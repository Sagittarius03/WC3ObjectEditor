"""Offscreen interaction tests using isolated map files and settings."""

import os
import json
import wave
import unittest
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEvent, QSettings, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QLineEdit,
    QListWidget,
    QTableWidget,
    QTableWidgetItem,
    QDialogButtonBox,
)

from ui.editor_tools import History, RowFilter
from ui.director import Cast, Director
from core.director import load_project
from core.voice_studio import Voice
from ui.voice_dialogue import DialogueDialog


class EditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.host = QDialog()
        self.host.settings = QSettings(str(self.root / "studio.ini"), QSettings.IniFormat)
        self.host.takes = QListWidget(self.host)
        self.host.add_to_map = None
        self.host.session = None
        self.addCleanup(self.app.sendPostedEvents, None, QEvent.DeferredDelete)
        self.addCleanup(self.host.deleteLater)

    def test_filter_keeps_cells_and_disables_hidden_selection(self):
        grid = QTableWidget(400, 1)
        for i in range(400):
            grid.setItem(i, 0, QTableWidgetItem(f"Строка {i}"))
        search = RowFilter(grid, "Поиск", "Пусто")
        cell = grid.item(399, 0)
        search.edit.setText("399 СТРОКА")
        QTest.keyClick(search.edit, Qt.Key_Return)
        self.assertEqual(grid.currentRow(), 399)
        search.edit.setText("404")
        search.apply()
        self.assertEqual(grid.currentRow(), -1)
        search.edit.clear()
        search.apply()
        self.assertIs(grid.item(399, 0), cell)
        self.assertFalse(grid.isRowHidden(399))

    def test_history_branch(self):
        seen = []
        history = History(self.host, seen.append)
        history.reset("one")
        history.record("two")
        history.back.click()
        self.assertEqual(seen, ["one"])
        history.record("three")
        self.assertFalse(history.forward.isEnabled())

    def campaign(self):
        editor = Director(self.host)
        files = [self.root / name for name in ("a.w3x", "b.w3m", "c.w3x")]
        for path in files:
            path.touch()
        with patch(
            "ui.director.QFileDialog.getOpenFileNames",
            return_value=([str(p) for p in files[:2]] + [str(files[0])], ""),
        ):
            editor.add()
        self.assertEqual(len(editor.chapters), 3)
        return editor, files

    def test_campaign_reorder_duplicate_remove_and_save(self):
        d, files = self.campaign()
        d.target.setCurrentIndex(2)
        d.move(-1)
        self.assertEqual(d.chapters[d.target.currentIndex()].path, files[1])
        with patch("ui.director.QFileDialog.getOpenFileName", return_value=(str(files[2]), "")):
            d.duplicate_chapter()
        self.assertEqual(d.chapters[2].path, files[2])
        d.grid.item(1, 0).setText(" ")
        self.assertEqual(d.grid.item(1, 0).text(), "c")
        with patch("ui.director.confirm_delete", return_value=True):
            d.remove()
        self.assertEqual(len(d.chapters), 3)
        self.assertTrue(files[2].exists())
        d.history.back.click()
        self.assertEqual(len(d.chapters), 4)
        d.file = self.root / "campaign.json"
        self.assertTrue(d.save())
        self.assertEqual(load_project(d.file), d.chapters)
        d.history.forward.click()
        self.assertTrue(d.dirty)
        d.history.back.click()
        self.assertFalse(d.dirty)

    def test_campaign_validation_cancel_and_invalid_open(self):
        d, _ = self.campaign()
        d.set_option("title", "Я" * 55)
        self.assertFalse(d.save())
        self.assertTrue(d.details["title"].property("invalid"))
        with patch("ui.director.QMessageBox.question", return_value=0):
            d.new_project()
        self.assertEqual(len(d.chapters), 3)
        bad = self.root / "bad.json"
        bad.write_text("{")
        with patch("ui.director.QFileDialog.getOpenFileName", return_value=(str(bad), "")):
            d.load()
        self.assertEqual(len(d.chapters), 3)
        self.assertTrue(d.dirty)

    def test_wave_error_in_another_chapter_and_duplicate(self):
        d, _ = self.campaign()
        d.ai()
        d.new_wave()
        d.duplicate_wave()
        d.units.item(1, 1).setText("13")
        self.assertFalse(d.copy.isEnabled())
        self.assertIn("Игрок", d.units.item(1, 1).toolTip())
        d.target.setCurrentIndex(0)
        d.tabs.setCurrentIndex(0)
        self.assertFalse(d.save())
        self.assertEqual((d.tabs.currentIndex(), d.target.currentIndex()), (1, 2))
        self.assertEqual((d.units.currentRow(), d.units.currentColumn()), (1, 1))
        d.units.item(1, 1).setText("4")
        self.assertTrue(d.copy.isEnabled())
        self.assertEqual(d.chapters[2].waves[0][1], "2")
        d.wave_filter.edit.setText("нет")
        d.wave_filter.apply()
        self.assertFalse(d.wave_actions["Убрать волну"].isEnabled())
        self.assertEqual(d.code.toPlainText().count("CreateUnit"), 6)
        d.wave_filter.reveal(1)
        with patch("ui.director.confirm_delete", side_effect=[False, True]):
            d.drop_wave()
            self.assertEqual(d.units.rowCount(), 2)
            d.drop_wave()
            self.assertEqual(d.units.rowCount(), 1)
        d.history.back.click()
        self.assertEqual(d.units.rowCount(), 2)
        d.file = self.root / "waves.json"
        self.assertTrue(d.save())
        self.assertEqual(load_project(d.file), d.chapters)

    def test_wave_series_one_history_step(self):
        d = Director(self.host)
        d.tabs.setCurrentIndex(1)
        d.new_wave()
        with patch("ui.director.QInputDialog.getInt", side_effect=[(100, True), (250, True)]):
            d.repeat_wave()
        self.assertEqual(d.units.rowCount(), 101)
        self.assertEqual(d.units.item(100, 0).text(), "25000")
        d.history.back.click()
        self.assertEqual(d.units.rowCount(), 1)
        self.assertTrue(d.dirty)

    def cast(self):
        self.host.session = SimpleNamespace(map_path=self.root / "chapter.w3x")
        return Cast(self.host)

    def test_cast_draft_cancel_and_restore_named_duration(self):
        cast = self.cast()
        cast.length.setValue(47)
        with patch("ui.director.QInputDialog.getText", return_value=("Сцена", True)):
            self.assertTrue(cast.store())
        cast.new_set()
        cast.length.setValue(52)
        with patch("ui.director.QInputDialog.getText", return_value=("Бой", True)):
            self.assertTrue(cast.store())
        cast.length.setValue(80)
        with patch("ui.director.QMessageBox.question", return_value=0):
            cast.names.setCurrentIndex(1)
            cast.switch(1)
        self.assertEqual(cast.names.currentText(), "Бой")
        self.assertEqual(cast.length.value(), 80)
        again = self.cast()
        again.switch(again.names.findText("Сцена"))
        self.assertEqual(again.length.value(), 47)
        self.assertFalse(again.dirty)

    def test_cast_edit_remove_restore_and_missing_file(self):
        cast = self.cast()
        with patch("ui.director.QInputDialog.getText", return_value=("Воин", True)):
            cast.new_role()
        cast.duplicate()
        cast.grid.item(1, 0).setText("@point")
        self.assertFalse(cast.store())
        cast.grid.item(1, 0).setText("Друг")
        cast.move(-1)
        self.assertEqual(cast.grid.item(0, 0).text(), "Друг")
        with patch("ui.director.confirm_delete", return_value=True):
            cast.drop()
        cast.history.back.click()
        self.assertEqual(cast.grid.rowCount(), 2)
        with patch("ui.director.QFileDialog.getOpenFileNames", return_value=(["missing.wav"], "")):
            cast.wav()
        cast.edit()
        self.assertIn("missing.wav", cast.status.text())
        self.assertEqual(cast.grid.currentColumn(), 2)

    def audio(self):
        path = self.root / "voice.wav"
        with wave.open(str(path), "wb") as file:
            file.setparams((1, 2, 22050, 0, "NONE", ""))
            file.writeframes(bytes(4410))
        return path

    def test_take_replacement_timing_cancel_undo_and_reopen(self):
        initial = self.audio()
        new = self.root / "дубль.wav"
        with wave.open(str(new), "wb") as audio:
            audio.setparams((1, 2, 22050, 0, "NONE", ""))
            audio.writeframes(bytes(8820))
        tasks = [{"role": "Страж", "text": "Да"}, {"role": "Воин", "text": "Нет"}]
        paths = [initial, initial]
        d = DialogueDialog(self.host, tasks, paths)
        d.table.item(0, 5).setText("Yes")
        choose = "ui.voice_dialogue.QInputDialog.getItem"
        with patch("ui.voice_dialogue.QFileDialog.getOpenFileName", return_value=(str(new), "")):
            with patch(choose, return_value=("", False)):
                d.replace_take()
            self.assertEqual(d.lines[0].path, initial)
            with patch(choose, side_effect=lambda *args: (args[3][-1], True)):
                d.replace_take()
            self.assertEqual(d.lines[0].pause, 300)
            d.history.back.click()
            self.assertEqual(d.lines[0].path, initial)
            with patch(choose, side_effect=lambda *args: (args[3][0], True)):
                d.replace_take()
        self.assertEqual((d.lines[0].pause, d.lines[0].translation), (200, "Yes"))
        self.assertEqual(d.table.cellWidget(0, 3).value(), 200)
        d.reject()
        reopened = DialogueDialog(self.host, tasks, paths)
        self.assertEqual(reopened.lines[0].path, new)
        self.assertEqual(reopened.lines[0].pause, 200)
        broken = self.root / "broken.wav"
        broken.write_bytes(initial.read_bytes()[:-40])
        with patch("ui.voice_dialogue.QFileDialog.getOpenFileName", return_value=(str(broken), "")):
            reopened.replace_take()
        self.assertEqual(reopened.lines[0].path, new)
        self.assertIn("открыть дубль", reopened.status.text())
        reopened.reject()

    def test_dialogue_legacy_draft_and_reopen(self):
        path = self.audio()
        self.host.settings.setValue(
            "studio/selection",
            json.dumps(
                [
                    {"text": "другой", "pause": 999},
                    {"text": "да", "subtitle": "точно", "pause": 5},
                ]
            ),
        )
        tasks = [{"role": role, "text": "да"} for role in ("a", "b")]
        d = DialogueDialog(self.host, tasks, [path, path])
        self.assertEqual([line.pause for line in d.lines], [300, 5])
        d.table.item(0, 5).setText("yes")
        d.table.cellWidget(0, 3).setValue(750)
        d.move(1)
        d.duplicate()
        d.table.item(2, 5).setText("copy")
        self.assertEqual(d.lines[1].translation, "yes")
        d.reject()
        again = DialogueDialog(self.host, tasks, [path, path])
        self.assertEqual(again.lines, d.lines)
        self.assertEqual(again.lines[0].subtitle, "точно")
        self.assertEqual(again.lines[1].pause, 750)
        self.assertEqual(again.lines[2].translation, "copy")
        again.reject()

    def test_dialogue_create_save_delete_and_undo(self):
        self.host.profiles = [Voice("Тест", "ru_igor")]
        self.host.common = {}
        d = DialogueDialog(self.host, [], [], workspace=True)
        self.assertFalse(d.ready or d.play.isEnabled() or d.render.isEnabled())

        def enter():
            dlg = QApplication.activeModalWidget()
            dlg.findChild(QLineEdit).setText("Первая строка")
            dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()

        QTimer.singleShot(0, enter)
        d.buttons[0].click()
        self.assertTrue(d.render.isEnabled())
        self.assertEqual(d.lines[0].task["role"], "Тест")
        with patch("ui.voice_dialogue.QInputDialog.getText", return_value=("Пост", True)):
            self.assertTrue(d.save_document())
        with patch("ui.voice_dialogue.confirm_delete", return_value=True):
            d.drop()
            self.assertEqual(len(d.lines), 0)
            d.history.back.click()
            self.assertFalse(d.dirty)
            d.new_dialogue()
            with patch("ui.voice_dialogue.QInputDialog.getItem", return_value=("Пост", True)):
                d.open_document()
            self.assertEqual(d.lines[0].subtitle, "Первая строка")
            d.delete_document()
        self.assertFalse(d.library())
        self.assertFalse(d.lines)
        d.reject()

    def test_dialogue_srt_and_source_protection(self):
        path = self.audio()
        d = DialogueDialog(self.host, [{"role": "a", "text": "Да"}], [path])
        d.language.setCurrentIndex(1)
        d.export(True)
        self.assertEqual(d.table.currentColumn(), 5)
        d.table.item(0, 5).setText("Yes")
        srt = self.root / "translation.srt"
        with patch(
            "ui.voice_dialogue.QFileDialog.getSaveFileName",
            side_effect=[(str(srt), ""), (str(path), "")],
        ):
            d.export(True)
            self.assertIn("a: Yes", srt.read_text(encoding="utf-8-sig"))
            original = path.read_bytes()
            d.export(False)
            self.assertIn("отдельный", d.status.text())
            self.assertEqual(path.read_bytes(), original)
        d.reject()

    def test_rpg_late_tree_result_preserves_new_selection_and_uncommitted_input(self):
        from unittest.mock import Mock
        from PySide6.QtTest import QSignalSpy
        from map_editor import MainWindow
        from core.object_db import FieldMeta, FieldValue, ObjectRow

        self.host.settings.setValue("property_view", "rpg")
        with (
            patch("map_editor.QSettings", return_value=self.host.settings),
            patch("map_editor.get_default_checker"),
            patch("map_editor.attach_spellchecker"),
        ):
            window = MainWindow()
        self.addCleanup(window.deleteLater)
        units = [
            ObjectRow("unit", oid, None, True, True, None, None, None, oid)
            for oid in ("H001", "H002")
        ]
        fields = ["uhpm", "unam"] + [f"f{i:03}" for i in range(90)]

        def rows(kind, oid, **_):
            return [
                FieldValue(
                    fid,
                    100 if oid == "H001" else 200,
                    "modified",
                    0,
                    meta=FieldMeta(fid, category="stats", display_name=fid),
                )
                for fid in fields
            ]

        db = window.db = SimpleNamespace(
            db_path=self.root / "test.db",
            revision=lambda: 1,
            hidden_fields=lambda _: [],
            list_object_fields_bulk=rows,
            list_folders=lambda _: [],
            get_object=lambda kind, oid: next(u for u in units if u.object_id == oid),
            effective_value=lambda *_: "",
            preview_model_paths=lambda _: {},
            set_field=Mock(),
        )
        window.field_model.set_db(db)
        window.tree_model.rebuild({"unit": units})
        window.show()
        window._select_object("unit", "H001")
        view = window.property_views
        card = view.card
        spin = card.spins["uhpm"]
        view.choose(1)
        window._data_pool = Mock()
        window._reload_tree(preserve_selection_fields=True)
        generation = window._tree_generation
        window._select_object("unit", "H002")
        self.assertIs(card.spins["uhpm"], spin)
        self.assertEqual(spin.value(), 200)
        self.app.processEvents()
        bar = window.field_table.verticalScrollBar()
        bar.setValue(12)
        self.assertGreater(bar.value(), 0)
        spin.setFocus()
        spin.selectAll()
        QTest.keyClicks(spin, "456")
        self.assertEqual(spin.value(), 200)
        resets = QSignalSpy(window.field_model.modelReset)
        scroll = bar.value()
        window._on_tree_load_finished(generation, {"unit": units}, {}, None)
        self.app.processEvents()
        self.assertEqual(resets.count(), 0)
        self.assertEqual((card.oid, view.selected, bar.value()), ("H002", "stats", scroll))
        self.assertTrue(spin.hasFocus())
        self.assertEqual(spin.text(), "456")
        QTest.keyClick(spin, Qt.Key_Return)
        self.assertEqual(db.set_field.call_args.args, ("unit", "H002", "uhpm", 456))
        window._reload_after_edit()
        window._on_tree_load_finished(window._tree_generation, {"unit": units}, {}, None)
        self.assertEqual(resets.count(), 1)
        self.assertIs(view.card, card)
        self.assertIs(card.spins["uhpm"], spin)
        card.load_timer.stop()
        window.hide()

    def test_ctrl_s_commits_open_delegate(self):
        d, _ = self.campaign()
        d.file = self.root / "active.json"
        d.show()
        self.app.processEvents()
        d.grid.setFocus()
        d.grid.editItem(d.grid.item(1, 0))
        self.app.processEvents()
        edit = self.app.focusWidget()
        self.assertIsInstance(edit, QLineEdit)
        edit.selectAll()
        QTest.keyClicks(edit, "Harbor")
        QTest.keyClick(edit, Qt.Key_S, Qt.ControlModifier)
        QTest.qWait(200)  # QAbstractButton animates keyboard activation before clicked.
        self.assertEqual(load_project(d.file)[2].title, "Harbor")
        self.assertFalse(d.dirty)
        d.close()

    def test_workspace_reopens_unsaved_draft_with_switch_guard(self):
        d = DialogueDialog(self.host, [], [], workspace=True)
        d.switch_document("", [])
        from core.voice_dialogue import Line

        d.lines = [Line(Voice("Страж", "ru_igor").task("Стой"), subtitle="Стой")]
        d.restructure(0)
        d.reject()
        restored = DialogueDialog(self.host, [], [], workspace=True)
        self.assertTrue(restored.dirty)
        with patch("ui.voice_dialogue.QMessageBox.question", return_value=0):
            restored.new_dialogue()
        self.assertEqual(restored.lines[0].subtitle, "Стой")
        restored.reject()

    def test_scene_key_editing_and_ai_reopen(self):
        from core.scene_timeline import Key
        from ui.voice_binding import SceneDialog

        self.host.session = SimpleNamespace(map_path=self.root / "map.w3x", extracted_dir=self.root)
        (self.root / "war3map.j").write_text("unit gg_unit_H001_0001 = null")
        d = DialogueDialog(self.host, [{"role": "actor", "text": "Привет"}], [self.audio()])
        d.table.cellWidget(0, 3).setValue(1900)
        scene = SceneDialog(d)
        t = scene.timeline
        self.assertFalse(t.copy_key.isEnabled())
        t.edit(None, Key(200, "frame", x=19, smooth=True))
        t.select(0)
        t.copy_key.trigger()
        self.assertEqual(len(t.keys), 1)
        t.seek(700)
        t.copy_key.trigger()
        self.assertEqual(t.keys[1], Key(700, "frame", x=19, smooth=True))
        t.previous_key.trigger()
        self.assertEqual(t.selected, 0)
        self.assertEqual(t.tracks.snap_time(113), 100)
        self.assertEqual(t.tracks.snap_time(113, exclude=0), 113)
        with patch("ui.scene_timeline.QInputDialog.getInt", return_value=(300, True)):
            t.shift_keys.trigger()
        self.assertEqual([k.time for k in t.keys], [500, 1000])
        t.back.click()
        self.assertEqual((t.selected, t.time.value()), (0, 200))
        self.assertEqual([k.time for k in t.keys], [200, 700])
        t.forward.click()
        t.next_key.trigger()
        for delta in (-500, 1200):
            with patch("ui.scene_timeline.QInputDialog.getInt", return_value=(delta, True)):
                t.shift_keys.trigger()
            self.assertEqual([k.time for k in t.keys], [500, 1000])
        scene.ending.assign([], "Дозор", steps=[{"action": "wait", "ms": 1750}])
        scene.ending.skip.setChecked(True)
        scene.reject()
        again = SceneDialog(d)
        self.assertEqual([k.time for k in again.timeline.keys], [500, 1000])
        self.assertTrue(again.ending.skip.isChecked())
        self.assertEqual(again.ending.steps[0]["ms"], 1750)
        self.assertIn("TriggerSleepAction(1.750)", again.preview.toPlainText())
        again.reject()
        d.reject()

    def test_copy_scene_range_as_one_edit(self):
        from core.scene_timeline import Key
        from ui.voice_binding import SceneDialog

        self.host.session = SimpleNamespace(map_path=self.root / "map.w3x", extracted_dir=self.root)
        (self.root / "war3map.j").write_text("unit gg_unit_H001_0001 = null")
        d = DialogueDialog(self.host, [{"role": "actor", "text": "Привет"}], [self.audio()])
        d.table.cellWidget(0, 3).setValue(2900)
        scene = SceneDialog(d)
        t = scene.timeline
        t.edit(None, Key(200, "frame", x=19, smooth=True))
        t.edit(None, Key(500, "move", role="actor", x=-10))
        t.insert_range(200, 500, 800)
        self.assertEqual([k.time for k in t.keys], [200, 500, 800, 1100])
        self.assertTrue(t.keys[2].smooth)
        for dest in (200, 800, t.limit):
            with self.assertRaises(ValueError):
                t.insert_range(200, 500, dest)
        t.back.click()
        self.assertEqual(len(t.keys), 2)
        t.forward.click()
        scene.reject()
        again = SceneDialog(d)
        self.assertEqual([k.time for k in again.timeline.keys], [200, 500, 800, 1100])
        again.reject()
        d.reject()

    def test_scene_does_not_override_new_dialogue_pause(self):
        from ui.voice_binding import SceneDialog

        self.host.session = SimpleNamespace(map_path=self.root / "map.w3x", extracted_dir=self.root)
        (self.root / "war3map.j").write_text("unit gg_unit_H001_0001 = null")
        path = self.audio()
        tasks = [{"role": "actor", "text": "Привет"}]
        d = DialogueDialog(self.host, tasks, [path])
        first = SceneDialog(d)
        first.reject()
        d.table.cellWidget(0, 3).setValue(1700)
        again = SceneDialog(d)
        self.assertEqual(d.lines[0].pause, 1700)
        again.reject()
        d.reject()

    def test_voice_studio_workspace_and_profile_regression(self):
        from ui.voice_studio import VoiceStudio

        with patch("ui.voice_studio.QSettings", return_value=self.host.settings):
            studio = VoiceStudio(root=self.root)
            studio.script.setPlainText("[Командир] К воротам!")
            studio.search.setText("Коман")
            self.assertGreater(studio.tree.topLevelItemCount(), 0)
            studio.search.setText("missing")
            self.assertEqual(studio.tree.topLevelItemCount(), 0)
            studio.search.clear()
            studio.show_profile(studio.profiles[0])
            with patch("ui.voice_dialogue.DialogueDialog.exec", autospec=True, return_value=0):
                studio.open_dialogue(workspace=True)
                studio.open_dialogue()
            self.assertEqual(studio.script.toPlainText(), "[Командир] К воротам!")
            studio.reject()
            reopened = VoiceStudio(root=self.root)
            self.assertEqual(reopened.script.toPlainText(), "[Командир] К воротам!")
            reopened.reject()
            studio.deleteLater()
            reopened.deleteLater()

    def test_named_cast_timing_isolated_with_same_lines(self):
        from ui.voice_binding import SceneDialog

        self.host.session = SimpleNamespace(map_path=self.root / "map.w3x", extracted_dir=self.root)
        (self.root / "war3map.j").write_text("unit gg_unit_H001_0001 = null")
        path = self.audio()

        def open_set(name):
            d = DialogueDialog(
                self.host, [{"role": "actor", "text": "Да"}], [path], draft_key="shared"
            )
            d.scope_scene(name)
            return d, SceneDialog(d)

        first, a = open_set("Первый")
        first.table.cellWidget(0, 3).setValue(920)
        a.reject()
        first.reject()
        second, b = open_set("Второй")
        self.assertNotEqual(a.draft_key, b.draft_key)
        self.assertEqual(second.lines[0].pause, 0)
        b.reject()
        second.reject()
        again, c = open_set("Первый")
        self.assertEqual(again.lines[0].pause, 920)
        c.reject()
        again.reject()

    def test_bad_cast_setting_not_silently_replaced(self):
        cast = self.cast()
        malformed = '{"old":[["bad"]]}'
        self.host.settings.setValue(cast.key, malformed)
        again = self.cast()
        self.assertFalse(again.store())
        self.assertEqual(self.host.settings.value(cast.key), malformed)

    def test_route_flags_are_local_to_each_victory(self):
        from ui.campaign import RouteDialog
        from core.director import Chapter

        d, files = self.campaign()
        maps = d.chapters[1:] + [Chapter("Цитадель", files[2])]
        maps[0].condition = maps[1].condition = "udg_Win"
        maps[0].destination = files[2].name
        maps[1].destination = "@end"
        test = RouteDialog(d, maps, True)
        self.assertEqual(test.grid.item(2, 2).text(), "Шаг 3")
        test.grid.item(1, 1).setCheckState(Qt.Checked)
        self.assertEqual(test.grid.item(2, 2).text(), "Пропущена")
        test.grid.item(0, 1).setCheckState(Qt.Checked)
        self.assertEqual(test.grid.item(1, 2).text(), "Пропущена")
        self.assertEqual(test.grid.item(2, 2).text(), "Шаг 2")
        self.assertEqual(maps[0].destination, files[2].name)
        self.assertEqual(maps[1].destination, "@end")
        test.reject()

    def test_relink_branch_remove_confirm_and_undo(self):
        d, files = self.campaign()
        with patch("ui.director.QFileDialog.getOpenFileNames", return_value=([str(files[2])], "")):
            d.add()
        d.chapters[1].condition = "udg_Win"
        d.chapters[1].destination = files[2].name
        d.mark()
        other = self.root / "new.w3x"
        other.touch()
        with patch("ui.director.QFileDialog.getOpenFileName", return_value=(str(other), "")):
            d.replace_map()
        self.assertEqual(d.chapters[1].destination, other.name)
        with patch("ui.director.confirm_delete", return_value=True):
            d.remove()
        self.assertFalse(d.chapters[1].condition or d.chapters[1].destination)
        d.history.back.click()
        self.assertEqual(d.chapters[1].destination, other.name)
        d.history.back.click()
        self.assertEqual(d.chapters[1].destination, files[2].name)
        self.assertTrue(other.exists() and files[2].exists())

    def test_reopen_same_campaign_after_save_prompt(self):
        from PySide6.QtWidgets import QMessageBox

        d, _ = self.campaign()
        d.file = self.root / "active.json"
        self.assertTrue(d.save())
        d.grid.item(1, 0).setText("Вторая")
        with (
            patch("ui.director.QFileDialog.getOpenFileName", return_value=(str(d.file), "")),
            patch("ui.director.QMessageBox.question", return_value=QMessageBox.Save),
        ):
            d.load()
        self.assertEqual(d.chapters[2].title, "Вторая")
        self.assertFalse(d.dirty)

    def test_cast_saved_set_delete_does_not_delete_take(self):
        path = self.audio()
        cast = self.cast()
        with (
            patch("ui.director.QFileDialog.getOpenFileNames", return_value=([str(path)], "")),
            patch("ui.director.QInputDialog.getText", return_value=("Акт", True)),
        ):
            cast.wav()
            self.assertTrue(cast.store())
        with patch("ui.director.confirm_delete", side_effect=[False, True]):
            cast.remove()
            self.assertIn("Акт", cast.sets)
            cast.remove()
        self.assertNotIn("Акт", self.cast().sets)
        self.assertTrue(path.exists())

    def test_dialogue_open_save_cancel_and_failed_wave_generator(self):
        from ui.voice_studio import VoiceStudio

        with patch("ui.voice_studio.QSettings", return_value=self.host.settings):
            studio = VoiceStudio(root=self.root)
        d = DialogueDialog(studio, [studio.profiles[0].task("Вперёд")], [])
        d.generate()
        self.assertFalse(d.busy)
        self.assertIn("Silero", d.status.text())
        d.table.item(0, 4).setText("За мной")
        with patch("ui.voice_dialogue.QInputDialog.getText", return_value=("", False)):
            self.assertFalse(d.save_document())
        self.assertTrue(d.dirty)
        d.reject()
        studio.deleteLater()
