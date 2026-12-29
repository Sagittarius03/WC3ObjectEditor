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
