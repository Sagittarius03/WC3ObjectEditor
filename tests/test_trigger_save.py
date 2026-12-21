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

    def test_mpq_has_no_preview_or_implicit_import(self):
        folder = self.root.parent
        wtg, wct = folder / "war3map.wtg", folder / "war3map.wct"
        wtg.write_bytes(self.donor.serialize_wtg())
        wct.write_bytes(self.donor.serialize(self.donor.source))
        archive = ApiArchiveMerger(write_mpq([(p.name, p) for p in (wtg, wct)], folder / "TriggerAPI.w3x"))
        with patch("ui.trigger_editor.ApiArchiveMerger", return_value=archive):
            d = self.dialog()
        titles = [d.tree.topLevelItem(i).text(0) for i in range(d.tree.topLevelItemCount())]
        self.assertFalse(any("TriggerAPI" in title for title in titles))
        self.assertFalse(d.has_unpublished_edits())
        self.assertEqual(d.project.triggers, [])
        self.assertNotIn("Imported", d.project.assemble(d._snapshot())[0])
        self.assertEqual(self.path.read_bytes(), self.before)

    def test_deleted_source_does_not_return_after_source_only_save(self):
        self.script.write_bytes(SCRIPT.replace(b"function main", b"""function Init_Obsolete takes nothing returns nothing
call Nonexistent()
endfunction
function InitTrig_API takes nothing returns nothing
call TimerStart(CreateTimer(),0.,false,function Init_Obsolete)
endfunction
function InitCustomTriggers takes nothing returns nothing
call InitTrig_API()
endfunction
function main""").replace(b"call InitGlobals()", b"call InitGlobals()\ncall InitCustomTriggers()"))
        project = TriggerProject(self.root, self.script)
        code, _ = project.assemble(project.source)
        self.assertNotIn("Obsolete", code)
        self.assertNotIn("InitTrig_API", code)
        self.assertIn("call InitCustomTriggers()", code)

    def test_stale_initializers_are_not_restored(self):
        p = TriggerProject(self.root, self.script)
        i = p.add_source("Keep", 1, "jass")
        p.source[i] = "function InitTrig_Keep takes nothing returns nothing\nendfunction\n"
        p.script = p.script.replace("function InitGlobals", """function Removed__Init takes nothing returns nothing
endfunction
function InitGlobals""").replace("function main", """function InitCustomTriggers takes nothing returns nothing
call InitTrig_Keep()
endfunction
function main""").replace("call InitGlobals()", """call InitGlobals()
call ExecuteFunc("Removed__Init")
call InitTrig_Keep()""")
        code, _ = p.assemble(p.source)
        self.assertNotIn("Removed__Init", code)
        self.assertEqual(code.count("call InitTrig_Keep()"), 1)
        self.assertIn("call InitTrig_Keep()", code.split("function main")[1])

    def test_delete_and_save_twice_keeps_remaining_source(self):
        d = self.dialog()
        self.edit(d)
        d.tree.setCurrentItem(d.items[0])
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            d._delete_selected()
        expected = d._snapshot()[1]
        self.click_save(d)
        self.assertEqual(d._snapshot()[0], expected)
        self.assertNotIn(1, d.editors)
        self.click_save(d)
        self.assertEqual(TriggerProject(self.root, self.script).source[0], expected)

    def test_find_navigation_replace_undo_and_escape(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest

        d = self.dialog()
        d.show()
        d.tree.setCurrentItem(d.items[d.project.HEADER])
        editor = d._active_editor()
        original = "😀 Foo1 Foo2 foobar Foo3"
        editor.setPlainText(original)
        editor.setFocus()
        self.app.processEvents()
        QTest.keyClick(editor, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
        self.assertTrue(d.search_panel.isVisible())
        self.assertFalse(d.replace_row.isVisible())
        d.search_regex.setChecked(True)
        d.find_text.setText(r"foo(\d)")
        self.assertEqual(editor.textCursor().selectedText(), "Foo1")
        self.assertEqual(len(editor.search_marks), 3)
        QTest.keyClick(d.find_text, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(editor.textCursor().selectedText(), "Foo3")
        QTest.keyClick(d.find_text, Qt.Key.Key_F3)
        self.assertEqual(editor.textCursor().selectedText(), "Foo1")
        d.expand_replace.click()
        d.replace_text.setText("bar$1")
        d.replace_all_button.click()
        self.assertEqual(editor.toPlainText(), "😀 bar1 bar2 foobar bar3")
        editor.undo()
        self.assertEqual(editor.toPlainText(), original)
        d.find_text.setText("[")
        self.assertFalse(editor.search_marks)
        self.assertTrue(d.find_count.toolTip())
        QTest.keyClick(d.find_text, Qt.Key.Key_Escape)
        self.assertFalse(d.search_panel.isVisible())
        self.assertTrue(d.isVisible())
        d.hide()

    def test_project_filter_navigation_and_replace(self):
        d = self.dialog()
        self.edit(d)
        d.show()
        d._show_project_search(True)
        d.project_query.setText("sample")
        d.project_include.setText("*.j")
        d.project_exclude.setText("*Manual.j")
        d.project_generated.setChecked(True)
        for index in (0, 1, d.project.GENERATED):
            d.editors[index][1].setPlainText("😀 sample\nSample")
        with patch.object(d.pool, "start", side_effect=lambda job: job.run()):
            d._search_project()
            self.assertEqual(d.project_results.topLevelItemCount(), 2)
            d._next_search_result(backward=True)
            self.assertEqual(d._active_editor().textCursor().selectedText(), "Sample")
            d._next_search_result()
            self.assertEqual(d._active_editor().textCursor().selectedText(), "sample")
            d.project_replace_text.setText("new")
            with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
                d._replace_project_all()
            self.assertEqual(d.editors[0][1].toPlainText(), "😀 sample\nSample")
            with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                d._replace_project_all()
            self.assertEqual(d.editors[0][1].toPlainText(), "😀 new\nnew")
            for index in (1, d.project.GENERATED):
                self.assertEqual(d.editors[index][1].toPlainText(), "😀 sample\nSample")
        d.hide()

    def test_quick_open_by_partial_path(self):
        from ui.trigger_search import QuickOpen
        d = self.dialog()
        self.edit(d)
        popup = QuickOpen(d, [(index, d.project.filename(index)) for index in d.editors])
        popup.query.setText("ts/mnl")
        self.assertEqual(popup.results.count(), 1)
        self.assertTrue(popup.results.currentItem().text().endswith("Manual.j"))

    def test_translated_errors_and_search_invalidation(self):
        d = self.dialog()
        d._edits = d._snapshot()
        task = _CompileTask("", "vjass", {}, {}, {}, self.root)
        error = CompilerError("logs\\currentmapscript.j\nJASSHelper - Step 2 (structs)\n"
                              "Line 2: Broken\nLine 2: Broken\nLine 3: Other\n3", "one\ntwo\nthree", True)
        d._compiler_diagnostics(error, task)
        self.assertEqual(d.diagnostics.rowCount(), 2)
        self.assertTrue(d.diagnostics.item(0, 0).text())
        with patch.object(d, "_view_text") as view:
            d._next_problem()
            self.assertEqual(view.call_args.kwargs["line"], 2)
        d.show()
        d._show_project_search()
        d.project_query.setText("InitGlobals")
        with patch.object(d.pool, "start", side_effect=lambda job: job.run()):
            d._search_project()
            self.assertEqual(d.project_results.topLevelItemCount(), 0)
            d.project_generated.setChecked(True)
            d._search_project()
            self.assertEqual(d.project_results.topLevelItemCount(), 1)
            old = d._project_search_generation
            d.project_query.clear()
            d._project_search_finished(old, [(-2, 0, 1, 1, "stale")], "")
            self.assertEqual(d.project_results.topLevelItemCount(), 0)
        d.hide()

    def test_editor_moves_and_bounds_after_api_fallback(self):
        from zipfile import ZipFile
        archive = ApiArchiveMerger(self.root.parent / "TriggerAPI.w3x")
        with ZipFile(archive.path, "w") as z:
            z.writestr("First.j", "// First")
            z.writestr("Other.j", "// Other")
        from PySide6.QtCore import QSettings
        settings = QSettings(str(self.root.parent / "test.ini"), QSettings.Format.IniFormat)
        with patch("ui.trigger_editor.ApiArchiveMerger", return_value=archive), \
                patch("ui.trigger_editor.QSettings", return_value=settings):
            first = self.dialog()
            self.assertFalse(first.project.triggers)
            settings.setValue(first._legacy_zip_key, True)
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
