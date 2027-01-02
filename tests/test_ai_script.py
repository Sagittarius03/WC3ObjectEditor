import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core.ai_script import StepError, plan_steps
from core.director import Chapter, ai_plan, dump_project, load_project, orders

RECRUIT = dict(action="recruit", squad="Дозор", unit="hfoo", player=2, count=4, x=10, y=-20)
WAVE = ["1500", "2", "hrif", "2", "0", "0", "attack", "400", "0"]
STEPS = [
    RECRUIT,
    dict(action="guard", squad="Дозор"),
    dict(action="wait", ms=1000),
    dict(action="move", squad="дозор", x=-30, y=40),
    dict(action="wait", ms=1000),
    dict(action="attack", squad="Дозор", x=600, y=700),
    dict(action="wait", ms=5000),
    dict(action="retreat", squad="Дозор"),
    dict(action="signal", trigger="gg_trg_Gate"),
]
HELPER = Path(__file__).resolve().parents[1] / "assets/toolchain/jasshelper"


def check_jass(code):
    with TemporaryDirectory() as temp:
        path = Path(temp) / "commands.j"
        path.write_text(
            "globals\ntrigger gg_trg_Gate = null\nendglobals\n"
            "function TestCommands takes nothing returns nothing\n" + code + "\nendfunction\n",
            encoding="utf8",
        )
        result = subprocess.run(
            [HELPER / "pjass.exe", "common.j", "Blizzard.j", path],
            cwd=HELPER,
            capture_output=True,
            timeout=30,
        )
        if result.returncode:
            raise AssertionError((result.stdout + result.stderr).decode(errors="replace")[-2000:])


