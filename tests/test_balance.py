import os
import shutil
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtGui import QAction
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMainWindow

from core.balance import Entry, multiplier, read_unit, rules, simulate, totals
from core.balance_arena import build_arena, rawcode, script
from core.map_to_db import WtsResolver, parse_w3i
from core.mpq import open_mpyq_archive
from core.object_db import ObjectDB
from core.terrain import Pathing, Placements, Terrain
from map_editor import IconCache
from ui.balance import BalanceDialog


class BalanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.source = self.root / "extracted"
        self.source.mkdir()
        self.db_path = self.source / "war3map.db"
        shutil.copyfile(
            Path(__file__).resolve().parents[1] / "wc3_metadata.db", self.db_path
        )
        self.db = ObjectDB(self.db_path)
        self.db.connect()
        self.addCleanup(self.db.close)
        self.config = rules(self.db, self.source)
        self.session = SimpleNamespace(
            db_path=self.db_path,
            extracted_dir=self.source,
            map_path=self.root / "map.w3x",
        )

    def unit(self, oid, **kwargs):
        return read_unit(self.db, Entry(oid, **kwargs), self.config)

    def test_economy(self):
        foot = self.unit("hfoo", count=4)
        barracks = self.unit("hbar")
        water = self.unit("hwat", count=5, summoned=True, price=100, batch=2)
        army = [foot, barracks, water]
        summary = totals(army)
        self.assertEqual(summary["gold"], foot.gold * 4 + barracks.gold)
        self.assertEqual(summary["cost"], 300)
        self.assertEqual(summary["time"], foot.seconds * 4 + barracks.seconds)
        self.assertLess(totals(army, 2)["time"], summary["time"])
        self.assertEqual(summary["buildings"], barracks.hp)
        self.assertEqual(summary["summons"], water.hp * 5)
        self.assertEqual(summary["hp"], 4 * foot.hp + barracks.hp + water.hp * 5)
        self.assertEqual(
            summary["low"], 4 * foot.attacks[0].low + 5 * water.attacks[0].low
        )
        self.assertEqual(
            summary["high"], 4 * foot.attacks[0].high + 5 * water.attacks[0].high
        )

    def test_heroes(self):
        with self.assertRaises(ValueError):
            Entry("Hamg", count=2)
        with self.assertRaises(ValueError):
            Entry("hfoo", batch=0)
        (self.source / "war3mapMisc.txt").write_text(
            "[Misc]\nMaxHeroLevel=15\nStrHitPointBonus=30"
        )
        self.config = rules(self.db, self.source)
        hero = self.unit("Hamg", level=10, learn=True)
        self.assertEqual(hero.hp, 100 + 30 * hero.attributes[0])
        self.assertEqual(len(hero.skills), 10)
        self.assertNotIn("AHmt", hero.skills[:5])
        self.assertEqual(self.unit("Hamg", level=15).skills, ())
        with self.assertRaises(ValueError):
            self.unit("Hamg", level=16)
        self.assertGreater(hero.mana, self.unit("Hamg").mana)
        self.assertLess(hero.attacks[0].period, self.unit("Hamg").attacks[0].period)

    def test_simulation(self):
        unit = self.unit("hfoo")

        def run(a, b, flag=None):
            return simulate(
                [[a], [b]], self.config, 20, True, 5, flag or Event(), lambda n: None
            )

        self.assertEqual(run(unit, unit), run(unit, unit))
        stop = Event()
        stop.set()
        self.assertIsNone(run(unit, unit, stop))
        dummy = replace(unit, attacks=())
        self.assertEqual(run(dummy, unit)[0], [0, 20, 0])
        self.assertEqual(run(dummy, dummy)[0], [0, 0, 20])
        self.assertEqual(run(unit, replace(dummy, target="air"))[0], [0, 0, 20])
        self.assertEqual(run(replace(unit, hp=1), replace(unit, hp=1))[0], [0, 0, 20])
        self.assertEqual(
            multiplier(unit.attacks[0], unit, {"damagebonusnormal": "1,0,1"}), 0
        )

    def test_template(self):
        (self.source / "war3map.j").write_text("original")
        (self.source / "war3mapMap.blp").write_bytes(b"old")
        (self.source / "hero.blp").write_bytes(b"art")
        hero = self.unit("Hamg", level=5, learn=True)
        teams = [[hero, hero], [self.unit("ogru", count=3)]]
        out = build_arena(self.session, teams, 800, self.root / "arena.w3x")
        with open_mpyq_archive(out) as mpq:
            jass = mpq.read_file("war3map.j").decode()
            self.assertEqual(jass.count("set u = CreateUnit("), 5)
            self.assertEqual(jass.count("call SetHeroLevel(u,5,false)"), 2)
            self.assertEqual(jass.count("call SelectHeroSkill("), 10)
            self.assertIn(f"CreateUnit(Player(1),{rawcode('Hamg')},-400", jass)
            self.assertNotIn("CreateUnit(Player(0)", jass)
            self.assertEqual(mpq.read_file("hero.blp"), b"art")
            self.assertFalse(mpq.read_file("war3mapMap.blp"))
            info = parse_w3i(mpq.read_file("war3map.w3i"), WtsResolver({}))
            self.assertEqual([p["type"] for p in info["players"]], [1, 2, 2])
            terrain = Terrain(mpq.read_file("war3map.w3e"))
            Pathing(mpq.read_file("war3map.wpm"), terrain)
            self.assertEqual(
                len(Placements(mpq.read_file("war3mapUnits.doo"), True).entries), 3
            )
        self.assertEqual((self.source / "war3map.j").read_text(), "original")
        with self.assertRaises(ValueError):
            script([[hero], [self.unit("ogru", count=513)]], 800)

    def test_dialog(self):
        window = QMainWindow()
        window.session = self.session
        window.db = self.db
        window.act_balance = QAction(window)
        window.icons = IconCache(self.source, [])
        self.addCleanup(window.icons._pool.waitForDone)
        quiet = patch.object(window.icons, "_report_icon_failure")
        quiet.start()
        self.addCleanup(quiet.stop)
        dialog = BalanceDialog(window)
        dialog.show()
        self.addCleanup(dialog.close)
        a, b = dialog.sides
        a.assign([Entry("Hamg")])
        a.duplicate()
        self.assertIsNone(a.table.cellWidget(1, 2))
        a.table.cellWidget(1, 3).setValue(5)
        a.learn.click()
        self.assertTrue(a.units[1].skills)
        self.assertEqual(a.entries[0].level, 1)
        self.assertIn("Интервал", dialog.tooltip(a.units[1]))
        b.assign([Entry("hwat", count=5)])
        b.summon.click()
        b.price.setValue(100)
        b.batch.setValue(2)
        for _ in range(100):
            QTest.qWait(10)
            if dialog.cells[1, "cost"].text() == "300":
                break
        self.assertEqual(dialog.cells[1, "cost"].text(), "300")
        name = str(self.root / "test.json")
        with patch.object(QFileDialog, "getSaveFileName", return_value=(name, "")):
            dialog.presets(True)
        a.remove(1)
        with patch.object(QFileDialog, "getOpenFileName", return_value=(name, "")):
            dialog.presets(False)
        self.assertEqual(a.entries[1].level, 5)
        self.assertTrue(a.entries[1].learn)
        (self.source / "war3mapMisc.txt").write_text("[Misc]\nMaxHeroLevel=3")
        dialog.refresh_source()
        self.assertEqual(a.entries[1].level, 3)
        dialog.runs.setValue(5)
        dialog.start()
        for _ in range(100):
            QTest.qWait(10)
            if dialog.trial is None:
                break
        self.assertIn("Победы A", dialog.report.text())
        dialog.close()
        self.assertFalse(dialog.poll.isActive())
