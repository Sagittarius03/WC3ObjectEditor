import unittest
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory

from core.scene_map import read_w3c, resources
from core.scene_preview import Playback
from core.scene_timeline import Key
from core.voice_dialogue import RATE, Line
from core.voice_map import key_action, scene_action


class MapShots(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.data = (
            pack("<II10f", 0, 1, 25, 200, 90, 135, 315, 800, 5, 65, 5100, 100)
            + "Ворота".encode()
            + bytes(1)
        )
        (self.root / "war3map.w3c").write_bytes(self.data)

    def test_camera_and_trigger(self):
        (self.root / "war3map.j").write_text("""globals
trigger gg_trg_A = null
camerasetup gg_cam_Close = null
endglobals
call CameraSetupSetField( gg_cam_Close, CAMERA_FIELD_ROTATION, 75.0, 0.0 )
call CameraSetupSetDestPosition( gg_cam_Close, 50.0, 80.0, 0.0 )
""")
        cams, triggers, warning = resources(self.root)
        self.assertFalse(warning)
        self.assertEqual(triggers, ["gg_trg_A"])
        self.assertEqual(cams["Close"].rotation, 75)
        self.assertIn(
            "CameraSetupApplyForceDuration(gg_cam_Close", cams["Close"].action(500)
        )
        key = Key(100, "preset", value="Ворота", duration=500)
        code = key_action(key, {}, {}, cams, triggers)
        self.assertIn("PanCameraToTimed(25.000, 200.000, 0.500)", code)
        self.assertIn("CAMERA_FIELD_ROLL, 5.000", code)
        trigger = Key(400, "trigger", value="gg_trg_A")
        self.assertEqual(
            key_action(trigger, {}, {}, cams, triggers),
            "call ConditionalTriggerExecute(gg_trg_A)",
        )
        for k in (trigger, key):
            with self.assertRaises(ValueError):
                key_action(k, {}, {})
        plan = Playback({}, {}, [], [], {}, {"keys": [key, trigger], "cameras": cams})
        self.assertEqual(plan.frame(610)[1], (25, 200, 800, 45, 135, 90, 5, 65, 5100))
        self.assertIsNone(plan.frame(0)[1])
        with self.assertRaises(ValueError):
            read_w3c(self.data[:-1])

    def test_silent_temporary_actor_and_fixed_frame(self):
        unit = "gg_unit_hfoo_90000000"
        line = Line({"role": "A", "silent": True})
        line.frames = 30 * RATE
        line.path = self.root / "time.wav"
        keys = [
            Key(100, "frame", x=20, y=400, distance=900),
            Key(200, "move", "A", x=-10, y=200),
        ]
        args = ([line], {"A": (unit, "")}, "Scene_X")
        code, files = scene_action(*args, keys=keys, spawned={unit: ["hfoo", 5, 6, 15]})
        self.assertFalse(files)
        self.assertNotIn("CreateSound", code)
        self.assertIn("CreateUnit(Player(15)", code)
        self.assertIn("PanCameraToTimed(20.0, 400.0", code)
        self.assertIn("IssuePointOrder", code)
        self.assertIn("RemoveUnit", code)
        with self.assertRaises(ValueError):
            scene_action(*args, spawned={unit: ["bad'", 5, 6, 15]})
