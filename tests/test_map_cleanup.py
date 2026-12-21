import os
import sqlite3
import struct
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from core.map_cleanup import analyze, apply, clean_release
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

    def test_release_defaults_to_files_and_keeps_object_dependencies(self):
        source = self.root.parent / "source.db"
        with closing(sqlite3.connect(source)) as original:
            self.db.backup(original)
        before = (self.root / "war3map.w3u").read_bytes()
        self.assertEqual(clean_release(self.root, source), (0, 2))
        self.assertEqual((self.root / "war3map.w3u").read_bytes(), before)
        with closing(sqlite3.connect(self.root / "war3map.db")) as staged:
            self.assertEqual(staged.execute("SELECT count(*) FROM map_object").fetchone()[0], 5)
        for name in ("bad.mdx", "unused.blp", "Shared.blp"):
            self.assertTrue((self.root / name).exists())
        self.assertFalse((self.root / "orphan.blp").exists())

    def test_object_cleanup_alone_leaves_imports_intact(self):
        self.db.execute("CREATE TABLE map_config(key PRIMARY KEY, value)")
        source = self.root.parent / "source.db"
        with closing(sqlite3.connect(source)) as original:
            self.db.backup(original)
        manifest = (self.root / "war3map.imp").read_bytes()
        with patch("core.map_cleanup.build_files") as export:
            self.assertEqual(clean_release(self.root, source, remove_files=False, remove_objects=True), (2, 0))
        export.assert_called_once_with(self.root / "war3map.db", self.root, only={"w3u"})
        self.assertEqual((self.root / "war3map.imp").read_bytes(), manifest)
        self.assertTrue((self.root / "orphan.blp").exists())
        with closing(sqlite3.connect(source)) as original:
            self.assertEqual(original.execute("SELECT count(*) FROM map_object").fetchone()[0], 5)

    def test_indexed_spawn_keeps_siblings_and_their_dependencies(self):
        self.db.executescript("""
        INSERT INTO map_object VALUES (6,'unit','zGM0','hfoo',1),(7,'unit','zGM1','hfoo',1),
            (8,'unit','zGM9','hfoo',1),(9,'unit','zGN1','hfoo',1);
        INSERT INTO map_object_field VALUES(8,'h002',NULL);
        """)
        for script, expression in (("j", "'zGM0' + j"), ("j", "j+'zGM0'"),
                                   ("j", "0x7A474D30+j"), ("j", f"{int.from_bytes(b'zGM0', 'big')}+j"),
                                   ("lua", 'FourCC("zGM0") + j')):
            with self.subTest(expression=expression):
                path = self.root / ("war3map." + script)
                path.write_text(f"call CreateUnit(p, {expression}, x, y, 0)\ncall Use('h004')")
                plan = analyze(self.db, self.root)
                self.assertEqual(plan.objects, [("unit", "zGN1")])
                self.assertNotIn(self.root / "unused.blp", plan.files)
                path.unlink()
        (self.root / "war3map.j").write_bytes(b"call CreateUnit(p, 'zGM0', x, y, 0)")
        self.assertIn(("unit", "zGM9"), analyze(self.db, self.root).objects)

    def test_portrait_and_its_textures_follow_the_model(self):
        portrait = self.root / "Effects/Blue Fire_Portrait.mdx"
        portrait.write_bytes(b"face.blp\0")
        texture = self.root / "face.blp"
        texture.touch()
        plan = analyze(self.db, self.root)
        self.assertNotIn(portrait, plan.files)
        self.assertNotIn(texture, plan.files)

    def test_release_dialog_cleanup_flags_are_independent(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from ui.map_release_dialog import MapReleaseDialog

        self.app = QApplication.instance() or QApplication([])
        db = SimpleNamespace(get_map_info=dict, get_config=lambda key, default: default)
        dialog = MapReleaseDialog(db, session=SimpleNamespace(extracted_dir=self.root))
        self.addCleanup(dialog.close)
        self.assertFalse(dialog.cleanup.isChecked())
        self.assertFalse(dialog.cleanup_objects.isChecked())
        for files, objects in ((True, False), (False, True), (True, True), (False, False)):
            dialog.cleanup.setChecked(files)
            dialog.cleanup_objects.setChecked(objects)
            dialog._apply({}, {}, None)
            self.assertEqual(dialog.options()["cleanup"], files)
            self.assertEqual(dialog.options()["cleanup_objects"], objects)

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
