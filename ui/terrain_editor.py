"""Landscape editor for Warcraft III Classic maps."""
from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import hashlib
import json
import math
import zlib

import numpy as np

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QAction, QColor, QImage, QIcon, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFileDialog, QFormLayout, QGraphicsPixmapItem, QGraphicsScene, QGraphicsView, QHBoxLayout, QInputDialog,
    QGridLayout, QGroupBox, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QSpinBox,
    QScrollArea, QSplitter, QTabWidget, QToolButton, QVBoxLayout, QWidget)

from core.mpq import MPQ
from core.terrain import (FILES, PATH_BUILD, PATH_FLY, PATH_WALK, RUNTIME_ID, TILE_SIZE,
                          Pathing, Placements, Terrain, read_tile_catalog, update_placement_scripts)
from core.trigger_project import decode, read_wct
from importers.assemble_slk import parse_slk
from ui.model_preview import _Assets
from ui.terrain_viewport import TerrainViewport, tile_heights
from utils.blp import decode_blp


TILE_RULES = "evialTerrainRules.json"


class TerrainCanvas(QGraphicsView):
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.setScene(QGraphicsScene(self))
        self.setBackgroundBrush(QColor("#101821"))
        self.setMouseTracking(True)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.stroke = False
        self.previous = None

    def wheelEvent(self, event):
        factor = 1.2 if event.angleDelta().y() > 0 else 1 / 1.2
        if 0.12 < self.transform().m11() * factor < 120:
            self.scale(factor, factor)
        event.accept()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.editor.mode.currentData() == "pan":
            position = self.mapToScene(event.position().toPoint())
            if self.sceneRect().contains(position):
                self.editor.viewport3d.navigate(position.x(), self.editor.terrain.height-1-position.y())
                self.editor.views.setCurrentIndex(0)
                return
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.editor.mode.currentData() != "pan":
            self.stroke = True
            self.previous = None
            if self.editor.mode.currentData() != "select":
                self.editor.checkpoint()
            self.use_brush(event)
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        point = self.mapToScene(event.position().toPoint())
        self.editor.show_location(point)
        if self.stroke and self.editor.mode.currentData() not in ("select", "place", "move"):
            self.use_brush(event)
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.stroke and event.button() == Qt.MouseButton.LeftButton:
            self.stroke = False
            return
        super().mouseReleaseEvent(event)

    def use_brush(self, event):
        point = self.mapToScene(event.position().toPoint())
        cell = math.floor(point.x()), math.floor(point.y())
        if cell != self.previous:
            self.previous = cell
            self.editor.click_map(point)


class TerrainSurface(QGraphicsPixmapItem):
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.setFlag(QGraphicsPixmapItem.GraphicsItemFlag.ItemUsesExtendedStyleOption)

    def paint(self, painter, option, widget=None):
        super().paint(painter, option, widget)
        editor = self.editor
        if painter.worldTransform().m11() < 10 or editor.path_overlay.isChecked() or not editor.visibility["terrain"].isChecked():
            return
        terrain = editor.terrain
        rect = option.exposedRect
        painter.setOpacity(.75)
        for row in range(max(0, math.floor(rect.top())), min(terrain.height - 1, math.ceil(rect.bottom()))):
            for x in range(max(0, math.floor(rect.left())), min(terrain.width - 1, math.ceil(rect.right()))):
                offset = terrain.offset(x, terrain.height - 2 - row)
                tile = terrain.points[offset + 4]
                if tile & 64 or (tile & 15) >= len(terrain.tiles):
                    continue
                sample = editor.tile_samples.get(terrain.tiles[tile & 15])
                if sample is not None:
                    painter.drawImage(QRectF(x, row, 1, 1), sample)
        painter.setOpacity(1.)
        if editor.visibility["grid"].isChecked():
            painter.setPen(QPen(QColor(164, 186, 201, 100), 0))
            left, right = max(0, math.floor(rect.left())), min(terrain.width-1, math.ceil(rect.right()))
            top, bottom = max(0, math.floor(rect.top())), min(terrain.height-1, math.ceil(rect.bottom()))
            for x in range(left, right+1):
                painter.drawLine(QPointF(x,top), QPointF(x,bottom))
            for y in range(top, bottom+1):
                painter.drawLine(QPointF(left,y), QPointF(right,y))


