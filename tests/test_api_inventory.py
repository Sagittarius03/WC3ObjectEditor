from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from core.api_archive_merger import ApiArchiveMerger
from core.api_packages import import_packages, install_bundled_packages
from core.api_inventory import audit, compare_libraries
from core.mpq_writer import write_mpq
from core.trigger_blocks import integer, string
from core.trigger_project import TriggerProject


class InventoryTests(unittest.TestCase):
    def test_bundled_chat_import_is_standalone_and_idempotent(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            directory = root / "APIs"
            install_bundled_packages(Path(__file__).resolve().parents[1] / "APIs", directory)
            (root / "war3map.wtg").write_bytes(
                b"WTG!" + integer(7) + integer(1) + integer(1) + string("Tests")
                + integer(0) + integer(2) + integer(0) + integer(0))
            (root / "war3map.wct").write_bytes(integer(1) + b"\0" + integer(0) + integer(0))
            project = TriggerProject(root, root / "war3map.j")
            enabled = ["TriggerAPI/Chat.j"]
            report = import_packages(project, directory, enabled, b"", {})
            self.assertEqual(len(report.added), 1, report.notes)
            chat = project.source[report.added[0]]
            self.assertIn("library TriggerAPIChat initializer Setup", chat)
            self.assertIn('set channel[i]="global"', chat)
            self.assertNotIn("Evial", chat)
            self.assertNotIn("Roles.god", chat)
            self.assertFalse(import_packages(project, directory, enabled, b"", {}).added)
            enabled.append("TriggerAPI/Multiplayer.j")
            self.assertEqual(len(import_packages(project, directory, enabled, b"", {}).added), 1)

    def test_comments_disabled_duplicates_and_unknown(self):
        report = compare_libraries({"A", "B", "C", "D", "E"}, [
            (True, "/*\nlibrary C\n*/\nlibrary_once A\nendlibrary\n// library B"),
            (False, "library B"),
            (None, "library D"),
            (True, "library E\nendlibrary\nlibrary E")])
        self.assertEqual(dict(report.rows), {"A": "ok", "B": "disabled", "C": "missing",
                                              "D": "unknown", "E": "duplicate"})

    def test_mpq_inventory_and_unsaved_edits(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            root = folder / "extracted"
            root.mkdir()
            script = root / "war3map.j"
            wct = root / "war3map.wct"
            wtg = root / "war3map.wtg"
            wtg.write_bytes(b"WTG!" + integer(7) + integer(1) + integer(1) + string("Tests")
                            + integer(0) + integer(2) + integer(0) + integer(0))
            wct.write_bytes(integer(1) + b"\0" + integer(0) + integer(0))
            project = TriggerProject(root, script)
            index = project.add_source("Example", 1, "jass")
            project.source[index] = "library Demo\nendlibrary"
            project.source[-1] = "library_once Header\nendlibrary"
            wct.write_bytes(project.serialize(project.source))
            archive = ApiArchiveMerger(write_mpq([("war3map.wct", wct)], folder / "TriggerAPI.w3x"))
            project.touch(index, enabled=False)
            wtg.write_bytes(project.serialize_wtg())
            before = {p: p.read_bytes() for p in (wct, wtg, archive.path)}
            report = audit(root, archive=archive)
            self.assertEqual(dict(report.rows), {"Demo": "disabled", "Header": "ok"}, report.error)
            project.touch(index, enabled=True)
            edits = dict(project.source)
            edits[-1] = ""
            report = audit(root, archive=archive, project=project, edits=edits)
            self.assertEqual(dict(report.rows), {"Demo": "ok", "Header": "missing"})
            self.assertTrue(all(p.read_bytes() == data for p, data in before.items()))
            archive.path.write_bytes(b"broken")
            self.assertTrue(audit(root, archive=archive).error)
