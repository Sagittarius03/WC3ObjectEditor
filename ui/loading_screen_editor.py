"""Layout and typography editor for custom Warcraft III loading screens."""
from __future__ import annotations

import base64
import binascii
from copy import deepcopy
from functools import lru_cache
from io import BytesIO
from math import isfinite
from tempfile import TemporaryDirectory

from PIL import Image, ImageFilter
from pathlib import Path

from PySide6.QtCore import QByteArray, QPointF, Qt, QRectF, QTimer
from PySide6.QtGui import (
    QColor, QFont, QFontDatabase, QFontMetricsF, QIcon, QKeySequence, QPainter, QPen, QShortcut,
    QImage, QLinearGradient, QPainterPath, QPixmap, QTextCharFormat, QTextCursor, QTextDocument, QTextOption,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLayout,
    QDoubleSpinBox, QFileDialog, QFormLayout, QGraphicsPixmapItem, QGraphicsRectItem,
    QGraphicsScene, QGraphicsTextItem, QGraphicsView, QLabel,
    QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSpinBox,
    QSplitter, QTabWidget, QVBoxLayout, QWidget,
)


CANVAS_SIZE = (1280, 720)
PREVIEW_ASPECTS = {"4:3": 4 / 3, "16:9": 16 / 9, "2:1": 2, "21:9": 21 / 9}
EXTRA_TEXT_STYLE = {"x": .12, "y": .12, "width": .36, "font": "Serif", "size": 24, "color": "#f2f2f2"}
ICON_DIR = Path(__file__).resolve().parent.parent / "assets" / "icons" / "loading"
DEFAULT_LAYOUT = {
    "layout_version": 2,
    "enabled": False,
    "overlays": [],
    "text_layers": [],
    "preview_aspect": "16:9",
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
    for key in ("enabled", "source", "preview_aspect", "magnetic"):
        if key in layout:
            result[key] = layout[key]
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
                result["overlays"].append({**layer, **geometry})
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
    option = QTextOption()
    option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    document.setDefaultTextOption(option)
    document.setTextWidth(width)
    document.setPlainText(text)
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
    aspect = PREVIEW_ASPECTS.get(str(layout.get("preview_aspect")), 16 / 9)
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
            rect = _layer_rect(layer).translated(layer["x"] * CANVAS_SIZE[0], layer["y"] * CANVAS_SIZE[1])
            _paint_overlay(painter, rect, _read_overlay(layer))
    if include_text and cfg.get("enabled"):
        texts = cfg["custom_text"] if cfg.get("source") == "custom" else (map_parameters or cfg["map_parameters"])
        blocks = [(texts.get(name), style) for name, style in cfg["styles"].items()]
        blocks.extend((layer["text"], layer["style"]) for layer in cfg["text_layers"])
        for value, style in blocks:
            text = str(value or "").strip()
            if text:
                painter.save()
                painter.translate(float(style["x"]) * CANVAS_SIZE[0], float(style["y"]) * CANVAS_SIZE[1])
                _paint_text(painter, float(style["width"]) * CANVAS_SIZE[0], text, style)
                painter.restore()
    painter.end()
    image = qimage.convertToFormat(QImage.Format_RGB888)
    return Image.frombytes("RGB", (width, height), image.bits().tobytes(),
                           "raw", "RGB", image.bytesPerLine(), 1)


def _snap_axis(anchors, guides, tolerance, bounds):
    candidates = ((guide - anchor, guide) for guide in guides for anchor in anchors)
    return min(((delta, guide) for delta, guide in candidates
                if abs(delta) <= tolerance and bounds[0] <= delta <= bounds[1]),
               key=lambda pair: abs(pair[0]), default=(0, None))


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
        self.setTextWidth(float(style["width"]) * CANVAS_SIZE[0])
        self.setPos(float(style["x"]) * CANVAS_SIZE[0], float(style["y"]) * CANVAS_SIZE[1])
        self.setVisible(bool(self.toPlainText().strip()))
        self.update()

    def paint(self, painter, option, widget=None):
        _paint_text(painter, self.textWidth(), self.toPlainText().strip(), self.style)
        if self.isSelected():
            painter.setPen(QPen(QColor("#84c7ff"), 0, Qt.DashLine))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(self.boundingRect())

    def set_overlay_text(self, value: str):
        self.setPlainText(value.strip())
        self.setVisible(bool(value.strip()))

    def itemChange(self, change, value):
        if change == self.GraphicsItemChange.ItemPositionChange:
            return self.view.align_item(self, value)
        if change == self.GraphicsItemChange.ItemPositionHasChanged:
            self.style.update(x=self.x() / CANVAS_SIZE[0], y=self.y() / CANVAS_SIZE[1])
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

    def paint(self, painter, option, widget=None):
        _paint_overlay(painter, self.rect(), self.art)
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
        self._color_name = "#ffd92f"
        self._extra_items = {}
        self._text_serial = 0

        root = QVBoxLayout(self)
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
        self.preview_aspect.currentTextChanged.connect(self._fit_canvas)
        preview_form.addRow("Пропорции экрана в игре", self.preview_aspect)
        self.snap_enabled = QCheckBox("Магнитное выравнивание")
        self.snap_enabled.setChecked(bool(self.config["magnetic"]))
        self.snap_enabled.setToolTip("Временно отключить привязку при перетаскивании можно клавишей Alt")
        preview_form.addRow(self.snap_enabled)
        canvas_layout.addLayout(preview_form)
        canvas_layout.addWidget(QLabel(
            "Щёлкните по надписи для её настройки; перетаскивайте для перемещения. "
            "Индикатор загрузки показан внизу."))
        splitter.addWidget(canvas)

        panel = QWidget()
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(4, 4, 4, 4)
        controls = QTabWidget()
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
        self.title_edit = QLineEdit(str(self.config["custom_text"].get("title", "")))
        self.subtitle_edit = QLineEdit(str(self.config["custom_text"].get("subtitle", "")))
        self.description_edit = QPlainTextEdit(str(self.config["custom_text"].get("description", "")))
        self.description_edit.setMaximumHeight(100)
        form.addRow("Заголовок:", self.title_edit)
        form.addRow("Подзаголовок:", self.subtitle_edit)
        form.addRow("Описание:", self.description_edit)

        self.block = QComboBox()
        self.block.addItem("Заголовок", "title")
        self.block.addItem("Подзаголовок", "subtitle")
        self.block.addItem("Описание", "description")
        form.addRow("Настраиваемый блок:", self.block)
        manage_text = QHBoxLayout()
        add_text = QPushButton("Добавить текст…")
        add_text.clicked.connect(self._add_text)
        self.remove_text = QPushButton("Удалить блок")
        self.remove_text.clicked.connect(self._remove_text)
        manage_text.addWidget(add_text)
        manage_text.addWidget(self.remove_text)
        form.addRow(manage_text)
        self.extra_text = QPlainTextEdit()
        self.extra_text.setMaximumHeight(85)
        self.extra_text.textChanged.connect(self._extra_text_changed)
        form.addRow("Текст блока:", self.extra_text)
        self.text_form = form
        self.font = QComboBox()
        self.font.setEditable(True)
        self.font.addItems(QFontDatabase.families())
        form.addRow("Шрифт:", self.font)
        self.font_size = QSpinBox()
        self.font_size.setRange(8, 120)
        self.font_size.setSuffix(" px")
        form.addRow("Размер:", self.font_size)
        self.text_width = QDoubleSpinBox()
        self.text_width.setRange(1, 100)
        self.text_width.setDecimals(1)
        self.text_width.setSuffix(" %")
        form.addRow("Ширина блока:", self.text_width)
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
            spin = QDoubleSpinBox()
            spin.setRange(0, 100)
            spin.setDecimals(1)
            spin.setSuffix(" %")
            spin.setValue(float(backdrop.get(field, 0.0)) * 100)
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
        self.title_edit.textChanged.connect(lambda _: self._texts_changed())
        self.subtitle_edit.textChanged.connect(lambda _: self._texts_changed())
        self.description_edit.textChanged.connect(self._texts_changed)
        self._source_changed()
        self._style_selection_changed()
        self._refresh_scene()
        self._fit_canvas()
        for sequence, callback in (
                ("Ctrl+Return", self.accept), ("Ctrl+Enter", self.accept),
                ("Ctrl+S", self.accept),
                ("F2", lambda: self.block.setCurrentIndex(0)),
                ("F3", lambda: self.block.setCurrentIndex(1)),
                ("F4", lambda: self.block.setCurrentIndex(2)),
                ("Alt+Up", lambda: self.font_size.setValue(min(120, self.font_size.value() + 2))),
                ("Alt+Down", lambda: self.font_size.setValue(max(8, self.font_size.value() - 2))),
                ("Ctrl+0", self._fit_canvas)):
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(callback)

    def _overlays_tab(self):
        page = QWidget()
        body = QVBoxLayout(page)
        form = QFormLayout()
        self.layers = QComboBox()
        self.layers.currentIndexChanged.connect(self._select_overlay)
        form.addRow("Слой", self.layers)
        add = QPushButton("Добавить изображение или SVG…")
        add.clicked.connect(self._add_overlay)
        remove = QPushButton("Удалить слой")
        remove.clicked.connect(self._remove_overlay)
        form.addRow(add)
        form.addRow(remove)
        self.layer_controls = {}
        for name, label in (("x", "X"), ("y", "Y"), ("width", "Ширина"), ("height", "Высота")):
            spin = QDoubleSpinBox()
            spin.setDecimals(1)
            spin.setRange(0 if name in ("x", "y") else 1, 100)
            spin.setSuffix(" %")
            spin.valueChanged.connect(self._overlay_changed)
            self.layer_controls[name] = spin
            form.addRow(label, spin)
        body.addLayout(form)
        body.addStretch(1)
        self._update_overlay_list()
        return page

    def _update_overlay_list(self, index=0):
        self.layers.blockSignals(True)
        self.layers.clear()
        for layer in self.config["overlays"]:
            self.layers.addItem(layer.get("name", "Изображение"))
        self.layers.setCurrentIndex(min(index, self.layers.count() - 1))
        self.layers.blockSignals(False)
        self._select_overlay()

    def _select_overlay(self):
        index = self.layers.currentIndex()
        layer = self.config["overlays"][index] if index >= 0 else None
        for key, spin in self.layer_controls.items():
            spin.blockSignals(True)
            spin.setEnabled(layer is not None)
            if layer is not None:
                spin.setValue(float(layer[key]) * 100)
            spin.blockSignals(False)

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
        if index == self.layers.currentIndex():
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
        })
        self._update_overlay_list(len(self.config["overlays"]) - 1)
        self._sync_overlay_items()

    def _remove_overlay(self):
        index = self.layers.currentIndex()
        if index >= 0:
            del self.config["overlays"][index]
            self._update_overlay_list(index)
            self._sync_overlay_items()

    def _overlay_changed(self):
        index = self.layers.currentIndex()
        if index >= 0:
            self.config["overlays"][index].update(
                {key: spin.value() / 100 for key, spin in self.layer_controls.items()})
            self.overlay_items[index].apply_config()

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

    def _add_text(self):
        layer = {"text": "Новый текст", "style": dict(EXTRA_TEXT_STYLE)}
        self.config["text_layers"].append(layer)
        name = self._register_text(layer)
        self.scene.clearSelection()
        self.text_items[name].setSelected(True)
        self.block.setCurrentIndex(self.block.findData(name))
        self.extra_text.selectAll()
        self.extra_text.setFocus()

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

    def _extra_text_changed(self):
        if not self._updating and (name := self.block.currentData()) in self._extra_items:
            text = self.extra_text.toPlainText()
            self._extra_items[name]["text"] = text
            self.text_items[name].set_overlay_text(text)

    def _current_texts(self) -> dict:
        if self.source.currentData() == "map":
            return dict(self._map_parameters)
        return {"title": self.title_edit.text(),
                "subtitle": self.subtitle_edit.text(),
                "description": self.description_edit.toPlainText()}

    def _source_changed(self, *_):
        self.config["source"] = self.source.currentData()
        custom = self.config["source"] == "custom"
        for widget in (self.title_edit, self.subtitle_edit, self.description_edit):
            widget.setEnabled(custom)
        self._texts_changed()

    def _texts_changed(self):
        self.config["custom_text"] = {
            "title": self.title_edit.text(),
            "subtitle": self.subtitle_edit.text(),
            "description": self.description_edit.toPlainText(),
        }
        texts = self._current_texts()
        for name in self.config["styles"]:
            self.text_items[name].set_overlay_text(str(texts.get(name) or ""))

    def _style_selection_changed(self, *_):
        name = self.block.currentData()
        style = self.text_items[name].style
        self._updating = True
        extra = self._extra_items.get(name)
        self.remove_text.setEnabled(extra is not None)
        self.text_form.setRowVisible(self.extra_text, extra is not None)
        self.extra_text.setPlainText(extra["text"] if extra else "")
        self.font.setCurrentText(str(style.get("font") or "Serif"))
        self.font_size.setValue(int(style.get("size", 24)))
        self.text_width.setValue(float(style["width"]) * 100)
        self._color_name = str(style.get("color") or "#ffffff")
        self.color_button.setStyleSheet(f"background:{self._color_name};")
        for effect, (spin, button) in self.effects.items():
            spin.setValue(float(style.get(effect, 0)))
            self._show_effect_color(button, self._effect_color(style, effect))
        self._updating = False

    def _selection_changed(self):
        """Select the corresponding style controls when a canvas label is clicked."""
        for item in self.scene.selectedItems():
            if isinstance(item, _TextItem):
                index = self.block.findData(item.name)
                if index >= 0 and index != self.block.currentIndex():
                    self.block.setCurrentIndex(index)
                break
            if isinstance(item, _OverlayItem):
                index = self.overlay_items.index(item)
                self.layers.setCurrentIndex(index)
                break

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
        style["width"] = self.text_width.value() / 100
        style["color"] = self._color_name
        for effect, (spin, _button) in self.effects.items():
            style[effect] = spin.value()
        self.text_items[name].apply_config()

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
            "x": self.backdrop_x.value() / 100,
            "y": self.backdrop_y.value() / 100,
            "width": self.backdrop_width.value() / 100,
            "height": self.backdrop_height.value() / 100,
        })
        if not self._backdrop_timer.isActive():
            self._backdrop_timer.start()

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
        self.backdrop_x.setValue(x * 100)
        self.backdrop_y.setValue(y * 100)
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
        self.config["custom_text"] = {
            "title": self.title_edit.text(),
            "subtitle": self.subtitle_edit.text(),
            "description": self.description_edit.toPlainText(),
        }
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

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_item = next(
                (item for item in self.items(event.position().toPoint())
                 if isinstance(item, (_TextItem, _BackdropItem))), None)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if event.button() == Qt.LeftButton:
            self._drag_item = None
            self._set_guides(None, None)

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

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.editor is not None:
            QTimer.singleShot(0, self.editor._fit_canvas)


def _icon(name: str) -> QIcon:
    path = ICON_DIR / name
    return QIcon(str(path)) if path.is_file() else QIcon()


def compose_loading_artwork(source: Image.Image, layout: dict,
                            map_parameters: dict | None = None, *,
                            size: tuple[int, int] = CANVAS_SIZE) -> Image.Image:
    return render_loading_artwork(source, layout, map_parameters, size=size)
