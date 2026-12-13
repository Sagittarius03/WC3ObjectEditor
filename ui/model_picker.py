# model_picker.py
"""
model_picker.py — обозреватель моделей карты (MDX/MDL) + импорт с диска.

Вкладки:
  • «Карта» — rglob("*.mdx", "*.mdl") по extracted_dir;
  • «Стандартные (MPQ игры)» — список .mdx/.mdl из (listfile) MPQ игры.

Фильтр + ручной ввод пути в верхнем QLineEdit.
"""
from __future__ import annotations

from utils.i18n import tr
import shutil
import tempfile
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QSettings, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton,
    QTreeWidget, QTreeWidgetItem, QLabel, QFileDialog, QInputDialog,
    QMessageBox, QDialogButtonBox, QTabWidget, QWidget, QSplitter, QStyle,
    QListWidget, QListWidgetItem, QStackedWidget,
)

from core.mpq import MPQ
from ui.model_preview import MODEL_EXTS, ModelPreview
from ui.resource_thumbnails import (
    ResourceThumbnailDelegate, ResourceThumbnails, set_list_presentation, view_selector,
)
from utils.settings import AppSettings


def _scan_folder_models(root: Path) -> list[str]:
    if not root or not root.is_dir():
        return []
    result: list[str] = []
    seen: set[str] = set()
    for ext in MODEL_EXTS:
        for p in root.rglob(f"*{ext}"):
            if not p.is_file():
                continue
            try:
                rel = p.relative_to(root)
            except ValueError:
                continue
            wc3 = str(rel).replace("/", "\\")
            low = wc3.lower()
            if low in seen:
                continue
            seen.add(low)
            result.append(wc3)
    result.sort(key=lambda x: x.lower())
    return result


def _scan_mpq_models(mpq_path: Path) -> list[str]:
    """Возвращает список .mdx/.mdl из (listfile) MPQ. Без извлечения."""
    tmp = Path(tempfile.mkdtemp(prefix="mpq_models_"))
    try:
        with MPQ(mpq_path) as mpq:
            names = mpq.listfile(tmp)
    except Exception:
        return []
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return sorted(
        (n for n in names if n.lower().endswith(MODEL_EXTS)),
        key=lambda x: x.lower(),
    )


class _GameModelsResult(QObject):
    finished = Signal(list)


class _GameModelsJob(QRunnable):
    def __init__(self, archives, folders):
        super().__init__()
        self.archives, self.folders = archives, folders
        self.result = _GameModelsResult()

    def run(self):
        paths = {}
        for folder in self.folders:
            for path in _scan_folder_models(folder):
                paths.setdefault(path.casefold(), path)
        for archive in self.archives:
            for path in _scan_mpq_models(Path(archive)):
                normalized = path.replace("/", "\\")
                paths.setdefault(normalized.casefold(), normalized)
        self.result.finished.emit(list(paths.values()))


class _ModelTreeItem(QTreeWidgetItem):
    def __lt__(self, other):
        return (bool(self.data(0, Qt.UserRole)), self.text(0).casefold()) < (
            bool(other.data(0, Qt.UserRole)), other.text(0).casefold())


def _populate_model_tree(tree, paths):
    tree.setSortingEnabled(False)
    tree.clear()
    folders = {}
    style = tree.style()
    folder_icon = style.standardIcon(QStyle.StandardPixmap.SP_DirIcon)
    file_icon = style.standardIcon(QStyle.StandardPixmap.SP_FileIcon)
    for path in sorted(paths, key=str.casefold):
        if not path.casefold().endswith(MODEL_EXTS):
            continue
        parts = path.replace("/", "\\").strip("\\").split("\\")
        parent = tree.invisibleRootItem()
        for i, part in enumerate(parts[:-1]):
            key = tuple(p.casefold() for p in parts[:i + 1])
            if key not in folders:
                folder = _ModelTreeItem(parent, [part])
                folder.setIcon(0, folder_icon)
                folders[key] = folder
            parent = folders[key]
        item = _ModelTreeItem(parent, [parts[-1]])
        item.setData(0, Qt.UserRole, path)
        item.setIcon(0, file_icon)
        item.setToolTip(0, path)
    tree.setSortingEnabled(True)
    tree.sortItems(0, Qt.SortOrder.AscendingOrder)


