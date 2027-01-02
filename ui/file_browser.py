# file_browser.py
"""Browse and edit files in an extracted Warcraft III map."""
from __future__ import annotations

import os
from tempfile import TemporaryDirectory
from pathlib import Path
from threading import Event

from PySide6.QtCore import (
    Qt, QEvent, QModelIndex, QDir, QSortFilterProxyModel, QStringListModel,
    QItemSelectionModel, QObject, QRunnable, QSettings, QThreadPool, Signal, QSize, Slot,
)
from PySide6.QtGui import QAction, QClipboard, QKeySequence, QIcon, QPixmap, QPalette, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QDialog, QVBoxLayout, QHBoxLayout, QTreeView, QListView,
    QPushButton, QLabel, QFileDialog, QInputDialog, QMessageBox, QLineEdit,
    QDialogButtonBox, QFileIconProvider, QFileSystemModel, QAbstractItemView, QSplitter,
    QWidget, QMenu, QToolButton, QCheckBox, QPlainTextEdit, QScrollArea, QProgressBar,
    QComboBox, QStyle, QStyleOptionViewItem,
)

from core.mpq import _write_imp
from core.map_file_import import (
    AssetChanges, ImportCancelled, asset_name, import_assets, is_protected_asset,
    remove_assets, update_asset_manifest,
)
from core.map_split import create_selection_mix
from utils.blp import decode_blp_file
from utils.i18n import language, tr
from utils.settings import AppSettings
from utils.model_textures import ModelTextureData
from ui.resource_thumbnails import (
    ResourceThumbnailDelegate, ResourceThumbnails, set_list_presentation, view_selector,
)


# ─────────────────────────── helpers ───────────────────────────

def _is_system_map_file(name: str) -> bool:
    lower = name.casefold()
    return (lower.startswith("war3map") or lower.startswith("war3campaign")
            or lower in {"(listfile)", "(attributes)", "(signature)"})


def _size_units():
    return ("Б", "КБ", "МБ", "ГБ", "ТБ") if language() == "ru" else (
        "B", "KB", "MB", "GB", "TB")


def _size_label(size):
    if size is None:
        return "—"
    units = _size_units()
    for unit in units:
        if size < 1024 or unit == units[-1]:
            return f"{size:.1f}".removesuffix(".0") + " " + unit
        size /= 1024


