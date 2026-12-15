import sqlite3
import struct
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from core.map_cleanup import analyze, apply
from core.release_optimizer import read_import_table, write_import_table


class CleanupTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "extracted"
        self.root.mkdir()
        self.trash = self.root.parent / "trash"
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
        CREATE TABLE map_object(pk INTEGER PRIMARY KEY,kind,object_id,origin_id,is_custom);
        CREATE TABLE map_object_field(object_pk,value_text,value_int);
        CREATE TABLE cleanup_whitelist(path);
        INSERT INTO map_object VALUES(1,'unit','h001','hfoo',1),(2,'ability','A001','AHbz',1),
          (3,'unit','h002','hfoo',1),(4,'unit','h003','h002',1),(5,'unit','h004','hfoo',1);
        INSERT INTO map_object_field VALUES(1,'A001',NULL),(2,'Effects/Blue Fire.mdl',NULL),
            (3,'h003',NULL),(4,'bad.mdx',NULL),(5,'BTNFire.blp',NULL);
        """)

        def add(path, data=b""):
            p = self.root / path
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)

        add("war3map.wts", b"STRING 7\n// h002\n{\nunused\n}")
        add("war3mapUnits.doo", b"\x01\0h001\x03")
        add("war3map.j", b'call Test(0x68303034,"Audio\\\\my sound.wav")')
        add("war3map.w3u", b"h002\0bad.mdx")
        add("war3map.w3e")
        add("war3mapMap.blp")
        add("Audio/my sound.wav")
        add("bad.mdx", b"unused.blp\0Shared.blp\0")
        add("unused.blp")
        add("orphan.blp")
        add("extra.xyz")
        add("BTNFire.blp")
        add("ReplaceableTextures/CommandButtonsDisabled/DISBTNFire.blp")
        add("Shared.blp")
        add("Effects/Blue Fire.mdx", b"MDLXTEXS" + struct.pack("<II260sI", 268, 0, b"Shared.blp", 0))
        write_import_table(self.root / "war3map.imp", 1, [(13, "bad.mdx"), (13, "Shared.blp")])
        add("(listfile)", b"bad.mdx\norphan.blp\nextra.xyz")

    def test_reachability_and_manifest(self):
        plan = analyze(self.db, self.root)
        self.assertEqual(plan.objects, [("unit", "h002"), ("unit", "h003")])
        self.assertEqual(
            {p.name for p in plan.files}, {"bad.mdx", "unused.blp", "orphan.blp", "extra.xyz"}
        )
        apply(self.db, self.root, plan, self.trash)
        self.assertEqual(read_import_table(self.root / "war3map.imp")[1], [(13, "Shared.blp")])
        self.assertTrue((self.trash / "files" / "bad.mdx").is_file())
        self.assertTrue((self.trash / "objects.sqlite").is_file())
        self.assertEqual(analyze(self.db, self.root).objects, [])
        self.assertEqual(analyze(self.db, self.root).files, [])

    def test_manual_exclusions_are_transitive(self):
        plan = analyze(self.db, self.root, keep_objects=[("unit", "h002")])
        self.assertEqual(plan.objects, [])
        self.assertNotIn(self.root / "unused.blp", plan.files)
        self.db.execute("INSERT INTO cleanup_whitelist VALUES ('bad.mdx')")
        self.assertNotIn(self.root / "unused.blp", analyze(self.db, self.root).files)

    def test_rollback(self):
        plan = analyze(self.db, self.root)
        with patch("core.map_cleanup.update_asset_manifest", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                apply(self.db, self.root, plan, self.trash)
        self.assertEqual(analyze(self.db, self.root), plan)

    def test_wts_lookup_and_object_exclusion(self):
        (self.root / "war3map.wts").write_text("STRING 7\n// h002\n{\nextra.xyz\n}")
        (self.root / "war3map.wtg").write_bytes(b"\0TRIGSTR_007\0")
        plan = analyze(self.db, self.root)
        self.assertNotIn(self.root / "extra.xyz", plan.files)
        self.assertIn(("unit", "h002"), plan.objects)
        self.db.execute("INSERT INTO cleanup_whitelist VALUES ('object:unit:h002')")
        plan = analyze(self.db, self.root)
        self.assertEqual(plan.objects, [])
        self.assertNotIn(self.root / "unused.blp", plan.files)