class TerrainEditorDialog(QDialog):
    changesApplied = Signal()
    CAMERA_HINT = "ЛКМ — кисть · ПКМ или стрелки — сдвиг · Ctrl+ПКМ — поворот · колесо — масштаб · Ctrl+колесо — дальность · СКМ — сброс угла"

    def __init__(self, session, db, game_archives, parent=None):
        super().__init__(parent)
        self.session, self.db = session, db
        self.root = session.extracted_dir
        self.original = {name: (self.root / name).read_bytes() for name in FILES}
        self.terrain = Terrain(self.original[FILES[0]])
        self.pathing = Pathing(self.original[FILES[1]], self.terrain)
        self.decoration = Placements(self.original[FILES[2]], False)
        self.units = Placements(self.original[FILES[3]], True)
        self.script = self.read_optional("war3map.j")
        self.wct = self.read_optional("war3map.wct")
        self.refresh_managed()
        self.archives = [Path(path) for path in game_archives]
        if not self.archives:
            game = Path(r"D:\Games\Warcraft III")
            self.archives = [game / name for name in ("war3patch.mpq", "war3x.mpq", "war3.mpq")
                             if (game / name).is_file()]
        self.assets = _Assets(self.root, self.archives)
        self.catalog = self.load_catalog()
        self.water_offset = self.load_water_offset()
        self.pending_assets = {}
        self.colors = {}
        self.tile_samples = {}
        self.tile_atlases = {}
        self.past, self.future = [], []
        self.selected = None
        self._stroke_height = None
        self.modified = False
        self.ground_2d_dirty = True
        self.placements_2d_dirty = True
        self.setWindowTitle("Ландшафт карты")
        self.resize(1210, 800)
        self.make_ui()
        self.refresh_palette()
        self.refresh_scene()
        self.viewport3d.activate(True)

    def read_optional(self, name):
        path = self.root / name
        return path.read_bytes() if path.is_file() else None

    def refresh_managed(self):
        markers = RUNTIME_ID.findall(decode(self.script or b""))
        if self.wct and self.wct.startswith(b"\x01\x00\x00\x00"):
            markers.extend(RUNTIME_ID.findall(decode(read_wct(self.wct)[2])))
        self.managed = {int(index): kind for index, kind in markers}

    def load_catalog(self):
        catalog = {}
        with TemporaryDirectory(prefix="terrain_catalog_", dir=self.session.work_dir) as tmp:
            for game in reversed(self.assets.archives):
                try:
                    with MPQ(game) as archive:
                        path = archive._extract_file_robust(r"TerrainArt\Terrain.slk", Path(tmp), verbose=False)
                    if path:
                        catalog.update(read_tile_catalog(path.read_bytes()))
                except (OSError, RuntimeError):
                    continue
        override = self.root / "TerrainArt" / "Terrain.slk"
        if override.is_file():
            catalog.update(read_tile_catalog(override.read_bytes()))
        return catalog

    def load_water_offset(self):
        key = self.terrain.main.decode("ascii", errors="replace") + "Sha"
        default = -1.5 if key == "OSha" else -.7
        with TemporaryDirectory(prefix="terrain_water_", dir=self.session.work_dir) as tmp:
            override = self.root / "TerrainArt" / "Water.slk"
            for archive in (None, *self.assets.archives):
                try:
                    if archive is None:
                        table = override if override.is_file() else None
                    else:
                        with MPQ(archive) as mpq:
                            table = mpq._extract_file_robust(r"TerrainArt\Water.slk", Path(tmp), verbose=False)
                    if table is not None:
                        rows, _ = parse_slk(table)
                        for row in rows:
                            if row.get("waterID") == key:
                                value = float(row["height"])
                                if math.isfinite(value):
                                    return value
                except (OSError, RuntimeError, KeyError, ValueError):
                    continue
        return default

    def make_ui(self):
        root = QVBoxLayout(self)
        actions = QHBoxLayout()
        self.mode = QComboBox()
        for label, key in (("Навигация", "pan"), ("Покрытие", "tile"),
                           ("Поднять", "raise"), ("Опустить", "lower"),
                           ("Выровнять", "flatten"), ("Сгладить", "smooth"),
                           ("Вода", "water"), ("Убрать воду", "dry"),
                           ("Блокировать проход", "block"), ("Снять блокировку", "unblock"),
                           ("Разместить объект", "place"), ("Выбрать объект", "select"),
                           ("Переместить выбранный", "move")):
            self.mode.addItem(label, key)
        self.mode.currentIndexChanged.connect(
            lambda: self.canvas.setDragMode(QGraphicsView.DragMode.ScrollHandDrag
                if self.mode.currentData() == "pan" else QGraphicsView.DragMode.NoDrag))
        self.mode.hide()
        for tool, label in (("pan", "Навигация"), ("select", "Выбор")):
            button = QPushButton(label)
            button.clicked.connect(lambda _=False, key=tool: self.set_tool(key))
            actions.addWidget(button)
        for label, callback in (("Вся карта", self.fit),
                                 ("Отменить", self.undo), ("Повторить", self.redo)):
            button = QPushButton(label)
            button.clicked.connect(callback)
            actions.addWidget(button)
        menu_button = QToolButton()
        menu_button.setText("Вид")
        menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.view_menu = QMenu(menu_button)
        menu_button.setMenu(self.view_menu)
        actions.addWidget(menu_button)
        actions.addStretch()
        root.addLayout(actions)
        split = QSplitter()
        self.canvas = TerrainCanvas(self)
        self.views = QTabWidget()
        self.viewport3d = TerrainViewport(self)
        self.views.addTab(self.viewport3d, "3D-сцена")
        self.views.addTab(self.canvas, "Обзор карты")
        self.views.currentChanged.connect(self.change_view)
        self.viewport3d.failed.connect(self.status_3d_error)
        split.addWidget(self.views)
        sidebar = QWidget()
        sidebar.setMaximumWidth(395)
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)
        panel = QTabWidget()
        panel.setObjectName("terrainTools")
        sidebar_layout.addWidget(panel, 1)
        common = QGroupBox("Параметры кисти")
        brush_form = QFormLayout(common)
        sidebar_layout.addWidget(common)
        terrain_tools, object_tools, path_tools = QWidget(), QWidget(), QWidget()
        for page, title in ((terrain_tools, "Рельеф"), (object_tools, "Объекты"),
                            (path_tools, "Проходимость")):
            scroll = QScrollArea()
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            scroll.setWidgetResizable(True)
            scroll.setWidget(page)
            panel.addTab(scroll, title)
        form = QFormLayout(terrain_tools)
        object_form = QFormLayout(object_tools)
        path_form = QFormLayout(path_tools)
        self.palette = QComboBox(terrain_tools)
        self.palette.hide()
        palette_box = QGroupBox("Покрытия")
        self.tile_buttons = QButtonGroup(self)
        self.tile_grid = QGridLayout(palette_box)
        self.tile_grid.setSpacing(4)
        self.tile_filter = QLineEdit()
        self.tile_filter.setPlaceholderText("Найти покрытие по имени или ID")
        self.tile_filter.setClearButtonEnabled(True)
        self.tile_filter.textChanged.connect(self.filter_tiles)
        form.addRow(self.tile_filter)
        form.addRow(palette_box)
        self.palette.currentIndexChanged.connect(self.sync_tile_button)
        self.palette_label = QLabel()
        form.addRow(self.palette_label)
        self.tile_buttons.idClicked.connect(self.pick_terrain_tile)
        tiles = QWidget()
        row = QHBoxLayout(tiles)
        row.setContentsMargins(0,0,0,0)
        for label, callback in (("Добавить", lambda: self.choose_tile(False)),
                                ("Заменить", lambda: self.choose_tile(True)),
                                ("BLP…", self.import_tile)):
            button = QPushButton(label)
            button.clicked.connect(callback)
            row.addWidget(button)
        form.addRow(tiles)
        self.make_tool_group(form, "Высота", (
            ("↑", "Поднять", "raise"), ("↓", "Опустить", "lower"),
            ("═", "Выровнять", "flatten"), ("≈", "Сгладить", "smooth")))
        self.make_tool_group(form, "Вода", (
            ("＋", "Добавить воду", "water"), ("−", "Убрать воду", "dry")))
        self.radius = QSpinBox()
        self.radius.setRange(1, 32)
        brush = QWidget()
        brush_row = QHBoxLayout(brush)
        brush_row.setContentsMargins(0, 0, 0, 0)
        for size in (1, 2, 3, 5, 8):
            button = QToolButton()
            button.setText(str(size))
            button.setToolTip(f"Радиус {size}")
            button.clicked.connect(lambda _=False, n=size: self.radius.setValue(n))
            brush_row.addWidget(button)
        brush_row.addWidget(self.radius)
        brush_form.addRow("Радиус", brush)
        self.brush_shape = QComboBox()
        self.brush_shape.addItem("●  Круг", "circle")
        self.brush_shape.addItem("■  Квадрат", "square")
        brush_form.addRow("Форма", self.brush_shape)
        self.brush_shape.currentIndexChanged.connect(self.viewport3d.send_controls)
        self.mode.currentIndexChanged.connect(self.viewport3d.send_controls)
        self.radius.valueChanged.connect(self.viewport3d.send_controls)
        self.step = QSpinBox()
        self.step.setRange(1, 256)
        self.step.setValue(24)
        form.addRow("Шаг высоты", self.step)
        self.walk = QCheckBox("Ходьба")
        self.fly = QCheckBox("Полёт")
        self.build = QCheckBox("Строительство")
        self.walk.setChecked(True)
        layers = QWidget()
        row = QHBoxLayout(layers)
        row.setContentsMargins(0, 0, 0, 0)
        for box in (self.walk,self.fly,self.build):
            row.addWidget(box)
        path_form.addRow("Флаги прохода", layers)
        self.make_tool_group(path_form, "Кисть проходимости", (
            ("＋", "Заблокировать клетки", "block"), ("−", "Разблокировать клетки", "unblock")))
        self.path_overlay = QCheckBox("Показать блокировки")
        self.path_overlay.toggled.connect(self.refresh_ground)
        path_form.addRow(self.path_overlay)
        for name, block in (("Блокировать выбранное покрытие", True), ("Разблокировать выбранное покрытие", False)):
            button = QPushButton(name)
            button.clicked.connect(lambda _checked=False, value=block: self.apply_tile_pathing(value))
            path_form.addRow(button)
        self.install_view_options()
        self.make_tool_group(object_form, "Размещение", (
            ("＋", "Разместить", "place"), ("↖", "Выбрать", "select"),
            ("✥", "Переместить", "move")))
        self.kind = QComboBox()
        for name, value in (("Юнит / здание","unit"), ("Предмет","item"), ("Декорация","doodad"),
                            ("Разрушаемый объект","destructable")):
            self.kind.addItem(name,value)
        object_form.addRow("Тип", self.kind)
        self.rawcode = QLineEdit()
        self.rawcode.setMaxLength(4)
        object_form.addRow("ID объекта", self.rawcode)
        pick = QPushButton("Выбрать объект…")
        pick.clicked.connect(self.pick_object)
        object_form.addRow(pick)
        self.owner = QComboBox()
        for i in range(12):
            self.owner.addItem(f"Игрок {i+1}", i)
        self.owner.addItem("Нейтральный враждебный", 12)
        self.owner.addItem("Нейтральный пассивный", 15)
        object_form.addRow("Владелец",self.owner)
        self.angle = QDoubleSpinBox()
        self.angle.setRange(0,360)
        object_form.addRow("Угол",self.angle)
        self.scale_value = QDoubleSpinBox()
        self.scale_value.setRange(.1,15)
        self.scale_value.setSingleStep(.1)
        self.scale_value.setValue(1.)
        object_form.addRow("Масштаб",self.scale_value)
        apply = QPushButton("Применить к выбранному объекту")
        apply.clicked.connect(self.apply_selection)
        object_form.addRow(apply)
        remove = QPushButton("Удалить выбранный объект")
        remove.clicked.connect(self.remove_selection)
        object_form.addRow(remove)
        self.selection_label = QLabel()
        self.selection_label.setWordWrap(True)
        object_form.addRow(self.selection_label)
        split.addWidget(sidebar)
        split.setStretchFactor(0, 1)
        split.setSizes([880, 330])
        root.addWidget(split, 1)
        self.active_tool = QLabel()
        self.mode.currentTextChanged.connect(
            lambda text: self.active_tool.setText(f"Инструмент: {text}"))
        self.active_tool.setText(f"Инструмент: {self.mode.currentText()}")
        root.addWidget(self.active_tool)
        self.status = QLabel()
        root.addWidget(self.status)
        self.hint = QLabel(self.CAMERA_HINT)
        self.hint.setWordWrap(True)
        root.addWidget(self.hint)
        self.finished.connect(self.viewport3d.close_work)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Применить к карте")
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        fullscreen = QAction("Полноэкранный режим", self)
        fullscreen.setShortcut("F11")
        fullscreen.triggered.connect(self.toggle_full_screen)
        self.addAction(fullscreen)
        for keys, callback in (("Ctrl+Z", self.undo), ("Ctrl+Y", self.redo),
                               ("Delete", self.remove_selection)):
            action = QAction(self.views)
            action.setShortcut(keys)
            action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            self.views.addAction(action)
            action.triggered.connect(callback)

    def toggle_full_screen(self):
        if self.isFullScreen():
            if self._was_maximized:
                self.showMaximized()
            else:
                self.showNormal()
        else:
            self._was_maximized = self.isMaximized()
            self.showFullScreen()

    def set_tool(self, key, button=None):
        self.mode.setCurrentIndex(self.mode.findData(key))
        if button is not None:
            button.setChecked(True)

    def make_tool_group(self, form, label, specs):
        box = QGroupBox(label)
        grid = QGridLayout(box)
        for index, (symbol, description, key) in enumerate(specs):
            button = QPushButton(f"{symbol}  {description}")
            button.setMinimumHeight(32)
            button.setToolTip(description)
            button.setAccessibleName(description)
            button.setCheckable(True)
            button.clicked.connect(lambda _=False, target=button, tool=key: self.set_tool(tool, target))
            self.mode.currentIndexChanged.connect(
                lambda _=0, target=button, tool=key: target.setChecked(self.mode.currentData() == tool))
            grid.addWidget(button, index // 2, index % 2)
        form.addRow(box)

    def install_view_options(self):
        self.visibility = {}
        for key, label, checked, shortcut in (
            ("terrain", "Рельеф", True, "Ctrl+T"),
            ("doodads", "Декорации", True, "Ctrl+D"),
            ("units", "Войска и предметы", True, "Ctrl+U"),
            ("helpers", "Блокираторы и стартовые точки", False, ""),
            ("water", "Вода", True, "W"),
            ("lighting", "Освещение рельефа", True, "L"),
            ("grid", "Сетка", False, "G"),
        ):
            action = self.view_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(checked)
            action.setShortcut(shortcut)
            action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            self.views.addAction(action)
            self.visibility[key] = action
            action.toggled.connect(self.update_view_options)
        self.view_menu.addSeparator()
        path = self.view_menu.addAction("Проходимость")
        path.setCheckable(True)
        path.setShortcut("P")
        path.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.views.addAction(path)
        path.toggled.connect(self.path_overlay.setChecked)
        self.path_overlay.toggled.connect(path.setChecked)

    def update_view_options(self, *_):
        self.refresh_ground()
        self.refresh_placements()
        self.viewport3d.send_controls()
        self.viewport3d.invalidate(objects=True)

    def pick_terrain_tile(self, index):
        self.palette.setCurrentIndex(index)
        self.set_tool("tile")

    def filter_tiles(self, text):
        folded = text.strip().casefold()
        position = 0
        for button in self.tile_buttons.buttons():
            self.tile_grid.removeWidget(button)
            matches = folded in button.accessibleName().casefold()
            button.setVisible(matches)
            if matches:
                self.tile_grid.addWidget(button, position // 5, position % 5)
                position += 1

    def sync_tile_button(self, index):
        button = self.tile_buttons.button(index)
        if button is not None:
            button.setChecked(True)
        self.palette_label.setText(self.palette.currentText())

    def fit(self):
        self.views.setCurrentIndex(1)
        self.canvas.fitInView(self.canvas.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def change_view(self, index):
        self.viewport3d.activate(index == 0)
        self.hint.setText(
            self.CAMERA_HINT
            if index == 0 else
            "В режиме «Навигация» двойной щелчок переносит камеру 3D-сцены к выбранной точке.")
        if index == 1:
            if self.ground_2d_dirty:
                self.refresh_ground()
            if self.placements_2d_dirty:
                self.refresh_placements()
            if self.canvas.transform().isIdentity():
                self.fit()

    def status_3d_error(self, reason):
        self.status.setText(reason)
        self.views.setCurrentIndex(1)

    def checkpoint(self):
        self._stroke_height = None
        self.past.append(self.snapshot())
        del self.past[:-12]
        self.future.clear()
        self.modified = True

    def snapshot(self):
        files = self.terrain.encode(), self.pathing.encode(), self.decoration.encode(), self.units.encode()
        return tuple(zlib.compress(raw, 1) for raw in files), dict(self.managed), dict(self.pending_assets)

    def restore(self, state):
        files, self.managed, self.pending_assets = state
        terrain, path, decoration, units = (zlib.decompress(raw) for raw in files)
        self.terrain = Terrain(terrain)
        self.pathing = Pathing(path, self.terrain)
        self.decoration = Placements(decoration, False)
        self.units = Placements(units, True)
        self.selected = None
        self.selection_label.clear()
        self.colors.clear()
        self.tile_samples.clear()
        self.tile_atlases.clear()
        self.refresh_palette()
        self.refresh_scene()
        self.modified = True

    def undo(self):
        if self.past:
            self.future.append(self.snapshot())
            self.restore(self.past.pop())

    def redo(self):
        if self.future:
            self.past.append(self.snapshot())
            self.restore(self.future.pop())

    def refresh_palette(self):
        index = self.palette.currentIndex()
        self.palette.clear()
        for button in self.tile_buttons.buttons():
            self.tile_grid.removeWidget(button)
            self.tile_buttons.removeButton(button)
            button.deleteLater()
        for slot, raw in enumerate(self.terrain.tiles):
            label = self.catalog.get(raw, (raw, "", 0))[0]
            self.get_tile_color(raw)
            sample = self.tile_samples.get(raw)
            icon = QIcon(QPixmap.fromImage(sample)) if sample is not None else QIcon()
            title = label.removeprefix("WESTRING_TILE_").replace("_", " ").title() if label.startswith("WESTRING_TILE_") else label
            caption = f"{title} · {raw}"
            self.palette.addItem(icon, caption, raw)
            button = QToolButton()
            button.setFixedSize(42, 42)
            button.setCheckable(True)
            button.setAccessibleName(caption)
            button.setToolTip(caption)
            if icon.isNull():
                button.setText(raw)
            else:
                button.setIcon(icon)
                button.setIconSize(QSize(35, 35))
            self.tile_grid.addWidget(button, slot // 5, slot % 5)
            self.tile_buttons.addButton(button, slot)
        self.palette.setCurrentIndex(max(0,min(index,self.palette.count()-1)))

        self.sync_tile_button(self.palette.currentIndex())
        self.filter_tiles(self.tile_filter.text())

    def choose_tile(self, replace):
        index = self.palette.currentIndex()
        options = {f"{raw} · {spec[0]}": raw for raw,spec in sorted(self.catalog.items())}
        if not options:
            QMessageBox.information(self, "Палитра", "Укажите папку Warcraft III с TerrainArt/Terrain.slk в архивах игры.")
            return
        if not replace and len(self.terrain.tiles) == 16:
            QMessageBox.information(self, "Палитра", "В карте 16 покрытий. Для другого тайла выберите «Заменить».")
            return
        label, ok = QInputDialog.getItem(self, "Покрытие", "Тайл из любого набора", list(options), 0, False)
        if ok:
            self.checkpoint()
            raw = options[label]
            if replace:
                self.terrain.replace_slot(index, raw)
            else:
                index = self.terrain.add_tile(raw)
            self.refresh_palette()
            self.palette.setCurrentIndex(index)
            self.refresh_ground()

    def import_tile(self):
        name, _ = QFileDialog.getOpenFileName(self, "Текстура покрытия Warcraft III", "", "Текстуры BLP (*.blp)")
        if not name:
            return
        raw = self.palette.currentData()
        separate = False
        if len(self.terrain.tiles) < 16:
            separate = QMessageBox.question(self, "Импорт покрытия",
                "Добавить как отдельный тайл? «Нет» заменит текстуру выбранного покрытия.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel)
            if separate == QMessageBox.StandardButton.Cancel:
                return
            separate = separate == QMessageBox.StandardButton.Yes
        elif QMessageBox.question(self, "Импорт покрытия",
            "Палитра заполнена. Заменить текстуру выбранного покрытия на всей карте?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            return
        if separate:
            raw = next((key for key, value in self.catalog.items() if key not in self.terrain.tiles
                        and value[1].casefold() not in {self.catalog[t][1].casefold()
                        for t in self.terrain.tiles if t in self.catalog}), None)
        if raw not in self.catalog:
            QMessageBox.warning(self, "Импорт покрытия", "Для этого покрытия отсутствует путь в Terrain.slk.")
            return
        try:
            data = Path(name).read_bytes()
            if not data.startswith(b"BLP1"):
                raise ValueError("Для Warcraft III 1.26 нужен атлас BLP1.")
            image = decode_blp(data)
            if (image.width,image.height) not in ((256,256),(512,256),(512,512),(1024,512)):
                raise ValueError("Выберите атлас покрытия с переходами, а не отдельную текстуру.")
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Импорт покрытия", str(exc))
            return
        self.checkpoint()
        index = self.terrain.add_tile(raw) if separate else self.palette.currentIndex()
        self.pending_assets[self.catalog[raw][1]] = data
        self.colors.pop(raw,None)
        self.tile_samples.pop(raw,None)
        self.tile_atlases.pop(raw,None)
        self.refresh_palette()
        self.palette.setCurrentIndex(index)
        self.refresh_ground()

    def tile_color(self, index):
        raw = self.terrain.tiles[index] if index < len(self.terrain.tiles) else ""
        return self.get_tile_color(raw)

    def get_tile_color(self, raw):
        if raw in self.colors:
            return self.colors[raw]
        code = hashlib.sha256(raw.encode()).digest()
        color = QColor(57+code[0]//4, 70+code[1]//5, 51+code[2]//5)
        spec = self.catalog.get(raw)
        if spec:
            path = spec[1]
            data = self.pending_assets.get(path) or self.assets.texture(path, (None,None,None), Event())
            if data:
                try:
                    texture = decode_blp(data)
                    array = np.frombuffer(texture.rgba, dtype=np.uint8).reshape(texture.height,texture.width,4)
                    size = texture.height // 4
                    if size < 1 or texture.width < size * 4:
                        raise ValueError("Invalid terrain atlas")
                    image = QImage(texture.rgba, texture.width, texture.height, texture.width * 4,
                                   QImage.Format.Format_RGBA8888).copy()
                    wide = texture.width >= 2 * texture.height
                    atlas = image.scaled(512 if wide else 256, 256, Qt.AspectRatioMode.IgnoreAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation)
                    if not wide:
                        atlas = atlas.copy(0, 0, 512, 256)
                    self.tile_atlases[raw] = atlas, wide
                    inner = np.ascontiguousarray(array[3*size:4*size,3*size:4*size,:3])
                    self.tile_samples[raw] = QImage(inner.data, size, size, inner.strides[0],
                                                    QImage.Format.Format_RGB888).copy()
                    color = QColor(*map(int,inner.mean(axis=(0,1))))
                except (ValueError, OSError):
                    pass
        self.colors[raw] = color
        return color

    def refresh_scene(self):
        self.canvas.scene().clear()
        self.canvas.scene().setSceneRect(0,0,self.terrain.width-1,self.terrain.height-1)
        self.ground = TerrainSurface(self)
        self.canvas.scene().addItem(self.ground)
        self.refresh_ground()
        self.refresh_placements()

    def refresh_ground(self):
        self.viewport3d.invalidate()
        self.ground_2d_dirty = self.views.currentIndex() != 1
        if self.ground_2d_dirty:
            return
        width,height = self.terrain.width,self.terrain.height
        points = np.frombuffer(self.terrain.points,dtype=np.uint8).reshape(height,width,7)
        ids = points[:-1,:-1,4] & 15
        palette = np.zeros((16,3),dtype=np.uint8)
        for i, raw in enumerate(self.terrain.tiles):
            color = self.get_tile_color(raw)
            palette[i] = color.red(), color.green(), color.blue()
        picture = palette[ids].astype(np.float32)
        levels = (points[:,:,0].astype(np.int32) + points[:,:,1].astype(np.int32)*256
                  + (points[:,:,6] & 15).astype(np.int32)*512)
        relief = (levels[1:,:-1]-levels[:-1,:-1] + levels[:-1,:-1]-levels[:-1,1:]) / 900.
        if self.visibility["lighting"].isChecked():
            picture *= np.clip(1. + relief[:,:,None],.60,1.4)
        water_raw = (points[..., 2].astype(np.int32) + 256 * points[..., 3].astype(np.int32)) & 0x3fff
        water_height = (water_raw - 8192) / (4 * TILE_SIZE) + self.water_offset
        wet = ((points[:-1,:-1,4] & 64) != 0) & (water_height[:-1,:-1] > tile_heights(points)[:-1,:-1])
        if not self.visibility["water"].isChecked():
            wet.fill(False)
        if not self.visibility["terrain"].isChecked():
            picture[:] = (25, 33, 45)
            wet.fill(False)
        picture[wet] = picture[wet]*.45 + np.array([27,80,119])*.55
        if self.path_overlay.isChecked():
            path = np.frombuffer(self.pathing.cells,dtype=np.uint8).reshape(height-1,4,width-1,4)
            bits = np.bitwise_or.reduce(np.bitwise_or.reduce(path,axis=3),axis=1)
            for flag,color in ((PATH_WALK,[238,60,92]),(PATH_FLY,[65,175,240]),(PATH_BUILD,[248,183,60])):
                mask = bits & flag != 0
                picture[mask] = picture[mask]*.66 + np.array(color)*.34
        pixel = np.ascontiguousarray(np.clip(picture[::-1],0,255).astype(np.uint8))
        image = QImage(pixel.data,width-1,height-1,pixel.strides[0], QImage.Format.Format_RGB888).copy()
        self.ground.setPixmap(QPixmap.fromImage(image))

    def refresh_placements(self):
        self.viewport3d.invalidate(objects=True)
        self.placements_2d_dirty = self.views.currentIndex() != 1
        if self.placements_2d_dirty:
            return
        scene = self.canvas.scene()
        for item in scene.items():
            if item != self.ground:
                scene.removeItem(item)
        for layer, files, color, radius in (
            ("doodads", self.decoration, "#bac8a8", .20), ("units", self.units, "#ffe392", .51)
        ):
            if not self.visibility[layer].isChecked():
                continue
            path = QPainterPath()
            for entry in files.entries:
                x,y = self.scene_point(*entry.xy)
                path.addEllipse(QPointF(x,y),radius,radius)
            scene.addPath(path, QPen(Qt.PenStyle.NoPen), QColor(color))
        if self.selected:
            x,y = self.scene_point(*self.selected.xy)
            marker = scene.addEllipse(x-.8,y-.8,1.6,1.6,QPen(QColor("#ffbe51"),0.25))
            marker.setZValue(2)

    def scene_point(self,x,y):
        t = self.terrain
        return (x-t.x)/TILE_SIZE, t.height-1-(y-t.y)/TILE_SIZE

    def world_point(self,point):
        t = self.terrain
        return t.x+point.x()*TILE_SIZE, t.y+(t.height-1-point.y())*TILE_SIZE

    def show_location(self,point):
        x,y = self.world_point(point)
        self.status.setText(f"X {x:.0f} · Y {y:.0f} · высота {self.terrain.height_at(x,y):.0f}")

    def flags(self):
        return sum(flag for box, flag in ((self.walk,PATH_WALK),(self.fly,PATH_FLY),
                   (self.build,PATH_BUILD)) if box.isChecked())

    def tile_rules(self):
        raw = self.pending_assets.get(TILE_RULES) or self.read_optional(TILE_RULES)
        if raw:
            try:
                return {key: (int(block) & 14, int(clear) & 14)
                        for key, (block, clear) in json.loads(raw).items()}
            except (AttributeError, ValueError, TypeError):
                pass
        return {}

    def apply_tile_pathing(self, blocked):
        flags = self.flags()
        if not flags:
            return
        if not blocked and QMessageBox.question(self,"Снять блокировки",
                "Это снимет выбранные флаги на всех клетках покрытия, включая вручную заблокированные.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            return
        self.checkpoint()
        p = np.frombuffer(self.pathing.cells,dtype=np.uint8).reshape(
            self.terrain.height-1,4,self.terrain.width-1,4)
        points = np.frombuffer(self.terrain.points,dtype=np.uint8).reshape(self.terrain.height,self.terrain.width,7)
        mask = (points[:-1,:-1,4] & 15)==self.palette.currentIndex()
        np.bitwise_or(p, flags, out=p, where=mask[:,None,:,None]) if blocked else np.bitwise_and(
            p, 255^flags, out=p, where=mask[:,None,:,None])
        raw = self.palette.currentData()
        rules = self.tile_rules()
        block, clear = rules.get(raw, (0, 0))
        rules[raw] = (block | flags, clear & ~flags) if blocked else (block & ~flags, clear | flags)
        self.pending_assets[TILE_RULES] = json.dumps(rules, sort_keys=True).encode("ascii")
        self.path_overlay.setChecked(True)
        self.refresh_ground()

    def click_map(self, point, *, refresh=True):
        t = self.terrain
        if not self.canvas.sceneRect().contains(point):
            return
        mode = self.mode.currentData()
        if mode == "select":
            self.select_at(point)
            return
        if mode == "place":
            self.place_at(point)
            return
        if mode == "move":
            entry = self.editable_selection()
            if entry is not None:
                x, y = self.world_point(point)
                entry.move(x, y, t.height_at(x, y), entry.angle, entry.scale, entry.owner)
                self.selection_label.setText(f"{entry.rawcode} · X {x:.0f} · Y {y:.0f}")
                self.refresh_placements()
            return
        x,y = math.floor(point.x()), t.height - 2 - math.floor(point.y())
        r = self.radius.value()-1
        square = self.brush_shape.currentData() == "square"
        left, right = max(0, x-r), min(t.width, x+r+1)
        bottom, top = max(0, y-r), min(t.height, y+r+1)
        if mode == "flatten" and self._stroke_height is None:
            self._stroke_height = t.height_at(t.x+x*TILE_SIZE, t.y+y*TILE_SIZE)
        heights = None
        if mode == "smooth":
            sample_x, sample_y = max(0, left-1), max(0, bottom-1)
            points = np.frombuffer(t.points, dtype=np.uint8).reshape(t.height, t.width, 7)
            heights = tile_heights(points[sample_y:top+1, sample_x:right+1])
        flags = self.flags()
        raw = self.palette.currentData()
        block, clear = self.tile_rules().get(raw, (0, 0)) if mode == "tile" else (0, 0)
        block |= self.catalog.get(raw, ("", "", 0))[2] & ~clear
        for cy in range(bottom, top):
            for cx in range(left, right):
                if not square and (cx-x)**2+(cy-y)**2>r*r:
                    continue
                if mode == "tile":
                    t.set_tile(cx,cy,self.palette.currentIndex())
                    if block:
                        self.pathing.set_tile(cx, cy, block, True)
                    if clear:
                        self.pathing.set_tile(cx, cy, clear, False)
                elif mode in ("raise","lower"):
                    t.set_height(cx,cy,self.step.value()*(4 if mode=="raise" else -4))
                elif mode in ("flatten","smooth"):
                    current = t.height_at(t.x+cx*TILE_SIZE, t.y+cy*TILE_SIZE)
                    goal = self._stroke_height
                    if heights is not None:
                        row, column = cy-sample_y, cx-sample_x
                        neighbors = heights[max(0, row-1):row+2, max(0, column-1):column+2]
                        goal = (current + float(neighbors.mean()) * TILE_SIZE) / 2
                    t.set_height(cx,cy,round((goal-current)*4))
                elif mode in ("water","dry"):
                    t.set_water(cx, cy, mode == "water", surface_offset=self.water_offset)
                    if mode == "water":
                        self.pathing.set_tile(cx,cy,PATH_WALK|PATH_BUILD,True)
                elif flags:
                    self.pathing.set_tile(cx,cy,flags,mode=="block")
        if refresh:
            self.refresh_ground()

    def pick_object(self):
        from ui.object_list_picker import ObjectListPickerDialog

        picker = ObjectListPickerDialog(self.db,self.kind.currentData(),work_dir=self.root,parent=self,multi=False)
        if picker.exec() == QDialog.DialogCode.Accepted:
            self.rawcode.setText(picker.selected())
            self.mode.setCurrentIndex(self.mode.findData("place"))

    def place_at(self,point):
        raw,kind = self.rawcode.text().strip(),self.kind.currentData()
        if self.db.get_object(kind,raw) is None:
            QMessageBox.warning(self,"Размещение","Выберите существующий объект нужного типа.")
            return
        x,y = self.world_point(point)
        files = self.units if kind in ("unit","item") else self.decoration
        try:
            entry = files.add(raw,x,y,self.terrain.height_at(x,y),self.angle.value(),
                              self.scale_value.value(),self.owner.currentData())
        except ValueError as exc:
            QMessageBox.warning(self,"Размещение",str(exc))
            return
        if files.unit_file:
            self.managed[entry.id] = kind
        self.selected = entry
        self.selection_label.setText(f"{entry.rawcode} · X {x:.0f} · Y {y:.0f}")
        self.refresh_placements()

    def select_at(self,point):
        def distance(entry):
            x,y = self.scene_point(*entry.xy)
            return (x-point.x())**2+(y-point.y())**2
        nearby = [entry for layer, files in (("units", self.units), ("doodads", self.decoration))
                  if self.visibility[layer].isChecked() for entry in files.entries if distance(entry)<1.5]
        self.select_entry(min(nearby,key=distance) if nearby else None)

    def select_entry(self, entry):
        self.selected = entry
        if self.selected:
            e = self.selected
            self.angle.setValue(e.angle % 360)
            self.scale_value.setValue(e.scale)
            owner = self.owner.findData(e.owner)
            if owner >= 0:
                self.owner.setCurrentIndex(owner)
            self.selection_label.setText(f"{e.rawcode} · запись {e.id}")
        else:
            self.selection_label.clear()
        self.refresh_placements()

    def editable_selection(self):
        e = self.selected
        if e is None:
            return None
        if e.unit_file and e.id not in self.managed:
            QMessageBox.information(self,"Размещение",
                "Этот объект создан исходным игровым скриптом карты. Здесь можно менять размещённые в Object Editor юниты и предметы.")
            return None
        return e

    def apply_selection(self):
        e = self.editable_selection()
        if e is None:
            return
        self.checkpoint()
        x,y = e.xy
        e.move(x,y,self.terrain.height_at(x,y),self.angle.value(),
               self.scale_value.value(),self.owner.currentData())
        self.refresh_placements()

    def remove_selection(self):
        e = self.editable_selection()
        if e is None:
            return
        self.checkpoint()
        if e.unit_file:
            self.units.entries.remove(e)
            self.managed.pop(e.id,None)
        else:
            self.decoration.entries.remove(e)
        self.selected = None
        self.selection_label.clear()
        self.refresh_placements()

    def reject(self):
        if self.past and QMessageBox.question(
                self, "Ландшафт", "Отменить несохранённые изменения ландшафта?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel
        ) != QMessageBox.StandardButton.Yes:
            return
        super().reject()

    def save(self):
        payloads = dict(zip(FILES,(self.terrain.encode(),self.pathing.encode(),
                                   self.decoration.encode(),self.units.encode())))
        if payloads[FILES[3]] != self.original[FILES[3]]:
            try:
                script,wct = update_placement_scripts(self.script or b"", self.wct,self.units.entries,self.managed)
            except ValueError as exc:
                QMessageBox.critical(self,"Сохранение ландшафта",str(exc))
                return
            payloads["war3map.j"] = script
            if wct is not None:
                payloads["war3map.wct"] = wct
        payloads.update(self.pending_assets)
        changes = {name:data for name,data in payloads.items() if self.read_optional(name)!=data}
        try:
            if any(self.read_optional(name)!=before for name,before in self.original.items()):
                raise ValueError("Файлы ландшафта изменились с момента открытия редактора.")
            if "war3map.j" in changes and (self.read_optional("war3map.j")!=self.script
                    or self.read_optional("war3map.wct")!=self.wct):
                raise ValueError("Скрипт карты изменился с момента открытия редактора.")
            self.session.write_terrain_files(changes)
        except (OSError,ValueError) as exc:
            QMessageBox.critical(self,"Сохранение ландшафта",str(exc))
            return
        self.original = {name: payloads[name] for name in FILES}
        self.script = payloads.get("war3map.j", self.script)
        self.wct = payloads.get("war3map.wct", self.wct)
        self.refresh_managed()
        self.pending_assets.clear()
        self.past.clear()
        self.future.clear()
        self.status.setText("Изменения применены к открытой карте" if changes else "Изменений нет")
        if changes:
            self.modified = True
            self.changesApplied.emit()
