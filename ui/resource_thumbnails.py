"""Render thumbnails only for resource items painted by the browser."""
from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import QByteArray, QObject, QRunnable, QSize, Qt, QThreadPool, QTimer, Signal, Slot
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication, QComboBox, QListView, QStackedLayout, QStyle,
    QStyledItemDelegate, QStyleOptionViewItem, QWidget,
)

from ui.model_preview import MODEL_EXTS, ModelPreview
from utils.blp import decode_blp_file
from utils.i18n import tr


def view_selector():
    combo = QComboBox()
    combo.setAccessibleName(tr("Вид"))
    combo.addItems([
        tr("Список"), tr("Плитка"),
        tr("Просмотр ресурсов списком"), tr("Просмотр ресурсов плиткой"),
    ])
    return combo


def set_list_presentation(view, mode):
    tiles = bool(mode % 2)
    thumbnails = mode >= 2
    view.setViewMode(QListView.IconMode if tiles else QListView.ListMode)
    view.setMovement(QListView.Static)
    view.setWrapping(tiles)
    view.setWordWrap(tiles)
    view.setUniformItemSizes(True)
    view.setLayoutMode(QListView.Batched)
    view.setResizeMode(QListView.Adjust)
    side = (104 if tiles else 54) if thumbnails else (32 if tiles else 20)
    view.setIconSize(QSize(side, side))
    view.setGridSize(QSize(152, 142) if thumbnails and tiles else
                     QSize(112, 75) if tiles else QSize())


class _BitmapResult(QObject):
    received = Signal(object, object)


class _BitmapJob(QRunnable):
    def __init__(self, key, path):
        super().__init__()
        self.key, self.path = key, path
        self.result = _BitmapResult()

    def run(self):
        image = QImage()
        try:
            decoded = decode_blp_file(self.path)
            image = QImage(decoded.rgba, decoded.width, decoded.height,
                           QImage.Format_RGBA8888).copy()
            image = image.scaled(128, 128, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        except Exception:
            pass
        self.result.received.emit(self.key, image)


class ResourceThumbnails(QWidget):
    def __init__(self, foreground, root, archives, parent=None):
        super().__init__(parent)
        self.preview = ModelPreview(root, archives, snapshot_only=True)
        self.preview.setAttribute(Qt.WA_TransparentForMouseEvents)
        renderer_layer = QWidget()
        renderer_layout = QStackedLayout(renderer_layer)
        renderer_layout.addWidget(self.preview)
        renderer_layer.setMaximumSize(192, 144)
        layers = QStackedLayout(self)
        layers.setStackingMode(QStackedLayout.StackAll)
        layers.addWidget(renderer_layer)
        layers.addWidget(foreground)
        layers.setCurrentWidget(foreground)
        self.foreground = foreground
        self._cache = OrderedDict()
        self._pending = OrderedDict()
        self._bitmaps = set()
        self._current = None
        self._generation = 0
        self.enabled = False
        self._next = QTimer(self, singleShot=True)
        self._next.timeout.connect(self._start)
        self._timeout = QTimer(self, singleShot=True, interval=12_000)
        self._timeout.timeout.connect(self._timed_out)
        self.preview.snapshot_ready.connect(self._model_ready)
        views = ([foreground] if isinstance(foreground, QListView)
                 else foreground.findChildren(QListView))
        for view in views:
            view.verticalScrollBar().valueChanged.connect(self._discard_queued)

    def _discard_queued(self):
        self._pending.clear()

    def reset(self, enabled, *, refresh=False):
        self.enabled = enabled
        self._generation += 1
        self._next.stop()
        self._timeout.stop()
        self._pending.clear()
        self._current = None
        self.preview.clear()
        if refresh:
            self._cache.clear()

    def icon(self, path):
        suffix = Path(path).suffix.casefold()
        if not self.enabled or suffix not in (*MODEL_EXTS, ".blp"):
            return None
        key = str(path).replace("\\", "/").casefold()
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        if suffix == ".blp":
            request = self._generation, key
            if len(self._bitmaps) < 4 and request not in self._bitmaps:
                self._bitmaps.add(request)
                job = _BitmapJob(request, path)
                job.result.received.connect(self._bitmap_ready)
                QThreadPool.globalInstance().start(job)
            return None
        if len(self._pending) < 72 and (not self._current or self._current[1] != key):
            self._pending.setdefault(key, path)
            if self._current is None and not self._next.isActive():
                self._next.start(0)
        return None

    def _start(self):
        if not self.enabled or self._current or not self._pending:
            return
        key, path = self._pending.popitem(last=False)
        self._current = self._generation, key
        self._timeout.start()
        self.preview.load(str(path), snapshot=True)

    def _model_ready(self, encoded):
        if self._current is None:
            return
        image = QImage()
        if encoded:
            image.loadFromData(QByteArray.fromBase64(encoded.encode("ascii")), "PNG")
        self._image_ready(self._current, image)

    @Slot(object, object)
    def _image_ready(self, request, image):
        if request != self._current:
            return
        self._timeout.stop()
        self._current = None
        self._store_icon(request, image)
        if self._pending:
            self._next.start(0)

    @Slot(object, object)
    def _bitmap_ready(self, request, image):
        self._bitmaps.discard(request)
        if request[0] == self._generation:
            self._store_icon(request, image)
        elif self.enabled:
            self._update_views()

    def _store_icon(self, request, image):
        if max(image.width(), image.height()) > 128:
            image = image.scaled(128, 128, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self._cache[request[1]] = QIcon(QPixmap.fromImage(image)) if not image.isNull() else None
        if len(self._cache) > 768:
            self._cache.popitem(last=False)
        self._update_views()

    def _update_views(self):
        for view in self.foreground.findChildren(QListView):
            if view.isVisible():
                view.viewport().update()
        if isinstance(self.foreground, QListView):
            self.foreground.viewport().update()

    def _timed_out(self):
        if self._current is not None:
            self.preview.clear()
            self._image_ready(self._current, QImage())


class ResourceThumbnailDelegate(QStyledItemDelegate):
    def __init__(self, view, thumbnails, path_for_index):
        super().__init__(view)
        self.thumbnails = thumbnails
        self.path_for_index = path_for_index

    def paint(self, painter, option, index):
        if self.thumbnails.enabled:
            path = self.path_for_index(index)
            icon = self.thumbnails.icon(path) if path else None
            if icon is not None:
                preview = QStyleOptionViewItem(option)
                self.initStyleOption(preview, index)
                preview.icon = icon
                preview.decorationSize = option.decorationSize
                preview.features |= QStyleOptionViewItem.HasDecoration
                style = option.widget.style() if option.widget else QApplication.style()
                style.drawControl(QStyle.CE_ItemViewItem, preview, painter, option.widget)
                return
        super().paint(painter, option, index)