def _is_inside(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


# ─────────────────────────── model ───────────────────────────

_MODEL_EXTENSIONS = {".mdx", ".mdl"}
_IMAGE_EXTENSIONS = {".blp", ".png", ".jpg", ".jpeg", ".bmp", ".tga", ".dds", ".gif", ".webp"}
_TEXT_EXTENSIONS = {
    ".txt", ".j", ".ai", ".pld", ".lua", ".ini", ".slk",
    ".fdf", ".toc", ".xml", ".json", ".wts", ".cfg", ".md",
}
_AUDIO_EXTENSIONS = {".wav", ".mp3", ".ogg", ".flac", ".mid"}


class MapFileIconProvider(QFileIconProvider):
    def __init__(self):
        super().__init__()
        directory = Path(__file__).resolve().parents[1] / "assets" / "icons" / "map-files"
        self.icons = {path.stem: QIcon(str(path)) for path in directory.glob("*.svg")}

    def icon(self, info):
        category = "file"
        if isinstance(info, QFileIconProvider.IconType):
            if info == QFileIconProvider.Folder:
                category = "folder"
        else:
            name = info.fileName()
            suffix = Path(name).suffix.casefold()
            if info.isDir():
                category = "folder"
            elif _is_system_map_file(name):
                category = "system"
            elif "btn" in name.casefold():
                category = "button"
            elif suffix in _MODEL_EXTENSIONS:
                category = "model"
            elif suffix in _IMAGE_EXTENSIONS:
                category = "image"
            elif suffix in _AUDIO_EXTENSIONS:
                category = "audio"
            elif suffix in _TEXT_EXTENSIONS:
                category = "text"
        return self.icons.get(category, QIcon())


class W3MapFileSystemModel(QFileSystemModel):
    transfer_requested = Signal(object, object, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFilter(QDir.AllDirs | QDir.Files | QDir.NoDotAndDotDot)
        self._file_icons = MapFileIconProvider()
        self.setIconProvider(self._file_icons)

    def flags(self, index):
        flags = super().flags(index)
        if not index.isValid():
            return flags
        path = Path(self.filePath(index))
        if not is_protected_asset(path, Path(self.rootPath())):
            flags |= Qt.ItemIsDragEnabled
        if self.isDir(index):
            flags |= Qt.ItemIsDropEnabled
        return flags

    def supportedDropActions(self):
        return Qt.CopyAction | Qt.MoveAction

    def canDropMimeData(self, data, action, row, column, parent):
        return parent.isValid() and data.hasUrls()

    def dropMimeData(self, data, action, row, column, parent):
        if action == Qt.IgnoreAction:
            return True
        if not self.canDropMimeData(data, action, row, column, parent):
            return False
        destination = Path(self.filePath(parent))
        if not destination.is_dir():
            destination = destination.parent
        root = Path(self.rootPath())
        paths = [Path(url.toLocalFile()) for url in data.urls() if url.isLocalFile()]
        if len(paths) != len(data.urls()) or not _is_inside(destination, root):
            return False
        internal = [_is_inside(path, root) for path in paths]
        if any(internal) and not all(internal):
            return False
        self.transfer_requested.emit(paths, destination, all(internal) and action == Qt.MoveAction)
        # The worker owns the operation. Qt and Explorer must keep their sources.
        return False


class _AssetImportSignals(QObject):
    progress = Signal(str, object, object)
    conflict = Signal(object, object, bool)
    finished = Signal(object, object)


class _AssetImport(QRunnable):
    def __init__(self, root, destination, sources, move):
        super().__init__()
        self.root, self.destination, self.sources = root, destination, sources
        self.move = move
        self.cancelled = Event()
        self.signals = _AssetImportSignals()
        self._answered = Event()
        self._answer = None
        self._apply_to_all = None

    def resolve_conflict(self, source, target, can_replace):
        if self._apply_to_all and (can_replace or self._apply_to_all != "replace"):
            return self._apply_to_all
        self._answered.clear()
        self.signals.conflict.emit(source, target, can_replace)
        while not self._answered.wait(.1):
            if self.cancelled.is_set():
                raise ImportCancelled()
        return self._answer

    def answer(self, decision, apply_to_all):
        self._answer = decision
        if apply_to_all:
            self._apply_to_all = decision
        self._answered.set()

    def run(self):
        try:
            changes = import_assets(
                self.root, self.destination, self.sources, self.cancelled,
                self.signals.progress.emit, self.resolve_conflict, move=self.move,
            )
        except Exception as exc:
            self.signals.finished.emit(None, exc)
        else:
            self.signals.finished.emit(changes, None)


class _MixExport(QRunnable):
    def __init__(self, root, paths, output, template, remove):
        super().__init__()
        self.root, self.paths, self.output = root, paths, output
        self.template, self.remove = template, remove
        self.signals = _AssetImportSignals()

    def run(self):
        try:
            result = create_selection_mix(
                self.root, self.paths, self.output, self.template, remove=self.remove)
        except Exception as exc:
            self.signals.finished.emit(None, exc)
        else:
            self.signals.finished.emit(result, None)


class _MixSaveDialog(QFileDialog):
    def __init__(self, parent, default_path):
        super().__init__(parent, tr("Создать MIX"), str(default_path.parent),
                         tr("MIX контейнер (*.mix)"))
        self.setOption(QFileDialog.DontUseNativeDialog)
        self.setOption(QFileDialog.DontConfirmOverwrite)
        self.setAcceptMode(QFileDialog.AcceptSave)
        self.setDefaultSuffix("mix")
        self.selectFile(default_path.name)
        self.remove_files = QCheckBox(tr("Удалить файлы из карты"))
        self.remove_files.setChecked(False)
        layout = self.layout()
        layout.addWidget(self.remove_files, layout.rowCount(), 0, 1, layout.columnCount())

    def accept(self):
        if self.selectedFiles() and Path(self.selectedFiles()[0]).is_file():
            QMessageBox.warning(self, tr("MIX"), tr("Файл назначения уже существует. Выберите другое имя."))
            return
        super().accept()


class W3MapFileFilterProxy(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.show_system_files = False
        self.setDynamicSortFilter(True)
        self.setRecursiveFilteringEnabled(True)

    def filterAcceptsRow(self, source_row, source_parent):
        model = self.sourceModel()
        index = model.index(source_row, 0, source_parent)
        if not index.isValid():
            return False
        return (model.isDir(index) or self.show_system_files
                or not _is_system_map_file(model.fileName(index)))


class _FolderSizeSignals(QObject):
    ready = Signal(int, object, object)


class _FolderSizes(QRunnable):
    def __init__(self, root, generation):
        super().__init__()
        self.root = root
        self.generation = generation
        self.signals = _FolderSizeSignals()

    def run(self):
        totals = {}
        files = []

        def measure(folder):
            total = 0
            try:
                with os.scandir(folder) as entries:
                    for entry in entries:
                        if entry.is_symlink() or (hasattr(entry, "is_junction") and entry.is_junction()):
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            size = measure(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            size = entry.stat(follow_symlinks=False).st_size
                            totals[Path(entry.path)] = size
                            name = Path(entry.path).relative_to(self.root).as_posix()
                            files.append((name, name.casefold(), _is_system_map_file(entry.name)))
                        else:
                            continue
                        total = total + size if total is not None and size is not None else None
            except OSError:
                total = None
            totals[folder] = total
            return total

        measure(self.root)
        files.sort(key=lambda item: item[1])
        self.signals.ready.emit(self.generation, totals, files)


class _MapFileDelegate(ResourceThumbnailDelegate):
    def __init__(self, view, dialog):
        path_for_index = dialog._thumbnail_path if view is dialog.list_view else lambda _: None
        super().__init__(view, dialog.thumbnails, path_for_index)
        self.dialog = dialog

    def size_text(self, index):
        source = self.dialog._source_index(index)
        model = self.dialog.model
        if model.isDir(source):
            path = Path(model.filePath(source))
            if path not in self.dialog._folder_sizes:
                return "…"
            size = self.dialog._folder_sizes[path]
            if size is None:
                return "—"
        else:
            size = model.size(source)
        return _size_label(size)

    def _tiles(self):
        view = self.parent()
        return view is self.dialog.list_view and view.viewMode() == QListView.IconMode

    def sizeHint(self, option, index):
        if self._tiles():
            return self.parent().gridSize()
        return super().sizeHint(option, index)

    def paint(self, painter, option, index):
        item = QStyleOptionViewItem(option)
        label = option.rect.adjusted(0, 0, -5, 0)
        if self._tiles():
            height = option.fontMetrics.height() + 3
            item.rect.adjust(0, 0, 0, -height)
            label = option.rect.adjusted(0, option.rect.height() - height, 0, 0)
            alignment = Qt.AlignHCenter
        else:
            width = option.fontMetrics.horizontalAdvance("1023.9 " + _size_units()[2]) + 12
            item.rect.adjust(0, 0, -width, 0)
            label.setLeft(item.rect.right() + 1)
            alignment = Qt.AlignRight
        super().paint(painter, item, index)
        painter.save()
        if option.state & QStyle.State_Selected:
            painter.fillRect(label, option.palette.highlight())
            painter.setPen(option.palette.color(QPalette.HighlightedText))
        else:
            painter.setPen(option.palette.color(QPalette.Text))
            painter.setOpacity(0.75)
        painter.setFont(option.font)
        painter.drawText(label, alignment | Qt.AlignVCenter, self.size_text(index))
        painter.restore()


class _MapDropMixin:
    _drop_marker = None

    def _show_drop_target(self, index, point, destination, over_file):
        rect = self.visualRect(index) if index.isValid() else self.viewport().rect()
        if over_file:
            # Files are siblings of the import, never containers.
            y = rect.top() if point.y() < rect.center().y() else rect.bottom() - 1
            rect.setTop(y)
            rect.setHeight(2)
        marker = (rect, over_file)
        if marker != self._drop_marker:
            self._drop_marker = marker
            self.viewport().update()
        self._dialog._show_drop_path(destination)

    def _clear_drop_target(self):
        if self._drop_marker is not None:
            self._drop_marker = None
            self.viewport().update()
            self._dialog._drop_path.hide()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._drop_marker is None:
            return
        rect, over_file = self._drop_marker
        with QPainter(self.viewport()) as painter:
            color = self.palette().highlight().color()
            if over_file:
                painter.fillRect(rect, color)
            else:
                painter.setPen(QPen(color, 2))
                painter.drawRect(rect.adjusted(1, 1, -1, -1))

    def dragLeaveEvent(self, event):
        self._clear_drop_target()
        super().dragLeaveEvent(event)

    def dragEnterEvent(self, event):
        if not self._dialog._handle_external_drop(self, event):
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if not self._dialog._handle_external_drop(self, event):
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        self._clear_drop_target()
        if self._dialog._handle_external_drop(self, event):
            return
        super().dropEvent(event)


class _MapDropTreeView(_MapDropMixin, QTreeView):
    def __init__(self, dialog, parent=None):
        self._dialog = dialog
        super().__init__(parent)


class _MapDropListView(_MapDropMixin, QListView):
    def __init__(self, dialog, parent=None):
        self._dialog = dialog
        super().__init__(parent)


# ─────────────────────────── dialog ───────────────────────────

class _SkinDialog(QDialog):
    """Preview one replaced texture slot without writing to the original model."""

    def __init__(self, parent, model_path, data, source, skin, archives):
        from ui.model_preview import ModelPreview

        super().__init__(parent)
        self.setWindowTitle(tr("Создать модель на основании"))
        self.resize(680, 600)
        self.model = ModelTextureData(data)
        self.slot = QComboBox()
        for i, texture in enumerate(self.model.slots):
            if not texture.replaceable_id and texture.path:
                self.slot.addItem(f"{i + 1} · {texture.path}", i)
        if not self.slot.count():
            raise ValueError(tr("У модели нет файловых текстур для замены."))
        self.preview = ModelPreview(parent._root, archives, self, embedded=True)
        self.finished.connect(self.preview.clear)
        layout = QVBoxLayout(self)
        for text in (tr("Модель · {path}", path=model_path), tr("Новый скин · {path}", path=skin)):
            label = QLabel(text)
            label.setTextFormat(Qt.PlainText)
            label.setWordWrap(True)
            layout.addWidget(label)
        layout.addWidget(QLabel(tr("Какую текстуру заменить?")))
        layout.addWidget(self.slot)
        layout.addWidget(self.preview, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText(tr("Сохранить копию…"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        def show_skin():
            paths = [texture.path for texture in self.model.slots]
            paths[self.slot.currentData()] = skin
            self.content = self.model.render(paths)
            self.preview.load(model_path, model_data=self.content, source=source)

        self.slot.currentIndexChanged.connect(show_skin)
        show_skin()


class FileBrowserDialog(QDialog):
    assets_changed = Signal(object)

    def __init__(self, extracted_dir: Path, parent=None, *, can_import=lambda: True,
                 save_model_name: str | None = None, map_path: Path | None = None):
        super().__init__(parent)
        self.setWindowTitle(tr("Файлы карты"))
        self.resize(1100, 750)

        self._root = Path(extracted_dir).resolve()
        self._map_path = map_path
        self._modified = False
        self._current_dir = self._root
        self._clipboard: list[Path] = []
        self._clipboard_is_cut = False
        self._import_task = None
        self._can_import = can_import
        self._save_model_name = save_model_name
        self.selected_model_path: Path | None = None
        if save_model_name is not None:
            self.setWindowTitle(tr("Создать копию модели"))

        # Модель
        self.model = W3MapFileSystemModel(self)
        self.model.setRootPath(str(self._root))
        self.model.transfer_requested.connect(self._start_import)
        self.proxy = W3MapFileFilterProxy(self)
        self.proxy.setSourceModel(self.model)

        # Левый tree
        self.tree = _MapDropTreeView(self)
        self.tree.setModel(self.proxy)
        self.tree.setRootIndex(self.proxy.mapFromSource(self.model.index(str(self._root))))
        self.tree.setColumnHidden(1, True)
        self.tree.setColumnHidden(2, True)
        self.tree.setColumnHidden(3, True)
        self.tree.setHeaderHidden(True)
        self.tree.setDragDropMode(QAbstractItemView.DragDrop)
        self.tree.setDefaultDropAction(Qt.MoveAction)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tree.clicked.connect(self._on_tree_clicked)
        self.tree.doubleClicked.connect(self._on_tree_double_clicked)
        self.tree.selectionModel().selectionChanged.connect(self._on_list_selection_changed)

        # Правый list
        self.list_view = _MapDropListView(self)
        self.list_view.setModel(self.proxy)
        self.list_view.setDragDropMode(QAbstractItemView.DragDrop)
        self.list_view.setDefaultDropAction(Qt.MoveAction)
        self.list_view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list_view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.list_view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list_view.customContextMenuRequested.connect(self._list_menu)
        self.list_view.doubleClicked.connect(self._on_double_click)
        self._view_settings = QSettings("wc3tools", "map_editor")
        self.view_mode = view_selector()
        self.view_mode.setCurrentIndex(max(0, min(3, self._view_settings.value(
            "files/view_mode", 1, type=int))))
        self.thumbnails = ResourceThumbnails(
            self.list_view, self._root, AppSettings().discovered_game_mpqs())
        self._size_generation = 0
        self._folder_sizes = {}
        self._search_files = None
        for view in (self.tree, self.list_view):
            view.setItemDelegate(_MapFileDelegate(view, self))
        self.view_mode.currentIndexChanged.connect(self._set_view_mode)
        self._set_view_mode(self.view_mode.currentIndex())
        self.finished.connect(lambda: self.thumbnails.reset(False))

        # Навигация
        self.root_btn = QToolButton()
        self.root_btn.setText("⌂")
        self.root_btn.setToolTip("В корень карты")
        self.root_btn.clicked.connect(self._navigate_root)

        self.up_btn = QToolButton()
        self.up_btn.setText("↑")
        self.up_btn.setToolTip("На уровень вверх (Backspace / Alt+↑)")
        self.up_btn.clicked.connect(self._navigate_up)

        self.breadcrumb_widget = QWidget()
        from PySide6.QtWidgets import QSizePolicy
        self.breadcrumb_widget.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._drop_path = QLabel(self.breadcrumb_widget)
        self._drop_path.setTextFormat(Qt.PlainText)
        self._drop_path.setStyleSheet(
            "background: palette(highlight); color: palette(highlighted-text); padding: 0 6px;")
        self._drop_path.hide()
        self.breadcrumb_layout = QHBoxLayout(self.breadcrumb_widget)
        self.breadcrumb_layout.setContentsMargins(0, 0, 0, 0)
        self.breadcrumb_layout.setSpacing(2)
        self.breadcrumb_layout.addStretch(1)

        nav_bar = QHBoxLayout()
        nav_bar.setContentsMargins(0, 0, 0, 0)
        nav_bar.addWidget(self.root_btn)
        nav_bar.addWidget(self.up_btn)
        nav_bar.addWidget(self.breadcrumb_widget, 1)
        nav_bar.addWidget(QLabel(tr("Вид")))
        nav_bar.addWidget(self.view_mode)

        # Splitter
        splitter = QSplitter(Qt.Horizontal)
        self._browser_pane = splitter
        splitter.addWidget(self.tree)

        right_w = QWidget()
        right_l = QVBoxLayout(right_w)
        right_l.setContentsMargins(0, 0, 0, 0)
        right_l.addLayout(nav_bar)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText(tr("Поиск по имени или пути во всей карте (Ctrl+F)"))
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.installEventFilter(self)
        self.search_count = QLabel()
        search_bar = QHBoxLayout()
        search_bar.addWidget(self.search_edit, 1)
        search_bar.addWidget(self.search_count)
        right_l.addLayout(search_bar)
        right_l.addWidget(self.thumbnails, 1)

        self.search_results = QListView()
        self.search_model = QStringListModel(self)
        self.search_results.setModel(self.search_model)
        self.search_results.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.search_results.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.search_results.setUniformItemSizes(True)
        self.search_results.setSpacing(2)
        self.search_results.setTextElideMode(Qt.ElideMiddle)
        self.search_results.setContextMenuPolicy(Qt.CustomContextMenu)
        self.search_results.customContextMenuRequested.connect(
            lambda pos: self._file_menu(self.search_results, pos))
        self.search_results.selectionModel().selectionChanged.connect(self._on_list_selection_changed)
        self.search_results.doubleClicked.connect(self._on_double_click)
        self.search_results.hide()
        right_l.addWidget(self.search_results, 1)
        self.search_edit.textChanged.connect(self._update_search)
        self._refresh_folder_sizes()

        splitter.addWidget(right_w)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 3)

        # Кнопки
        self.add_file_btn = QPushButton("Добавить файлы...")
        self.add_folder_btn = QPushButton("Добавить папку...")
        self.mkdir_btn = QPushButton("Создать папку...")
        self.move_to_btn = QPushButton("Переместить в...")
        self.delete_btn = QPushButton(tr("Удалить"))
        self.rebuild_imp_btn = QPushButton("Пересобрать imp")
        self.show_system_files = QCheckBox("Показать системные файлы карты")
        self.show_system_files.setChecked(False)
        self.show_system_files.toggled.connect(self._set_show_system_files)

        self._tools = QWidget()
        from ui.screen_fit import CommandRow
        row = CommandRow(self._tools)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.add_file_btn)
        row.addWidget(self.add_folder_btn)
        row.addWidget(self.mkdir_btn)
        row.addWidget(self.move_to_btn)
        row.addWidget(self.delete_btn)
        row.addWidget(self.show_system_files)
        row.addWidget(self.rebuild_imp_btn)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Save | QDialogButtonBox.Cancel
            if save_model_name is not None else QDialogButtonBox.Close)
        if save_model_name is not None:
            self._save_name_edit = QLineEdit(save_model_name)
            self._save_name_edit.setPlaceholderText(tr("Имя модели"))
            self._save_name_edit.setClearButtonEnabled(True)
            buttons.button(QDialogButtonBox.Save).setText(tr("Сохранить копию"))
            buttons.button(QDialogButtonBox.Save).clicked.connect(self._accept_model_path)
            buttons.rejected.connect(self.reject)
        else:
            buttons.rejected.connect(self.reject)
        self._close_buttons = buttons

        self._import_status = QLabel()
        self._import_status.setTextFormat(Qt.PlainText)
        self._import_status.setWordWrap(True)
        self._import_progress = QProgressBar()
        self._cancel_import_btn = QPushButton(tr("Отменить"))
        self._cancel_import_btn.clicked.connect(self._cancel_import)
        self._import_panel = QWidget()
        import_layout = QVBoxLayout(self._import_panel)
        import_layout.setContentsMargins(0, 0, 0, 0)
        import_layout.addWidget(self._import_status)
        progress_row = QHBoxLayout()
        progress_row.addWidget(self._import_progress, 1)
        progress_row.addWidget(self._cancel_import_btn)
        import_layout.addLayout(progress_row)
        self._import_panel.hide()

        lay = QVBoxLayout(self)
        lay.addWidget(self._tools)
        lay.addWidget(splitter, 1)
        lay.addWidget(self._import_panel)
        if save_model_name is not None:
            lay.addWidget(self._save_name_edit)
        footer = QHBoxLayout()
        self.file_status = QLabel(tr("Подсчёт файлов…"))
        self.file_status.setTextFormat(Qt.PlainText)
        self.file_status.setWordWrap(True)
        self.file_status.setToolTip(tr("Общий размер файлов до сжатия, включая системные и вложенные файлы."))
        footer.addWidget(self.file_status, 1)
        footer.addWidget(buttons)
        lay.addLayout(footer)

        self.add_file_btn.clicked.connect(self._add_file)
        self.add_folder_btn.clicked.connect(self._add_folder)
        self.mkdir_btn.clicked.connect(lambda: self._mkdir())
        self.move_to_btn.clicked.connect(lambda: self._move_to_dialog(self._active_selection()))
        self.delete_btn.clicked.connect(lambda: self._delete(self._active_selection()))
        self.rebuild_imp_btn.clicked.connect(self._rebuild_imp)

        self.list_view.selectionModel().selectionChanged.connect(
            self._on_list_selection_changed)

        self._active_view = self.list_view
        for view in (self.tree, self.list_view, self.search_results):
            view.installEventFilter(self)
            if view is not self.list_view:
                view.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
                view.verticalScrollBar().setSingleStep(max(48, view.fontMetrics().height() * 3))
        self._setup_actions()
        self._navigate_to(self._root)
        imported_dir = self._root / "war3mapImported"
        if save_model_name is not None and imported_dir.is_dir():
            self._navigate_to(imported_dir)

    # ─────────── shortcuts ───────────

    def _setup_actions(self):
        find = QAction(self)
        find.setShortcuts(QKeySequence.Find)
        find.triggered.connect(self._focus_search)
        self.addAction(find)
        for view in (self.tree, self.list_view, self.search_results):
            def add_action(shortcuts, slot):
                action = QAction(view)
                action.setShortcuts(shortcuts)
                action.setShortcutContext(Qt.WidgetWithChildrenShortcut)
                action.triggered.connect(slot)
                view.addAction(action)

            add_action(QKeySequence.Copy, lambda _checked=False, v=view: self._copy_selection(self._selected_paths(v)))
            add_action(QKeySequence.Cut, lambda _checked=False, v=view: self._cut_selection(self._selected_paths(v)))
            add_action(QKeySequence.Paste, lambda: self._paste(self._current_dir))
            add_action(QKeySequence.Delete, lambda _checked=False, v=view: self._delete(self._selected_paths(v)))
            add_action([QKeySequence(Qt.Key_F2)],
                       lambda _checked=False, v=view: self._rename_selected(self._selected_paths(v)))
            add_action([QKeySequence(Qt.Key_Backspace), QKeySequence("Alt+Up")], self._navigate_up)

    def _show_drop_path(self, destination):
        parts = destination.relative_to(self._root).parts
        text = " → " + " / ".join((tr("Карта"), *parts))
        label = self._drop_path
        label.setGeometry(self.breadcrumb_widget.rect())
        label.setText(label.fontMetrics().elidedText(text, Qt.ElideLeft, max(0, label.width() - 12)))
        label.raise_()
        label.show()

    def _handle_external_drop(self, view, event):
        source = event.source()
        if isinstance(source, QWidget) and source.window() is self:
            return False
        data = event.mimeData()
        if not data.hasUrls() or not event.possibleActions() & Qt.CopyAction:
            return False
        urls = data.urls()
        if not urls or not all(url.isLocalFile() for url in urls):
            return False
        point = event.position().toPoint()
        index = view.indexAt(point)
        over_file = index.isValid() and not self.model.isDir(self._source_index(index))
        destination = self._path(index) if index.isValid() else self._current_dir
        if over_file:
            destination = destination.parent
        if event.type() != QEvent.Drop:
            view._show_drop_target(index, point, destination, over_file)
            event.setDropAction(Qt.CopyAction)
            event.accept()
            return True
        if not destination.is_dir() or not _is_inside(destination, self._root):
            return False
        paths = [Path(url.toLocalFile()) for url in urls]
        self._start_import(paths, destination, False)
        event.setDropAction(Qt.CopyAction)
        event.accept()
        return True

    def _accept_model_path(self):
        if not self._save_name_edit.text().strip():
            QMessageBox.warning(self, tr("Файлы карты"), tr("Укажите имя файла."))
            return
        name = self._save_name_edit.text().strip()
        if not self._valid_name(name):
            QMessageBox.warning(self, tr("Файлы карты"), tr("Укажите допустимое имя файла."))
            return
        if not Path(name).suffix:
            name += Path(self._save_model_name).suffix
        target = self._current_dir / name
        if target.suffix.casefold() not in _MODEL_EXTENSIONS:
            QMessageBox.warning(self, tr("Файлы карты"), tr("Выберите файл модели MDX или MDL."))
            return
        casefold_collision = any(
            entry.name.casefold() == target.name.casefold()
            for entry in target.parent.iterdir())
        if target.exists() or casefold_collision:
            QMessageBox.warning(self, tr("Файлы карты"), tr("Файл уже существует. Выберите другое имя."))
            return
        if is_protected_asset(target, self._root):
            QMessageBox.warning(self, tr("Файлы карты"), tr("Этот путь зарезервирован для файла карты."))
            return
        if not _is_inside(target, self._root):
            QMessageBox.warning(self, tr("Файлы карты"), tr("Файл должен находиться внутри карты."))
            return
        self.selected_model_path = target
        self.accept()

    # ─────────── навигация ───────────

    def _source_index(self, index: QModelIndex) -> QModelIndex:
        return index.model().mapToSource(index) if index.isValid() else index

    def _path(self, index: QModelIndex) -> Path:
        if index.isValid() and index.model() is self.search_model:
            return self._root / index.data()
        source_index = self._source_index(index)
        return Path(self.model.filePath(source_index)) if source_index.isValid() else self._root

    def _thumbnail_path(self, index):
        source = self._source_index(index)
        if source.isValid() and not self.model.isDir(source):
            return self.model.filePath(source)
        return None

    def _refresh_folder_sizes(self):
        self._size_generation += 1
        job = _FolderSizes(self._root, self._size_generation)
        job.signals.ready.connect(self._apply_folder_sizes)
        QThreadPool.globalInstance().start(job)

    @Slot(int, object, object)
    def _apply_folder_sizes(self, generation, totals, files):
        if generation == self._size_generation:
            self._folder_sizes = totals
            self._search_files = files
            if self.search_edit.text().strip():
                self._update_search()
            self.tree.viewport().update()
            self.list_view.viewport().update()
            self._update_file_status()

    def _update_file_status(self, paths=None):
        if self._search_files is None or not hasattr(self, "file_status"):
            return
        message = tr("Файлов в паке: {count} · {size}", count=len(self._search_files),
                     size=_size_label(self._folder_sizes.get(self._root)))
        if paths is None:
            paths = self._active_selection()
        if paths:
            selected = set(paths)
            # A tree selection may contain a folder and one of its descendants.
            sizes = [self._folder_sizes.get(path) for path in selected
                     if selected.isdisjoint(path.parents)]
            size = None if None in sizes else sum(sizes)
            message += tr("    |    Выделено: {count} · {size}",
                          count=len(selected), size=_size_label(size))
        self.file_status.setText(message)

    def _focus_search(self):
        self.search_edit.setFocus()
        self.search_edit.selectAll()

    def _update_search(self):
        query = self.search_edit.text().strip().replace("\\", "/").casefold()
        self.thumbnails.setVisible(not query)
        self.view_mode.setEnabled(not query)
        self.search_results.setVisible(bool(query))
        self._active_view = self.search_results if query else self.list_view
        if not query:
            self.search_count.clear()
            self.search_model.setStringList([])
        elif self._search_files is None:
            self.search_count.setText(tr("Поиск…"))
        else:
            show_system = self.show_system_files.isChecked()
            matches = [name for name, key, system in self._search_files
                       if (show_system or not system) and query in key]
            self.search_model.setStringList(matches)
            self.search_count.setText(tr("Найдено файлов: {count}", count=len(matches))
                                      if matches else tr("Файлы не найдены"))
        self._update_delete_button()

    def _show_in_folder(self, path):
        self._navigate_to(path.parent)
        index = self.proxy.mapFromSource(self.model.index(str(path)))
        if index.isValid():
            self.list_view.setCurrentIndex(index)
            self.list_view.scrollTo(index)
        self.list_view.setFocus()

    def _set_view_mode(self, mode):
        self._view_settings.setValue("files/view_mode", mode)
        self.thumbnails.reset(mode >= 2)
        set_list_presentation(self.list_view, mode)
        if mode % 2:
            grid = self.list_view.gridSize()
            self.list_view.setGridSize(grid + QSize(0, self.list_view.fontMetrics().height() + 3))
        self.list_view.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        step = max(48, self.list_view.fontMetrics().height() * 3,
                   self.list_view.gridSize().height() // 2, self.list_view.iconSize().height())
        self.list_view.verticalScrollBar().setSingleStep(step)
        self.list_view.setDragDropMode(QAbstractItemView.DragDrop)
        self.list_view.setDragEnabled(True)
        # QListView.Static can disable drops on the viewport independently of the view.
        self.list_view.viewport().setAcceptDrops(True)
        self.list_view.viewport().update()

    def _set_show_system_files(self, show: bool):
        self.proxy.show_system_files = bool(show)
        self.proxy.invalidateFilter()
        if self.search_edit.text().strip():
            self._update_search()
        else:
            self._navigate_to(self._current_dir)

    def _navigate_to(self, path: Path):
        try:
            path = Path(path).resolve()
        except OSError:
            return

        if not _is_inside(path, self._root):
            path = self._root
        if not path.is_dir():
            path = path.parent

        self.search_edit.clear()
        self._current_dir = path
        source = self.model.index(str(path))
        index = self.proxy.mapFromSource(source)
        if index.isValid() and index != self.list_view.rootIndex():
            self.thumbnails.reset(self.view_mode.currentIndex() >= 2)
            self.list_view.clearSelection()
            self.list_view.setRootIndex(index)

        if index.isValid():
            if path == self._root:
                self.tree.clearSelection()
            else:
                parent = index.parent()
                while parent.isValid() and parent != self.tree.rootIndex():
                    self.tree.setExpanded(parent, True)
                    parent = parent.parent()
                self.tree.setCurrentIndex(index)
                self.tree.scrollTo(index)

        self._update_breadcrumb()
        self._update_delete_button()
        self.up_btn.setEnabled(path != self._root)

    def _navigate_root(self):
        self._navigate_to(self._root)

    def _navigate_up(self):
        if self._current_dir == self._root:
            return
        self._navigate_to(self._current_dir.parent)

    def _on_tree_clicked(self, index):
        if (QApplication.keyboardModifiers() & (Qt.ControlModifier | Qt.ShiftModifier)
                or len(self.tree.selectionModel().selectedRows()) > 1):
            return
        if self.model.isDir(self._source_index(index)):
            self._navigate_to(self._path(index))

    def _on_tree_double_clicked(self, index):
        path = self._path(index)
        if path.is_dir():
            self._rename_selected([path])
        elif path.is_file():
            self._open_preview(path)

    def _on_double_click(self, index):
        """Двойной клик в списке — навигация внутрь папки."""
        if not index.isValid():
            return
        p = self._path(index)
        if p.is_file():
            self._open_preview(p)
        if p.is_dir():
            self._navigate_to(p)

    def _open_preview(self, path: Path):
        suffix = path.suffix.casefold()
        if suffix in _MODEL_EXTENSIONS:
            self._preview_model(path)
        elif suffix in _IMAGE_EXTENSIONS:
            self._preview_image(path)
        elif suffix in _TEXT_EXTENSIONS:
            self._edit_text(path)
        else:
            self._preview_hex(path)

    def _preview_model(self, path: Path):
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Предпросмотр модели — {path.name}")
        dialog.resize(960, 720)
        layout = QVBoxLayout(dialog)
        try:
            from ui.model_preview import ModelPreview
            preview = ModelPreview(self._root, AppSettings().discovered_game_mpqs(), dialog,
                                   edit_textures=True,
                                   can_edit_textures=lambda: not self.is_importing and self._can_import())
            preview.model_saved.connect(self._notify_changes)
            dialog.finished.connect(preview.clear)
            layout.addWidget(preview, 1)
            preview.load(str(path))
        except Exception as exc:
            QMessageBox.warning(self, tr("Предпросмотр модели"), str(exc))
            return
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(dialog.reject)
        buttons.accepted.connect(dialog.accept)
        layout.addWidget(buttons)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def _preview_image(self, path: Path):
        try:
            from PIL import Image
            import io
            if path.suffix.casefold() == ".blp":
                decoded = decode_blp_file(path)
                image = Image.frombytes("RGBA", (decoded.width, decoded.height), decoded.rgba)
            else:
                with Image.open(path) as source:
                    image = source.convert("RGBA")
            dimensions = image.size
            image.thumbnail((1600, 1100), Image.Resampling.LANCZOS)
            stream = io.BytesIO()
            image.save(stream, format="PNG")
            pixmap = QPixmap()
            if not pixmap.loadFromData(stream.getvalue(), "PNG"):
                raise ValueError("Формат изображения не удалось прочитать.")
        except Exception as exc:
            QMessageBox.warning(self, tr("Предпросмотр изображения"),
                                f"Не удалось открыть {path.name}:\n{exc}")
            return

        dialog = QDialog(self)
        dialog.setWindowTitle(f"Предпросмотр изображения — {path.name}")
        dialog.resize(920, 700)
        layout = QVBoxLayout(dialog)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        label = QLabel()
        label.setAlignment(Qt.AlignCenter)
        label.setPixmap(pixmap)
        scroll.setWidget(label)
        layout.addWidget(scroll, 1)
        layout.addWidget(QLabel(f"{dimensions[0]} × {dimensions[1]} px"))
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(dialog.reject)
        buttons.accepted.connect(dialog.accept)
        layout.addWidget(buttons)
        dialog.exec()

    def _edit_text(self, path: Path):
        try:
            if path.stat().st_size > 8 * 1024 * 1024:
                raise ValueError("Текстовый файл больше 8 МБ.")
            raw = path.read_bytes()
            text = None
            encoding = "utf-8"
            for candidate in ("utf-8-sig", "cp1251", "cp1252"):
                try:
                    text = raw.decode(candidate)
                    encoding = candidate
                    break
                except UnicodeDecodeError:
                    continue
            if text is None:
                raise ValueError("Файл не удалось декодировать как текст.")
        except Exception as exc:
            QMessageBox.warning(self, tr("Текстовый файл"), str(exc))
            return

        dialog = QDialog(self)
        dialog.setWindowTitle(f"Текстовый файл — {path.name}")
        dialog.resize(900, 680)
        layout = QVBoxLayout(dialog)
        editor = QPlainTextEdit()
        editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        editor.setStyleSheet("font-family: monospace;")
        editor.setPlainText(text)
        layout.addWidget(editor, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText(tr("Сохранить файл"))
        buttons.accepted.connect(lambda: self._save_text_file(path, editor, encoding, dialog))
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()

    def _save_text_file(self, path: Path, editor: QPlainTextEdit,
                        encoding: str, dialog: QDialog):
        if self.is_importing or not self._can_import():
            return
        try:
            path.write_bytes(editor.toPlainText().encode(encoding))
            self._notify_changes(AssetChanges(added=(asset_name(path, self._root),)))
            dialog.accept()
        except Exception as exc:
            QMessageBox.critical(self, tr("Ошибка сохранения"), str(exc))

    def _preview_hex(self, path: Path):
        try:
            with path.open("rb") as stream:
                data = stream.read(512)
            size = path.stat().st_size
            lines = [f"Файл: {path.name}", f"Размер: {size} байт", ""]
            for offset in range(0, len(data), 16):
                chunk = data[offset:offset + 16]
                hex_part = " ".join(f"{value:02X}" for value in chunk)
                text_part = "".join(chr(value) if 32 <= value < 127 else "."
                                    for value in chunk)
                lines.append(f"{offset:08X}  {hex_part:<47}  {text_part}")
        except OSError as exc:
            QMessageBox.warning(self, tr("Предпросмотр файла"), str(exc))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Сведения о файле — {path.name}")
        layout = QVBoxLayout(dialog)
        editor = QPlainTextEdit("\n".join(lines))
        editor.setReadOnly(True)
        editor.setStyleSheet("font-family: monospace;")
        layout.addWidget(editor)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(dialog.reject)
        buttons.accepted.connect(dialog.accept)
        layout.addWidget(buttons)
        dialog.resize(720, 420)
        dialog.exec()

    def _update_breadcrumb(self):
        while self.breadcrumb_layout.count():
            it = self.breadcrumb_layout.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()

        try:
            rel = self._current_dir.relative_to(self._root)
            parts = [] if str(rel) == "." else list(rel.parts)
        except ValueError:
            parts = []

        crumbs = [(tr("Карта"), self._root)]
        accum = self._root
        for part in parts:
            accum = accum / part
            crumbs.append((part, accum))

        for i, (label, path) in enumerate(crumbs):
            if i > 0:
                sep = QLabel("/")
                sep.setStyleSheet("color:#888; padding:0 2px;")
                self.breadcrumb_layout.addWidget(sep)

            is_last = (i == len(crumbs) - 1)
            if is_last:
                lbl = QLabel(label)
                lbl.setStyleSheet(
                    "color:#ddd; padding:2px 6px; font-weight:bold;")
                self.breadcrumb_layout.addWidget(lbl)
            else:
                btn = QPushButton(label)
                btn.setFlat(True)
                btn.setCursor(Qt.PointingHandCursor)
                btn.setStyleSheet(
                    "QPushButton { background:transparent; color:#6cb8ff; "
                    "padding:2px 6px; border:none; }"
                    "QPushButton:hover { text-decoration:underline; }")
                btn.clicked.connect(
                    lambda _=False, p=path: self._navigate_to(p))
                self.breadcrumb_layout.addWidget(btn)

        self.breadcrumb_layout.addStretch(1)

    # ─────────── выбор ───────────

    def eventFilter(self, watched, event):
        if event.type() == QEvent.KeyPress and watched in (self.search_edit, self.search_results):
            if event.key() == Qt.Key_Escape and self.search_edit.text():
                self.search_edit.clear()
                self.list_view.setFocus()
                return True
            if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Down):
                if watched is self.search_edit:
                    if self.search_model.rowCount():
                        self.search_results.setFocus()
                        self.search_results.setCurrentIndex(self.search_model.index(0))
                    return True
                if event.key() != Qt.Key_Down:
                    self._on_double_click(self.search_results.currentIndex())
                    return True
        if event.type() == QEvent.FocusIn and watched in (self.tree, self.list_view, self.search_results):
            self._active_view = watched
            self._update_delete_button()
        return super().eventFilter(watched, event)

    def _selected_paths(self, view) -> list[Path]:
        return list(dict.fromkeys(
            self._path(idx) for idx in view.selectedIndexes() if idx.isValid()))

    def _active_selection(self):
        return self._selected_paths(self._active_view)

    def _mutable_paths(self, paths):
        return [
            path for path in paths
            if path.exists() and _is_inside(path, self._root)
            and not path.is_symlink() and not path.is_junction()
            and not is_protected_asset(path, self._root)
        ]

    def _on_list_selection_changed(self, *_):
        if hasattr(self, "_active_view"):
            self._update_delete_button()

    def _update_delete_button(self):
        paths = self._active_selection()
        self._update_file_status(paths)
        enabled = bool(self._mutable_paths(paths))
        self.delete_btn.setEnabled(enabled)
        self.move_to_btn.setEnabled(enabled)

    def _copy_selection(self, paths):
        paths = self._mutable_paths(paths)
        if paths:
            self._clipboard = paths
            self._clipboard_is_cut = False

    def _cut_selection(self, paths):
        paths = self._mutable_paths(paths)
        if paths:
            self._clipboard = paths
            self._clipboard_is_cut = True

    def _paste(self, target_dir):
        self._clipboard = [path for path in self._clipboard if path.exists()]
        self._start_import(self._clipboard, target_dir, self._clipboard_is_cut)

    def _move_to_dialog(self, paths):
        paths = self._mutable_paths(paths)
        if not paths:
            return
        target = QFileDialog.getExistingDirectory(
            self, tr("Переместить в папку"), str(self._current_dir))
        if target:
            self._start_import(paths, Path(target), True)

    def _asset_files(self, path):
        if path.is_dir():
            return tuple(asset_name(file, self._root) for file in path.rglob("*") if file.is_file())
        return (asset_name(path, self._root),)

    def _notify_changes(self, changes):
        if not changes.changed:
            return
        self._modified = True
        self._refresh_folder_sizes()
        self.thumbnails.reset(self.view_mode.currentIndex() >= 2, refresh=True)
        self.list_view.viewport().update()
        self.assets_changed.emit(changes)

    def _delete(self, paths):
        paths = self._mutable_paths(paths)
        if not paths or self.is_importing or not self._can_import():
            return
        if QMessageBox.question(
                self, tr("Удалить"), f"Удалить выбранные файлы и папки ({len(paths)})?"
        ) != QMessageBox.Yes:
            return

        try:
            removed = tuple(name for path in paths for name in self._asset_files(path))
            changes = remove_assets(self._root, paths, removed)
        except Exception as exc:
            QMessageBox.critical(self, tr("Ошибки удаления"), str(exc))
            return

        if not self._current_dir.is_dir():
            self._navigate_root()
        self._notify_changes(changes)

    def _valid_name(self, name):
        return (bool(name.strip()) and name not in {".", ".."}
                and not name.endswith((" ", "."))
                and not any(character in name for character in '<>:"/\\|?*'))

    def _rename_selected(self, paths):
        paths = self._mutable_paths(paths)
        if len(paths) != 1 or self.is_importing or not self._can_import():
            return
        path = paths[0]
        name, ok = QInputDialog.getText(self, tr("Переименовать"), "Новое имя:", text=path.name)
        if not ok or name == path.name:
            return
        if not self._valid_name(name):
            QMessageBox.warning(self, tr("Ошибка"), "Укажите допустимое имя.")
            return
        target = path.with_name(name)
        if is_protected_asset(target, self._root) or (
                target != path and any(p.name.casefold() == name.casefold() for p in path.parent.iterdir())):
            QMessageBox.warning(self, tr("Ошибка"), "Это имя уже занято или защищено.")
            return
        current = self._current_dir
        is_dir = path.is_dir()
        try:
            removed = self._asset_files(path)
            with TemporaryDirectory(prefix=".asset-rename-", dir=self._root.parent) as temp:
                path.rename(target)
                try:
                    changes = AssetChanges(self._asset_files(target), removed, is_dir)
                    if removed:
                        update_asset_manifest(self._root, changes, Path(temp) / "imports.tmp")
                except Exception:
                    target.rename(path)
                    raise
        except Exception as exc:
            QMessageBox.critical(self, tr("Ошибка"), str(exc))
            return
        if current.is_relative_to(path):
            self._navigate_to(target / current.relative_to(path))
        self._notify_changes(changes)

    def _mkdir(self, base=None):
        if self.is_importing or not self._can_import():
            return
        base = base or self._current_dir
        name, ok = QInputDialog.getText(self, "Создать папку", "Имя папки:")
        if not ok:
            return
        if not self._valid_name(name) or is_protected_asset(base / name, self._root):
            QMessageBox.warning(self, tr("Ошибка"), "Укажите допустимое имя.")
            return
        try:
            (base / name).mkdir()
            self._notify_changes(AssetChanges(folders_changed=True))
        except OSError as exc:
            QMessageBox.critical(self, tr("Ошибка"), str(exc))

    def _add_file(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Файлы для импорта", str(self._current_dir))
        self._start_import(paths)

    def _add_folder(self):
        path = QFileDialog.getExistingDirectory(
            self, "Папка для импорта", str(self._current_dir))
        if path:
            self._start_import([path])

    @property
    def is_importing(self):
        return self._import_task is not None

    def _start_import(self, paths, destination=None, move=False):
        if not paths or self.is_importing:
            return
        if not self._can_import():
            self._import_status.setText("Дождитесь завершения текущей операции с картой.")
            self._import_progress.hide()
            self._cancel_import_btn.hide()
            self._import_panel.show()
            return
        task = _AssetImport(self._root, destination or self._current_dir, tuple(paths), move)
        task.signals.progress.connect(self._on_import_progress)
        task.signals.conflict.connect(self._on_import_conflict)
        task.signals.finished.connect(self._on_import_finished)
        self._start_file_task(task, "Подготовка импорта…")

    def _start_file_task(self, task, message):
        self._import_task = task
        for widget in (self._tools, self._browser_pane, self._close_buttons):
            widget.setEnabled(False)
        self._import_panel.show()
        self._import_progress.show()
        self._cancel_import_btn.setVisible(isinstance(task, _AssetImport))
        self._cancel_import_btn.setEnabled(True)
        self._import_status.setText(message)
        self._import_progress.setRange(0, 0)
        QThreadPool.globalInstance().start(task)

    def _on_import_progress(self, text, current, total):
        if not isinstance(self._import_task, _AssetImport) or self._import_task.cancelled.is_set():
            return
        self._import_status.setText(text)
        self._import_progress.setRange(0, 100 if total else 0)
        self._import_progress.setValue(min(100, current * 100 // total) if total else 0)
        if text == "Обновление списка импортов…":
            self._cancel_import_btn.setEnabled(False)

    def _cancel_import(self):
        if isinstance(self._import_task, _AssetImport):
            self._import_task.cancelled.set()
            self._cancel_import_btn.setEnabled(False)
            self._import_status.setText("Отмена импорта…")

    def _on_import_conflict(self, source, target, can_replace):
        task = self._import_task
        if not isinstance(task, _AssetImport) or task.cancelled.is_set():
            return
        message = QMessageBox(QMessageBox.Question, "Совпадение имён", "", parent=self)
        message.setTextFormat(Qt.PlainText)
        message.setText(f"Имя «{target.name}» уже занято.")
        message.setInformativeText(f"Источник: {source}\nВ карте: {target.relative_to(self._root)}")
        apply_to_all = QCheckBox("Применить ко всем конфликтам", message)
        message.setCheckBox(apply_to_all)
        replace = message.addButton("Заменить", QMessageBox.DestructiveRole) if can_replace else None
        keep = message.addButton("Сохранить оба", QMessageBox.ActionRole)
        skip = message.addButton("Пропустить", QMessageBox.AcceptRole)
        message.addButton(QMessageBox.Cancel)
        message.setDefaultButton(skip)
        message.exec()
        chosen = message.clickedButton()
        decisions = {keep: "keep", skip: "skip"}
        if replace is not None:
            decisions[replace] = "replace"
        task.answer(decisions.get(chosen), apply_to_all.isChecked())

    def _finish_file_task(self):
        self._import_task = None
        for widget in (self._tools, self._browser_pane, self._close_buttons):
            widget.setEnabled(True)
        if self.isActiveWindow():
            self._active_view.setFocus()
        self._cancel_import_btn.hide()
        self._import_progress.hide()

    def _on_import_finished(self, changes, error):
        self._finish_file_task()
        if error is None:
            self._notify_changes(changes)
            if not self._current_dir.is_dir():
                self._navigate_root()
            self._import_status.setText(
                f"Перенос завершён. Файлов: {len(changes.added)}."
                if changes.changed else "Перенос завершён. Изменений нет.")
        elif isinstance(error, ImportCancelled):
            self._import_status.setText("Перенос отменён.")
        else:
            self._import_status.setText(f"Ошибка переноса: {error}")

    def reject(self):
        if not self.is_importing:
            super().reject()

    def closeEvent(self, event):
        if self.is_importing:
            event.ignore()
        else:
            super().closeEvent(event)

    # ─────────── imp / model ───────────

    def _create_skin_model(self, path):
        from ui.model_picker import pick_model
        from ui.model_preview import shared_assets

        if self.is_importing or not self._can_import():
            return
        selected = pick_model(self, "", self._root, pick_only=True)
        if not selected:
            return
        archives = AppSettings().discovered_game_mpqs()
        try:
            data, *source = shared_assets(self._root, archives).model(selected, Event())
            dialog = _SkinDialog(self, selected, data, source, asset_name(path, self._root), archives)
            try:
                if dialog.exec() != QDialog.Accepted:
                    return
                suffix = ".mdx" if dialog.model.binary else ".mdl"
                content = dialog.content
            finally:
                dialog.deleteLater()
            stem = Path(selected.replace("\\", "/")).stem
            browser = FileBrowserDialog(self._root, self, can_import=self._can_import,
                                        save_model_name=f"{stem}_{path.stem}{suffix}")
            browser.assets_changed.connect(self._notify_changes)
            try:
                if browser.exec() != QDialog.Accepted or browser.selected_model_path is None:
                    return
                target = browser.selected_model_path
            finally:
                browser.deleteLater()
            if target.suffix.casefold() != suffix:
                raise ValueError(tr("Расширение копии должно быть {extension}.", extension=suffix))
            if not path.is_file() or not _is_inside(path, self._root):
                raise ValueError(tr("Выбранная текстура больше не доступна в карте."))
            self._save_skin_model(target, content)
        except FileNotFoundError as error:
            QMessageBox.warning(self, tr("Создать модель на основании"),
                                str(error) or tr("Модель не найдена."))
        except (OSError, ValueError, ImportCancelled) as error:
            QMessageBox.warning(self, tr("Создать модель на основании"), str(error))

    def _save_skin_model(self, target, content):
        if self.is_importing or not self._can_import():
            raise ValueError(tr("Дождитесь окончания операции с картой."))

        def conflict(*_):
            raise FileExistsError(tr("Файл уже существует. Выберите другое имя."))

        with TemporaryDirectory(dir=self._root.parent) as folder:
            staged = Path(folder) / target.name
            staged.write_bytes(content)
            changes = import_assets(self._root, target.parent, [staged], Event(), lambda *_: None, conflict)
        self._notify_changes(changes)
        self._show_in_folder(target)

    def _create_mix(self, paths):
        if not paths or self.is_importing:
            return
        default = (self._map_path.with_name(self._map_path.stem + "_assets.mix")
                   if self._map_path else self._root.parent / "assets.mix")
        dialog = _MixSaveDialog(self, default)
        try:
            if dialog.exec() != QDialog.Accepted:
                return
            output = Path(dialog.selectedFiles()[0])
            remove = dialog.remove_files.isChecked()
        finally:
            dialog.deleteLater()
        template = Path(__file__).resolve().parents[1] / "advanced.mix"
        if not template.is_file():
            selected, _ = QFileDialog.getOpenFileName(
                self, tr("Выбрать шаблон MIX"), str(output.parent), tr("MIX контейнер (*.mix)"))
            if not selected:
                return
            template = Path(selected)
        if self.is_importing or not self._can_import():
            QMessageBox.warning(self, tr("MIX"), tr("Дождитесь завершения текущей операции с картой."))
            return
        task = _MixExport(self._root, paths, output, template, remove)
        task.signals.finished.connect(self._on_mix_finished)
        self._start_file_task(task, tr("Сборка MIX…"))

    def _on_mix_finished(self, result, error):
        output = self._import_task.output
        self._finish_file_task()
        if error is not None:
            self._import_status.setText(str(error))
            QMessageBox.critical(self, tr("Сборка MIX"), str(error))
            return
        count, changes = result
        if not self._current_dir.is_dir():
            self._navigate_root()
        self._notify_changes(changes)
        message = tr("MIX создан. Файлов: {count}.", count=count)
        if changes.changed:
            message += " " + tr("Файлы удалены из карты. Сохраните карту для применения изменений.")
        self._import_status.setText(f"{message}\n{output}")

    def _rebuild_imp(self):
        if self.is_importing or not self._can_import():
            return
        try:
            with TemporaryDirectory(prefix=".asset-manifest-", dir=self._root.parent) as temp:
                stage = Path(temp) / "imports.tmp"
                _write_imp(self._root, destination=stage)
                stage.replace(self._root / "war3map.imp")
            self._notify_changes(AssetChanges(added=("war3map.imp",)))
        except Exception as exc:
            QMessageBox.critical(self, tr("Ошибка"), str(exc))

    # ─────────── context menus ───────────

    def _list_menu(self, pos):
        self._file_menu(self.list_view, pos)

    def _tree_menu(self, pos):
        self._file_menu(self.tree, pos)

    def _file_menu(self, view, pos):
        index = view.indexAt(pos)
        paths = []
        if index.isValid():
            selection = view.selectionModel()
            if not selection.isSelected(index):
                selection.setCurrentIndex(index, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
            paths = self._selected_paths(view)

        path = paths[0] if len(paths) == 1 else None
        target = self._current_dir if path is None else path if path.is_dir() else path.parent
        mutable = self._mutable_paths(paths)
        menu = QMenu(self)

        def add_action(label, enabled, slot):
            action = menu.addAction(label)
            action.setEnabled(enabled)
            action.triggered.connect(slot)

        if view is self.search_results and path is not None:
            add_action(tr("Показать в папке"), True, lambda: self._show_in_folder(path))
        if (self._save_model_name is None and path is not None and path.is_file()
                and path.suffix.casefold() == ".blp"):
            add_action(tr("Создать модель на основании"), not self.is_importing and self._can_import(),
                       lambda: self._create_skin_model(path))
            menu.addSeparator()
        add_action("Копировать", bool(mutable), lambda: self._copy_selection(paths))
        add_action(tr("Копировать расположение"), len(paths) == 1,
                   lambda _checked=False, selected=path: self._copy_location(selected))
        add_action("Вырезать", bool(mutable), lambda: self._cut_selection(paths))
        add_action("Вставить сюда", bool(self._clipboard), lambda: self._paste(target))
        menu.addSeparator()
        if self._save_model_name is None:
            add_action(tr("Создать MIX…"), bool(paths) and len(mutable) == len(paths),
                       lambda: self._create_mix(paths))
        add_action("Создать папку…", True, lambda: self._mkdir(target))
        add_action("Переименовать", len(paths) == len(mutable) == 1, lambda: self._rename_selected(paths))
        add_action("Переместить в…", bool(mutable), lambda: self._move_to_dialog(paths))
        add_action("Удалить", bool(mutable), lambda: self._delete(paths))
        if path is not None:
            menu.addSeparator()
            if path.is_dir():
                add_action("Открыть папку", True, lambda: self._navigate_to(path))
            else:
                add_action("Предпросмотр / текстовый редактор", True, lambda: self._open_preview(path))
        menu.exec(view.viewport().mapToGlobal(pos))

    def _copy_location(self, path: Path | None):
        if path is None:
            return
        try:
            internal = "\\".join(path.relative_to(self._root).parts)
        except ValueError:
            return
        clipboard = QApplication.clipboard()
        clipboard.setText(internal, QClipboard.Mode.Clipboard)

    # ─────────── properties ───────────

    @property
    def modified(self) -> bool:
        return self._modified

    def rebuild_imp(self):
        self._rebuild_imp()