class ScriptTests(unittest.TestCase):
    def test_shared_clock_and_cleanup(self):
        plan = ai_plan([WAVE], STEPS)
        self.assertEqual(
            [t for t, *_ in plan.trace], [0, 0, 0, 1000, 1000, 1500, 2000, 2000, 7000, 7000]
        )
        code = orders([WAVE], STEPS)
        self.assertEqual(code.count("TriggerSleepAction(0.500)"), 2)
        self.assertIn('GroupPointOrder(evSquad1, "move", 10.0, -20.0)', code)
        self.assertLess(code.index("ConditionalTriggerExecute"), code.index("DestroyGroup"))
        self.assertEqual(code.count("CreateGroup()"), 1)
        self.assertEqual(code.count("DestroyGroup("), 1)
        self.assertNotIn("Дозор", code)
        self.assertIn("TriggerSleepAction(1.000)", orders([], [dict(action="wait", ms=1000)]))

    def test_multiple_squads_and_validation(self):
        code = orders([], [RECRUIT, dict(RECRUIT, squad="Атака"), dict(RECRUIT, unit="hrif")])
        self.assertEqual(code.count("CreateGroup()"), 2)
        self.assertEqual(code.count("GroupAddUnit("), 3)
        for bad in (
            dict(RECRUIT, player=0),
            dict(RECRUIT, count=True),
            dict(RECRUIT, unit="'bad"),
            dict(RECRUIT, squad=" "),
            dict(RECRUIT, extra=1),
            dict(action="oops"),
            dict(action="wait", ms=-1),
            dict(action="signal", trigger="gg_trg_x)"),
            dict(action="move", squad="Нет", x=1, y=2),
        ):
            with self.subTest(step=bad), self.assertRaises(StepError):
                plan_steps([bad])
        for steps in ([RECRUIT, dict(RECRUIT, player=3)], [dict(action="wait", ms=86400000)] * 2):
            with self.assertRaises(StepError) as error:
                plan_steps(steps)
            self.assertEqual(error.exception.row, 1)
        with self.assertRaisesRegex(StepError, "gg_trg_Gate"):
            plan_steps(STEPS, [])

    def test_chapter_start_opt_in_and_validation(self):
        from core.campaign import install_chapter_ai
        script = "globals\nendglobals\nfunction main takes nothing returns nothing\nendfunction\n"
        c = Chapter("Старт", Path("a.w3x"), [WAVE], steps=STEPS)
        self.assertEqual(install_chapter_ai(script, c), script)
        c.ai_start_ms = 0
        with self.assertRaisesRegex(ValueError, "gg_trg_Gate"):
            install_chapter_ai(script, c)
        c.steps = [RECRUIT, dict(action="patrol", squad="Дозор", x=0, y=1),
                   dict(action="stop", squad="Дозор")]
        modified = install_chapter_ai(script, c)
        self.assertIn("TriggerRegisterTimerEvent(t, 0.000, false)", modified)
        with self.assertRaises(ValueError):
            install_chapter_ai(modified, c)
        for delay in (False, -1, 86400001):
            c.ai_start_ms = delay
            with self.assertRaises(ValueError):
                install_chapter_ai(script, c)

    def test_portable_version(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        path = root / "campaign.json"
        chapters = [Chapter("Карта"), Chapter("Глава", root / "gate.w3x", [WAVE])]
        data = json.loads(dump_project(chapters, root))
        self.assertEqual(data["version"], 1)
        self.assertNotIn("steps", data["missions"][1])
        chapters[1].steps = STEPS
        path.write_text(dump_project(chapters, root), encoding="utf8")
        self.assertEqual(json.loads(path.read_text(encoding="utf8"))["version"], 2)
        self.assertEqual(load_project(path), chapters)

    @unittest.skipUnless(os.name == "nt" and (HELPER / "pjass.exe").is_file(), "pJass")
    def test_standalone_pjass(self):
        check_jass(orders([WAVE], STEPS))


class ScriptWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from PySide6.QtCore import QEvent
        from PySide6.QtWidgets import QDialog
        from ui.director import Director

        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.host = QDialog()
        self.host.session = None
        # No outer app.exec() is running in unittest. Drain deferred widget
        # deletion before removing the temporary map and opening another test.
        self.addCleanup(self.app.sendPostedEvents, None, QEvent.DeferredDelete)
        self.addCleanup(self.host.deleteLater)
        self.editor = Director(self.host)
        self.editor.tabs.setCurrentIndex(1)
        self.panel = self.editor.script_panel
        self.editor.ai_tabs.setCurrentWidget(self.panel)

    def test_demo_reorder_validation_and_undo(self):
        d, p = self.editor, self.panel
        p.demo()
        self.assertEqual(len(d.chapters[0].steps), 4)
        p.move(1)
        self.assertFalse(d.copy.isEnabled())
        self.assertFalse(d.save())
        self.assertEqual(p.grid.currentRow(), 0)
        d.history.back.click()
        self.assertTrue(d.copy.isEnabled())
        d.new_wave()
        d.ai_tabs.setCurrentWidget(d.order_log)
        self.assertEqual(d.order_log.grid.rowCount(), 5)
        self.assertEqual(d.order_log.grid.item(4, 0).text(), "5.000")
        self.assertIn("GroupPointOrder", d.code.toPlainText())
        d.order_log.grid.cellActivated.emit(3, 0)
        self.assertEqual(d.ai_tabs.currentIndex(), 0)
        self.assertEqual(d.units.currentRow(), 0)
        d.ai_tabs.setCurrentWidget(d.order_log)
        d.order_log.grid.cellActivated.emit(4, 0)
        self.assertIs(d.ai_tabs.currentWidget(), p)
        self.assertEqual(p.grid.currentRow(), 3)

    def test_chapter_timer_and_history(self):
        from core.director import Campaign
        d = self.editor
        chapters = [Chapter("Карта"), Chapter("Глава", self.root / "a.w3x", [WAVE])]
        d.start_project(chapters, Campaign(), None)
        self.assertFalse(d.auto_ai.isEnabled())
        d.target.setCurrentIndex(1)
        d.auto_ai.click()
        d.delay.setValue(2700)
        self.assertEqual(d.chapters[1].ai_start_ms, 2700)
        self.assertEqual(d.grid.item(0, 3).text(), "2.7 с")
        d.history.back.click()
        self.assertEqual(d.delay.value(), 1000)
        d.history.forward.click()
        d.file = self.root / "chapter.json"
        from unittest.mock import patch
        with patch("ui.director.QFileDialog.getSaveFileName", return_value=(str(d.file), "")):
            self.assertTrue(d.save())
        self.assertEqual(load_project(d.file)[1].ai_start_ms, 2700)
        d.auto_ai.click()
        self.assertIsNone(d.chapters[1].ai_start_ms)

    def test_v1_upgrade_asks_for_new_path_and_keeps_original(self):
        from unittest.mock import patch

        d = self.editor
        old = self.root / "v1.json"
        d.file = old
        self.assertTrue(d.save())
        before = old.read_bytes()
        self.panel.demo()
        new = self.root / "v2.json"
        with patch(
            "ui.director.QFileDialog.getSaveFileName", side_effect=[("", ""), (str(new), "")]
        ):
            self.assertFalse(d.save())
            self.assertTrue(d.dirty)
            self.assertTrue(d.save())
        self.assertEqual(before, old.read_bytes())
        self.assertEqual(load_project(new), d.chapters)

    def test_step_form_respects_fields_and_validation(self):
        from ui.ai_script import StepDialog

        dlg = StepDialog(self.panel, RECRUIT, ["Дозор"])
        dlg.inputs["unit"].setText("bad")
        dlg.accept()
        self.assertIn("ID", dlg.note.text())
        dlg.inputs["unit"].setText("hfoo")
        dlg.accept()
        self.assertEqual(dlg.step, RECRUIT)
        for step in STEPS:
            dialog = StepDialog(self.panel, step, ["Дозор"])
            dialog.accept()
            self.assertEqual(dialog.step, step)

    def test_pick_point_on_matching_map_and_validate_trigger(self):
        from types import SimpleNamespace
        from PySide6.QtCore import Qt, QTimer
        from PySide6.QtTest import QTest
        from core.new_map import create_map
        from core.mpq import open_mpyq_archive
        from ui.ai_script import StepDialog
        from ui.voice_blocking import Stage

        path = self.root / "city.w3x"
        create_map(path, "City", "L", 32, 32)
        with open_mpyq_archive(path) as archive:
            for name in ("war3map.w3e", "war3mapUnits.doo"):
                (self.root / name).write_bytes(archive.read_file(name))
        (self.root / "war3map.j").write_text("globals\ntrigger gg_trg_Gate = null\nendglobals\n")
        self.host.session = SimpleNamespace(map_path=path, extracted_dir=self.root)
        self.panel.bind(Chapter("Город", path))
        form = StepDialog(self.panel, RECRUIT, [])
        self.assertTrue(form.pick.isEnabled())

        def pick():
            dialog = self.app.activeModalWidget()
            stage = dialog.findChild(Stage)
            QTest.mouseClick(stage, Qt.LeftButton, pos=stage.screen(256, -512).toPoint())
            if dialog.isVisible():
                dialog.reject()

        QTimer.singleShot(20, pick)
        form.pick_point()
        self.assertAlmostEqual(form.inputs["x"].value(), 256, delta=6)
        self.assertAlmostEqual(form.inputs["y"].value(), -512, delta=6)
        trigger = StepDialog(self.panel, dict(action="signal", trigger="gg_trg_Missing"), [])
        trigger.accept()
        self.assertIn("существующий триггер", trigger.note.text())
        self.panel.bind(Chapter("Другая", self.root / "other.w3x"))
        self.assertFalse(StepDialog(self.panel, RECRUIT, []).pick.isEnabled())

    def test_log_search_and_keyboard_jump_in_long_script(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest

        d, p = self.editor, self.panel
        p.chapter.steps = [RECRUIT] + [dict(action="wait", ms=100)] * 400 + [STEPS[-2]]
        p.changed(0)
        d.ai_tabs.setCurrentWidget(d.order_log)
        d.show()
        search = d.order_log.search
        search.edit.setText("отступить")
        search.apply()
        self.assertEqual(d.order_log.grid.currentRow(), 401)
        QTest.keyClick(d.order_log.grid, Qt.Key_Return)
        self.assertIs(d.ai_tabs.currentWidget(), p)
        self.assertEqual(p.grid.currentRow(), 401)
        self.assertEqual(p.grid.item(401, 0).text(), "40.000")
        d.hide()

    def test_scene_snapshot_independent_and_backwards_compatible(self):
        from types import SimpleNamespace
        from ui.scene_ending import Ending

        self.host.refresh = lambda *args: None
        self.host.timeline = SimpleNamespace(triggers=[])
        ending = Ending(self.host)
        steps = [RECRUIT.copy()]
        ending.assign([], "Глава", steps=steps)
        steps[0]["count"] = 33
        self.assertEqual(ending.steps, [RECRUIT])
        draft = json.loads(json.dumps(ending.options()))
        ending.restore({"waves": [WAVE], "wave_source": "v1"})
        self.assertFalse(ending.steps)
        self.assertEqual(ending.grid.item(0, 0).text(), "1.500")
        ending.restore(draft)
        self.assertEqual(ending.steps, [RECRUIT])
        with self.assertRaises(ValueError):
            ending.assign([], "Ошибка", steps=[{}])
        self.assertEqual(ending.steps, [RECRUIT])


class SceneScriptTests(unittest.TestCase):
    def setUp(self):
        from core.voice_dialogue import Line, RATE

        line = Line({"role": "A", "silent": True})
        line.path = Path("silent.wav")
        line.frames = RATE
        self.actor = "gg_unit_hfoo_90000000"
        self.args = ([line], {"A": (self.actor, "")}, "Scene_X")
        self.options = dict(
            steps=STEPS,
            waves=[WAVE],
            triggers=["gg_trg_Gate"],
            spawned={self.actor: ["hfoo", 5, 6, 0]},
        )

    def test_common_ending_esc_and_normal(self):
        from core.voice_map import scene_action

        for skip in (True, False):
            code, files = scene_action(*self.args, skip=skip, **self.options)
            self.assertFalse(files)
            self.assertEqual(code.count("call ConditionalTriggerExecute("), 1)
            self.assertEqual(code.count("CreateGroup()"), 1)
            self.assertLess(code.index("local group"), code.index("call "))
            self.assertLess(code.index("call RemoveUnit"), code.index("CreateGroup()"))
            if skip:
                self.assertLess(code.index("DestroyTrigger"), code.index("CreateGroup()"))
            if os.name == "nt" and (HELPER / "pjass.exe").is_file():
                check_jass(code)

    def test_duplicate_and_deleted_trigger(self):
        from types import SimpleNamespace
        from core.voice_map import scene_action, import_scene

        with self.assertRaisesRegex(ValueError, "один вызов"):
            scene_action(*self.args, finish="gg_trg_Gate", **self.options)
        root = Path(self.enterContext(TemporaryDirectory()))
        (root / "war3map.j").write_text("globals\nendglobals\n")
        with self.assertRaisesRegex(ValueError, "gg_trg_Gate"):
            import_scene(SimpleNamespace(extracted_dir=root), *self.args, **self.options)
