"""Selective MIX export and rollback using a real embedded MPQ."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from core.map_split import create_selection_mix
from core.mpq import open_mpyq_archive
from core.mpq_writer import write_mpq
from core.release_optimizer import read_import_table, write_import_table


class SelectionMixTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.root = base / "map"
        self.folder = self.root / "Models"
        self.model = self.folder / "Sub" / "sample.mdx"
        self.model.parent.mkdir(parents=True)
        self.model.write_bytes(b"model")
        self.texture = self.root / "icon.blp"
        self.texture.write_bytes(b"texture")
        self.keep = self.root / "keep.txt"
        self.keep.write_bytes(b"keep")
        self.imp = self.root / "war3map.imp"
        write_import_table(self.imp, 1, [(13, r"Models\Sub\sample.mdx"), (13, "icon.blp"),
                                         (13, "keep.txt")])
        self.output = base / "addon.mix"
        self.template = base / "template.mix"
        payload = base / "template.mpq"
        write_mpq([("old.txt", self.keep)], payload)
        self.template.write_bytes(b"MZ" + bytes(510) + payload.read_bytes())

    def export(self, *paths, remove=False):
        return create_selection_mix(self.root, paths, self.output, self.template, remove=remove)

    def test_copy_only_preserves_names_and_ignores_overlapping_selections(self):
        before = self.imp.read_bytes()
        count, changes = self.export(self.model, self.folder, self.texture)
        self.assertEqual(count, 2)
        self.assertFalse(changes.changed)
        self.assertEqual(self.imp.read_bytes(), before)
        with open_mpyq_archive(self.output, listfile=True) as archive:
            self.assertEqual(set(archive.files), {rb"Models\Sub\sample.mdx", b"icon.blp"})
            self.assertEqual(archive.read_file(r"Models\Sub\sample.mdx"), self.model.read_bytes())
            self.assertEqual(archive.read_file("icon.blp"), self.texture.read_bytes())

    def test_single_file_keeps_parent_folders(self):
        count, changes = self.export(self.model, remove=True)
        self.assertEqual(count, 1)
        self.assertEqual(changes.removed, (r"Models\Sub\sample.mdx",))
        self.assertTrue(self.model.parent.is_dir())
        self.assertFalse(self.model.exists())
        self.assertEqual(self.texture.read_bytes(), b"texture")

    def test_remove_updates_imports_and_leaves_other_files(self):
        count, changes = self.export(self.folder, self.texture, remove=True)
        self.assertEqual(count, 2)
        self.assertTrue(changes.folders_changed)
        self.assertEqual(set(changes.removed), {r"Models\Sub\sample.mdx", "icon.blp"})
        self.assertFalse(self.folder.exists())
        self.assertFalse(self.texture.exists())
        self.assertEqual(self.keep.read_bytes(), b"keep")
        self.assertEqual(read_import_table(self.imp), (1, [(13, "keep.txt")]))

    def test_failed_build_or_manifest_preserves_sources(self):
        with patch("core.map_split.create_embedded_mix", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.export(self.folder, remove=True)
        self.assertFalse(self.output.exists())
        self.assertEqual(self.model.read_bytes(), b"model")
        self.imp.write_bytes(b"invalid")
        with self.assertRaisesRegex(RuntimeError, "MIX создан"):
            self.export(self.folder, remove=True)
        self.assertTrue(self.output.is_file())
        self.assertEqual(self.model.read_bytes(), b"model")
        self.assertEqual(self.imp.read_bytes(), b"invalid")

    def test_rejects_protected_files_and_existing_outputs(self):
        with self.assertRaises(ValueError):
            self.export(self.imp, remove=True)
        self.output.write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            self.export(self.texture, remove=True)
        self.assertEqual(self.output.read_bytes(), b"existing")
        self.assertTrue(self.texture.exists())
