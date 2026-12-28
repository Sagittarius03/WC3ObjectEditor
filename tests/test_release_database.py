import tempfile
import unittest
from pathlib import Path

from core.release_optimizer import (
    PROTECTED_TRIGGER_STUB,
    read_import_table,
    transform_release_files,
    write_import_table,
)


class ReleaseDatabaseTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.keep = ["war3map.w3u", "war3mapUnits.doo", "war3map.j", "custom.db",
                     "models/war3map.db", "war3map.wtg", "war3map.wct"]
        self.drop = ["War3Map.DB", "war3map.db-wal", "war3map.db-shm"]
        for name in self.keep + self.drop:
            path = self.root / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b"original")
        self.imp = self.root / "war3map.imp"
        write_import_table(self.imp, 1, [(13, "war3map.db"), (13, "war3map.db-journal"),
                                         (13, "custom.db"), (13, "models\\war3map.db")])

    def transform(self, **kwargs):
        return transform_release_files(
            self.root, optimize_scripts=False, protect_scripts_and_names=False,
            protect_editor_data=kwargs.pop("protect_editor_data", False), **kwargs)

    def test_only_database(self):
        self.assertEqual(self.transform(remove_map_db=True), {*self.drop, "war3map.imp"})
        for name in self.drop:
            self.assertFalse((self.root / name).exists())
        for name in self.keep:
            self.assertEqual((self.root / name).read_bytes(), b"original")
        self.assertEqual(read_import_table(self.imp)[1],
                         [(13, "custom.db"), (13, "models\\war3map.db")])
        self.assertEqual(self.transform(remove_map_db=True), set())

    def test_optional_unless_full_protection(self):
        self.assertEqual(self.transform(), set())
        self.assertTrue((self.root / self.drop[0]).is_file())
        self.transform(protect_editor_data=True)
        self.assertFalse((self.root / self.drop[0]).exists())
        self.assertEqual((self.root / "war3map.wtg").read_bytes(), PROTECTED_TRIGGER_STUB)
