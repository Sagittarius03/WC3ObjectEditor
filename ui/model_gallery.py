"""Scrollable model cards with a shared renderer for thumbnails."""
from __future__ import annotations

from collections import defaultdict

from PySide6.QtCore import QByteArray, QSize, QTimer, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QListWidget,
    QListWidgetItem, QSplitter, QStackedLayout, QStackedWidget, QStyledItemDelegate,
    QVBoxLayout, QWidget,
)

from ui.model_preview import ModelPreview, animation_tags
from ui.model_scene import ModelScene
from utils.i18n import tr


class _GalleryDelegate(QStyledItemDelegate):
    def __init__(self, gallery):
        super().__init__(gallery.cards)
        self.gallery = gallery

    def paint(self, painter, option, index):
        self.gallery.request_snapshot(index.data(Qt.ItemDataRole.UserRole))
        super().paint(painter, option, index)


class ModelGallery(QDialog):
    edit_requested = Signal(int)

    def __init__(self, entries, root, archives, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Предпросмотр моделей"))
        self.resize(1180, 730)

        self.cards = QListWidget()
        self.cards.setViewMode(QListWidget.ViewMode.IconMode)
        self.cards.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.cards.setMovement(QListWidget.Movement.Static)
        self.cards.setLayoutMode(QListWidget.LayoutMode.Batched)
        self.cards.setUniformItemSizes(True)
        self.cards.setGridSize(QSize(198, 156))
        self.cards.setIconSize(QSize(180, 126))
        self.cards.setMinimumWidth(410)
        self.cards.setItemDelegate(_GalleryDelegate(self))
        self.cards.setCurrentRow(-1)

        self.preview = ModelPreview(root, archives)
        self._snapshots = ModelPreview(root, archives)
        self._snapshots.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._snapshots.snapshot_ready.connect(self._received)
        self._items = defaultdict(list)
        self._models = {}
        self._queued = {}
        self._done = set()
        self._active = None
        self._next = QTimer(self, singleShot=True)
        self._next.timeout.connect(self._start_next)
        self._timeout = QTimer(self, singleShot=True, interval=30_000)
        self._timeout.timeout.connect(self._snapshot_timed_out)
        self._closed = False
        self.entries = [(obj, path, animation, scale[0] if scale else 1.0)
                        for obj, path, animation, *scale in entries]
        self._keys = {}
        self._snapshots_cache = {}
        self.quick_editors = {}
        for row in range(len(self.entries)):
            self._set_card(row)

        self.cards.currentItemChanged.connect(self._select)
        self.cards.itemDoubleClicked.connect(lambda item: self.edit_requested.emit(self.cards.row(item)))
        count = sum(map(len, self._items.values()))
        self.summary = QLabel(tr("Объекты: {total} · С моделью: {count}",
                                total=len(entries), count=count))
        # WebEngine must stay visible for texture uploads. The card list
        # covers the renderer while it produces snapshots in the background.
        card_pane = QWidget()
        layers = QStackedLayout(card_pane)
        layers.setStackingMode(QStackedLayout.StackingMode.StackAll)
        layers.addWidget(self._snapshots)
        layers.addWidget(self.cards)
        layers.setCurrentWidget(self.cards)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(card_pane)
        split.addWidget(self.preview)
        split.setSizes([690, 490])
        split.setChildrenCollapsible(False)
        self.scene = ModelScene(root, archives)
        self.scene.set_entries(self.entries)
        self.scene.edit_requested.connect(self.edit_requested)
        self.pages = QStackedWidget()
        self.pages.addWidget(split)
        self.pages.addWidget(self.scene)
        self.mode = QComboBox()
        self.mode.addItems([tr("Карточки"), tr("Общая 3D-сцена")])
        self.mode.currentIndexChanged.connect(self._set_mode)
        toolbar = QHBoxLayout()
        toolbar.addWidget(self.mode)
        toolbar.addStretch()
        toolbar.addWidget(self.summary)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(toolbar)
        layout.addWidget(self.pages, 1)
        layout.addWidget(close)
        self.finished.connect(self._stop)

    def _set_card(self, row):
        obj, path, animation, _scale = self.entries[row]
        model_key = (path.replace("\\", "/").casefold(), animation_tags(animation))
        key = self._keys.setdefault(model_key, len(self._keys)) if path else None
        label = f"{obj.display_name} ({obj.object_id})"
        item = self.cards.item(row)
        if item is None:
            item = QListWidgetItem()
            item.setSizeHint(self.cards.gridSize())
            self.cards.addItem(item)
        else:
            old_key = item.data(Qt.ItemDataRole.UserRole)
            if old_key is not None:
                self._items[old_key].remove(item)
        item.setText(label if path else f"{label}\n{tr('У объекта нет модели')}")
        item.setData(Qt.ItemDataRole.UserRole, key)
        item.setIcon(self._snapshots_cache.get(key, QIcon()))
        tooltip = f"{label}\n{path or tr('У объекта нет модели')}"
        if animation:
            tooltip += f"\nuani: {animation}"
        item.setToolTip(tooltip)
        if path:
            self._items[key].append(item)
            self._models.setdefault(key, (path, animation))

    def update_entry(self, row, entry):
        old, old_path, old_animation, old_scale = self.entries[row]
        obj, path, animation, scale = entry
        self.entries[row] = entry
        visible = (old.display_name, old_path, old_animation)
        updated = (obj.display_name, path, animation)
        if visible == updated and old_scale == scale:
            return
        if visible != updated:
            self._set_card(row)
        count = sum(map(len, self._items.values()))
        self.summary.setText(tr("Объекты: {total} · С моделью: {count}",
                                total=len(self.entries), count=count))
        self.scene.set_entries(self.entries)
        if self.pages.currentIndex() == 0 and self.cards.currentRow() == row:
            self._select(self.cards.currentItem(), None)

    def _set_mode(self, mode):
        if mode == 1:
            self._next.stop()
            self._timeout.stop()
            if self._active is not None:
                self._queued[self._active] = None
                self._active = None
            self._snapshots.clear()
            self.preview.clear()
        self.pages.setCurrentIndex(mode)
        self.scene.set_active(mode == 1)
        if mode == 0:
            if self._queued:
                self._next.start(0)
            self._select(self.cards.currentItem(), None)

    def _select(self, item, _previous):
        key = item.data(Qt.ItemDataRole.UserRole) if item else None
        path, animation = self._models.get(key, ("", ""))
        self.preview.load(path, animation=animation)
        if item and not path:
            self.preview.status.setText(tr("У объекта нет модели"))

    def request_snapshot(self, key):
        if (self._closed or key not in self._models or key == self._active
                or key in self._done or key in self._queued):
            return
        self._queued[key] = None
        if self._active is None and not self._next.isActive():
            self._next.start(0)

    def _start_next(self):
        if self._closed or self.pages.currentIndex() != 0 or self._active is not None or not self._queued:
            return
        self._active = next(iter(self._queued))
        del self._queued[self._active]
        self._timeout.start()
        path, animation = self._models[self._active]
        self._snapshots.load(path, animation=animation, snapshot=True)

    def _received(self, encoded):
        key = self._active
        if key is None or self._closed:
            return
        self._timeout.stop()
        self._active = None
        self._done.add(key)
        image = QPixmap()
        if encoded:
            image.loadFromData(QByteArray.fromBase64(encoded.encode("ascii")), "PNG")
        if not image.isNull():
            self._snapshots_cache[key] = QIcon(image)
        for item in self._items[key]:
            if image.isNull():
                item.setToolTip(item.toolTip() + "\n" + tr("Предпросмотр недоступен"))
            else:
                item.setIcon(self._snapshots_cache[key])
        if self._queued:
            self._next.start(0)

    def _snapshot_timed_out(self):
        self._snapshots.clear()
        self._received("")

    def _stop(self):
        self._closed = True
        self._next.stop()
        self._timeout.stop()
        self._snapshots.clear()
        self.preview.clear()
        self.scene.close_scene()
