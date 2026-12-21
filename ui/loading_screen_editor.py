"""Layout and typography editor for custom Warcraft III loading screens."""
from __future__ import annotations

import base64
import binascii
from copy import deepcopy
from contextlib import ExitStack
from functools import lru_cache
from io import BytesIO
from math import isfinite
from tempfile import TemporaryDirectory
from time import monotonic

from PIL import Image, ImageFilter
from pathlib import Path

from PySide6.QtCore import QByteArray, QEvent, QPointF, QSignalBlocker, Qt, QRectF, QTimer
from PySide6.QtGui import (
    QColor, QFont, QFontDatabase, QIcon, QKeySequence, QPainter, QPen, QShortcut,
    QImage, QLinearGradient, QPainterPath, QPixmap, QTextCharFormat, QTextCursor, QTextDocument, QTextOption,
)
from PySide6.QtSvg import QSvgRenderer

from ui.loading_text import LoadingTextEdit, populate_text, text_ranges
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLayout,
    QDoubleSpinBox, QFileDialog, QFormLayout, QGraphicsPixmapItem, QGraphicsRectItem,
    QGraphicsScene, QGraphicsTextItem, QGraphicsView, QLabel,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QScrollArea, QSpinBox, QToolButton,
    QSplitter, QTabWidget, QVBoxLayout, QWidget,
)


CANVAS_SIZE = (1280, 720)
PREVIEW_ASPECTS = {"4:3": 4 / 3, "16:9": 16 / 9, "2:1": 2, "21:9": 21 / 9}
EXTRA_TEXT_STYLE = {"x": .12, "y": .12, "width": .36, "font": "Serif", "size": 24, "color": "#f2f2f2"}
ICON_DIR = Path(__file__).resolve().parent.parent / "assets" / "icons" / "loading"
DEFAULT_LAYOUT = {
    "layout_version": 2,
    "text_sharpness": 65,
    "enabled": False,
    "overlays": [],
    "text_layers": [],
    "preview_aspect": "16:9",
    "simulate_aspect": True,
    "magnetic": True,
    "source": "map",
    "map_parameters": {"title": "", "subtitle": "", "description": ""},
    "custom_text": {"title": "", "subtitle": "", "description": ""},
    "styles": {
        "title": {"x": 0.70, "y": 0.57, "width": 0.27, "height": 0.08,
                  "font": "Serif", "size": 24, "color": "#ffd92f"},
        "subtitle": {"x": 0.70, "y": 0.62, "width": 0.27, "height": 0.10,
                     "font": "Serif", "size": 36, "color": "#ffd92f"},
        "description": {"x": 0.41, "y": 0.67, "width": 0.44, "height": 0.25,
                        "font": "Serif", "size": 18, "color": "#f2f2f2"},
    },
    "backdrop": {"enabled": False, "x": 0.38, "y": 0.57, "width": 0.48,
                 "height": 0.27, "blur": 12, "darken": 55},
}


def normalized_layout(layout: dict | None) -> dict:
    result = deepcopy(DEFAULT_LAYOUT)
    if not isinstance(layout, dict):
        return result
    for key in ("enabled", "source", "preview_aspect", "simulate_aspect", "magnetic"):
        if key in layout:
            result[key] = layout[key]
    try:
        result["text_sharpness"] = max(0, min(150, int(layout.get("text_sharpness", 65))))
    except (TypeError, ValueError, OverflowError):
        pass
    if result["preview_aspect"] not in tuple(PREVIEW_ASPECTS):
        result["preview_aspect"] = "16:9"
    for group in ("map_parameters", "custom_text", "backdrop", "styles"):
        source = layout.get(group)
        if not isinstance(source, dict):
            continue
        if group == "styles":
            for name, style in source.items():
                if name in result[group] and isinstance(style, dict):
                    result[group][name].update(style)
        else:
            result[group].update(source)
    if isinstance(layout.get("overlays"), list):
        for layer in layout["overlays"]:
            if not isinstance(layer, dict) or layer.get("format") not in ("png", "svg"):
                continue
            try:
                geometry = {key: float(layer[key]) for key in ("x", "y", "width", "height")}
            except (KeyError, TypeError, ValueError):
                continue
            if all(isfinite(value) and 0 <= value <= 1 for value in geometry.values()):
                opacity = layer.get("opacity", 1.0)
                if not isinstance(opacity, (float, int)) or not 0 <= opacity <= 1:
                    opacity = 1.0
                result["overlays"].append({
                    "visible": True, "lock_aspect": True, **layer, **geometry, "opacity": opacity,
                })
    if isinstance(layout.get("text_layers"), list):
        for layer in layout["text_layers"]:
            if isinstance(layer, dict) and isinstance(layer.get("style"), dict):
                result["text_layers"].append({
                    "text": str(layer.get("text") or ""), "style": EXTRA_TEXT_STYLE | layer["style"],
                })
    if layout.get("layout_version") != 2 and result["backdrop"].get("enabled"):
        # Move the original default Warcraft text positions into the optional
        # description panel when opening layouts saved by earlier builds.
        old_positions = {"title": (0.70, 0.47), "subtitle": (0.70, 0.52),
                         "description": (0.41, 0.59)}
        new_positions = {"title": (0.70, 0.57), "subtitle": (0.70, 0.62),
                         "description": (0.41, 0.67)}
        for name, old in old_positions.items():
            style = result["styles"][name]
            if abs(float(style.get("x", 0)) - old[0]) < 0.001 and abs(
                    float(style.get("y", 0)) - old[1]) < 0.001:
                style["x"], style["y"] = new_positions[name]
    return result


def _pil_to_pixmap(image: Image.Image) -> QPixmap:
    rgba = image.convert("RGBA")
    data = rgba.tobytes("raw", "RGBA")
    from PySide6.QtGui import QImage
    qimage = QImage(data, rgba.width, rgba.height, rgba.width * 4,
                    QImage.Format_RGBA8888).copy()
    return QPixmap.fromImage(qimage)


def _text_font(style):
    font = QFont(str(style.get("font") or "Serif"))
    font.setPixelSize(max(8, min(160, round(float(style.get("size", 24))))))
    return font


