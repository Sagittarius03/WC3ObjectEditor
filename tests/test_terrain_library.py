import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtGui import QIcon
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QInputDialog, QPushButton, QVBoxLayout

from core.object_db import ObjectRow
from ui.terrain_library import TerrainLibrary


class LibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.settings = QSettings(str(Path(temp.name)/"test.ini"), QSettings.IniFormat)
        self.db = Mock()
        self.db.list_folders.return_value = []
        self.rows = [ObjectRow(kind, raw, None, False, False, None, None, None, name)
                     for kind, raw, name in (("unit", "hfoo", "Пехотинец"),
                                             ("doodad", "hfoo", "Ёлка"),
                                             ("item", "I001", "Амулет"),
                                             ("destructable", "B001", "Ворота"))]
        self.db.list_all.side_effect = lambda kind: [r for r in self.rows if r.kind == kind]
        self.cache = Mock()
        self.cache.get.return_value = QIcon()
        self.lib = self.library()
        self.dialog = QDialog()
        layout = QVBoxLayout(self.dialog)
        layout.addWidget(self.lib)
        self.save = QPushButton("Save")
        self.save.setDefault(True)
        layout.addWidget(self.save)
        self.dialog.resize(1200, 300)
        self.dialog.show()
        self.app.processEvents()
        self.addCleanup(self.dialog.close)

    def library(self, key="map"):
        return TerrainLibrary(self.db, self.cache, {}, self.settings, key)

    def test_search_and_enter_do_not_save_map(self):
        save = Mock()
        self.save.clicked.connect(save)
        picked = Mock()
        self.lib.picked.connect(picked)
        self.lib.search.setFocus()
        self.lib.search.setText("елка")
        QTest.keyClick(self.lib.search, Qt.Key_Return)
        picked.assert_called_once_with("doodad", "hfoo")
        self.lib.search.setText("HFOO")
        self.lib.kind.setCurrentIndex(self.lib.kind.findData("unit"))
        QTest.keyClick(self.lib.search, Qt.Key_Enter)
        picked.assert_called_with("unit", "hfoo")
        save.assert_not_called()

    def test_name_prefix_and_exact_rawcode_rank_first(self):
        self.rows[2].display_name = "Доспехи с шипами"
        self.rows[3].display_name = "hfoo (ворота)"
        self.lib.reload()
        self.lib.search.setText("пех")
        self.assertEqual(self.lib.results.model().keys, ["unit:hfoo", "item:I001"])
        self.lib.search.setText("hfoo")
        self.assertEqual(self.lib.results.model().keys[-1], "destructable:B001")

    def test_mixed_slots_and_layout(self):
        lib = self.lib
        self.assertTrue(lib.quick.viewport().acceptDrops())
        self.assertTrue(lib.results.model().index(0).flags() & Qt.ItemIsDragEnabled)
        for width in (1200, 800, 1650):
            self.dialog.resize(width, 300)
            self.app.processEvents()
            rects = [lib.quick.visualRect(lib.quick.model().index(i)) for i in range(24)]
            self.assertEqual(len({r.top() for r in rects}), 3)
            self.assertTrue(all(lib.quick.viewport().rect().contains(r) for r in rects))
        picked = Mock()
        lib.picked.connect(picked)
        for i, obj in enumerate(self.rows):
            lib.assign(i, f"{obj.kind}:{obj.object_id}")
            QTest.mouseClick(lib.quick.viewport(), Qt.LeftButton, pos=rects[i].center())
            picked.assert_called_with(obj.kind, obj.object_id)
        lib.assign(1, "unit:hfoo", source=0)
        self.assertEqual(lib.slots()[:2], ["doodad:hfoo", "unit:hfoo"])
        with patch.object(QInputDialog, "getText", return_value=("Лагерь", True)):
            lib.name_collection(True)
        self.assertEqual(lib.slots(), [None]*24)
        lib.assign(23, "item:I001")
        restored = self.library()
        self.assertEqual(restored.slots()[23], "item:I001")
        restored.combo.setCurrentIndex(0)
        self.assertEqual(restored.slots()[:2], lib.sets["Основной"][:2])
        self.assertEqual(self.library("other").slots(), [None]*24)

    def test_collections_and_deleted_definition(self):
        lib = self.lib
        key = "doodad:hfoo"
        lib.switch(False)
        model = lib.results.model()
        index = model.index(model.keys.index(key))
        star = lib.results.visualRect(index).topRight() + QPoint(-12, 12)
        QTest.mouseClick(lib.results.viewport(), Qt.LeftButton, pos=star)
        self.assertEqual(lib.favorites, [key])
        self.assertIsNone(lib.active)
        with patch.object(QInputDialog, "getText", return_value=("Лес", True)):
            lib.name_collection(False, key=key)
        lib.choose(key)
        lib.assign(0, key)
        restored = self.library()
        self.assertFalse(restored.tiles)
        for scope in ("favorites", "recent", "personal:Лес"):
            restored.nav.select_scope(scope)
            self.assertEqual(restored.results.model().keys, [key])
        self.rows.pop(1)
        restored.reload()
        self.assertEqual(restored.results.model().keys, [])
        picked = Mock()
        restored.picked.connect(picked)
        restored.choose(key)
        picked.assert_not_called()

    def test_nested_catalog_and_direct_contents(self):
        lib = self.lib
        self.rows[0].group_key = "Альянс/Сражения/Войска"
        self.rows[1].group_key = "Альянс"
        self.rows.extend([
            ObjectRow("unit", "H001", "hfoo", True, True, "Фракции/Ящеры", None, None, "Воин"),
            ObjectRow("unit", "H002", "hfoo", True, True, "Фракции/Ящеры/Герои", None, None, "Маг"),
            ObjectRow("unit", "hpea", None, False, True, None, None, None, "Работник"),
        ])
        self.db.list_folders.side_effect = lambda kind: ["Фракции/Пустая"] if kind == "unit" else []
        lib.reload()
        lib.folder_search.setText("ящеры")
        QTest.keyClick(lib.folder_search, Qt.Key_Return)
        scope = "catalog:unit/custom/Фракции/Ящеры"
        self.assertEqual(lib.scope, scope)
        self.assertEqual(set(lib.results.model().keys), {"unit:H001", "unit:H002"})
        lib.folder_search.clear()
        lib.recursive.setChecked(False)
        self.assertEqual(lib.results.model().keys, ["unit:H001"])
        restored = self.library()
        self.assertEqual(restored.scope, scope)
        self.assertEqual(restored.results.model().keys, ["unit:H001"])
        lib.nav.select_scope(scope + "/Герои")
        self.assertEqual(lib.results.model().keys, ["unit:H002"])
        lib.search.setText("воин")
        self.assertFalse(lib.results.model().keys)
        lib.show_in_folder("unit:hfoo")
        self.assertEqual(lib.scope, "catalog:unit/standard/Альянс/Сражения/Войска")
        self.assertEqual(lib.results.model().keys, ["unit:hfoo"])
        lib.nav.select_scope("catalog:unit/modified")
        self.assertEqual(lib.results.model().keys, ["unit:hpea"])
        lib.nav.select_scope("catalog:unit/custom/Фракции/Пустая")
        self.assertFalse(lib.results.model().keys)
        lib.kind.setCurrentIndex(lib.kind.findData("doodad"))
        self.assertEqual(lib.results.model().keys, ["doodad:hfoo"])
        lib.collapse_folders()
        self.assertEqual(len(lib.results.model().keys), len(self.rows))