class ModelPickerDialog(QDialog):
    assets_changed = Signal(object)

    def __init__(self, current_value: str = "",
                 extracted_dir: Path | None = None, parent=None, *, animation="",
                 can_edit_textures=lambda: True):
        super().__init__(parent)
        self.setWindowTitle(tr("Выбор модели (MDX/MDL)"))
        self.resize(1080, 670)
        self._root = Path(extracted_dir) if extracted_dir else None
        self._result = current_value
        self._game_mpqs = AppSettings().discovered_game_mpqs()
        self._paths = [[], []]

        self.value_edit = QLineEdit(current_value)
        self.browse_btn = QPushButton(tr("С диска..."))
        self.import_btn = QPushButton(tr("Импортировать в карту..."))
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText(tr("Фильтр по пути..."))
        self.filter_edit.textChanged.connect(self._apply_filter)

        # Вкладка "Карта"
        self.list_map = QTreeWidget()
        self.list_map.setHeaderHidden(True)
        self.list_map.setUniformRowHeights(True)
        self.list_map.itemActivated.connect(self._activate_model)
        self.info_map = QLabel("")

        map_w = QWidget()
        lay_map = QVBoxLayout(map_w)
        lay_map.setContentsMargins(0, 0, 0, 0)
        self.map_resources = QListWidget()
        self.map_stack = QStackedWidget()
        self.map_stack.addWidget(self.list_map)
        self.map_stack.addWidget(self.map_resources)
        lay_map.addWidget(self.map_stack, 1)
        lay_map.addWidget(self.info_map)

        # Вкладка "Стандартные (MPQ игры)"
        self.list_std = QTreeWidget()
        self.list_std.setHeaderHidden(True)
        self.list_std.setUniformRowHeights(True)
        self.list_std.itemActivated.connect(self._activate_model)
        self.info_std = QLabel(tr("Стандартные модели не загружены."))
        self._std_loaded = False

        std_w = QWidget()
        lay_std = QVBoxLayout(std_w)
        lay_std.setContentsMargins(0, 0, 0, 0)
        self.game_resources = QListWidget()
        self.game_stack = QStackedWidget()
        self.game_stack.addWidget(self.list_std)
        self.game_stack.addWidget(self.game_resources)
        lay_std.addWidget(self.game_stack, 1)
        lay_std.addWidget(self.info_std)

        self.tabs = QTabWidget()
        self.tabs.addTab(map_w, tr("Карта"))
        self.tabs.addTab(std_w, tr("Игра"))
        self.tabs.currentChanged.connect(self._on_tab_changed)

        self.thumbnails = ResourceThumbnails(self.tabs, self._root, self._game_mpqs)
        self.view_mode = view_selector()
        self._view_settings = QSettings("wc3tools", "map_editor")
        self.view_mode.setCurrentIndex(max(0, min(3, self._view_settings.value(
            "model_picker/view_mode", 0, type=int))))
        self.view_mode.currentIndexChanged.connect(self._set_view_mode)
        for view, map_model in ((self.map_resources, True), (self.game_resources, False)):
            view.setItemDelegate(ResourceThumbnailDelegate(
                view, self.thumbnails,
                lambda index, on_map=map_model: self._resource_path(index, on_map)))
            view.currentItemChanged.connect(self._resource_selected)
            view.itemActivated.connect(self._resource_activated)

        self.preview = ModelPreview(self._root, self._game_mpqs, edit_textures=True,
                                    can_edit_textures=can_edit_textures)
        self.preview.model_saved.connect(self._model_saved)
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(220)
        self._preview_timer.timeout.connect(
            lambda: self.preview.load(self.value_edit.text(), animation=animation))
        self.value_edit.textChanged.connect(self._queue_preview)
        self.finished.connect(self._stop_preview)
        for model_list in (self.list_map, self.list_std):
            model_list.currentItemChanged.connect(self._preview_selection)
            model_list.itemClicked.connect(self._preview_selection)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._on_ok)
        buttons.rejected.connect(self.reject)

        top = QHBoxLayout()
        top.addWidget(QLabel(tr("Путь:")))
        top.addWidget(self.value_edit, 1)
        top.addWidget(self.browse_btn)
        top.addWidget(self.import_btn)

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        browser = QWidget()
        browser_layout = QVBoxLayout(browser)
        browser_layout.setContentsMargins(0, 0, 0, 0)
        search = QHBoxLayout()
        search.addWidget(self.filter_edit, 1)
        search.addWidget(QLabel(tr("Вид")))
        search.addWidget(self.view_mode)
        browser_layout.addLayout(search)
        browser_layout.addWidget(self.thumbnails)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        split.addWidget(browser)
        split.addWidget(self.preview)
        split.setSizes([420, 640])
        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 3)
        lay.addWidget(split, 1)
        lay.addWidget(buttons)

        self.browse_btn.clicked.connect(self._browse_file)
        self.import_btn.clicked.connect(self._import_to_map)

        self._populate_map()
        self._set_view_mode(self.view_mode.currentIndex())
        if current_value:
            self._preview_timer.start()

    def _queue_preview(self):
        self.preview.clear()
        self._preview_timer.start()

    def _stop_preview(self):
        self._preview_timer.stop()
        self.preview.clear()
        self.thumbnails.reset(False)

    def _model_saved(self, changes):
        self.thumbnails.reset(self.view_mode.currentIndex() >= 2, refresh=True)
        self.map_resources.viewport().update()
        self.assets_changed.emit(changes)

    def _resource_path(self, index, on_map):
        value = index.data(Qt.UserRole)
        if value and on_map and self._root is not None:
            return str(self._root / value.replace("\\", "/"))
        return value

    def _resource_selected(self, item, _previous=None):
        if item is not None:
            self.value_edit.setText(item.data(Qt.UserRole))

    def _resource_activated(self, item):
        self._resource_selected(item)
        self._on_ok()

    def _set_view_mode(self, mode):
        self._view_settings.setValue("model_picker/view_mode", mode)
        self.thumbnails.reset(mode >= 2)
        for stack, view in ((self.map_stack, self.map_resources),
                            (self.game_stack, self.game_resources)):
            stack.setCurrentIndex(int(mode != 0))
            if mode:
                set_list_presentation(view, mode)
        self._apply_filter(self.filter_edit.text())

    def _fill_resources(self, query):
        tab = self.tabs.currentIndex()
        view = (self.map_resources, self.game_resources)[tab]
        current = self.value_edit.text().casefold().replace("/", "\\")
        view.setUpdatesEnabled(False)
        view.clear()
        icon = QIcon(str(Path(__file__).resolve().parents[1] /
                         "assets" / "icons" / "map-files" / "model.svg"))
        for path in self._paths[tab]:
            if query and query not in path.casefold():
                continue
            item = QListWidgetItem(icon, path.rsplit("\\", 1)[-1])
            item.setData(Qt.UserRole, path)
            item.setToolTip(path)
            view.addItem(item)
            if path.casefold() == current:
                view.setCurrentItem(item)
        view.setUpdatesEnabled(True)

    def _preview_selection(self, item, _column):
        path = item.data(0, Qt.UserRole) if item is not None else None
        if path:
            self.value_edit.setText(path)

    def _activate_model(self, item, column):
        if item.data(0, Qt.UserRole):
            self._preview_selection(item, column)
            self._on_ok()

    def _populate_map(self):
        models = _scan_folder_models(self._root)
        self._paths[0] = models
        _populate_model_tree(self.list_map, models)
        if self._root is None:
            self.info_map.setText(tr("Папка карты не указана."))
        else:
            self.info_map.setText(tr("Найдено в карте: {count}", count=len(models)))
        self._apply_filter(self.filter_edit.text())

    def _on_tab_changed(self, idx: int):
        self.thumbnails.reset(self.view_mode.currentIndex() >= 2)
        self._apply_filter(self.filter_edit.text())
        if idx == 1 and not self._std_loaded:
            self._std_loaded = True
            self.info_std.setText(tr("Поиск моделей игры…"))
            job = _GameModelsJob(self._game_mpqs, self.preview._assets.loose)
            job.result.finished.connect(self._show_game_models)
            QThreadPool.globalInstance().start(job)

    def _show_game_models(self, paths):
        self._paths[1] = sorted(paths, key=str.casefold)
        _populate_model_tree(self.list_std, paths)
        self.info_std.setText(tr("Найдено в игре: {count}", count=len(paths)))
        if not paths and not self._game_mpqs:
            self.info_std.setText(tr("MPQ игры не найдены. Укажите папку WC3 в Настройках."))
        self._apply_filter(self.filter_edit.text())

    def _apply_filter(self, text):
        query = text.strip().casefold().replace("/", "\\")
        if self.view_mode.currentIndex():
            self._fill_resources(query)
            return

        def reveal(item):
            path = item.data(0, Qt.UserRole)
            if path:
                visible = not query or query in path.casefold().replace("/", "\\")
            else:
                visible = any([reveal(item.child(i)) for i in range(item.childCount())])
                if query:
                    item.setExpanded(visible)
            item.setHidden(not visible)
            return visible

        for tree in (self.list_map, self.list_std):
            for i in range(tree.topLevelItemCount()):
                reveal(tree.topLevelItem(i))

    def _on_ok(self):
        self._result = self.value_edit.text().strip()
        self.accept()

    def _browse_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Модель"), str(self._root or ""),
            tr("Модели (*.mdx *.mdl);;Все файлы (*)"))
        if path:
            self.value_edit.setText(path)

    def _import_to_map(self):
        if self._root is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Импорт модели"), "",
            tr("Модели (*.mdx *.mdl);;Все файлы (*)"))
        if not path:
            return
        src = Path(path)
        internal, ok = QInputDialog.getText(
            self, tr("Внутренний путь"), tr("Куда положить:"),
            text=f"war3mapImported\\{src.name}")
        if not ok or not internal:
            return
        internal = internal.replace("/", "\\").strip("\\")
        dst = self._root / internal.replace("\\", "/")
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            dst.write_bytes(src.read_bytes())
        except OSError as e:
            QMessageBox.critical(self, tr("Ошибка"), str(e))
            return
        self._populate_map()
        self.value_edit.setText(internal)

    def selected(self) -> str:
        return self._result


def pick_model(parent, current: str,
               extracted_dir: Path | None, *, animation="", assets_changed=None,
               can_edit_textures=lambda: True) -> str | None:
    dlg = ModelPickerDialog(current, extracted_dir, parent, animation=animation,
                            can_edit_textures=can_edit_textures)
    if assets_changed is not None:
        dlg.assets_changed.connect(assets_changed)
    try:
        return dlg.selected() if dlg.exec() == QDialog.Accepted else None
    finally:
        dlg.deleteLater()
