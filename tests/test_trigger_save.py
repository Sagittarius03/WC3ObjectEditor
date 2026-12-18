"""Exercise save and recovery with pre-existing JASS bytes, without a compiler."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from core import memhack_api
from core.map_db import MapSession
from core.mpq import open_mpyq_archive
from core.mpq_writer import write_mpq
from core.trigger_blocks import integer, string
from core.trigger_project import TriggerProject
from core.api_archive_merger import ApiArchiveMerger
from ui.trigger_editor import CompilerError, TriggerEditorDialog, _CompileTask


SCRIPT = b"""globals
endglobals
function InitGlobals takes nothing returns nothing
endfunction
function main takes nothing returns nothing
    call InitGlobals()
endfunction
function config takes nothing returns nothing
endfunction
"""
OUTPUT = b"// saved script\n" + SCRIPT


class TriggerSaveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        self.root = folder / "Map.work" / "extracted"
        self.root.mkdir(parents=True)
        self.script = self.root / "war3map.j"
        self.script.write_bytes(SCRIPT)
        (self.root / "war3map.wtg").write_bytes(
            b"WTG!" + integer(7) + integer(1) + integer(1) + string("Tests")
            + integer(0) + integer(2) + integer(0) + integer(0))
        (self.root / "war3map.wct").write_bytes(integer(1) + b"\0" + integer(0) + integer(0))
        (self.root / "war3map.w3u").write_bytes(b"original objects")
        (self.root / "war3map.w3i").write_bytes(b"map info")
        (self.root / "war3map.w3e").write_bytes(b"terrain")
        (self.root / "other.txt").write_bytes(b"unrelated resource")
        self.path = write_mpq([(p.name, p) for p in self.root.iterdir()], folder / "Map.w3x")
        self.session = MapSession(self.path)
        self.session._source_snapshot.parent.mkdir()
        shutil.copy2(self.path, self.session._source_snapshot)
        self.session._source_signature = self.session._archive_signature(self.path)
        self.before = self.path.read_bytes()
        (self.root / "war3map.w3u").write_bytes(b"unsaved objects")
        # Never read the developer's local archive from an editor test.
        archive = ApiArchiveMerger(self.root.parent / "Missing.w3x")
        self.enterContext(patch("ui.trigger_editor.ApiArchiveMerger", return_value=archive))
        self.donor = TriggerProject(self.root, self.script)
        i = self.donor.add_source("Imported", 1, "vjass")
        self.donor.source[i] = "library Imported\n// Пример\nendlibrary\n"

    def dialog(self):
        dialog = TriggerEditorDialog(self.script, {}, {}, {}, self.root)
        dialog.live_check.setChecked(False)
        dialog._live_timer.stop()
        self.addCleanup(dialog.deleteLater)
        return dialog

    def edit(self, d):
        p = d.project
        imported, = p.import_triggers(self.donor, [0], [1])
        manual = p.add_source("Manual", 1, "vjass")
        for i in (imported, manual):
            d._add_file(p.triggers[i].name + ".j", i, p.source[i], folder=d.folder_items[1])
        d.tree.setCurrentItem(d.items[manual])
        d.editors[manual][1].insertPlainText("// Правка\n")
        self.assertTrue(d.items[manual].text(0).endswith(" *"))
        d._close_tab(d._tab_for(manual))
        d.editors[p.HEADER][1].insertPlainText("// header\n")
        return d._snapshot()

    def click_save(self, d, *, error=None):
        # Run the dispatch synchronously, using a fixture for the compiler output.
        with patch.object(_CompileTask, "_run", return_value=OUTPUT, side_effect=error), \
                patch.object(d.pool, "start", side_effect=lambda task: task.run()):
            d.save_button.click()

    def test_mpq_missing_branch_is_live_and_read_only(self):
        folder = self.root.parent
        wtg, wct = folder / "war3map.wtg", folder / "war3map.wct"
        wtg.write_bytes(self.donor.serialize_wtg())
        wct.write_bytes(self.donor.serialize(self.donor.source))
        archive = ApiArchiveMerger(write_mpq([(p.name, p) for p in (wtg, wct)], folder / "TriggerAPI.w3x"))
        with patch("ui.trigger_editor.ApiArchiveMerger", return_value=archive):
            d = self.dialog()
        self.assertEqual(d.missing_branch.childCount(), 1)
        child = d.missing_branch.child(0)
        self.assertEqual(child.text(0), "Imported · Imported")
        with patch.object(d, "_view_text") as preview:
            d.tree.itemActivated.emit(child, 0)
            preview.assert_called_once()
            self.assertEqual(preview.call_args.args[1], self.donor.source[0])
            self.assertTrue(preview.call_args.kwargs["jass"])
        d._refresh_missing()
        self.assertEqual(d.missing_branch.childCount(), 1)
        self.assertFalse(d.has_unpublished_edits())
        self.assertEqual(d.project.triggers, [])
        self.assertNotIn("Imported", d.project.assemble(d._snapshot())[0])
        d.editors[d.project.HEADER][1].setPlainText("library Imported\nendlibrary")
        d._refresh_missing()
        self.assertIsNone(d.missing_branch)
        d.editors[d.project.HEADER][1].clear()
        d._refresh_missing()
        self.assertEqual(d.missing_branch.childCount(), 1)
        self.assertEqual(self.path.read_bytes(), self.before)

    def test_editor_moves_and_bounds_after_api_fallback(self):
        from zipfile import ZipFile
        archive = ApiArchiveMerger(self.root.parent / "TriggerAPI.w3x")
        with ZipFile(archive.path, "w") as z:
            z.writestr("First.j", "// First")
            z.writestr("Other.j", "// Other")
        with patch("ui.trigger_editor.ApiArchiveMerger", return_value=archive):
            d = self.dialog()
        d.show()
        self.app.processEvents()
        self.assertLessEqual(d.height(), .88 * d.screen().availableGeometry().height())
        d.tree.setCurrentItem(d.items[0])
        d._step_item(1)
        self.assertEqual(d.project.order, [1, 0])
        d._move_item(d.items[0], d.folder_items[1], 0)
        self.assertEqual(d.project.triggers[0].category, 1)
        self.assertEqual(self.path.read_bytes(), self.before)
        self.assertEqual(self.script.read_bytes(), SCRIPT)
        d.hide()

    def test_failed_compile_recovers_new_and_imported_code_across_close(self):
        d = self.dialog()
        # Exercise the recovery path, independent of the UI's default
        # "save despite compiler errors" preference.
        d.ignore_errors.setChecked(False)
        edits = self.edit(d)
        self.click_save(d, error=CompilerError("fixture diagnostics"))
        self.assertTrue(d.draft_path.exists())
        self.assertEqual(self.path.read_bytes(), self.before)
        self.assertEqual(self.script.read_bytes(), SCRIPT)
        self.assertIn("*", d.items[1].text(0))
        self.session.cleanup(keep_extracted=True)
        reopened = self.dialog()
        self.assertEqual(reopened._snapshot(), edits)
        self.assertTrue(reopened.has_unpublished_edits())
        self.click_save(reopened)
        self.assertEqual(reopened.result(), QDialog.DialogCode.Accepted)
        self.assertFalse(reopened.draft_path.exists())
        self.assertEqual(TriggerProject(self.root, self.script).source, edits)

    def test_commit_failure_restores_working_files_and_keeps_edits(self):
        d = self.dialog()
        edits = self.edit(d)
        before = {f: f.read_bytes() for f in self.root.iterdir()}
        with patch("core.map_db.repack", side_effect=RuntimeError("archive is busy")):
            with self.assertRaisesRegex(RuntimeError, "archive is busy"):
                d.project.write(edits, OUTPUT, commit=self.session.save_triggers)
        self.assertEqual({f: f.read_bytes() for f in self.root.iterdir()}, before)
        self.assertEqual(self.path.read_bytes(), self.before)
        self.assertEqual(d._snapshot(), edits)
        self.assertTrue(d.has_unpublished_edits())
        self.path.write_bytes(b"updated elsewhere")
        with self.assertRaises(RuntimeError):
            d.project.write(edits, OUTPUT, commit=self.session.save_triggers)
        self.assertEqual(self.path.read_bytes(), b"updated elsewhere")
        self.assertEqual({f: f.read_bytes() for f in self.root.iterdir()}, before)

    def test_explicit_draft_clears_markers_but_does_not_publish(self):
        d = self.dialog()
        self.edit(d)
        d.draft_button.click()
        self.assertTrue(d.has_unpublished_edits())
        self.assertFalse(any(item.text(0).endswith(" *") for item in d.items.values()))
        self.assertNotIn("●", d.tabs.tabText(0))
        self.assertEqual(self.path.read_bytes(), self.before)
        self.assertEqual(self.script.read_bytes(), SCRIPT)

    def test_missing_api_warns_and_keeps_sources_without_publishing(self):
        d = self.dialog()
        # Missing runtime libraries must block save even when ordinary
        # compiler errors are allowed.
        d.ignore_errors.setChecked(True)
        d.editors[d.project.HEADER][1].insertPlainText('call SetUnitNameMemHack(null, "Test")')
        d._edits = d._snapshot()
        d._save_on_success = True
        task = _CompileTask("", "vjass", {}, {}, {}, self.root)
        task.memhack = memhack_api.plan(d._edits[d.project.HEADER])
        with patch.object(QMessageBox, "warning") as warning:
            d._compile_finished(None, CompilerError(task.memhack.error), task)
            warning.assert_called_once()
            self.assertIn("SetUnitNameMemHack", warning.call_args.args[2])
        self.assertEqual(self.dialog()._snapshot(), d._edits)
        self.assertEqual(self.path.read_bytes(), self.before)

    @unittest.skipUnless(os.name == "nt" and Path("MPQEditor.exe").is_file(), "MPQEditor")
    def test_workspace_only_save_is_published_once(self):
        d = self.dialog()
        edits = self.edit(d)
        d.project.write(edits, OUTPUT)
        current = TriggerProject(self.root, self.script)
        self.assertEqual(self.path.read_bytes(), self.before)
        self.assertTrue(current.write(current.source, OUTPUT, commit=self.session.save_triggers))
        saved = self.path.read_bytes()
        self.assertNotEqual(saved, self.before)
        self.assertFalse(current.write(current.source, OUTPUT, commit=self.session.save_triggers))
        self.assertEqual(self.path.read_bytes(), saved)
        self.assertEqual(self.path.with_suffix(".w3x.bak").read_bytes(), self.before)

    @unittest.skipUnless(os.name == "nt" and Path("MPQEditor.exe").is_file(), "MPQEditor")
    def test_archive_round_trip_and_repeated_save_with_unrelated_changes(self):
        d = self.dialog()
        edits = self.edit(d)
        jobs = []

        def pending(dialog, project, sources, output):
            jobs.append((project, sources, output))
            return jobs

        d.save_handler = pending
        self.click_save(d)
        self.assertTrue(d.is_compiling)
        self.assertIn("*", d.items[1].text(0))
        project, sources, output = jobs.pop()
        changed = project.write(sources, output, commit=self.session.save_triggers)
        d.finish_trigger_save(changed, None)
        self.assertTrue(d.modified)
        self.assertEqual(d.result(), QDialog.DialogCode.Accepted)
        self.assertFalse(any(item.text(0).endswith(" *") for item in d.items.values()))
        self.assertNotIn("●", d.tabs.tabText(0))
        self.assertEqual(self.path.with_suffix(".w3x.bak").read_bytes(), self.before)
        self.assertEqual(self.path.read_bytes(), self.session._source_snapshot.read_bytes())
        self.assertEqual(self.session._source_signature, self.session._archive_signature(self.path))
        reopened = self.path.parent / "reopened"
        reopened.mkdir()
        with open_mpyq_archive(self.path) as mpq:
            for name in ("war3map.j", "war3map.wtg", "war3map.wct"):
                (reopened / name).write_bytes(mpq.read_file(name))
            self.assertEqual(mpq.read_file("other.txt"), b"unrelated resource")
            self.assertEqual(mpq.read_file("war3map.w3u"), b"original objects")
        p = TriggerProject(reopened, reopened / "war3map.j")
        self.assertFalse(p.error)
        self.assertEqual(p.source, edits)
        self.assertEqual(p.script_bytes, OUTPUT)
        self.assertEqual([t.name for t in p.triggers], ["Imported", "Manual"])
        current = TriggerProject(self.root, self.script)
        edits[0] += "// second save\n"
        current.write(edits, OUTPUT, commit=self.session.save_triggers)
        with open_mpyq_archive(self.path) as mpq:
            self.assertIn(b"// second save", mpq.read_file("war3map.wct"))
            self.assertEqual(mpq.read_file("war3map.wtg"), p.wtg_bytes)
