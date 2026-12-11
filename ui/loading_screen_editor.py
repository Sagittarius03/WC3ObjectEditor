"""Layout and typography editor for custom Warcraft III loading screens."""
from __future__ import annotations

from copy import deepcopy

from PIL import Image, ImageFilter
from pathlib import Path

from PySide6.QtCore import Qt, QRectF, QTimer
from PySide6.QtGui import (
    QColor, QFont, QFontDatabase, QFontMetricsF, QIcon, QKeySequence, QPainter, QPen, QShortcut,
    QPixmap, QTextOption,
)
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QLayout,
    QDoubleSpinBox, QFormLayout, QGraphicsPixmapItem, QGraphicsRectItem,
    QGraphicsScene, QGraphicsTextItem, QGraphicsView, QLabel,
    QLineEdit, QPlainTextEdit, QPushButton, QScrollArea, QSpinBox,
    QSplitter, QTabWidget, QVBoxLayout, QWidget,
)


CANVAS_SIZE = (1280, 720)
ICON_DIR = Path(__file__).resolve().parent.parent / "assets" / "icons" / "loading"
DEFAULT_LAYOUT = {
    "enabled": False,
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
    for key in ("enabled", "source"):
        if key in layout:
            result[key] = layout[key]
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
    if result["backdrop"].get("enabled"):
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


def render_loading_artwork(source: Image.Image, layout: dict,
                           map_parameters: dict | None = None,
                           *, include_text: bool = True,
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

    if not include_text or not cfg.get("enabled"):
        return image

    from PySide6.QtGui import QImage
    qimage = QImage(width, height, QImage.Format_RGB32)
    qimage.fill(Qt.black)
    image_bytes = image.tobytes("raw", "RGB")
    qimage = QImage(image_bytes, width, height, width * 3,
                    QImage.Format_RGB888).copy()
    painter = QPainter(qimage)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    text_values = cfg["custom_text"]
    if cfg.get("source") == "map":
        text_values = map_parameters or cfg["map_parameters"]
    names = ("title", "subtitle", "description")
    for name in names:
        text = str(text_values.get(name) or "").strip()
        if not text:
            continue
        style = cfg["styles"][name]
        x, y = float(style["x"]) * width, float(style["y"]) * height
        rect = QRectF(x, y, float(style["width"]) * width,
                      float(style["height"]) * height)
        font = QFont(str(style.get("font") or "Serif"))
        font.setPixelSize(max(8, min(160, round(float(style.get("size", 24)) * height / 720))))
        painter.setFont(font)
        # Grow short legacy text boxes for larger fonts instead of clipping glyphs.
        metrics = QFontMetricsF(font)
        available_height = max(0.0, height - y)
        flags = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop |
                    Qt.TextFlag.TextWordWrap)
        measured = metrics.boundingRect(
            QRectF(0, 0, rect.width(), available_height), flags, text).height()
        rect.setHeight(min(available_height, max(
            rect.height(), measured + metrics.leading() + 4)))
        color = QColor(str(style.get("color") or "#ffffff"))
        painter.setPen(color)
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        option.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        painter.drawText(rect, text, option)
    painter.end()
    image = qimage.convertToFormat(QImage.Format_RGB888)
    return Image.frombytes("RGB", (width, height), image.bits().tobytes(),
                           "raw", "RGB", image.bytesPerLine(), 1)


class _TextItem(QGraphicsTextItem):
    def __init__(self, name: str, config: dict, changed, width: int, height: int):
        super().__init__()
        self.name = name
        self.config = config
        self.changed = changed
        self.canvas_width = width
        self.canvas_height = height
        self.setFlag(QGraphicsTextItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsTextItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QGraphicsTextItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.setZValue(2)
        self.apply_config()

    def apply_config(self):
        style = self.config["styles"][self.name]
        font = QFont(str(style.get("font") or "Serif"))
        font.setPixelSize(max(8, round(float(style.get("size", 24)) * self.canvas_height / 720)))
        self.setFont(font)
        self.setDefaultTextColor(QColor(style.get("color") or "#ffffff"))
        self.setTextWidth(float(style["width"]) * self.canvas_width)
        self.setPos(float(style["x"]) * self.canvas_width,
                    float(style["y"]) * self.canvas_height)
        self.setVisible(bool(self.toPlainText().strip()))

    def set_overlay_text(self, value: str):
        self.setPlainText(value)
        self.setVisible(bool(value.strip()))

    def itemChange(self, change, value):
        if change == QGraphicsTextItem.GraphicsItemChange.ItemPositionHasChanged:
            self.config["styles"][self.name]["x"] = max(
                0.0, min(0.95, self.pos().x() / self.canvas_width))
            self.config["styles"][self.name]["y"] = max(
                0.0, min(0.95, self.pos().y() / self.canvas_height))
            if self.changed:
                self.changed(self.name)
        return super().itemChange(change, value)


class _BackdropItem(QGraphicsRectItem):
    def __init__(self, changed):
        super().__init__()
        self.changed = changed
        self.setFlag(QGraphicsRectItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsRectItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QGraphicsRectItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setZValue(0)

    def itemChange(self, change, value):
        if (change == QGraphicsRectItem.GraphicsItemChange.ItemPositionHasChanged
                and self.changed):
            self.changed(self.pos())
        return super().itemChange(change, value)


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
        self.font = QComboBox()
        self.font.setEditable(True)
        self.font.addItems(QFontDatabase.families())
        form.addRow("Шрифт:", self.font)
        self.font_size = QSpinBox()
        self.font_size.setRange(8, 120)
        self.font_size.setSuffix(" px")
        form.addRow("Размер:", self.font_size)
        self.color_button = QPushButton("Цвет текста…")
        form.addRow(self.color_button)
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
        self.backdrop_item = _BackdropItem(self._backdrop_moved)
        self.backdrop_item.setPen(QPen(QColor("#84c7ff"), 2, Qt.PenStyle.DashLine))
        self.backdrop_item.setBrush(QColor(0, 0, 0, 65))
        self.scene.addItem(self.backdrop_item)
        self.text_items = {}
        for name in ("title", "subtitle", "description"):
            item = _TextItem(name, self.config, self._item_moved,
                             CANVAS_SIZE[0], CANVAS_SIZE[1])
            self.scene.addItem(item)
            self.text_items[name] = item
        self.scene.selectionChanged.connect(self._selection_changed)
        self._add_loading_bar_preview()

        self.source.currentIndexChanged.connect(self._source_changed)
        self.block.currentIndexChanged.connect(self._style_selection_changed)
        self.font.currentTextChanged.connect(self._style_changed)
        self.font_size.valueChanged.connect(self._style_changed)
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
        self.view.fitInView(self.scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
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
        for name, item in self.text_items.items():
            item.set_overlay_text(str(texts.get(name) or ""))
        self._refresh_scene()

    def _style_selection_changed(self, *_):
        name = self.block.currentData()
        style = self.config["styles"][name]
        self._updating = True
        self.font.setCurrentText(str(style.get("font") or "Serif"))
        self.font_size.setValue(int(style.get("size", 24)))
        self._color_name = str(style.get("color") or "#ffffff")
        self.color_button.setStyleSheet(f"background:{self._color_name};")
        self._updating = False
        self._style_changed()

    def _selection_changed(self):
        """Select the corresponding style controls when a canvas label is clicked."""
        for item in self.scene.selectedItems():
            if isinstance(item, _TextItem):
                index = self.block.findData(item.name)
                if index >= 0 and index != self.block.currentIndex():
                    self.block.setCurrentIndex(index)
                break

    def _add_loading_bar_preview(self):
        """Show a non-editable approximation of the game's loading indicator."""
        x, y = CANVAS_SIZE[0] * 0.22, CANVAS_SIZE[1] * 0.87
        width, height = CANVAS_SIZE[0] * 0.56, max(22, CANVAS_SIZE[1] * 0.055)
        frame = QGraphicsRectItem(QRectF(0, 0, width, height))
        frame.setPen(QPen(QColor("#171717"), 5))
        frame.setBrush(QColor("#151923"))
        frame.setPos(x, y)
        frame.setZValue(4)
        frame.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.scene.addItem(frame)

        fill = QGraphicsRectItem(QRectF(4, 4, (width - 8) * 0.42, height - 8), frame)
        fill.setPen(QPen(Qt.PenStyle.NoPen))
        fill.setBrush(QColor("#0878d1"))
        fill.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        label = QGraphicsTextItem("Загрузка", frame)
        label.setDefaultTextColor(QColor("#ffd92f"))
        label.setFont(QFont("Serif", 10))
        label.setTextWidth(width)
        label.setPos(0, max(0, (height - label.boundingRect().height()) / 2))
        label.setZValue(1)
        label.setAcceptedMouseButtons(Qt.MouseButton.NoButton)

    def _style_changed(self, *_):
        if self._updating:
            return
        name = self.block.currentData()
        style = self.config["styles"][name]
        style["font"] = self.font.currentText() or "Serif"
        style["size"] = self.font_size.value()
        style["color"] = self._color_name
        self.text_items[name].apply_config()
        self._refresh_scene()

    def _choose_color(self):
        selected = QColorDialog.getColor(QColor(self._color_name), self,
                                         "Цвет текста")
        if selected.isValid():
            self._color_name = selected.name()
            self.color_button.setStyleSheet(f"background:{self._color_name};")
            self._style_changed()

    def _item_moved(self, name):
        # _TextItem has already written its normalized position to config.
        pass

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
        self._refresh_scene()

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
        self._refresh_scene()

    def _refresh_scene(self):
        cfg = normalized_layout(self.config)
        # The editor's backdrop is drawn on the preview even when the text
        # rasterization option is off, so the effect can be tuned independently.
        cfg["enabled"] = True
        background = render_loading_artwork(self.image, cfg, self._current_texts(),
                                            include_text=False)
        self.background_item.setPixmap(_pil_to_pixmap(background).scaled(
            *CANVAS_SIZE, Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation))
        b = cfg["backdrop"]
        self.backdrop_item.setRect(QRectF(0, 0,
                                          b["width"] * CANVAS_SIZE[0],
                                          b["height"] * CANVAS_SIZE[1]))
        self.backdrop_item.setPos(b["x"] * CANVAS_SIZE[0],
                                  b["y"] * CANVAS_SIZE[1])
        self.backdrop_item.setVisible(bool(b.get("enabled")))

    def result_config(self) -> dict:
        self.config["enabled"] = True
        self.config["source"] = self.source.currentData()
        self.config["map_parameters"] = dict(self._map_parameters)
        self.config["custom_text"] = {
            "title": self.title_edit.text(),
            "subtitle": self.subtitle_edit.text(),
            "description": self.description_edit.toPlainText(),
        }
        return normalized_layout(self.config)

    def _fit_canvas(self):
        self.view.fitInView(self.scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self._fit_canvas)


class _CanvasView(QGraphicsView):
    def __init__(self, scene, editor):
        super().__init__(scene)
        self.editor = editor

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
