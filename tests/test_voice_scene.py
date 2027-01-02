import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

import numpy as np

from core.map_db import MapSession
from core.release_optimizer import read_import_table
from core.unit_voices import UnitVoice, map_units
from core.voice_dialogue import Line
from core.voice_map import (
    assign_response,
    import_scene,
    map_voices,
    placed_units,
    scene_action,
)
from voice.worker import write_audio


class SceneTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        path = root / "scene.w3x"
        path.touch()
        self.session = MapSession(path, work_dir=root / "work")
        self.root = self.session.extracted_dir
        self.root.mkdir(parents=True)
        self.audio = root / "one.wav"
        write_audio(self.audio, np.full(22050, 300, dtype="<i2"))
        self.target = r"Units\Orc\Example\ExampleWhat1.wav"
        self.unit = UnitVoice(
            "O001", "orc", "Chief", "", "Example", (("What", self.target, None),)
        )
        self.lines = [
            Line(
                {"role": role},
                subtitle='Он сказал "Да"\nИ ушёл',
                translation="Yes",
                pause=450,
            )
            for role in ("chief", "story")
        ]
        for line in self.lines:
            line.bind(self.audio)
        self.actors = {"chief": ("gg_unit_O001_0002", "talk"), "story": (None, "")}

    def test_map_sound_inheritance_and_changes(self):
        db = Mock()
        db.list_modified_standard.return_value = [Mock(object_id="O001")]
        db.list_custom.return_value = [
            Mock(object_id="O002", display_name="Hero", icon_path="")
        ]
        db.effective_value.side_effect = lambda kind, oid, field: (
            "orc" if field == "urac" else "example" if oid == "O002" else ""
        )
        units = map_units([self.unit], db)
        self.assertEqual([u.rawcode for u in units], ["O002"])
        self.assertEqual(units[0].clips, self.unit.clips)

    def test_exact_override_and_confirmation(self):
        def assign(**kw):
            return assign_response(
                self.session, self.audio, self.unit, self.target, **kw
            )

        self.assertEqual(assign(), self.target)
        stored = self.root.joinpath(*self.target.split(chr(92)))
        old = stored.read_bytes()
        write_audio(self.audio, np.full(22050, 600, dtype="<i2"))
        with self.assertRaises(FileExistsError):
            assign()
        self.assertEqual(stored.read_bytes(), old)
        self.assertEqual(assign(replace=True), self.target)
        self.assertEqual(stored.read_bytes(), self.audio.read_bytes())
        self.assertEqual(
            read_import_table(self.root / "war3map.imp")[1], [(13, self.target)]
        )
        with self.assertRaises(ValueError):
            assign_response(
                self.session, self.audio, self.unit, r"Units\..\outside.wav"
            )

    def test_scene_and_reuse(self):
        code = import_scene(
            self.session, self.lines, self.actors, "Scene_Gate", camera=True
        )
        self.assertEqual(map_voices(self.root), [(r"Voice\Scene_Gate_001.wav", 1000)])
        self.assertEqual(code.count("AttachSoundToUnit"), 1)
        self.assertEqual(code.count("PanCameraToTimed"), 1)
        self.assertIn("ResetUnitAnimation(gg_unit_O001_0002)", code)
        self.assertIn('Он сказал \\"Да\\"|nИ ушёл', code)
        self.assertEqual(code.count("TriggerSleepAction(1.450)"), 2)
        with self.assertRaises(FileExistsError):
            import_scene(self.session, self.lines, self.actors, "Scene_Gate")
        code, _ = scene_action(self.lines, self.actors, "Scene_Gate", translated=True)
        self.assertIn("chief: Yes", code)
        self.assertNotIn("Он сказал", code)

    def test_portrait_subtitles_and_skip_cleanup(self):
        code, _ = scene_action(self.lines, self.actors, "Scene_Cine", skip=True)
        self.assertIn("if bj_cineModeAlreadyIn then", code)
        self.assertIn("call ForceCinematicSubtitles(true)", code)
        self.assertIn("SetCinematicScene(GetUnitTypeId(gg_unit_O001_0002)", code)
        self.assertIn("DisplayTimedTextToPlayer", code)
        self.assertGreater(code.index("call EndCinematicScene()"), code.index("call DestroyTrigger(evEscape)"))
        self.assertIn("call ForceCinematicSubtitles(false)", code)
        muted, _ = scene_action(self.lines, self.actors, "Scene_Cine", captions=False)
        self.assertNotIn("CinematicScene", muted)

    def test_invalid_actor_and_changed_take_do_not_import(self):
        self.assertEqual(
            placed_units("// unit gg_unit_wrong\n unit gg_unit_hero = null"),
            ["gg_unit_hero"],
        )
        with self.assertRaises(ValueError):
            import_scene(
                self.session,
                self.lines,
                dict(self.actors, chief=("u()", "")),
                "Scene_Gate",
            )
        self.lines[1].frames += 1
        with self.assertRaises(ValueError):
            import_scene(self.session, self.lines, self.actors, "Scene_Gate")
        self.assertFalse((self.root / "war3map.imp").exists())

    def test_per_line_look_and_turn(self):
        target = "gg_unit_U002_0001"
        actors = self.actors | {"story": (target, "")}
        looks = [(target, "head"), (actors["chief"][0], "body")]
        code, _ = scene_action(self.lines, actors, "Scene_Look", looks=looks)
        self.assertIn(
            'SetUnitLookAt(gg_unit_O001_0002, "head", gg_unit_U002_0001', code
        )
        self.assertLess(code.index("ResetUnitLookAt"), code.index("SetUnitFacingTimed"))
        self.assertIn("SetUnitFacingTimed(gg_unit_U002_0001", code)
        for invalid in ([], [(target, "head")] * 2, [("u()", "head"), (None, "body")]):
            with self.assertRaises(ValueError):
                scene_action(self.lines, actors, "Scene_Look", looks=invalid)

    def test_blocking_uses_the_selected_actor_at_each_line(self):
        actor = self.actors["chief"][0]
        moves = {0: {actor: ("place", -50, 30)}, 1: {actor: ("move", 128, 64)}}
        code, _ = scene_action(self.lines, self.actors, "Scene_Path", moves=moves)
        self.assertIn(f"SetUnitPosition({actor}, -50.0, 30.0)", code)
        self.assertIn(f'IssuePointOrder({actor}, "move", 128.0, 64.0)', code)
        self.assertLess(code.index("SetUnitPosition"), code.index("StartSound"))
        self.assertLess(code.index("TriggerSleepAction"), code.index("IssuePointOrder"))
        for bad in [
            {0: {"u()": ("move", 1, 1)}},
            {2: moves[0]},
            {1: {actor: ("move", float("nan"), 1)}},
            {1: {actor: ("bad", 10, 10)}},
        ]:
            with self.assertRaises(ValueError):
                scene_action(self.lines, self.actors, "Scene_Path", moves=bad)

    def test_keys_split_wait_and_share_instant(self):
        from core.scene_timeline import Key

        keys = [
            Key(900, "animation", "chief", "spell"),
            Key(300, "camera", "chief", duration=250),
            Key(300, "move", "chief", x=11, y=-3),
        ]
        code, _ = scene_action(self.lines, self.actors, "Scene_Keys", keys=keys)
        self.assertIn("TriggerSleepAction(0.300)\ncall PanCameraToTimed", code)
        self.assertIn(
            '0.250)\ncall IssuePointOrder(gg_unit_O001_0002, "move", 11.0, -3.0)', code
        )
        self.assertIn("TriggerSleepAction(0.600)\ncall SetUnitAnimation", code)
        self.assertIn("TriggerSleepAction(0.550)", code)
        self.assertNotIn('"talk"', code)
        self.assertTrue(code.endswith("ResetUnitAnimation(gg_unit_O001_0002)"))

    def test_keys_validate_and_import_rechecks_audio(self):
        from core.scene_timeline import Key

        sound = r"Voice\Test.wav"
        keys = [Key(500, "sound", value=sound)]
        code, _ = scene_action(
            self.lines, self.actors, "Scene_Sound", keys=keys, sounds={sound: 345}
        )
        self.assertIn("SetSoundDuration(bj_lastPlayedSound, 345)", code)
        with self.assertRaises(ValueError):
            import_scene(
                self.session,
                self.lines,
                self.actors,
                "Scene_Sound",
                keys=keys,
                sounds={sound: 345},
            )
        self.assertFalse((self.root / "war3map.imp").exists())
        for key in (
            Key(3000, "camera", "chief"),
            Key(100, "camera", "story"),
            Key(50, "animation", "chief", 'bad"'),
            Key(100, "place", "other"),
        ):
            with self.assertRaises(ValueError):
                scene_action(self.lines, self.actors, "Scene_Bad", keys=[key])
        for invalid in (-10, True, 0.3):
            with self.assertRaises(ValueError):
                Key(invalid, "camera", "chief")

    def test_timeline_uses_cumulative_frame_positions(self):
        from core.scene_timeline import spans
        from core.voice_dialogue import timeline

        self.lines[0].frames = 30012
        self.lines[0].pause = 137
        self.lines[1].frames = 13942
        times = list(spans(self.lines))
        for (a, b), (start, end, _) in zip(timeline(self.lines), times, strict=True):
            self.assertEqual(
                (start, end), (round(a * 1000 / 22050), round(b * 1000 / 22050))
            )
        self.assertEqual(times[0][2], times[1][0])

    def test_editor_reopens_and_keeps_absolute_time(self):
        import os

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication, QDialog

        from ui.voice_binding import SceneDialog
        from ui.voice_dialogue import DialogueDialog

        app = QApplication.instance() or QApplication([])
        studio = QDialog()
        studio.session = self.session
        studio.settings = QSettings(
            str(self.root / "timeline.ini"), QSettings.IniFormat
        )
        studio.add_to_map = None
        (self.root / "war3map.j").write_text("unit gg_unit_O001_0002 = null")
        tasks = [{"role": role, "text": "Проверка"} for role in ("chief", "story")]
        dialog = DialogueDialog(studio, tasks, [self.audio, self.audio])
        scene = SceneDialog(dialog)
        scene.rows["chief"][0].setCurrentIndex(1)
        ed = scene.timeline
        ed.seek(1250)
        ed.add.click()
        ed.pause.setValue(800)
        self.assertEqual(ed.times[1][0], 1800)
        self.assertEqual(ed.keys[0].time, 1250)
        ed.back.click()
        self.assertEqual(ed.times[1][0], 1300)
        ed.forward.click()
        self.assertTrue(scene.add.isEnabled())
        scene.reject()
        restored = SceneDialog(dialog)
        self.assertEqual(restored.timeline.keys, ed.keys)
        self.assertEqual(restored.actors["chief"][0], "gg_unit_O001_0002")
        self.assertIn("TriggerSleepAction(1.250)", restored.preview.toPlainText())
        restored.timeline.select(0)
        restored.timeline.delete.click()
        self.assertFalse(restored.timeline.keys)
        restored.reject()
        dialog.reject()
        studio.deleteLater()
        app.processEvents()

    def test_first_seek_waits_for_audio_and_can_be_cancelled(self):
        from PySide6.QtMultimedia import QMediaPlayer

        from ui.scene_timeline import SceneTimeline

        editor = Mock()
        editor.pending = 3200
        SceneTimeline.loaded(editor, QMediaPlayer.LoadingMedia)
        editor.player.setPosition.assert_not_called()
        SceneTimeline.loaded(editor, QMediaPlayer.LoadedMedia)
        editor.player.setPosition.assert_called_once_with(3200)
        editor.player.play.assert_called_once()
        editor.pending = 1200
        SceneTimeline.stop(editor)
        SceneTimeline.loaded(editor, QMediaPlayer.LoadedMedia)
        editor.player.play.assert_called_once()

    def test_reorder_overlap_sources_and_sound_tail(self):
        import wave

        from core.scene_timeline import Key, mix_scene, montage, scene_length

        times = montage(self.lines, [1, 0], [500, None])
        self.assertEqual([a for a, _, _ in times], [500, 0])
        with self.assertRaises(ValueError):
            montage(self.lines, [1, 1])
        name = r"Voice\fx.wav"
        keys = [Key(2500, "sound", "@point", name, 42, 3)]
        length = scene_length(times, keys, {name: 800})
        self.assertEqual(length, 3300)
        path = self.root / "mix.wav"
        mix_scene(self.lines, times, length, path)
        with wave.open(str(path)) as audio:
            samples = np.frombuffer(audio.readframes(audio.getnframes()), "<i2")
        self.assertEqual(list(samples[[100, 15000, 25000, -1]]), [300, 600, 300, 0])
        actors = {"chief": ("gg_unit_O001_0001", ""), "story": (None, "")}
        code, _ = scene_action(
            self.lines,
            actors,
            "Scene_A",
            order=[1, 0],
            starts=[500, None],
            sources=[("point", 7, 9), ("global", 0, 0)],
            keys=keys,
            sounds={name: 800},
        )
        self.assertLess(code.index("story:"), code.index("chief:"))
        self.assertNotIn("AttachSoundToUnit", code)
        self.assertIn("7.0, 9.0, 0.0", code)
        self.assertIn("42.0, 3.0, 0.0", code)
        self.assertTrue(code.endswith("TriggerSleepAction(0.800)\nif bj_cineModeAlreadyIn then\ncall EndCinematicScene()\ncall ForceCinematicSubtitles(false)\nendif"))
