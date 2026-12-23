"""Regression checks for editor workflows, without a local Warcraft installation."""
import json
import os
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace as NS
import unittest
from zipfile import ZipFile
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QLineEdit
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PIL import Image
import numpy as np

from core import portals
from core.api_packages import import_packages
from core.object_db import ObjectDB
from core.terrain import Placement, PATH_BUILD, PATH_WALK, PATH_FLY
from core.trigger_blocks import integer, string
from core.trigger_project import TriggerProject, read_wct, read_wtg
from ui.loading_screen_editor import render_loading_artwork
from ui.terrain_editor import TerrainEditorDialog, moved_height, _ObjectPathsJob
from utils.file_access import replace_file


class EditorWorkflows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.wtg = (b"WTG!" + integer(7) + integer(1) + integer(1) + string("Тест")
                    + integer(1) + integer(2) + integer(0) + integer(0))
        self.wct = integer(1) + b"\0" + integer(0) + integer(0)
        self.script = (b"globals\nendglobals\nfunction main takes nothing returns nothing\n"
                       b"endfunction\nfunction config takes nothing returns nothing\nendfunction\n")

    def test_placement_escape_is_local_to_terrain_window(self):
        dialog = QDialog()
        self.addCleanup(dialog.close)
        dialog.mode = QComboBox(dialog)
        dialog.mode.addItem("Select", "select")
        dialog.mode.addItem("Place", "place")
        dialog.set_tool = lambda key: dialog.mode.setCurrentIndex(dialog.mode.findData(key))
        field = QLineEdit(dialog)
        dialog.show()
        dialog.activateWindow()
        field.setFocus()
        self.app.processEvents()
        with patch.object(self.app, "installEventFilter") as install:
            TerrainEditorDialog._setup_placement_escape(dialog)
            dialog.set_tool("place")
            install.assert_not_called()
        QTest.keyClick(field, Qt.Key_Escape)
        self.assertEqual(dialog.mode.currentData(), "select")
        self.assertTrue(dialog.isVisible())
        QTest.keyClick(field, Qt.Key_Escape)
        self.assertFalse(dialog.isVisible())

    def project(self):
        for key, value in [("wtg", self.wtg), ("wct", self.wct), ("j", self.script)]:
            (self.root / ("war3map." + key)).write_bytes(value)
        project = TriggerProject(self.root, self.root / "war3map.j")
        self.assertFalse(project.error)
        return project

    def test_metadata_and_folders_reopen(self):
        path = self.root / "map.db"
        shutil.copyfile(Path(__file__).resolve().parents[1] / "wc3_metadata.db", path)
        with ObjectDB(path) as db:
            with self.assertRaises(ValueError):
                db.set_field("unit", "hfoo", "unam", " ")
            db.set_field("unit", "hfoo", "uhpm", "")
            db.set_field("unit", "hfoo", "uabi", "")
            db.set_field_override("unit", "umdl", None, None, allow_empty=False)
            db.create_folder("unit", "A_%/Empty")
            db.create_folder("unit", "ABC/Untouched")
            db.set_folder("unit", "hfoo", "A_%/Child")
            with self.assertRaises(ValueError):
                db.rename_folder("unit", "A_%", "A_%/Empty/invalid")
            self.assertEqual(db.rename_folder("unit", "A_%", "B/C"), 1)
        with ObjectDB(path) as db:
            self.assertEqual(db.effective_value("unit", "hfoo", "uhpm"), 0)
            self.assertEqual(db.effective_value("unit", "hfoo", "uabi"), "")
            self.assertFalse(db.get_metadata("unit", "umdl").can_be_empty)
            self.assertIn("B/C/Empty", db.list_folders("unit"))
            self.assertIn("ABC/Untouched", db.list_folders("unit"))
            self.assertEqual(db.get_object("unit", "hfoo").folder_path, "B/C/Child")
            db.delete_folder("unit", "B")
            self.assertIsNone(db.get_object("unit", "hfoo").folder_path)

    def test_trigger_rename_draft_preserves_folder_flag(self):
        project = self.project()
        project.rename_folder(1, "Навигация")
        copy = self.project()
        copy.restore_draft(json.loads(json.dumps(project.draft(project.source))))
        folders, _, records, *_ = read_wtg(copy.serialize_wtg(), {})
        self.assertEqual(folders, {1: "Навигация"})
        self.assertEqual(records[1][-4:], integer(1))

    def test_import_skips_only_duplicates_and_empty_sources(self):
        project = self.project()
        code = "library Already\nendlibrary"
        idx = project.add_source("Local", 1, "jass")
        project.source[idx] = code
        for name, body in (("A.j", code), ("B.j", "  "), ("C.j", "library NewCode\nendlibrary")):
            (self.root / name).write_text(body)
        enabled = ["A.j", "B.j", "C.j"]
        report = import_packages(project, self.root, enabled, b"", {})
        self.assertEqual(len(report.added), 1)
        self.assertEqual(len(report.notes), 2)
        self.wct, self.wtg = project.serialize(project.source), project.serialize_wtg()
        copy = self.project()
        self.assertFalse(import_packages(copy, self.root, enabled, b"", {}).added)
        self.assertIn("library NewCode", copy.source[1])

    def test_map_package_with_comments_partial_duplicates_and_reload(self):
        donor = self.project()
        for name in ("Present", "Missing", "Empty"):
            idx = donor.add_source(name, 1, "jass")
            donor.source[idx] = "" if name == "Empty" else f"library {name}\nendlibrary"
        idx = donor.add_source("Separator", 1, "jass")
        donor.touch(idx, comment=True, custom=False)
        with ZipFile(self.root / "Package.w3x", "w") as archive:
            archive.writestr("war3map.wtg", donor.serialize_wtg())
            archive.writestr("war3map.wct", donor.serialize(donor.source))
        project = self.project()
        project.import_triggers(donor, [0], [])
        report = import_packages(project, self.root, ["Package.w3x"], b"", {})
        self.assertEqual(report.added, [1])
        self.assertEqual(project.source[1], donor.source[1])
        self.wct, self.wtg = project.serialize(project.source), project.serialize_wtg()
        reopened = self.project()
        self.assertFalse(import_packages(reopened, self.root, ["Package.w3x"], b"", {}).added)
        self.assertEqual(len(reopened.triggers), 2)

    def test_movement_and_bridge_deck(self):
        unit = Placement(bytearray(64), True)
        terrain = NS(height_at=lambda x, y: x + y, height=3, width=3, points=bytes(63))
        self.assertEqual(moved_height(terrain, unit, (10, 20), (20, 30), 45), 65)
        mask = np.array([[PATH_BUILD|PATH_WALK, PATH_BUILD]], np.uint8)
        job = _ObjectPathsJob(0, (8,8), {("bridge",0): [(4,4,80)]}, {"bridge":mask}, None)
        results = []
        job.signals.ready.connect(lambda _, data, masks: results.append(data))
        job.run()
        grid, decks = results[0]
        self.assertEqual(decks, {(4,4):80})
        context = NS(_path_files={}, path_profile=lambda k,r: ("", r), terrain=terrain,
                     playable_margins=(0,0,0,0), _placement_rules={"foot":(0,0),"fly":(0,0)},
                     _decks=decks, pathing=NS(width=8,height=8,cells=bytearray([PATH_WALK]*64)))
        check = TerrainEditorDialog._allowed_at
        self.assertTrue(check(context,QPointF(1,1),"unit","foot",0,grid))
        self.assertFalse(check(context,QPointF(.75,1),"unit","foot",0,grid))
        self.assertTrue(check(context,QPointF(.75,1),"unit","fly",0,grid))
        grid[4,3] |= PATH_FLY
        self.assertFalse(check(context,QPointF(.75,1),"unit","fly",0,grid))

    def test_portals_repeat_and_manual_mode(self):
        entries = [NS(id=i,rawcode="nwgt",xy=(i*100.,50.)) for i in range(2)]
        rule = dict(kind="unit",target=1,both=True,radius=128,delay=.2,cooldown=1,
                    ordered=True,ally=True,hero=False,facing=True,incoming="",outgoing="")
        config = {"auto": True, "rules": {"0":rule}}
        for attempt in range(2):
            data = portals.update(config,entries,[],{},self.script,self.wtg,self.wct,b"")
            if attempt:
                self.assertEqual(self.script, data["war3map.j"])
            self.wtg, self.wct, self.script = (data["war3map."+ext] for ext in ("wtg","wct","j"))
            config = portals.read_config(data[portals.FILE])
            self.assertEqual(len(read_wtg(self.wtg,{})[1]), 1)
            self.assertEqual(read_wct(self.wct)[3][0].count(b"call PortalSystem_Scan("), 2)
            self.assertEqual(self.script.count(b"call InitTrig_PortalSystem()"), 1)
        cleared = portals.update(dict(config, rules={}),entries,[],{},self.script,self.wtg,self.wct,b"")
        self.assertFalse(read_wtg(cleared["war3map.wtg"], {})[1])
        self.assertNotIn(b"PortalSystem", cleared["war3map.j"])
        self.wct = self.wct.replace(b"128.0000", b"129.0000")
        with self.assertRaises(ValueError):
            portals.update(config,entries,[],{},self.script,self.wtg,self.wct,b"")
        config["auto"] = False
        self.assertEqual(set(portals.update(config,entries,[],{},self.script,self.wtg,self.wct,b"")),
                         {portals.FILE})

    def test_sharpness_leaves_background_intact(self):
        source = Image.new("RGB",(512,512),"#303030")
        cfg = dict(enabled=True,map_parameters={"title":"Эвиал"})
        before, after = [render_loading_artwork(source,dict(cfg,text_sharpness=v),size=source.size)
                         for v in (0,80)]
        self.assertNotEqual(before.tobytes(), after.tobytes())
        self.assertEqual(after.crop((0,0,300,300)).getextrema(), ((48,48),)*3)

    def test_sharing_violation_retry(self):
        source = Mock()
        error = PermissionError()
        error.winerror = 32
        source.replace.side_effect = [error, None]
        with patch("utils.file_access.time.sleep"):
            replace_file(source, "file")
        self.assertEqual(source.replace.call_count, 2)
        source.replace.side_effect = PermissionError()
        with self.assertRaises(PermissionError):
            replace_file(source, "file")
