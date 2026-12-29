import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from core.director import Chapter, dump_project, load_project, orders, transition
from core.scene_preview import Playback
from core.scene_timeline import Key


class DirectorTests(unittest.TestCase):
    def test_portable_project_and_transition(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        chapters = [
            Chapter("Отдельная карта"),
            Chapter("I", folder / "a.w3x"),
            Chapter(
                "II",
                folder / "b.w3x",
                [["500", "2", "hfoo", "2", "0", "0", "attack", "400", "600"]],
            ),
        ]
        p = folder / "test.json"
        p.write_text(dump_project(chapters, folder), encoding="utf8")
        self.assertNotIn(str(folder), p.read_text(encoding="utf8"))
        self.assertEqual(chapters, load_project(p))
        self.assertIn('SetNextLevelBJ("b.w3x")', transition(chapters, 1))
        self.assertNotIn("SetNextLevelBJ", transition(chapters, 2))
        chapters[1], chapters[2] = chapters[2], chapters[1]
        self.assertIn('SetNextLevelBJ("a.w3x")', transition(chapters, 1))
        self.assertEqual(orders(chapters[1].waves).count("CreateUnit"), 2)
        chapters[2].path = folder / "B.w3x"
        with self.assertRaises(ValueError):
            transition(chapters, 1)

    def test_orders(self):
        wave = ["1500", "12", "hfoo", "2", "0", "-50", "attack", "512", "0"]
        code = orders([wave, ["500", *wave[1:]], wave])
        self.assertTrue(code.startswith("call TriggerSleepAction(0.500)"))
        self.assertEqual(code.count("TriggerSleepAction"), 2)
        self.assertIn("TriggerSleepAction(1.000)", code)
        self.assertEqual(code.count("Player(11)"), 6)
        for index, value in [
            (0, "-1"),
            (1, "13"),
            (2, "'bad"),
            (3, "101"),
            (6, 'move"'),
        ]:
            bad = wave.copy()
            bad[index] = value
            with self.assertRaises(ValueError):
                orders([bad])

    def test_seek_after_interruption(self):
        keys = [
            Key(0, "move", "a", x=300),
            Key(1000, "move", "a", x=100, y=200),
            Key(2000, "animation", "a", "attack"),
            Key(1000, "camera", "a", duration=500, distance=600),
        ]
        plan = Playback(
            {"unit": (0, 0, 0)},
            {"unit": 100},
            [],
            [],
            {"a": ("unit", "")},
            {"keys": keys},
        )
        states, lens, _ = plan.frame(2100)
        self.assertAlmostEqual(states["unit"][1], 110)
        self.assertEqual(states["unit"][2:], [90, "attack", 100])
        self.assertEqual(lens[:3], (100, 0, 600))
        self.assertEqual(plan.frame(500)[0]["unit"][:4], [50, 0, 0, "walk"])
        self.assertEqual(plan.frame(2100)[0], states)
