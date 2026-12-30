"""Exercise the map browser with local file-manager drops on Qt viewports."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QMimeData, QPoint, QUrl, Qt
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from ui.file_browser import FileBrowserDialog, _MixSaveDialog, _SkinDialog
from core.map_file_import import AssetChanges
from core.release_optimizer import read_import_table
from utils.model_textures import ModelTextureData


class MapFileBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "map"
        self.folder = self.root / "folder"
        (self.folder / "nested").mkdir(parents=True)
        (self.folder / "nested" / "data.txt").write_bytes(b"a" * 1536)
        (self.root / "empty.txt").touch()
        with patch("ui.file_browser.QSettings") as settings, patch(
                "ui.file_browser.language", return_value="ru"):
            settings.return_value.value.return_value = 0
            self.dialog = FileBrowserDialog(self.root)
        self.addCleanup(self.dialog.close)
        self.dialog.show()
        self.wait_for(lambda: self.folder in self.dialog._folder_sizes
                      and self.dialog.proxy.rowCount(self.dialog.list_view.rootIndex()) == 2)

    def wait_for(self, condition):
        for _ in range(200):
            QTest.qWait(10)
            if condition():
                return
        self.fail(self.dialog._import_status.text() or "Timed out waiting for Qt")

    def index(self, path):
        return self.dialog.proxy.mapFromSource(self.dialog.model.index(str(path)))

    def drop(self, view, point, source):
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(str(source))])
        for event_type in (QDragEnterEvent, QDragMoveEvent, QDropEvent):
            event = event_type(point, Qt.CopyAction | Qt.MoveAction, data,
                               Qt.LeftButton, Qt.ShiftModifier)
            QApplication.sendEvent(view.viewport(), event)
            self.assertTrue(event.isAccepted(), event_type)
            self.assertEqual(event.dropAction(), Qt.CopyAction)
            if event_type is QDragMoveEvent:
                self.assertTrue(self.dialog._drop_path.isVisible())
                self.assertIsNotNone(view._drop_marker)
                view.viewport().repaint()
        self.assertFalse(self.dialog._drop_path.isVisible())
        self.assertIsNone(view._drop_marker)

    def test_drop_indicator_follows_target_and_clears_on_leave(self):
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(str(self.root.parent / "source.txt"))])
        for view in (self.dialog.tree, self.dialog.list_view):
            folder = view.visualRect(self.index(self.folder))
            file = view.visualRect(self.index(self.root / "empty.txt"))
            QApplication.sendEvent(view.viewport(), QDragEnterEvent(
                folder.center(), Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier))
            self.assertEqual(view._drop_marker, (folder, False))
            self.assertIn("folder", self.dialog._drop_path.text())
            QApplication.sendEvent(view.viewport(), QDragMoveEvent(
                file.center(), Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier))
            line, over_file = view._drop_marker
            self.assertTrue(over_file)
            self.assertEqual(line.height(), 2)
            self.assertTrue(file.contains(line))
            self.assertNotIn("folder", self.dialog._drop_path.text())
            QApplication.sendEvent(view.viewport(), QDragLeaveEvent())
            self.assertIsNone(view._drop_marker)
            self.assertFalse(self.dialog._drop_path.isVisible())

    def test_sizes_and_external_drops(self):
        view = self.dialog.list_view
        source = self.root.parent / "source.txt"
        source.touch()
        for mode in range(4):
            self.dialog.view_mode.setCurrentIndex(mode)
            QTest.qWait(20)
            for pane in (view, self.dialog.tree):
                delegate = pane.itemDelegate()
                self.assertEqual(delegate.size_text(self.index(self.root / "empty.txt")), "0 Б")
                self.assertEqual(delegate.size_text(self.index(self.folder)), "1.5 КБ")
            with patch.object(self.dialog, "_start_import") as start:
                for target in (self.folder, self.root / "empty.txt", None):
                    point = (view.visualRect(self.index(target)).center() if target
                             else view.viewport().rect().bottomRight())
                    self.drop(view, point, source)
                    destination = self.folder if target == self.folder else self.root
                    start.assert_called_once_with([source], destination, False)
                    start.reset_mock()

    def test_status_totals_selection_and_search(self):
        dialog = self.dialog
        self.assertIn("2 · 1.5 КБ", dialog.file_status.text())
        dialog.list_view.selectAll()
        self.assertIn("Выделено: 2 · 1.5 КБ", dialog.file_status.text())
        dialog.list_view.clearSelection()
        self.assertNotIn("Выделено", dialog.file_status.text())
        dialog.search_edit.setText("data.txt")
        dialog.search_results.selectAll()
        self.assertIn("Выделено: 1 · 1.5 КБ", dialog.file_status.text())
        dialog._update_file_status([self.folder, self.folder / "nested" / "data.txt"])
        self.assertIn("Выделено: 2 · 1.5 КБ", dialog.file_status.text())

    def test_mix_dialog_and_multiple_selection_in_both_views(self):
        output = self.root.parent / "addon.mix"
        save = _MixSaveDialog(self.dialog, output)
        self.assertFalse(save.remove_files.isChecked())
        self.assertEqual([Path(name) for name in save.selectedFiles()], [output])
        for view in (self.dialog.list_view, self.dialog.tree):
            view.clearSelection()
            for path, modifier in ((self.root / "empty.txt", Qt.NoModifier),
                                   (self.folder, Qt.ControlModifier)):
                QTest.mouseClick(view.viewport(), Qt.LeftButton, modifier,
                                 view.visualRect(self.index(path)).center())
            selected = self.dialog._selected_paths(view)
            self.assertEqual(set(selected), {self.root / "empty.txt", self.folder})
        self.assertFalse(self.dialog.modified)
        with patch("ui.file_browser._MixSaveDialog", return_value=save), patch.object(
                save, "exec", return_value=save.DialogCode.Accepted), patch(
                "ui.file_browser.create_selection_mix", return_value=(2, AssetChanges())) as export:
            self.dialog._create_mix(selected)
            self.wait_for(lambda: not self.dialog.is_importing)
            self.assertFalse(export.call_args.kwargs["remove"])
            self.assertEqual(export.call_args.args[:3], (self.root, selected, output))
            self.assertFalse(self.dialog.modified)

    def test_tree_drop_targets_folder(self):
        source = self.root.parent / "source.txt"
        source.touch()
        tree = self.dialog.tree
        with patch.object(self.dialog, "_start_import") as start:
            self.drop(tree, tree.visualRect(self.index(self.folder)).center(), source)
            start.assert_called_once_with([source], self.folder, False)

    def test_import_refreshes_folder_size_and_preserves_source(self):
        source = self.root.parent / "source.txt"
        source.write_bytes(b"x" * 512)
        self.dialog._navigate_to(self.folder)
        view = self.dialog.list_view
        self.drop(view, view.viewport().rect().bottomRight(), source)
        self.wait_for(lambda: not self.dialog.is_importing
                      and self.dialog._folder_sizes.get(self.folder) == 2048)
        self.assertEqual((self.folder / source.name).read_bytes(), source.read_bytes())

    def test_map_search_paths_navigation_and_preview(self):
        dialog = self.dialog
        dialog._navigate_to(self.folder)
        QTest.keyClick(dialog.list_view, Qt.Key_F, Qt.ControlModifier)
        self.assertTrue(dialog.search_edit.hasFocus())
        dialog.search_edit.setText(" EMPTY.TXT ")
        self.assertEqual(dialog.search_model.stringList(), ["empty.txt"])
        dialog.search_edit.setText(r"NESTED\da")
        self.assertEqual(dialog.search_model.stringList(), ["folder/nested/data.txt"])
        self.assertFalse(dialog.thumbnails.isVisible())
        QTest.keyClick(dialog.search_edit, Qt.Key_Return)
        file = self.folder / "nested" / "data.txt"
        self.assertEqual(dialog._active_selection(), [file])
        with patch.object(dialog, "_open_preview") as preview:
            QTest.keyClick(dialog.search_results, Qt.Key_Return)
            preview.assert_called_once_with(file)
        QTest.keyClick(dialog.search_results, Qt.Key_Escape)
        self.assertTrue(dialog.thumbnails.isVisible())
        self.assertEqual(dialog._current_dir, self.folder)
        dialog.search_edit.setText("data")
        dialog._show_in_folder(file)
        self.assertEqual(dialog.search_edit.text(), "")
        self.assertEqual(dialog._current_dir, file.parent)
        self.assertEqual(dialog._active_selection(), [file])

    def test_map_search_refresh_and_system_filter(self):
        dialog = self.dialog
        dialog.search_edit.setText(".txt")
        self.assertEqual(dialog.search_model.rowCount(), 2)
        (self.root / "war3map.txt").touch()
        (self.root / "data.txt").touch()
        dialog._notify_changes(AssetChanges(added=("war3map.txt", "data.txt")))
        self.wait_for(lambda: dialog.search_model.rowCount() == 3)
        self.assertEqual(dialog.search_model.stringList(),
                         ["data.txt", "empty.txt", "folder/nested/data.txt"])
        dialog.show_system_files.setChecked(True)
        self.assertIn("war3map.txt", dialog.search_model.stringList())
        dialog.show_system_files.setChecked(False)
        dialog.search_edit.setText("war3map")
        self.assertEqual(dialog.search_model.rowCount(), 0)
        self.assertTrue(dialog.search_count.text())

    def test_wheel_scrolls_lists_and_tiles(self):
        dialog = self.dialog
        for i in range(100):
            (self.root / f"skin_{i:03}.blp").touch()
        self.wait_for(lambda: dialog.proxy.rowCount(dialog.list_view.rootIndex()) == 102)

        def scroll(view):
            bar = view.verticalScrollBar()
            self.wait_for(lambda: bar.maximum() > 120)
            bar.setValue(0)
            point = view.viewport().rect().center()
            event = QWheelEvent(point, view.viewport().mapToGlobal(point), QPoint(), QPoint(0, -120),
                                Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
            QApplication.sendEvent(view.viewport(), event)
            self.assertGreaterEqual(bar.value(), 100)

        for mode in range(4):
            dialog.view_mode.setCurrentIndex(mode)
            QTest.qWait(40)
            scroll(dialog.list_view)
        scroll(dialog.tree)
        dialog._refresh_folder_sizes()
        dialog.search_edit.setText("skin_")
        self.wait_for(lambda: dialog.search_model.rowCount() == 100)
        scroll(dialog.search_results)

    def test_create_skin_only_changes_chosen_slot_and_registers_new_file(self):
        model = self.root / "base.mdl"
        original = (b'Textures 3 { Bitmap { Image "First.blp", } Bitmap { ReplaceableId 1, }'
                    b' Bitmap { Image "Second.blp", } }')
        model.write_bytes(original)
        skin = self.folder / "new.BLP"
        skin.write_bytes(b"skin")
        target = self.root / "copy.mdl"
        dialog = self.dialog
        changes = []
        dialog.assets_changed.connect(changes.append)

        def select_slot(chooser):
            self.assertEqual(chooser.slot.count(), 2)
            chooser.slot.setCurrentIndex(1)
            return chooser.DialogCode.Accepted

        def choose_destination(browser):
            browser.selected_model_path = target
            return browser.DialogCode.Accepted

        with patch("ui.model_picker.pick_model", return_value=model.name), \
                patch("ui.model_preview.ModelPreview.load"), \
                patch.object(_SkinDialog, "exec", select_slot), \
                patch.object(FileBrowserDialog, "exec", choose_destination):
            dialog._create_skin_model(skin)
        self.assertEqual(model.read_bytes(), original)
        self.assertEqual([s.path for s in ModelTextureData(target.read_bytes()).slots],
                         ["First.blp", "", r"folder\new.BLP"])
        self.assertEqual(changes, [AssetChanges(added=("copy.mdl",))])
        self.assertIn("copy.mdl", [name for _, name in read_import_table(self.root / "war3map.imp")[1]])
        with self.assertRaises(FileExistsError):
            dialog._save_skin_model(model, b"changed")
        self.assertEqual(model.read_bytes(), original)

    def test_skin_action_from_folder_tree_and_search_only_for_one_blp(self):
        browser = self.dialog
        skin = self.root / "Skin.BLP"
        skin.touch()
        browser._notify_changes(AssetChanges(added=(skin.name,)))
        self.wait_for(lambda: self.index(skin).isValid() and any(
            name == skin.name for name, *_ in browser._search_files or []))
        calls = []

        class TestMenu(QMenu):
            def exec(self, _point):
                actions = [action for action in self.actions() if action.text() == "Создать модель на основании"]
                calls.append(len(actions))
                if actions:
                    actions[0].trigger()

        with patch("ui.file_browser.QMenu", TestMenu), patch.object(browser, "_create_skin_model") as create:
            for view in (browser.tree, browser.list_view):
                for path in (self.root / "empty.txt", skin):
                    browser._file_menu(view, view.visualRect(self.index(path)).center())
            browser.search_edit.setText("Skin.BLP")
            self.app.processEvents()
            view = browser.search_results
            browser._file_menu(view, view.visualRect(browser.search_model.index(0)).center())
            self.assertEqual(calls, [0, 1, 0, 1, 1])
            self.assertEqual([args.args[0] for args in create.call_args_list], [skin] * 3)