def _paint_text(painter, width, text, style):
    document = QTextDocument()
    document.setDocumentMargin(0)
    document.setDefaultFont(_text_font(style))
    document.setTextWidth(width)
    populate_text(document, text, style)
    cursor = QTextCursor(document)
    cursor.select(QTextCursor.Document)
    outline = float(style.get("outline", 0))
    shadow = float(style.get("shadow", 0))
    color = QColor(str(style.get("color") or "#ffffff"))
    if shadow > 0:
        effect = QTextCharFormat()
        effect.setForeground(QColor(style.get("shadow_color", "#b0000000")))
        cursor.mergeCharFormat(effect)
        painter.save()
        painter.translate(shadow, shadow)
        document.drawContents(painter)
        painter.restore()
    face = QTextCharFormat()
    face.setForeground(color)
    if outline > 0:
        face.setTextOutline(QPen(QColor(style.get("outline_color", "#18120c")), outline,
                                 Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    cursor.mergeCharFormat(face)
    document.drawContents(painter)
    if outline > 0:
        face.setTextOutline(QPen(Qt.NoPen))
        cursor.mergeCharFormat(face)
        document.drawContents(painter)


def _read_overlay(layer):
    try:
        raw = base64.b64decode(layer.get("data", ""), validate=True)
    except (ValueError, binascii.Error):
        return None
    if len(raw) > 5 * 1024 ** 2:
        return None
    if layer.get("format") == "svg":
        svg = QSvgRenderer(QByteArray(raw))
        return svg if svg.isValid() else None
    image = QImage.fromData(raw, "PNG")
    return None if image.isNull() else image


def _layer_rect(layer):
    return QRectF(0, 0, layer["width"] * CANVAS_SIZE[0], layer["height"] * CANVAS_SIZE[1])


def _paint_overlay(painter, rect, overlay):
    if isinstance(overlay, QSvgRenderer):
        overlay.render(painter, rect)
    elif overlay is not None:
        painter.drawImage(rect, overlay)


@lru_cache(maxsize=4)
def _loading_bar_art(archives):
    from core.mpq import MPQ
    from utils.blp import decode_blp_file

    paths = (
        r"UI\Glues\Loading\LoadBar\Loading-BarBorder.blp",
        r"UI\Glues\Loading\LoadBar\Loading-BarFill.blp",
        r"Textures\Loading-BarGlass.blp",
    )
    with TemporaryDirectory(prefix="wc3-loadbar-") as directory:
        for archive in archives:
            try:
                mpq = MPQ(archive)
                parts = []
                for name in paths:
                    path = mpq.extract(name, directory, verbose=False)
                    if not path:
                        break
                    texture = decode_blp_file(path)
                    parts.append(QImage(texture.rgba, texture.width, texture.height,
                                        QImage.Format_RGBA8888).copy())
                if len(parts) >= 2:
                    return tuple(parts)
            except (OSError, ValueError, RuntimeError):
                continue
    return ()


def _game_loading_bar():
    from utils.settings import AppSettings

    settings = AppSettings()
    return _configured_loading_bar(settings.wc3_install_path())


@lru_cache(maxsize=4)
def _configured_loading_bar(install_path):
    from utils.settings import AppSettings

    archives = tuple(AppSettings().discovered_game_mpqs()) if install_path else ()
    if not archives:
        local = Path(r"D:\Games\Warcraft III\war3.mpq")
        if local.is_file():
            archives = (str(local),)
    game_order = {"war3patch.mpq": 0, "war3x.mpq": 1, "war3.mpq": 2}
    return _loading_bar_art(tuple(sorted(archives, key=lambda path: game_order.get(Path(path).name.lower(), 3))))


def loading_preview_size(layout, height=720):
    aspect = PREVIEW_ASPECTS.get(str(layout.get("preview_aspect")), 16 / 9) if layout.get("simulate_aspect", True) else 16 / 9
    return round(height * aspect), height


def _paint_loading_bar(painter, rect):
    """Draw the preview indicator in its in-game position and proportions."""
    painter.save()
    painter.translate(rect.left(), rect.top())
    painter.scale(rect.width() / CANVAS_SIZE[0], rect.height() / CANVAS_SIZE[1])
    painter.setRenderHint(QPainter.Antialiasing, True)
    x, y, width, height = 281, 621, 718, 41
    game_art = _game_loading_bar()
    if game_art:
        border, fill, *glass = game_art
        bounds = QRectF(x, y - 10, width, height + 20)
        track = bounds.adjusted(41, 20, -41, -19)
        loading = QRectF(track)
        loading.setWidth(track.width() * .47)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        painter.drawImage(loading, fill)
        if glass:
            painter.drawImage(bounds.adjusted(38, 8, -38, -8), glass[0])
        painter.drawImage(bounds, border)
        _paint_loading_label(painter, track)
        painter.restore()
        return
    frame = QPainterPath()
    frame.moveTo(x, y + height / 2)
    for dx, dy in ((14, 8), (30, 1), (width - 30, 1), (width - 14, 8),
                   (width, height / 2), (width - 14, height - 8),
                   (width - 30, height - 1), (30, height - 1), (14, height - 8)):
        frame.lineTo(x + dx, y + dy)
    frame.closeSubpath()
    steel = QLinearGradient(0, y, 0, y + height)
    for stop, color in ((0, "#a29677"), (.22, "#394048"), (.52, "#191d22"), (.82, "#65635b"), (1, "#292723")):
        steel.setColorAt(stop, QColor(color))
    painter.setPen(QPen(QColor("#171611"), 2))
    painter.setBrush(steel)
    painter.drawPath(frame)
    track = QRectF(x + 30, y + 8, width - 60, height - 16)
    painter.setPen(QPen(QColor("#11151b"), 2))
    painter.setBrush(QColor("#251f19"))
    painter.drawRoundedRect(track, 5, 5)
    fill = QRectF(track.adjusted(2, 2, -2, -2))
    fill.setWidth(fill.width() * .47)
    blue = QLinearGradient(0, fill.top(), 0, fill.bottom())
    for stop, color in ((0, "#16384e"), (.35, "#4aabc4"), (.70, "#205c86"), (1, "#0b2443")):
        blue.setColorAt(stop, QColor(color))
    painter.setPen(Qt.NoPen)
    painter.setBrush(blue)
    painter.drawRoundedRect(fill, 4, 4)
    _paint_loading_label(painter, track)
    painter.restore()


def _paint_loading_label(painter, track):
    font = QFont("Serif")
    font.setPixelSize(17)
    font.setLetterSpacing(QFont.AbsoluteSpacing, 2.5)
    painter.setFont(font)
    painter.setPen(QColor("#11141b"))
    painter.drawText(track.translated(1, 1), Qt.AlignCenter, "Загрузка")
    painter.setPen(QColor("#efc347"))
    painter.drawText(track, Qt.AlignCenter, "Загрузка")


class _LoadingBarItem(QGraphicsRectItem):
    def paint(self, painter, option, widget=None):
        _paint_loading_bar(painter, self.rect())


def render_loading_artwork(source: Image.Image, layout: dict,
                           map_parameters: dict | None = None,
                           *, include_text: bool = True,
                           include_overlays: bool = True,
                           size: tuple[int, int] = CANVAS_SIZE) -> Image.Image:
    """Scale, blur/darken a panel, and optionally rasterize custom text."""
    cfg = normalized_layout(layout)
    width, height = size
    image = source.convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
    backdrop = cfg["backdrop"]
    if backdrop.get("enabled"):
        left = round(float(backdrop["x"]) * width)
        top = round(float(backdrop["y"]) * height)
        right = round((float(backdrop["x"]) + float(backdrop["width"])) * width)
        bottom = round((float(backdrop["y"]) + float(backdrop["height"])) * height)
        left, top = max(0, left), max(0, top)
        right, bottom = min(width, right), min(height, bottom)
        if right > left and bottom > top:
            region = image.crop((left, top, right, bottom))
            blur_radius = max(0, min(48, int(backdrop.get("blur", 0))))
            if blur_radius:
                region = region.filter(ImageFilter.GaussianBlur(blur_radius))
            image.paste(region, (left, top))
            shade = Image.new("RGBA", (right - left, bottom - top),
                              (0, 0, 0, max(0, min(95, int(backdrop.get("darken", 0)))) * 255 // 100))
            image.paste(Image.alpha_composite(image.crop((left, top, right, bottom)).convert("RGBA"), shade)
                        .convert("RGB"), (left, top))

    image_bytes = image.tobytes("raw", "RGB")
    qimage = QImage(image_bytes, width, height, width * 3,
                    QImage.Format_RGB888).copy()
    painter = QPainter(qimage)
    painter.setRenderHints(QPainter.TextAntialiasing | QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    # Layout and wrapping share a single logical coordinate system with the
    # editor. The game stretches this same composited frame to its viewport.
    painter.scale(width / CANVAS_SIZE[0], height / CANVAS_SIZE[1])
    if include_overlays:
        for layer in cfg["overlays"]:
            if not layer["visible"]:
                continue
            painter.setOpacity(layer["opacity"])
            rect = _layer_rect(layer).translated(layer["x"] * CANVAS_SIZE[0], layer["y"] * CANVAS_SIZE[1])
            _paint_overlay(painter, rect, _read_overlay(layer))
        painter.setOpacity(1)
    strength = cfg["text_sharpness"] if include_text and cfg["enabled"] else 0
    if strength:
        # Only the text layer is supersampled. Keep photo and overlay pixels intact.
        painter.end()
        layer_image = QImage(width*2, height*2, QImage.Format_RGBA8888)
        layer_image.fill(Qt.transparent)
        painter = QPainter(layer_image)
        painter.setRenderHints(QPainter.TextAntialiasing | QPainter.Antialiasing)
        painter.scale(2*width/CANVAS_SIZE[0], 2*height/CANVAS_SIZE[1])
    if include_text and cfg.get("enabled"):
        texts = cfg["custom_text"] if cfg.get("source") == "custom" else (map_parameters or cfg["map_parameters"])
        blocks = [(texts.get(name), style) for name, style in cfg["styles"].items()]
        blocks.extend((layer["text"], layer["style"]) for layer in cfg["text_layers"])
        for value, style in blocks:
            text = str(value or "")
            if text.strip():
                painter.save()
                painter.translate(float(style["x"]) * CANVAS_SIZE[0], float(style["y"]) * CANVAS_SIZE[1])
                _paint_text(painter, float(style["width"]) * CANVAS_SIZE[0], text, style)
                painter.restore()
    painter.end()
    image = qimage.convertToFormat(QImage.Format_RGB888)
    frame = Image.frombytes("RGB", (width, height), image.bits().tobytes(),
                            "raw", "RGB", image.bytesPerLine(), 1)
    if strength:
        text_layer = Image.frombytes("RGBA", (width*2, height*2), layer_image.bits().tobytes())
        text_layer = text_layer.resize(size, Image.Resampling.LANCZOS)
        alpha = text_layer.getchannel("A").filter(ImageFilter.UnsharpMask(
            radius=.85, percent=strength, threshold=3))
        frame.paste(text_layer, mask=alpha)
    return frame


def _snap_axis(anchors, guides, tolerance, bounds):
    candidates = ((guide - anchor, guide) for guide in guides for anchor in anchors)
    return min(((delta, guide) for delta, guide in candidates
                if abs(delta) <= tolerance and bounds[0] <= delta <= bounds[1]),
               key=lambda pair: abs(pair[0]), default=(0, None))


class _LayoutHistory:
    def __init__(self, layout):
        self.states = [deepcopy(layout)]
        self.index = 0
        self.last_edit = None

    def record(self, layout, key):
        if self.states[self.index] == layout:
            return
        now = monotonic()
        del self.states[self.index + 1:]
        if (self.index and key is not None and self.last_edit is not None
                and self.last_edit[0] == key and now - self.last_edit[1] < .65):
            self.states[self.index] = deepcopy(layout)
        else:
            self.states.append(deepcopy(layout))
            if len(self.states) > 101:
                del self.states[0]
            self.index = len(self.states) - 1
        self.last_edit = (key, now) if key is not None else None

    def move(self, direction):
        target = self.index + direction
        self.last_edit = None
        if 0 <= target < len(self.states):
            self.index = target
            return deepcopy(self.states[target])


class _TextItem(QGraphicsTextItem):
    def __init__(self, name: str, style: dict, view):
        super().__init__()
        self.name = name
        self.style = style
        self.view = view
        self.setFlag(QGraphicsTextItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsTextItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QGraphicsTextItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.setZValue(2)
        self.document().setDocumentMargin(0)
        option = self.document().defaultTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.document().setDefaultTextOption(option)
        self.apply_config()

    def apply_config(self):
        style = self.style
        self.setFont(_text_font(style))
        populate_text(self.document(), self.toPlainText(), style)
        self.setTextWidth(float(style["width"]) * CANVAS_SIZE[0])
        self.setPos(float(style["x"]) * CANVAS_SIZE[0], float(style["y"]) * CANVAS_SIZE[1])
        self.setVisible(bool(self.toPlainText().strip()))
        self.update()

    def paint(self, painter, option, widget=None):
        _paint_text(painter, self.textWidth(), self.toPlainText(), self.style)
        if self.isSelected():
            painter.setPen(QPen(QColor("#84c7ff"), 0, Qt.DashLine))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(self.boundingRect())

    def set_overlay_text(self, value: str):
        populate_text(self.document(), value, self.style)
        self.setVisible(bool(value.strip()))
        self.update()

    def itemChange(self, change, value):
        if change == self.GraphicsItemChange.ItemPositionChange:
            return self.view.align_item(self, value)
        if change == self.GraphicsItemChange.ItemPositionHasChanged:
            self.style.update(x=self.x() / CANVAS_SIZE[0], y=self.y() / CANVAS_SIZE[1])
            self.view.editor._text_moved(self)
        return super().itemChange(change, value)


class _BackdropItem(QGraphicsRectItem):
    def __init__(self, view, changed):
        super().__init__()
        self.view = view
        self.changed = changed
        self.setFlag(QGraphicsRectItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsRectItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QGraphicsRectItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setZValue(0)

    def itemChange(self, change, value):
        if change == self.GraphicsItemChange.ItemPositionChange:
            return self.view.align_item(self, value)
        if (change == QGraphicsRectItem.GraphicsItemChange.ItemPositionHasChanged
                and self.changed):
            self.changed(self.pos())
        return super().itemChange(change, value)


class _OverlayItem(_BackdropItem):
    def __init__(self, view, layer, on_move):
        super().__init__(view, on_move)
        self.layer = layer
        self.art = _read_overlay(layer)
        self.setZValue(1)

    def apply_config(self):
        self.setRect(_layer_rect(self.layer))
        self.setPos(self.layer["x"] * CANVAS_SIZE[0], self.layer["y"] * CANVAS_SIZE[1])
        self.setVisible(bool(self.layer["visible"]))
        self.update()

    def paint(self, painter, option, widget=None):
        painter.save()
        painter.setOpacity(self.layer["opacity"])
        _paint_overlay(painter, self.rect(), self.art)
        painter.restore()
        if self.isSelected():
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#84c7ff"), 0, Qt.DashLine))
            painter.drawRect(self.rect())


class LoadingScreenEditor(QDialog):
    def __init__(self, image: Image.Image, layout: dict | None,
                 map_parameters: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Редактор экрана загрузки")
        self.resize(1150, 760)
        self.image = image.convert("RGB")
        self.config = normalized_layout(layout)
        self.config["map_parameters"] = dict(map_parameters)
        self._map_parameters = dict(map_parameters)
        self._updating = False
        self._formatting = False
        self._restoring = False
        self._color_name = "#ffd92f"
        self._extra_items = {}
        self._text_serial = 0

        root = QVBoxLayout(self)
        commands = QHBoxLayout()
        self.undo_button = QPushButton("Отменить")
        self.redo_button = QPushButton("Повторить")
        self.undo_button.clicked.connect(lambda: self._step_history(-1))
        self.redo_button.clicked.connect(lambda: self._step_history(1))
        commands.addWidget(self.undo_button)
        commands.addWidget(self.redo_button)
        commands.addStretch()
        shortcuts = QPushButton("Горячие клавиши · F1")
        shortcuts.clicked.connect(self._shortcut_help)
        commands.addWidget(shortcuts)
        root.addLayout(commands)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter, 1)
        canvas = QWidget()
        canvas_layout = QVBoxLayout(canvas)
        self.scene = QGraphicsScene(self)
        self.scene.setSceneRect(0, 0, *CANVAS_SIZE)
        self.view = _CanvasView(self.scene, self)
        self.view.setRenderHints(QPainter.RenderHint.Antialiasing |
                                 QPainter.RenderHint.SmoothPixmapTransform |
                                 QPainter.RenderHint.TextAntialiasing)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.view.setMaximumHeight(520)
        canvas_layout.addWidget(self.view, 1)
        preview_form = QFormLayout()
        self.preview_aspect = QComboBox()
        self.preview_aspect.addItems(PREVIEW_ASPECTS)
        self.preview_aspect.setCurrentText(self.config["preview_aspect"])
        self.preview_aspect.currentTextChanged.connect(self._preview_changed)
        preview_form.addRow("Пропорции экрана в игре", self.preview_aspect)
        self.simulate_aspect = QCheckBox("Имитировать пропорции экрана игры")
        self.simulate_aspect.setChecked(bool(self.config["simulate_aspect"]))
        self.simulate_aspect.toggled.connect(self._preview_changed)
        self.preview_aspect.setEnabled(self.simulate_aspect.isChecked())
        preview_form.addRow(self.simulate_aspect)
        self.snap_enabled = QCheckBox("Магнитное выравнивание")
        self.snap_enabled.setChecked(bool(self.config["magnetic"]))
        self.snap_enabled.setToolTip("Временно отключить привязку при перетаскивании можно клавишей Alt")
        self.snap_enabled.toggled.connect(self._preview_changed)
        preview_form.addRow(self.snap_enabled)
        canvas_layout.addLayout(preview_form)
        canvas_layout.addWidget(QLabel(
            "Щёлкните по надписи для её настройки; перетаскивайте для перемещения. "
            "Индикатор загрузки показан внизу."))
        splitter.addWidget(canvas)

        panel = QWidget()
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(4, 4, 4, 4)
        controls = self.controls = QTabWidget()
        panel_layout.addWidget(controls, 1)
        text_page = QWidget()
        text_column = QVBoxLayout(text_page)
        text_column.setContentsMargins(0, 0, 0, 0)
        text_column.setSpacing(0)
        form = QFormLayout()
        form.setContentsMargins(8, 8, 8, 8)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(6)
        form.setFormAlignment(Qt.AlignmentFlag.AlignTop)
        form.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        text_column.addLayout(form)
        text_column.addStretch(1)
        self.source = QComboBox()
        self.source.addItem("Из свойств карты", "map")
        self.source.addItem("Свой вариант текста", "custom")
        self.source.setCurrentIndex(max(0, self.source.findData(self.config.get("source"))))
        form.addRow("Источник текста:", self.source)
        self.block = QComboBox()
        self.block.addItem("Заголовок", "title")
        self.block.addItem("Подзаголовок", "subtitle")
        self.block.addItem("Описание", "description")
        form.addRow("Настраиваемый блок:", self.block)
        manage_text = QHBoxLayout()
        add_text = QPushButton("Добавить текст…")
        add_text.clicked.connect(self._insert_text)
        self.remove_text = QPushButton("Удалить блок")
        self.remove_text.clicked.connect(self._remove_text)
        manage_text.addWidget(add_text)
        manage_text.addWidget(self.remove_text)
        form.addRow(manage_text)
        format_bar = QHBoxLayout()
        self.format_buttons = {}
        for flag, label, tip in ((1, "Ж", "Жирный · Ctrl+B"), (2, "К", "Курсив · Ctrl+I"),
                                 (4, "Ч", "Подчёркнутый · Ctrl+U"), (8, "З", "Зачёркнутый · Ctrl+Shift+X")):
            button = QToolButton()
            button.setText(label)
            button.setToolTip(tip)
            button.setAccessibleName(tip)
            button.setFocusPolicy(Qt.NoFocus)
            button.setCheckable(True)
            sample = button.font()
            sample.setBold(flag == 1)
            sample.setItalic(flag == 2)
            sample.setUnderline(flag == 4)
            sample.setStrikeOut(flag == 8)
            button.setFont(sample)
            button.clicked.connect(lambda _checked=False, bit=flag: self._format_text(bit))
            format_bar.addWidget(button)
            self.format_buttons[flag] = button
        format_bar.addStretch()
        self.text_alignment = QComboBox()
        for label, value in (("Слева", "left"), ("По центру", "center"), ("Справа", "right")):
            self.text_alignment.addItem(label, value)
        self.text_alignment.currentIndexChanged.connect(self._alignment_changed)
        format_bar.addWidget(self.text_alignment)
        form.addRow(format_bar)
        self.text_edit = LoadingTextEdit()
        self.text_edit.setMaximumHeight(90)
        self.text_edit.textChanged.connect(self._rich_text_changed)
        self.text_edit.cursorPositionChanged.connect(self._update_format_buttons)
        self.text_edit.selectionChanged.connect(self._update_format_buttons)
        form.addRow("Содержимое:", self.text_edit)
        self.font = QComboBox()
        self.font.setEditable(True)
        self.font.addItems(QFontDatabase.families())
        form.addRow("Шрифт:", self.font)
        self.font_size = QSpinBox()
        self.font_size.setRange(8, 120)
        self.font_size.setSuffix(" px")
        form.addRow("Размер:", self.font_size)
        self.text_width = QDoubleSpinBox()
        self.text_width.setRange(1, CANVAS_SIZE[0])
        self.text_width.setDecimals(1)
        self.text_width.setSuffix(" px")
        form.addRow("Ширина блока:", self.text_width)
        self.text_position = {}
        for key, maximum in zip(("x", "y"), CANVAS_SIZE):
            spin = QDoubleSpinBox()
            spin.setRange(0, maximum)
            spin.setDecimals(1)
            spin.setKeyboardTracking(False)
            spin.setSuffix(" px")
            spin.valueChanged.connect(lambda value, axis=key, span=maximum:
                                      self._text_coordinate_changed(axis, value / span))
            self.text_position[key] = spin
            form.addRow(key.upper(), spin)
        self.color_button = QPushButton("Цвет текста…")
        form.addRow(self.color_button)
        self.effects = {}
        for name, label in (("outline", "Обводка"), ("shadow", "Смещение тени")):
            size = QDoubleSpinBox()
            size.setRange(0, 14)
            size.setDecimals(1)
            size.setSingleStep(.5)
            size.setSuffix(" px")
            size.valueChanged.connect(self._style_changed)
            color = QPushButton("Цвет обводки…" if name == "outline" else "Цвет тени…")
            color.clicked.connect(lambda _checked=False, key=name: self._choose_effect_color(key))
            form.addRow(label, size)
            form.addRow(color)
            self.effects[name] = size, color
        controls.addTab(text_page, "Текст")
        controls.setTabIcon(0, _icon("layout.svg"))

        effects_page = QWidget()
        effects_column = QVBoxLayout(effects_page)
        effects_column.setContentsMargins(0, 0, 0, 0)
        effects_column.setSpacing(0)
        effects_form = QFormLayout()
        effects_form.setContentsMargins(8, 8, 8, 8)
        effects_form.setHorizontalSpacing(10)
        effects_form.setVerticalSpacing(7)
        effects_form.setFormAlignment(Qt.AlignmentFlag.AlignTop)
        effects_form.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        effects_column.addLayout(effects_form)
        effects_column.addStretch(1)
        self.sharpness = QSpinBox()
        self.sharpness.setRange(0, 150)
        self.sharpness.setSuffix(" %")
        self.sharpness.setSpecialValueText("Исходный рендер")
        self.sharpness.setValue(self.config["text_sharpness"])
        self.sharpness.valueChanged.connect(self._sharpness_changed)
        effects_form.addRow("Резкость текста при экспорте", self.sharpness)
        compare_text = QPushButton("Сравнить до и после…")
        compare_text.clicked.connect(self._compare_text)
        effects_form.addRow(compare_text)
        backdrop = self.config["backdrop"]
        self.backdrop_enabled = QCheckBox("Вставить фон описания")
        self.backdrop_enabled.setChecked(bool(backdrop.get("enabled")))
        effects_form.addRow(self.backdrop_enabled)
        self.blur = QSpinBox()
        self.blur.setRange(0, 48)
        self.blur.setSuffix(" px")
        self.blur.setValue(int(backdrop.get("blur", 12)))
        effects_form.addRow("Размытие:", self.blur)
        self.darken = QSpinBox()
        self.darken.setRange(0, 95)
        self.darken.setSuffix(" %")
        self.darken.setValue(int(backdrop.get("darken", 55)))
        effects_form.addRow("Затемнение:", self.darken)
        for label, field in (("X:", "x"), ("Y:", "y"),
                             ("Ширина:", "width"), ("Высота:", "height")):
            span = CANVAS_SIZE[0 if field in ("x", "width") else 1]
            spin = QDoubleSpinBox()
            spin.setRange(0, span)
            spin.setDecimals(1)
            spin.setSuffix(" px")
            spin.setValue(float(backdrop.get(field, 0.0)) * span)
            effects_form.addRow(label, spin)
            setattr(self, f"backdrop_{field}", spin)

        effects_form.addRow(QLabel("Перемещайте рамку подложки прямо на изображении."))
        controls.addTab(effects_page, "Подложка")
        controls.setTabIcon(1, _icon("image.svg"))
        controls.addTab(self._overlays_tab(), "Изображения")
        help_label = QLabel("Текст встраивается при сборке. Щёлкните по надписи, чтобы выбрать её настройки. "
                            "F2/F3/F4 — блоки, "
                            "Alt+↑/↓ — размер, Ctrl+0 — вписать, Ctrl+S — применить.")
        help_label.setWordWrap(True)
        panel_layout.addWidget(help_label)
        panel_scroll = QScrollArea()
        panel_scroll.setWidgetResizable(True)
        panel_scroll.setWidget(panel)
        splitter.addWidget(panel_scroll)
        splitter.setStretchFactor(0, 7)
        splitter.setStretchFactor(1, 4)
        splitter.setSizes([720, 410])

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Применить")
        buttons.button(QDialogButtonBox.StandardButton.Ok).setIcon(_icon("apply.svg"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setIcon(_icon("cancel.svg"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self.background_item = QGraphicsPixmapItem()
        self.background_item.setZValue(-2)
        self.scene.addItem(self.background_item)
        self.backdrop_item = _BackdropItem(self.view, self._backdrop_moved)
        self.backdrop_item.setPen(QPen(QColor("#84c7ff"), 2, Qt.PenStyle.DashLine))
        self.backdrop_item.setBrush(Qt.NoBrush)
        self.scene.addItem(self.backdrop_item)
        self._backdrop_timer = QTimer(self)
        self._backdrop_timer.setInterval(25)
        self._backdrop_timer.setSingleShot(True)
        self._backdrop_timer.timeout.connect(self._refresh_scene)
        self.overlay_items = []
        self._sync_overlay_items()
        self.text_items = {}
        for name, style in self.config["styles"].items():
            self._make_text_item(name, style)
        for layer in self.config["text_layers"]:
            self._register_text(layer)
        self.scene.selectionChanged.connect(self._selection_changed)
        self._add_loading_bar_preview()

        self.source.currentIndexChanged.connect(self._source_changed)
        self.block.currentIndexChanged.connect(self._style_selection_changed)
        self.font.currentTextChanged.connect(self._style_changed)
        self.font_size.valueChanged.connect(self._style_changed)
        self.text_width.valueChanged.connect(self._style_changed)
        self.color_button.clicked.connect(self._choose_color)
        self.backdrop_enabled.toggled.connect(self._backdrop_changed)
        self.blur.valueChanged.connect(self._backdrop_changed)
        self.darken.valueChanged.connect(self._backdrop_changed)
        for field in ("x", "y", "width", "height"):
            getattr(self, f"backdrop_{field}").valueChanged.connect(self._backdrop_changed)
        self._source_changed()
        self._style_selection_changed()
        self._refresh_scene()
        self._fit_canvas()
        self.history = _LayoutHistory(self.config)
        self._update_history_buttons()
        QApplication.instance().installEventFilter(self)
        for sequence, callback in (
                ("Ctrl+Return", self.accept), ("Ctrl+Enter", self.accept),
                ("Ctrl+S", self.accept),
                ("F2", self._rename_or_title),
                ("F3", lambda: self.block.setCurrentIndex(1)),
                ("F4", lambda: self.block.setCurrentIndex(2)),
                ("F1", self._shortcut_help),
                ("Ctrl+Shift+T", self._insert_text),
                ("Ctrl+Shift+I", self._add_overlay),
                ("Alt+Up", lambda: self.font_size.setValue(min(120, self.font_size.value() + 2))),
                ("Alt+Down", lambda: self.font_size.setValue(max(8, self.font_size.value() - 2))),
                ("Ctrl+=", lambda: self.view.zoom(1.2)),
                ("Ctrl+-", lambda: self.view.zoom(1 / 1.2)),
                ("Ctrl+0", self._fit_canvas)):
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(callback)

        self._clipboard_layer = None
        for view in (self.view, self.layers):
            for sequence, callback in (
                    ("Ctrl+C", lambda: self._copy_layer()),
                    ("Ctrl+X", lambda: self._copy_layer(cut=True)),
                    ("Ctrl+V", self._paste_layer),
                    ("Ctrl+D", self._duplicate_layer),
                    ("Delete", self._delete_layer)):
                shortcut = QShortcut(QKeySequence(sequence), view)
                shortcut.setContext(Qt.WidgetShortcut if view is self.layers else Qt.WidgetWithChildrenShortcut)
                shortcut.activated.connect(callback)
        for key, step in (("Ctrl+Up", 1), ("Ctrl+Down", -1)):
            shortcut = QShortcut(QKeySequence(key), self.layers)
            shortcut.activated.connect(lambda direction=step: self._reorder_overlay(direction))

    def _rename_or_title(self):
        if self.layers.hasFocus() and self.layers.currentItem() is not None:
            self.layers.editItem(self.layers.currentItem())
        else:
            self.controls.setCurrentIndex(0)
            self.block.setCurrentIndex(0)

    def _overlays_tab(self):
        page = QWidget()
        body = QVBoxLayout(page)
        self.layers = QListWidget()
        self.layers.setMinimumHeight(90)
        self.layers.setMaximumHeight(175)
        self.layers.currentRowChanged.connect(self._select_overlay)
        self.layers.itemChanged.connect(self._layer_item_changed)
        body.addWidget(self.layers)
        actions = QHBoxLayout()
        for label, callback in (("Добавить…", self._add_overlay), ("↑", lambda: self._reorder_overlay(1)),
                                ("↓", lambda: self._reorder_overlay(-1)), ("Копия", self._duplicate_layer),
                                ("Удалить", self._remove_overlay)):
            button = QPushButton(label)
            button.clicked.connect(callback)
            actions.addWidget(button)
        actions.itemAt(1).widget().setToolTip("Поднять слой")
        actions.itemAt(2).widget().setToolTip("Опустить слой")
        body.addLayout(actions)
        form = QFormLayout()
        self.layer_controls = {}
        for name, label in (("x", "X"), ("y", "Y"), ("width", "Ширина"), ("height", "Высота")):
            spin = QDoubleSpinBox()
            span = CANVAS_SIZE[0 if name in ("x", "width") else 1]
            spin.setDecimals(1)
            spin.setRange(0 if name in ("x", "y") else 1, span)
            spin.setKeyboardTracking(False)
            spin.setSuffix(" px")
            spin.valueChanged.connect(lambda value, key=name, maximum=span: self._overlay_changed(key, value / maximum))
            self.layer_controls[name] = (spin, span)
            form.addRow(label, spin)
        self.lock_aspect = QCheckBox("Сохранять пропорции слоя")
        self.lock_aspect.toggled.connect(lambda checked: self._overlay_changed("lock_aspect", checked))
        form.addRow(self.lock_aspect)
        self.layer_opacity = QSpinBox()
        self.layer_opacity.setRange(0, 100)
        self.layer_opacity.setSuffix(" %")
        self.layer_opacity.valueChanged.connect(lambda value: self._overlay_changed("opacity", value / 100))
        form.addRow("Непрозрачность", self.layer_opacity)
        body.addLayout(form)
        body.addStretch(1)
        self._update_overlay_list()
        return page

    def _update_overlay_list(self, index=0):
        with QSignalBlocker(self.layers):
            self.layers.clear()
            for layer in reversed(self.config["overlays"]):
                row = QListWidgetItem(layer.get("name", "Изображение"))
                row.setFlags(row.flags() | Qt.ItemIsEditable | Qt.ItemIsUserCheckable)
                row.setCheckState(Qt.Checked if layer["visible"] else Qt.Unchecked)
                self.layers.addItem(row)
            if self.layers.count():
                self.layers.setCurrentRow(self.layers.count() - 1 - max(0, min(index, self.layers.count() - 1)))
        self._select_overlay()

    def _layer_index(self):
        row = self.layers.currentRow()
        return self.layers.count() - 1 - row if row >= 0 else -1

    def _select_overlay(self, *_):
        index = self._layer_index()
        layer = self.config["overlays"][index] if index >= 0 else None
        for key, (spin, span) in self.layer_controls.items():
            with QSignalBlocker(spin):
                spin.setEnabled(layer is not None)
                if layer is not None:
                    spin.setValue(float(layer[key]) * span)
        for control, value in ((self.lock_aspect, bool(layer and layer["lock_aspect"])),
                               (self.layer_opacity, round(layer["opacity"] * 100) if layer else 100)):
            with QSignalBlocker(control):
                control.setEnabled(layer is not None)
                if control == self.lock_aspect:
                    control.setChecked(value)
                else:
                    control.setValue(value)

    def _layer_item_changed(self, item):
        index = self.layers.count() - 1 - self.layers.row(item)
        self.config["overlays"][index].update(
            name=item.text().strip() or "Изображение", visible=item.checkState() == Qt.Checked)
        self.overlay_items[index].apply_config()
        self._remember()

    def _reorder_overlay(self, step):
        index = self._layer_index()
        layers = self.config["overlays"]
        target = index + step
        if index >= 0 and 0 <= target < len(layers):
            layers[index], layers[target] = layers[target], layers[index]
            self._update_overlay_list(target)
            self._sync_overlay_items()
            self._remember()

    def _sync_overlay_items(self):
        for item in self.overlay_items:
            self.scene.removeItem(item)
        self.overlay_items.clear()
        for index, layer in enumerate(self.config["overlays"]):
            item = _OverlayItem(self.view, layer, lambda position, i=index: self._overlay_moved(i, position))
            self.overlay_items.append(item)
            self.scene.addItem(item)
            item.apply_config()

    def _overlay_moved(self, index, position):
        layer = self.config["overlays"][index]
        layer.update(x=position.x() / CANVAS_SIZE[0], y=position.y() / CANVAS_SIZE[1])
        if index == self._layer_index():
            self._select_overlay()

    def _add_overlay(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Слой экрана загрузки", "", "Изображения (*.svg *.png *.jpg *.jpeg *.webp *.tga *.bmp)")
        if not path:
            return
        file = Path(path)
        kind = "svg" if file.suffix.lower() == ".svg" else "png"
        try:
            if kind == "svg":
                data = file.read_bytes()
                svg = QSvgRenderer(QByteArray(data))
                if not svg.isValid():
                    raise ValueError("Не удалось прочитать SVG.")
                size = svg.defaultSize()
                width, height = size.width(), size.height()
            else:
                with Image.open(file) as source:
                    raster = source.convert("RGBA")
                    raster.thumbnail((1920, 1080), Image.Resampling.LANCZOS)
                    width, height = raster.size
                    stream = BytesIO()
                    raster.save(stream, "PNG")
                    data = stream.getvalue()
            if len(data) > 5 * 1024 ** 2 or min(width, height) <= 0:
                raise ValueError("Размер слоя должен быть не больше 5 МиБ.")
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Слой экрана загрузки", str(error))
            return
        zoom = min(320 / width, 210 / height)
        self.config["overlays"].append({
            "name": file.name, "format": kind, "data": base64.b64encode(data).decode("ascii"),
            "x": .1, "y": .1, "width": width * zoom / CANVAS_SIZE[0], "height": height * zoom / CANVAS_SIZE[1],
            "visible": True, "lock_aspect": True, "opacity": 1.0,
        })
        self._update_overlay_list(len(self.config["overlays"]) - 1)
        self._sync_overlay_items()
        self.controls.setCurrentIndex(2)
        self.overlay_items[-1].setSelected(True)
        self._remember()

    def _remove_overlay(self):
        index = self._layer_index()
        if index >= 0:
            del self.config["overlays"][index]
            self._update_overlay_list(index)
            self._sync_overlay_items()
            self._remember()

    @staticmethod
    def _resize_image_layer(layer, width, height, preserve_ratio, axis, ratio=None):
        if preserve_ratio and layer["width"] and layer["height"]:
            ratio = ratio or layer["width"] / layer["height"]
            if axis == "height":
                height = min(height, 1 / ratio)
                width = height * ratio
            else:
                width = min(width, ratio)
                height = width / ratio
        layer.update(width=min(1.0, width), height=min(1.0, height))

    def _overlay_changed(self, key, value):
        index = self._layer_index()
        if index < 0:
            return
        layer = self.config["overlays"][index]
        if key in ("width", "height"):
            width = value if key == "width" else layer["width"]
            height = value if key == "height" else layer["height"]
            self._resize_image_layer(layer, width, height, layer["lock_aspect"], key)
        else:
            layer[key] = value
        self.overlay_items[index].apply_config()
        self._select_overlay()
        self._remember(("image", index, key))

    def _selected_layer(self):
        if self.controls.currentIndex() == 2 and (index := self._layer_index()) >= 0:
            return "image", self.config["overlays"][index]
        if self.controls.currentIndex() == 0 and (name := self.block.currentData()) in self._extra_items:
            return "text", self._extra_items[name]
        return None

    def _delete_layer(self):
        picked = self._selected_layer()
        if picked:
            (self._remove_overlay if picked[0] == "image" else self._remove_text)()

    def _copy_layer(self, cut=False):
        picked = self._selected_layer()
        if picked:
            self._clipboard_layer = deepcopy(picked)
            if cut:
                self._delete_layer()

    def _paste_layer(self):
        if self._clipboard_layer:
            self._insert_layer_copy(*self._clipboard_layer)

    def _duplicate_layer(self):
        picked = self._selected_layer()
        if picked:
            self._insert_layer_copy(*picked)

    def _insert_layer_copy(self, kind, original):
        layer = deepcopy(original)
        position = layer if kind == "image" else layer["style"]
        position["x"] = min(.98, position["x"] + 16 / CANVAS_SIZE[0])
        position["y"] = min(.98, position["y"] + 16 / CANVAS_SIZE[1])
        if kind == "text":
            self._add_text(layer)
            return
        layer["name"] += " (копия)"
        self.config["overlays"].append(layer)
        self._update_overlay_list(len(self.config["overlays"]) - 1)
        self._sync_overlay_items()
        self.controls.setCurrentIndex(2)
        self.overlay_items[-1].setSelected(True)
        self._remember()

    def _make_text_item(self, name, style):
        item = _TextItem(name, style, self.view)
        self.scene.addItem(item)
        self.text_items[name] = item
        return item

    def _register_text(self, layer):
        self._text_serial += 1
        name = f"extra-{self._text_serial}"
        self._extra_items[name] = layer
        item = self._make_text_item(name, layer["style"])
        item.set_overlay_text(layer["text"])
        self.block.addItem(f"Текст {self._text_serial}", name)
        return name

    def _insert_text(self):
        self._add_text({"text": "Новый текст", "style": dict(EXTRA_TEXT_STYLE)})

    def _add_text(self, layer):
        self.controls.setCurrentIndex(0)
        self.config["text_layers"].append(layer)
        name = self._register_text(layer)
        self.scene.clearSelection()
        self.text_items[name].setSelected(True)
        self.block.setCurrentIndex(self.block.findData(name))
        self.text_edit.selectAll()
        self.text_edit.setFocus()
        self._remember()

    def _remove_text(self):
        name = self.block.currentData()
        layer = self._extra_items.get(name)
        if layer is None:
            return
        self.scene.removeItem(self.text_items[name])
        index = self.block.currentIndex()
        self.block.removeItem(index)
        self.config["text_layers"] = [entry for entry in self.config["text_layers"] if entry is not layer]
        del self._extra_items[name]
        del self.text_items[name]
        self._remember()

    def _text_value(self, name):
        if name in self._extra_items:
            return self._extra_items[name]["text"]
        return self._current_texts().get(name, "")

    def _current_texts(self):
        return self._map_parameters if self.config["source"] == "map" else self.config["custom_text"]

    def _source_changed(self, *_):
        source = self.source.currentData()
        if source != self.config["source"] and source == "custom" and not any(self.config["custom_text"].values()):
            self.config["custom_text"].update(self._map_parameters)
        self.config["source"] = source
        for name in self.config["styles"]:
            self.text_items[name].set_overlay_text(self._text_value(name))
        self._style_selection_changed()
        self._remember()

    def _rich_text_changed(self):
        if self._updating:
            return
        name = self.block.currentData()
        value = self.text_edit.toPlainText()
        style = self.text_items[name].style
        ranges = text_ranges(self.text_edit.document())
        style["ranges"] = ranges
        style["range_text"] = value if ranges else ""
        if name in self._extra_items:
            self._extra_items[name]["text"] = value
        elif self.config["source"] == "custom":
            self.config["custom_text"][name] = value
        self.text_items[name].set_overlay_text(value)
        self._update_format_buttons()
        self._remember(("text", name) if not self._formatting else None)

    def _format_text(self, flag):
        self._formatting = True
        try:
            self.text_edit.toggle_style(flag)
        finally:
            self._formatting = False
        self._update_format_buttons()

    def _update_format_buttons(self):
        flags = self.text_edit.style_flags()
        for flag, button in self.format_buttons.items():
            button.setChecked(bool(flags & flag))
            button.setEnabled(not self.text_edit.isReadOnly() or self.text_edit.textCursor().hasSelection())

    def _alignment_changed(self, *_):
        if self._updating:
            return
        name = self.block.currentData()
        self.text_items[name].style["align"] = self.text_alignment.currentData()
        self.text_items[name].apply_config()
        self._style_selection_changed()
        self._remember()

    def _text_coordinate_changed(self, axis, value):
        if self._updating:
            return
        name = self.block.currentData()
        item = self.text_items[name]
        item.style[axis] = value
        item.apply_config()
        self._remember(("text-position", name, axis))

    def _text_moved(self, item):
        if hasattr(self, "text_position") and not self._updating and item.name == self.block.currentData():
            for key, span in zip(("x", "y"), CANVAS_SIZE):
                spin = self.text_position[key]
                with QSignalBlocker(spin):
                    spin.setValue(item.style[key] * span)

    def _style_selection_changed(self, *_):
        name = self.block.currentData()
        style = self.text_items[name].style
        self._updating = True
        extra = self._extra_items.get(name)
        self.remove_text.setEnabled(extra is not None)
        self.text_edit.setReadOnly(extra is None and self.config["source"] == "map")
        populate_text(self.text_edit.document(), self._text_value(name), style)
        self.text_alignment.setCurrentIndex(max(0, self.text_alignment.findData(style.get("align"))))
        for key, span in zip(("x", "y"), CANVAS_SIZE):
            self.text_position[key].setValue(float(style[key]) * span)
        self.font.setCurrentText(str(style.get("font") or "Serif"))
        self.font_size.setValue(int(style.get("size", 24)))
        self.text_width.setValue(float(style["width"]) * CANVAS_SIZE[0])
        self._color_name = str(style.get("color") or "#ffffff")
        self.color_button.setStyleSheet(f"background:{self._color_name};")
        for effect, (spin, button) in self.effects.items():
            spin.setValue(float(style.get(effect, 0)))
            self._show_effect_color(button, self._effect_color(style, effect))
        self._updating = False
        self._update_format_buttons()

    def _selection_changed(self):
        """Select the corresponding style controls when a canvas label is clicked."""
        for item in self.scene.selectedItems():
            if isinstance(item, _TextItem):
                index = self.block.findData(item.name)
                if index >= 0 and index != self.block.currentIndex():
                    self.block.setCurrentIndex(index)
                self.controls.setCurrentIndex(0)
                break
            if isinstance(item, _OverlayItem):
                index = self.overlay_items.index(item)
                self.layers.setCurrentRow(self.layers.count() - 1 - index)
                self.controls.setCurrentIndex(2)
                break
            if item is self.backdrop_item:
                self.controls.setCurrentIndex(1)

    def _add_loading_bar_preview(self):
        loading_bar = _LoadingBarItem(self.scene.sceneRect())
        loading_bar.setZValue(4)
        loading_bar.setAcceptedMouseButtons(Qt.NoButton)
        self.scene.addItem(loading_bar)

    def _style_changed(self, *_):
        if self._updating:
            return
        name = self.block.currentData()
        style = self.text_items[name].style
        style["font"] = self.font.currentText() or "Serif"
        style["size"] = self.font_size.value()
        style["width"] = self.text_width.value() / CANVAS_SIZE[0]
        style["color"] = self._color_name
        for effect, (spin, _button) in self.effects.items():
            style[effect] = spin.value()
        self.text_items[name].apply_config()
        self._remember(("text-style", name, id(self.sender())))

    def _resize_item(self, item, width, height, initial, invert_aspect=False):
        width, height = max(1, width), max(1, height)
        if isinstance(item, _TextItem):
            item.style["width"] = min(1, width / CANVAS_SIZE[0])
            item.apply_config()
            if item.name == self.block.currentData():
                with QSignalBlocker(self.text_width):
                    self.text_width.setValue(item.textWidth())
        elif isinstance(item, _OverlayItem):
            axis = "width" if abs(width - initial.width()) >= abs(height - initial.height()) else "height"
            keep = bool(item.layer["lock_aspect"]) != invert_aspect
            ratio = initial.width() * CANVAS_SIZE[1] / (initial.height() * CANVAS_SIZE[0]) if initial.height() else None
            self._resize_image_layer(item.layer, width / CANVAS_SIZE[0], height / CANVAS_SIZE[1], keep, axis, ratio)
            item.apply_config()
            self._select_overlay()
        else:
            backdrop = self.config["backdrop"]
            backdrop.update(width=min(1, width / CANVAS_SIZE[0]), height=min(1, height / CANVAS_SIZE[1]))
            with QSignalBlocker(self.backdrop_width), QSignalBlocker(self.backdrop_height):
                self.backdrop_width.setValue(backdrop["width"] * CANVAS_SIZE[0])
                self.backdrop_height.setValue(backdrop["height"] * CANVAS_SIZE[1])
            item.setRect(_layer_rect(backdrop))
            if not self._backdrop_timer.isActive():
                self._backdrop_timer.start()

    def _sharpness_changed(self, value):
        self.config["text_sharpness"] = value
        self._remember("text_sharpness")

    def _compare_text(self):
        from core.loading_screen import PRESET_OUTPUT_SIZE
        dialog = QDialog(self)
        dialog.setWindowTitle("Текст · слева исходный, справа с обработкой · масштаб 100 %")
        layout = QVBoxLayout(dialog)
        resolution = QComboBox()
        for size in PRESET_OUTPUT_SIZE.values():
            resolution.addItem(f"{size[0]} × {size[1]}", size)
        resolution.setCurrentIndex(2)
        layout.addWidget(resolution)
        row = QHBoxLayout()
        layout.addLayout(row)
        views = [QScrollArea(), QScrollArea()]
        for view in views:
            view.setWidget(QLabel())
            row.addWidget(view)
        for a, b in (views, views[::-1]):
            a.horizontalScrollBar().valueChanged.connect(b.horizontalScrollBar().setValue)
            a.verticalScrollBar().valueChanged.connect(b.verticalScrollBar().setValue)

        def refresh():
            for view, strength in zip(views, (0, self.sharpness.value())):
                frame = render_loading_artwork(self.image, dict(self.result_config(), text_sharpness=strength),
                                               self._map_parameters, size=resolution.currentData())
                view.widget().setPixmap(_pil_to_pixmap(frame))
                view.widget().resize(*frame.size)
        resolution.currentIndexChanged.connect(refresh)
        refresh()
        dialog.resize(1050, 640)
        dialog.exec()

    def _preview_changed(self, *_):
        self.config["simulate_aspect"] = self.simulate_aspect.isChecked()
        self.config["magnetic"] = self.snap_enabled.isChecked()
        self.preview_aspect.setEnabled(self.config["simulate_aspect"])
        self._fit_canvas()
        self._remember()

    def _remember(self, key=None):
        if hasattr(self, "history") and not self._restoring:
            self.history.record(self.config, key)
            self._update_history_buttons()

    def _update_history_buttons(self):
        self.undo_button.setEnabled(self.history.index > 0)
        self.redo_button.setEnabled(self.history.index + 1 < len(self.history.states))

    def _step_history(self, direction):
        layout = self.history.move(direction)
        if layout is None:
            return
        block_index = self.block.currentIndex()
        overlay_index = self._layer_index()
        cursor = self.text_edit.textCursor()
        position, anchor = cursor.position(), cursor.anchor()
        selected = self.scene.selectedItems()
        selected_item = selected[0] if len(selected) == 1 else None
        self._restoring = True
        try:
            with ExitStack() as blockers:
                for widget in (self.scene, self.block, self.source, self.preview_aspect, self.simulate_aspect,
                               self.snap_enabled, self.sharpness, self.backdrop_enabled, self.blur, self.darken,
                               self.backdrop_x, self.backdrop_y, self.backdrop_width, self.backdrop_height):
                    blockers.enter_context(QSignalBlocker(widget))
                self.config = layout
                self.source.setCurrentIndex(self.source.findData(layout["source"]))
                self.preview_aspect.setCurrentText(layout["preview_aspect"])
                self.simulate_aspect.setChecked(layout["simulate_aspect"])
                self.snap_enabled.setChecked(layout["magnetic"])
                self.sharpness.setValue(layout["text_sharpness"])
                backdrop = layout["backdrop"]
                self.backdrop_enabled.setChecked(backdrop["enabled"])
                self.blur.setValue(backdrop["blur"])
                self.darken.setValue(backdrop["darken"])
                for key, span in zip(("x", "y", "width", "height"), CANVAS_SIZE * 2):
                    getattr(self, "backdrop_" + key).setValue(backdrop[key] * span)
                for item in self.text_items.values():
                    self.scene.removeItem(item)
                self.text_items.clear()
                self._extra_items.clear()
                self._text_serial = 0
                while self.block.count() > 3:
                    self.block.removeItem(self.block.count() - 1)
                for name, style in layout["styles"].items():
                    self._make_text_item(name, style)
                for layer in layout["text_layers"]:
                    self._register_text(layer)
                self.block.setCurrentIndex(max(0, min(block_index, self.block.count() - 1)))
                self._update_overlay_list(overlay_index)
                self._sync_overlay_items()
                self._source_changed()
                cursor = self.text_edit.textCursor()
                maximum = self.text_edit.document().characterCount() - 1
                cursor.setPosition(min(anchor, maximum))
                cursor.setPosition(min(position, maximum), QTextCursor.KeepAnchor)
                self.text_edit.setTextCursor(cursor)
                if isinstance(selected_item, _TextItem):
                    self.text_items[self.block.currentData()].setSelected(True)
                elif isinstance(selected_item, _OverlayItem) and self._layer_index() >= 0:
                    self.overlay_items[self._layer_index()].setSelected(True)
            self._preview_changed()
            self._refresh_scene()
        finally:
            self._restoring = False
        self._update_history_buttons()

    def eventFilter(self, watched, event):
        if (event.type() in (QEvent.ShortcutOverride, QEvent.KeyPress) and isinstance(watched, QWidget)
                and watched.window() is self):
            modifiers = event.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier | Qt.AltModifier | Qt.MetaModifier)
            key = event.key()
            action = None
            if modifiers == Qt.ControlModifier and key in (Qt.Key_Z, Qt.Key_Y):
                action = lambda: self._step_history(-1 if key == Qt.Key_Z else 1)
            elif modifiers == (Qt.ControlModifier | Qt.ShiftModifier) and key == Qt.Key_Z:
                action = lambda: self._step_history(1)
            elif watched is self.text_edit or self.text_edit.isAncestorOf(watched):
                if modifiers == Qt.ControlModifier:
                    group = {Qt.Key_B: 1, Qt.Key_I: 2, Qt.Key_U: 4}
                    if key in group:
                        action = lambda: self._format_text(group[key])
                elif modifiers == (Qt.ControlModifier | Qt.ShiftModifier) and key == Qt.Key_X:
                    action = lambda: self._format_text(8)
            if action is not None:
                if event.type() == QEvent.KeyPress:
                    action()
                event.accept()
                return True
        return super().eventFilter(watched, event)

    def _shortcut_help(self):
        QMessageBox.information(
            self, "Горячие клавиши",
            "Ctrl+Z / Ctrl+Y или Ctrl+Shift+Z — отменить / повторить\n"
            "Ctrl+B / Ctrl+I / Ctrl+U / Ctrl+Shift+X — жирный / курсив / подчёркивание / зачёркивание\n"
            "Ctrl+Shift+T / Ctrl+Shift+I — добавить текст / изображение\n"
            "Ctrl+C / X / V, Ctrl+D, Delete — копировать, вырезать, вставить, дублировать, удалить слой\n"
            "Стрелки / Shift+стрелки — сдвиг на 1 / 10 пикселей на холсте\n"
            "Ctrl+↑/↓ в списке — поднять / опустить слой, F2 — имя слоя\n"
            "Alt при перетаскивании — отключить привязку, Shift при изменении размера — переключить пропорции\n"
            "F2/F3/F4 — стандартные поля текста, Alt+↑/↓ — размер шрифта\n"
            "Ctrl+колесо или Ctrl+=/− — масштаб, средняя кнопка — панорама\n"
            "Ctrl+0 — вписать в окно, Ctrl+S — применить",
        )

    @staticmethod
    def _effect_color(style, effect):
        return QColor(style.get(effect + "_color", "#b0000000" if effect == "shadow" else "#18120c"))

    @staticmethod
    def _show_effect_color(button, color):
        foreground = "#15191d" if color.lightnessF() >= .55 else "#ffffff"
        button.setStyleSheet(f"background:{color.name()}; color:{foreground};")

    def _choose_effect_color(self, effect):
        style = self.text_items[self.block.currentData()].style
        color = QColorDialog.getColor(self._effect_color(style, effect), self,
                                      "Цвет эффекта", QColorDialog.ShowAlphaChannel)
        if color.isValid():
            style[effect + "_color"] = color.name(QColor.HexArgb)
            self._show_effect_color(self.effects[effect][1], color)
            self._style_changed()

    def _choose_color(self):
        selected = QColorDialog.getColor(QColor(self._color_name), self,
                                         "Цвет текста")
        if selected.isValid():
            self._color_name = selected.name()
            self.color_button.setStyleSheet(f"background:{self._color_name};")
            self._style_changed()

    def _backdrop_changed(self, *_):
        backdrop = self.config["backdrop"]
        backdrop.update({
            "enabled": self.backdrop_enabled.isChecked(),
            "blur": self.blur.value(), "darken": self.darken.value(),
            "x": self.backdrop_x.value() / CANVAS_SIZE[0],
            "y": self.backdrop_y.value() / CANVAS_SIZE[1],
            "width": self.backdrop_width.value() / CANVAS_SIZE[0],
            "height": self.backdrop_height.value() / CANVAS_SIZE[1],
        })
        if not self._backdrop_timer.isActive():
            self._backdrop_timer.start()
        self._remember("backdrop")

    def _backdrop_moved(self, position):
        if self._updating:
            return
        backdrop = self.config["backdrop"]
        max_x = max(0.0, 1.0 - float(backdrop["width"]))
        max_y = max(0.0, 1.0 - float(backdrop["height"]))
        x = min(max_x, max(0.0, position.x() / CANVAS_SIZE[0]))
        y = min(max_y, max(0.0, position.y() / CANVAS_SIZE[1]))
        self._updating = True
        self.config["backdrop"].update({"x": x, "y": y})
        self.backdrop_x.setValue(x * CANVAS_SIZE[0])
        self.backdrop_y.setValue(y * CANVAS_SIZE[1])
        self._updating = False
        if not self._backdrop_timer.isActive():
            self._backdrop_timer.start()

    def _refresh_scene(self):
        cfg = normalized_layout(self.config)
        # The editor's backdrop is drawn on the preview even when the text
        # rasterization option is off, so the effect can be tuned independently.
        cfg["enabled"] = True
        background = render_loading_artwork(self.image, cfg, include_text=False, include_overlays=False)
        self.background_item.setPixmap(_pil_to_pixmap(background).scaled(
            *CANVAS_SIZE, Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation))
        b = cfg["backdrop"]
        self._updating = True
        self.backdrop_item.setRect(QRectF(0, 0,
                                          b["width"] * CANVAS_SIZE[0],
                                          b["height"] * CANVAS_SIZE[1]))
        self.backdrop_item.setPos(b["x"] * CANVAS_SIZE[0],
                                  b["y"] * CANVAS_SIZE[1])
        self.backdrop_item.setVisible(bool(b.get("enabled")))
        self._updating = False

    def result_config(self) -> dict:
        self.config["enabled"] = True
        self.config["magnetic"] = self.snap_enabled.isChecked()
        self.config["source"] = self.source.currentData()
        self.config["map_parameters"] = dict(self._map_parameters)
        return normalized_layout(self.config)

    def _fit_canvas(self):
        aspect = self.preview_aspect.currentText()
        self.config["preview_aspect"] = aspect
        width, height = CANVAS_SIZE
        displayed_width, _ = loading_preview_size(self.config, height)
        viewport = self.view.viewport()
        scale = min(max(1, viewport.width() - 8) / displayed_width,
                    max(1, viewport.height() - 8) / height)
        self.view.resetTransform()
        self.view.is_zoomed = False
        self.view.scale(scale * displayed_width / width, scale)
        self.view.centerOn(self.scene.sceneRect().center())

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self._fit_canvas)


class _CanvasView(QGraphicsView):
    def __init__(self, scene, editor):
        super().__init__(scene)
        self.editor = editor
        self._drag_item = None
        self._guides = (None, None)
        self._resizing = None
        self._pan_point = None
        self.is_zoomed = False
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)

    def _resize_handle(self):
        selected = self.scene().selectedItems()
        if len(selected) == 1 and isinstance(selected[0], (_TextItem, _BackdropItem)):
            item = selected[0]
            return item, self._alignment_rect(item).translated(item.pos()).bottomRight()
        return None

    def mousePressEvent(self, event):
        point = event.position().toPoint()
        if event.button() == Qt.MiddleButton:
            self._pan_point = point
            self.viewport().setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        if event.button() == Qt.LeftButton:
            handle = self._resize_handle()
            if handle and (self.mapFromScene(handle[1]) - point).manhattanLength() <= 12:
                self._resizing = (handle[0], self._alignment_rect(handle[0]))
                event.accept()
                return
            self._drag_item = next(
                (item for item in self.items(point)
                 if isinstance(item, (_TextItem, _BackdropItem))), None)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._pan_point is not None:
            point = event.position().toPoint()
            delta = self._pan_point - point
            self._pan_point = point
            for scrollbar, distance in ((self.horizontalScrollBar(), delta.x()), (self.verticalScrollBar(), delta.y())):
                scrollbar.setValue(scrollbar.value() + distance)
            return
        if self._resizing is not None:
            item, initial = self._resizing
            dimensions = self.mapToScene(event.position().toPoint()) - item.pos()
            self.editor._resize_item(item, dimensions.x(), dimensions.y(), initial,
                                     bool(event.modifiers() & Qt.ShiftModifier))
            self.viewport().update()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MiddleButton and self._pan_point is not None:
            self._pan_point = None
            self.viewport().unsetCursor()
            event.accept()
            return
        if event.button() == Qt.LeftButton and self._resizing is not None:
            self._resizing = None
            self.editor._remember()
            event.accept()
            return
        super().mouseReleaseEvent(event)
        if event.button() == Qt.LeftButton:
            if self._drag_item is not None:
                self.editor._remember()
            self._drag_item = None
            self._set_guides(None, None)

    def keyPressEvent(self, event):
        steps = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}
        if event.key() in steps and event.modifiers() in (Qt.NoModifier, Qt.ShiftModifier):
            items = self.scene().selectedItems()
            if items:
                dx, dy = steps[event.key()]
                amount = 10 if event.modifiers() & Qt.ShiftModifier else 1
                canvas = self.sceneRect()
                for item in items:
                    rect = self._alignment_rect(item)
                    x = min(max(0, canvas.width() - rect.width()), max(0, item.x() + dx * amount))
                    y = min(max(0, canvas.height() - rect.height()), max(0, item.y() + dy * amount))
                    item.setPos(x, y)
                self.editor._remember(("nudge", tuple(id(item) for item in items)))
                event.accept()
                return
        super().keyPressEvent(event)

    def zoom(self, factor):
        if .08 <= self.transform().m11() * factor <= 6:
            self.scale(factor, factor)
            self.is_zoomed = True

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            self.zoom(1.2 ** (event.angleDelta().y() / 120))
            event.accept()
        else:
            super().wheelEvent(event)

    @staticmethod
    def _alignment_rect(item):
        return item.rect() if isinstance(item, _BackdropItem) else item.boundingRect()

    @staticmethod
    def _anchors(rect):
        return ((rect.left(), rect.center().x(), rect.right()),
                (rect.top(), rect.center().y(), rect.bottom()))

    def _set_guides(self, x, y):
        if self._guides != (x, y):
            self._guides = (x, y)
            self.viewport().update()

    def align_item(self, item, position):
        if self._drag_item is None or (item is not self._drag_item and not item.isSelected()):
            return position
        canvas = self.sceneRect()
        rect = self._alignment_rect(item)
        left, top = canvas.left() - rect.left(), canvas.top() - rect.top()
        right = max(left, canvas.right() - rect.right())
        bottom = max(top, canvas.bottom() - rect.bottom())
        x = min(right, max(left, position.x()))
        y = min(bottom, max(top, position.y()))
        if (not self.editor.snap_enabled.isChecked() or len(self.scene().selectedItems()) > 1
                or QApplication.keyboardModifiers() & Qt.AltModifier):
            self._set_guides(None, None)
            return QPointF(x, y)

        x_targets, y_targets = map(list, self._anchors(canvas))
        for other in self.scene().items():
            if other is item or not other.isVisible() or not isinstance(other, (_TextItem, _BackdropItem)):
                continue
            x_anchors, y_anchors = self._anchors(self._alignment_rect(other).translated(other.pos()))
            x_targets.extend(x_anchors)
            y_targets.extend(y_anchors)
        x_anchors, y_anchors = self._anchors(rect.translated(x, y))
        transform = self.transform()
        dx, guide_x = _snap_axis(x_anchors, x_targets, 7 / transform.m11(), (left - x, right - x))
        dy, guide_y = _snap_axis(y_anchors, y_targets, 7 / transform.m22(), (top - y, bottom - y))
        self._set_guides(guide_x, guide_y)
        return QPointF(x + dx, y + dy)

    def drawForeground(self, painter, rect):
        x, y = self._guides
        bounds = self.sceneRect()
        painter.setPen(QPen(QColor("#ffbd53"), 0, Qt.DashLine))
        if x is not None:
            painter.drawLine(QPointF(x, bounds.top()), QPointF(x, bounds.bottom()))
        if y is not None:
            painter.drawLine(QPointF(bounds.left(), y), QPointF(bounds.right(), y))
        handle = self._resize_handle()
        if handle:
            transform = painter.worldTransform()
            radius_x, radius_y = 4 / transform.m11(), 4 / transform.m22()
            corner = handle[1]
            painter.setPen(QPen(QColor("#101419"), 0))
            painter.setBrush(QColor("#ffbd53"))
            painter.drawRect(QRectF(corner.x() - radius_x, corner.y() - radius_y, 2 * radius_x, 2 * radius_y))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.editor is not None and not self.is_zoomed:
            QTimer.singleShot(0, self.editor._fit_canvas)


def _icon(name: str) -> QIcon:
    path = ICON_DIR / name
    return QIcon(str(path)) if path.is_file() else QIcon()


def compose_loading_artwork(source: Image.Image, layout: dict,
                            map_parameters: dict | None = None, *,
                            size: tuple[int, int] = CANVAS_SIZE) -> Image.Image:
    return render_loading_artwork(source, layout, map_parameters, size=size)
