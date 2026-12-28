import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QIcon
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QGraphicsScene, QLabel,
                               QScrollArea, QTabWidget, QWidget)
from core.landscape_tools import starter_presets
from core.object_db import ObjectRow
from ui.terrain_library import KINDS, TerrainLibrary
from ui.terrain_workshop import Workshop


class WorkshopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        editor = self.editor = QDialog()
        self.addCleanup(editor.close)
        editor._bookmark_setting_key = lambda: "test"
        editor._ui_settings = QSettings(str(Path(temp.name)/"settings.ini"), QSettings.IniFormat)
        editor.mode = QComboBox()
        for mode in ["select", "workshop"]:
            editor.mode.addItem(mode,mode)
        editor.set_tool = lambda mode: editor.mode.setCurrentIndex(editor.mode.findData(mode))
        editor.layers = {}
        editor.layer_members = {}
        editor.regions = []
        editor.catalog = {}
        editor.icon_cache = None
        editor._kind_icons = {k:QIcon() for k in KINDS}
        editor.terrain = NS(tiles=[],x=-512,y=-512,height=9,width=9,points=bytearray(9*9*7),
                            offset=lambda i,j:7*(j*9+i),height_at=lambda x,y:0)
        editor.surface_for = lambda *args:0
        editor.scene_point = lambda x,y: (4+x/128,4-y/128)
        editor.canvas = Mock()
        editor.canvas.scene.return_value = QGraphicsScene(0,0,8,8,editor)
        editor.canvas.sceneRect.return_value = editor.canvas.scene().sceneRect()
        editor.viewport3d = Mock()
        editor.views = QTabWidget()
        editor.views.addTab(QWidget(),"map")
        editor.status = QLabel()
        editor.angle = NS(value=lambda:0)
        editor.units = NS(entries=[],unit_file=True)
        editor.decoration = NS(entries=[],unit_file=False)
        editor.groups = []
        editor.checkpoint = Mock()
        editor.refresh_placements = Mock()
        editor._update_selection = Mock()
        db = Mock()
        db.list_folders.return_value = []
        db.effective_value.return_value = 1
        def objects(kind):
            ids = {"doodad":"NOfp YObw YOec AOlg APbs ARrk APms ZPfw ZPsh YPbs LRrk ZPms LOth",
                   "destructable":"ATtr"}
            return [ObjectRow(kind,raw,None,False,False,None,None,None,raw)
                    for raw in ids.get(kind,"").split()]
        db.list_all.side_effect = objects
        editor.db = db
        lib = editor.library = TerrainLibrary(db,None,editor._kind_icons,editor._ui_settings,"library")
        self.addCleanup(lib.close)
        self.w = lib.workshop = Workshop(editor)
        self.w.install_defaults()

    def test_starters_and_repeated_composition(self):
        e = self.editor
        lib = e.library
        self.assertEqual(len(self.w.compositions),4)
        self.assertEqual(len(self.w.brushes),4)
        self.assertEqual(starter_presets({}), ({},{}))
        lib.resize(1400,235)
        lib.show()
        self.app.processEvents()
        view = lib.quick
        QTest.mouseClick(view.viewport(),Qt.LeftButton,pos=view.visualRect(view.model().index(0)).center())
        self.assertFalse(self.w.isVisible())
        self.w.hover(0,0)
        e.checkpoint.assert_not_called()
        for i in (0,200):
            self.w.point((i,0))
        self.assertEqual(len(e.decoration.entries),10)
        self.assertEqual(len({p.id for p in e.decoration.entries}),10)
        self.assertEqual(e.checkpoint.call_count,2)
        self.assertEqual(len(e.groups),2)
        e.set_tool("select")
        self.assertIsNone(self.w.direct)
        self.w.point((0,0))
        self.assertEqual(e.checkpoint.call_count,2)

    def test_direct_brush_preserves_form_and_respects_water_surface(self):
        e = self.editor
        self.w.radius.setValue(18)
        e.water_offset = 0
        for i in range(81):
            e.terrain.points[7*i+4] = 64
        e.library.choose("brush:Цветущий луг")
        self.w.point((0,0))
        self.w.finish_stroke()
        self.assertEqual(self.w.radius.value(),18)
        self.assertTrue(e.decoration.entries)
        self.assertEqual(e.checkpoint.call_count,1)
        self.assertTrue(self.w.isHidden())
        for i in range(81):
            e.terrain.points[7*i+3] = 40
        self.w.point((0,0))
        self.w.finish_stroke()
        self.assertEqual(e.checkpoint.call_count,1)

    def test_presets_survive_reopen_without_overwriting_user_changes(self):
        e = self.editor
        self.w.brushes["Смешанный лес"]["values"][0] = 500
        del self.w.compositions["Привал"]
        self.w.save()
        reopened = Workshop(e)
        reopened.install_defaults()
        self.assertNotIn("Привал",reopened.compositions)
        self.assertEqual(reopened.brushes["Смешанный лес"]["values"][0],500)
        reopened.install_defaults(restore=True)
        self.assertIn("Привал",reopened.compositions)
        self.assertEqual(reopened.brushes["Смешанный лес"]["values"][0],500)

    def test_panel_fits_controls(self):
        for i in range(len(self.w.pages)):
            self.w.open_page(i)
            self.app.processEvents()
            self.assertGreaterEqual(self.w.width(),500)
            self.assertEqual(self.w.findChild(QScrollArea).horizontalScrollBar().maximum(),0)

    def test_pin_unsaved_brush_keeps_changes(self):
        from unittest.mock import patch
        from PySide6.QtWidgets import QInputDialog
        self.w.new_brush()
        self.assertFalse(self.w.choices())
        self.w.choice("doodad:APbs", 4)
        self.w.radius.setValue(510)
        with patch.object(QInputDialog, "getText", return_value=("Берег", True)):
            self.w.pin_brush()
        self.assertIn("brush:Берег", self.editor.library.slots())
        self.assertEqual(self.w.brushes["Берег"]["values"][0], 510)
        self.assertEqual(self.w.brushes["Берег"]["items"], [["doodad:APbs",4]])

    def test_presets_skip_unavailable_ids(self):
        keys = set(self.editor.library.objects)
        keys.remove("doodad:NOfp")
        keys.remove("destructable:ATtr")
        compositions, brushes = starter_presets(keys)
        self.assertNotIn("Привал",compositions)
        self.assertNotIn("Лесная поляна",compositions)
        for mix in brushes.values():
            self.assertTrue(all(key in keys for key, _ in mix["items"]))
