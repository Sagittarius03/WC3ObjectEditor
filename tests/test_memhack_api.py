import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QTabBar, QWidget

from core import memhack_api as api
from core.trigger_blocks import Catalogue, integer, string
from core.trigger_project import TriggerProject
from core.api_archive_merger import ApiArchiveMerger
from ui.trigger_editor import CompilerError, TriggerEditorDialog, _CompileTask
from ui.trigger_blocks import Picker


BASE = """globals
endglobals
function InitGlobals takes nothing returns nothing
endfunction
function main takes nothing returns nothing
    call InitGlobals()
endfunction
function config takes nothing returns nothing
endfunction
"""
RENAME = 'call SetUnitNameMemHack(null, "Guard captain")'
HOST = "\n".join(f"library {name}\nendlibrary" for name in sorted(api.HOST)) + """
function Init_MemoryHack takes nothing returns nothing
endfunction
""" + "\n".join(e.signature.replace("function ", "native ", 1) for e in api.catalogue().values()
                if not e.library) + "\n"
HELPER = api.ROOT.parent / "jasshelper"


class LinkTests(unittest.TestCase):
    def test_public_gameplay(self):
        self.assertEqual(len(api.modules()), 49)
        self.assertEqual(len(api.catalogue()), 1258)
        self.assertEqual(api.catalogue()["SetUnitNameMemHack"].parameters, ("u", "newName"))
        for name in ["GetUnitDisplayNameMemHack", "ResetUnitNameMemHack", "GetAbilityOrderId",
                     "SetUnitModel", "GetFrameByName", "GetMouseWorldX", "GetGroupUnitCount"]:
            self.assertIn(name, api.catalogue())
        for name in ["WriteRealMemory", "ReadMemory", "OnChat", "Init_MemoryHack", "Init", "Tick"]:
            self.assertNotIn(name, api.catalogue())

    def test_adic_protects_only_stock_vjass_once(self):
        frame = api.modules()["APIMemoryFrameData"]
        protected = "//! nocjass\n" + frame + "\n//! endnocjass"
        self.assertEqual(api.protect_vjass(frame), protected)
        self.assertEqual(api.protect_vjass(protected), protected)
        modified = frame.replace("GetFrameType ", "CustomFrameType ", 1)
        self.assertEqual(api.protect_vjass(modified), modified)
        self.assertEqual(api.protect_vjass("nothing Test() {}"), "nothing Test() {}")

    def test_ignore_comments_definitions_literals_and_methods(self):
        text = r'''
// call SetUnitModel(null,"",true)
/* call SetUnitMaxLife(u, 500.)
   call ExecuteFunc("GetMouseWorldX") */
call BJDebugMsg("escaped \" SetUnitNameMemHack(")
call object.SetUnitModel()
function SetUnitAttackSpeed takes unit u, real speed returns nothing
endfunction
call SetUnitAttackSpeed(u, 1.)
'''
        self.assertFalse(api.plan(text).calls)
        self.assertFalse(api.plan(RENAME, {"SetUnitNameMemHack"}).calls)
        self.assertEqual(api.plan('call ExecuteFunc("GetMouseWorldX")').calls, ("GetMouseWorldX",))
        self.assertEqual(api.plan("call Foo(function GetMouseWorldX)").calls, ("GetMouseWorldX",))

    def test_full_pack_and_existing_library(self):
        existing = api.modules()["MemoryHackMouseAPI"]
        result = api.plan(HOST + existing + "\n" + RENAME)
        self.assertEqual(len(result.additions), 48)
        self.assertNotIn("MemoryHackMouseAPI", result.additions)
        self.assertIn("function SetUnitNameMemHack ", result.source())
        self.assertNotIn("TriggerRegisterPlayerChatEvent", result.source())
        self.assertNotIn("//! inject", result.source())
        self.assertFalse(api.plan(HOST + existing + "\n" + result.source() + RENAME).calls)

    def test_status_distinguishes_pending_sources_from_the_saved_script(self):
        with patch("utils.i18n.language", return_value="en"):
            report = api.installation_report(HOST + RENAME, BASE)
            self.assertIn("0 of 49", report)
            self.assertIn("UnitRenameCommand", report)
            source = HOST + api.plan(HOST + RENAME).source() + RENAME
            report = api.installation_report(source, "// function SetUnitNameMemHack takes")
            self.assertIn("49 of 49", report)
            self.assertIn("Active sources — SetUnitNameMemHack is implemented.", report)
            self.assertIn("Saved war3map.j — No implementation", report)
            self.assertNotIn("offer to install", report)

    def test_missing_runtime_and_name_conflict(self):
        self.assertTrue(api.plan(RENAME).error)
        conflict = api.plan(HOST + "function GetMouseWorldX takes nothing returns real\n"
                            "return 1.\nendfunction\n" + RENAME)
        self.assertIn("GetMouseWorldX", conflict.error)
        self.assertFalse(conflict.source())

    @unittest.skipUnless(os.name == "nt" and (HELPER / "clijasshelper.exe").is_file(), "JassHelper")
    def test_real_compiler_checks_types_without_saving_placeholder_natives(self):
        with tempfile.TemporaryDirectory() as temp:
            def task(call):
                return _CompileTask(BASE.replace("call InitGlobals()", call), "vjass",
                                    {"jass": str(HELPER / "clijasshelper.exe")},
                                    {"jass": '--scriptonly "{common}" "{blizzard}" "{input}" "{output}"'},
                                    {"common": str(HELPER / "common.j"),
                                     "blizzard": str(HELPER / "Blizzard.j")}, Path(temp))

            check = task(RENAME)
            check.check_only = True
            self.assertIsNone(check._run())
            with self.assertRaisesRegex(CompilerError, "MemHack"):
                task(RENAME)._run()
            wrong = task("call SetUnitNameMemHack(null, 123)")
            wrong.check_only = True
            with self.assertRaises(CompilerError):
                wrong._run()
            self.assertEqual(list(Path(temp).iterdir()), [])


class EditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "map"
        self.root.mkdir()
        self.script = self.root / "war3map.j"
        self.script.write_text(BASE, encoding="utf-8")
        (self.root / "war3map.wtg").write_bytes(
            b"WTG!" + integer(7) + integer(1) + integer(1) + string("Tests")
            + integer(0) + integer(2) + integer(0) + integer(0))
        (self.root / "war3map.wct").write_bytes(integer(1) + b"\0" + integer(0) + integer(0))
        # Never read the developer's local archive from an editor test.
        archive = ApiArchiveMerger(self.root.parent / "Missing.w3x")
        self.enterContext(patch("ui.trigger_editor.ApiArchiveMerger", return_value=archive))
        self.dialog = TriggerEditorDialog(self.script, {}, {}, {}, self.root)
        self.dialog._live_timer.stop()
        self.addCleanup(self.dialog.deleteLater)

    def test_close_background_last_and_reopen_dirty_with_undo(self):
        d = self.dialog
        d.show()
        self.app.processEvents()
        self.assertTrue(d.tabs.tabsClosable())
        self.assertEqual(d.api_types["SetUnitNameMemHack"], (["unit", "string"], "boolean"))
        editor = d._active_editor()
        editor.insertPlainText("// draft")
        d.tree.setCurrentItem(d.items[d.project.GENERATED])
        self.assertEqual(d.tabs.count(), 2)
        close = next(button for side in QTabBar.ButtonPosition if (button := d.tabs.tabButton(0, side)))
        QTest.mouseClick(close, Qt.MouseButton.LeftButton)
        self.assertEqual(d.tabs.count(), 1)
        self.assertTrue(d._active_editor().isReadOnly())
        QTest.keyClick(d._active_editor(), Qt.Key.Key_W, Qt.KeyboardModifier.ControlModifier)
        self.app.processEvents()
        self.assertEqual(d.tabs.count(), 0)
        self.assertIsNone(d._active_editor())
        self.assertFalse(d.source_path.text())
        self.assertEqual(d._snapshot()[d.project.HEADER], "// draft")
        d.tree.setCurrentItem(d.items[d.project.HEADER])
        self.assertIs(d._active_editor(), editor)
        self.assertIn("●", d.tabs.tabText(0))
        editor.undo()
        self.assertEqual(editor.toPlainText(), "")
        d.tree.setCurrentItem(d.items[d.project.GENERATED])
        d.tabs.tabCloseRequested.emit(d.tabs.currentIndex())
        self.assertIs(d._active_editor(), editor)

    def test_cancel_then_install_preserves_sources(self):
        d = self.dialog
        d._edits = {d.project.HEADER: RENAME}
        d._save_on_success = True
        task = _CompileTask("", "vjass", {}, {}, {}, self.root)
        task.memhack = api.plan(HOST + RENAME)
        before = {path: path.read_bytes() for path in self.root.iterdir()}
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Cancel) as msg:
            d._compile_finished(b"unused", None, task)
            self.assertIn("SetUnitNameMemHack", msg.call_args.args[2])
        self.assertEqual(before, {path: path.read_bytes() for path in self.root.iterdir()})
        self.assertFalse(d.project.structure_changed)
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Yes):
            d._compile_finished(BASE.encode(), None, task)
        saved = TriggerProject(self.root, self.script)
        self.assertFalse(saved.error)
        self.assertEqual(saved.source[saved.HEADER], RENAME)
        self.assertEqual(saved.source[0].count("function SetUnitNameMemHack takes"), 1)
        self.assertEqual(len(api.LIBRARY.findall(saved.source[0])), 49)

    def test_block_search_picks_set_instead_of_reset(self):
        panel = QWidget()
        panel.host = self.dialog
        panel.cat = Catalogue(b"[TriggerActions]\nCustomScriptCode=0,scriptcode\n")
        picker = Picker(panel, 2)
        picker.select.setCurrentIndex(picker.select.findData("MemHack v1.7"))
        self.assertEqual(picker.listing.count(), len(api.catalogue()))
        picker.query.setText("SetUnitNameMemHack")
        with patch.object(Picker, "exec", return_value=True):
            picked = picker.pick()
        self.assertEqual(picked.name, "CustomScriptCode")
        self.assertEqual(picked.arguments[0].value, "call SetUnitNameMemHack(u, newName)")

    def test_world_editor_rebuild_deduplicates_custom_helpers(self):
        project = self.dialog.project
        helper = "function Init_Example takes nothing returns nothing\nendfunction\n"
        project.script = BASE.replace("function main", helper + "function main")
        text, _ = project.assemble({project.HEADER: helper})
        self.assertEqual(text.count("function Init_Example takes"), 1)

    def test_library_initialization_does_not_accumulate_in_main(self):
        project = self.dialog.project
        project.script = BASE.replace("call InitGlobals()", 'call InitGlobals()\n'
                                      'call ExecuteFunc("UnitRenameCommand___Init")\n'
                                      'call ExecuteFunc("Other___Init")')
        text, _ = project.assemble({project.HEADER: api.modules()["UnitRenameCommand"]})
        self.assertNotIn('ExecuteFunc("UnitRenameCommand___Init")', text)
        self.assertIn('ExecuteFunc("Other___Init")', text)
