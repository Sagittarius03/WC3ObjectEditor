"""Landscape editor for Warcraft III Classic maps."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic
import hashlib
import json
import math
import sqlite3
import re
import sys
import struct
import zlib
from uuid import uuid4
from core import portals
from core.decoration_tilt import TiltPlan, angles_for, variants
from ui.portal_settings import PortalSettings
from ui.terrain_library import TerrainLibrary
from ui.terrain_workshop import Workshop, layer_key, PAGE_ICONS, ui_icon
from core.landscape_tools import walkable_grid

import numpy as np

from PySide6.QtCore import (QAbstractListModel, QByteArray, QEvent, QItemSelection, QItemSelectionModel, QSignalBlocker,
                            QModelIndex, QObject, QPointF, QRect, QRectF, QRunnable, QSize, Qt, Signal, QSettings, QThreadPool, QTime, QTimer, Slot)
from PySide6.QtGui import QAction, QActionGroup, QColor, QImage, QIcon, QKeySequence, QPainter, QPainterPath, QPen, QPixmap, QPalette, QPolygonF
from PySide6.QtWidgets import (QApplication, QButtonGroup, QColorDialog, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QKeySequenceEdit,
    QFileDialog, QFormLayout, QGraphicsPixmapItem, QGraphicsScene, QGraphicsView, QHBoxLayout, QInputDialog,
    QGridLayout, QGroupBox, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QSpinBox, QProgressBar, QPlainTextEdit,
    QScrollArea, QSplitter, QTabWidget, QToolButton, QVBoxLayout, QWidget, QListView, QListWidget, QListWidgetItem,
    QTimeEdit, QToolBar, QSizePolicy, QLayout)
from PySide6.QtWidgets import QRubberBand
from PySide6.QtWidgets import QDockWidget, QMainWindow, QTabBar, QStylePainter, QStyleOptionTab, QStyle
from PySide6.QtWidgets import QAbstractItemView
from PySide6.QtSvg import QSvgRenderer

from core.mpq import MPQ, imported_minimaps
from core.scenario import slot_limit
from core.terrain import (FILES, PATH_BUILD, PATH_FLY, PATH_WALK, TILE_SIZE,
                          Pathing, Placement, Placements, Terrain, read_tile_catalog,
                          update_player_positions, update_start_locations)
from core.placement_script import synchronize_placements
from core.terrain_minimap import decoration_color, decoration_overlay, minimap_blp, minimap_icons
from importers.assemble_slk import parse_slk
from ui.model_preview import shared_assets
from ui.terrain_viewport import TerrainViewport, tile_heights
from utils.blp import decode_blp
from core.terrain_texture_cache import decode_terrain_texture


TILE_RULES = "evialTerrainRules.json"
PLAYER_COLORS = ("#ff1616", "#3264ff", "#20dbce", "#a642d1", "#ffed19",
                 "#ff8b21", "#36dc30", "#ed79b5", "#a5a5a5", "#9bcbff",
                 "#208941", "#95542e", "#9b0000", "#0000c3", "#00eaff",
                 "#be00fe", "#ebcd87", "#f8a48b", "#bfff80", "#dcb9eb",
                 "#282828", "#ebf0ff", "#00781e", "#a46f33")

START_RADIUS = 235 / TILE_SIZE


def start_marker_path(x, y):
    path = QPainterPath()
    for i in range(8):
        angle = i * math.pi / 4
        c, s = math.cos(angle), math.sin(angle)
        for j, (r, w) in enumerate(((1., 0), (1.48, -.43), (1.48, -.22),
                                    (START_RADIUS, -.22), (START_RADIUS, .22),
                                    (1.48, .22), (1.48, .43))):
            point = QPointF(x + c*r - s*w, y + s*r + c*w)
            if j:
                path.lineTo(point)
            else:
                path.moveTo(point)
        path.closeSubpath()
    return path


LAYER_FILE = "war3map.editorLayers.json"
GROUP_FILE = "war3map.editorGroups.json"


def group_key(entry):
    return f"{int(entry.unit_file)}:{entry.id}:{entry.rawcode}"


def rotate_xy(x, y, center, degrees):
    cx, cy = center
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return cx+(x-cx)*c-(y-cy)*s, cy+(x-cx)*s+(y-cy)*c


def moved_height(terrain, entry, origin, destination, z):
    # Legacy zero unit Z means ground level. Keep this sentinel across slopes.
    if (entry.unit_file and z == 0) or origin == destination:
        return z
    if hasattr(terrain, "object_surface"):
        return z + terrain.object_surface(entry, *destination) - terrain.object_surface(entry, *origin)
    return z + terrain.height_at(*destination) - terrain.height_at(*origin)


def selection_center(entries):
    return tuple(sum(entry.xy[i] for entry in entries)/len(entries) for i in range(2))


_ICON_PATHS = {
    "hills": "M2 19 9 5l5 9 3-5 5 10zM6 11l3 2 3-2",
    "brush": "M8 14 19 3l2 2L11 16M8 14c-6 0-2 5-6 6 6 2 10-1 9-4z",
    "rotate": "M20 10a8 8 0 1 0 0 5M20 4v6h-6",
    "scale": "M4 20 20 4M12 4h8v8M4 12v8h8",
    "pan": "M4 12h15m-6-6 6 6-6 6M5 5v14",
    "select": "M5 3v17l5-5 3 6 3-2-3-6 7-1z",
    "place": "M12 5v14M5 12h14",
    "replace": "M4 7h13l-3-3m6 13H7l3 3",
    "move": "M12 3v18M3 12h18m-9-9-3 3m3-3 3 3m-12 6 3-3m-3 3 3 3m9 6-3-3m3 3 3-3m6-9-3 3m3-3-3-3",
    "overview": "M3 4h8v7H3zM13 4h8v7h-8zM3 13h8v7H3zM13 13h8v7h-8z",
    "scene": "M12 3 21 8v8l-9 5-9-5V8zM3 8l9 5 9-5m-9 5v8",
    "fit": "M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5",
    "undo": "M9 14 4 9l5-5M4 9h10a6 6 0 0 1 0 12h-2",
    "redo": "m15 14 5-5-5-5m5 5H10a6 6 0 0 0 0 12h2",
    "view": "M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12zm10-3a3 3 0 1 0 0 6 3 3 0 0 0 0-6",
    "map": "M3 6 8 3l8 3 5-3v15l-5 3-8-3-5 3zm5-3v15m8-12v15",
    "pin": "M12 21s7-6.2 7-12a7 7 0 1 0-14 0c0 5.8 7 12 7 12zm0-9a3 3 0 1 0 0-6 3 3 0 0 0 0 6",
    "copy": "M8 8V4h12v12h-4M4 8h12v12H4z",
    "duplicate": "M8 8V4h12v12h-4M4 8h12v12H4zM10 14h5m-2.5-2.5v5",
    "paste": "M8 4h8l2 2h3v14H3V6h3zm1 0V2h6v2m-7 7h10m-5-5v10",
    "keyboard": "M3 6h18v12H3zM6 9h1m3 0h1m3 0h1m3 0h1M6 12h1m3 0h1m3 0h1m3 0h1M8 15h8",
    "raise": "M12 20V4m-6 6 6-6 6 6",
    "lower": "M12 4v16m-6-6 6 6 6-6",
    "flatten": "M4 12h16M7 8l-3 4 3 4m10-8 3 4-3 4",
    "smooth": "M3 14c3-8 5 8 9 0s6 3 9-4",
    "block": "M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z",
    "unblock": "M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6zM7 7l10 10",
    "water": "M12 3s7 8 7 12a7 7 0 1 1-14 0c0-4 7-12 7-12z",
    "dry": "M4 4l16 16M12 3s7 8 7 12a7 7 0 0 1-12 6",
    "apply": "m5 12 4 4L19 6",
    "close": "m6 6 12 12M18 6 6 18",
    "help": "M12 18h.01M9.5 9a2.5 2.5 0 1 1 4.2 1.8c-1.1.9-1.7 1.3-1.7 2.7M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18",
}


def _svg_icon(name: str, color: QColor) -> QIcon:
    path = _ICON_PATHS.get(name)
    if not path:
        return QIcon()
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" '
           f'viewBox="0 0 24 24"><path d="{path}" fill="none" '
           f'stroke="{color.name()}" stroke-width="1.8" stroke-linecap="round" '
           f'stroke-linejoin="round"/></svg>')
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pixmap = QPixmap(24, 24)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return QIcon(pixmap)


def _set_svg_icon(button, name: str):
    color = button.palette().color(QPalette.ColorRole.ButtonText)
    button.setIcon(_svg_icon(name, color))
    button.setIconSize(QSize(18, 18))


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
        self.previous_move_cell = None
        self.selection_start = None
        self.object_gesture = None
        self.last_gesture_update = 0.
        self.selection_modifiers = Qt.KeyboardModifier.NoModifier
        self.rubber_band = QRubberBand(QRubberBand.Shape.Rectangle, self.viewport())

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if (event.modifiers() & Qt.KeyboardModifier.ControlModifier and delta and
                (self.editor.selected_marks or self.editor.selected_mark in self.editor.marks)):
            self.editor.scale_object((1 if delta > 0 else -1) * .25 * max(1, abs(delta)//120))
            event.accept()
            return
        factor = 1.2 if delta > 0 else 1 / 1.2
        if 0.12 < self.transform().m11() * factor < 120:
            self.scale(factor, factor)
        event.accept()
        if self.editor.minimap is not None:
            self.editor.minimap.update()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.editor.mode.currentData() == "select":
            self.editor.select_at(self.mapToScene(event.position().toPoint()))
            self.editor.edit_selection()
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self.editor.mode.currentData() == "pan":
            position = self.mapToScene(event.position().toPoint())
            if self.sceneRect().contains(position):
                self.editor.viewport3d.navigate(position.x(), self.editor.terrain.height-1-position.y())
                if self.editor.views.isTabEnabled(0):
                    self.editor.views.setCurrentIndex(0)
                return
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.editor.mode.currentData() == "select":
            self.stroke = True
            self.selection_start = self.mapToScene(event.position().toPoint())
            self.selection_modifiers = event.modifiers()
            hit = self.editor.object_at(self.selection_start)
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self.object_gesture = self.editor.begin_object_gesture(hit, rotate=True)
            elif not event.modifiers() & Qt.KeyboardModifier.ShiftModifier and any(
                    item is hit for item in self.editor.selection):
                self.object_gesture = self.editor.begin_object_gesture(hit)
            if self.object_gesture is None:
                self.rubber_band.setGeometry(QRectF(event.position(), event.position()).toRect())
                self.rubber_band.show()
            return
        if event.button() == Qt.MouseButton.LeftButton and self.editor.mode.currentData() != "pan":
            self.stroke = True
            self.previous = None
            self.previous_move_cell = None
            mode = self.editor.mode.currentData()
            locked = (self.editor.lock_terrain_action.isChecked() and
                      mode not in ("select", "place", "move", "pan", "mark", "start"))
            if mode not in ("select", "mark", "place", "workshop", "start") and not locked:
                self.editor.checkpoint()
            self.use_brush(event)
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        point = self.mapToScene(event.position().toPoint())
        self.editor.show_location(point)
        if self.stroke and self.selection_start is not None:
            start = self.mapFromScene(self.selection_start)
            if self.object_gesture is not None:
                dx = event.position().x() - start.x()
                now = monotonic()
                dragged = (event.position().toPoint() - start).manhattanLength() > 4
                if now-self.last_gesture_update >= .028 and (dragged or self.object_gesture["changed"]):
                    self.last_gesture_update = now
                    self.editor.update_object_gesture(self.object_gesture,
                                                      point - self.selection_start, dx*.75)
                return
            self.rubber_band.setGeometry(QRect(start, event.position().toPoint()).normalized())
            return
        if self.stroke and self.editor.mode.currentData() not in ("select", "place", "mark", "start"):
            self.use_brush(event)
            return
        super().mouseMoveEvent(event)
        if self.editor.minimap is not None:
            self.editor.minimap.update()

    def mouseReleaseEvent(self, event):
        if self.stroke and event.button() == Qt.MouseButton.LeftButton:
            if self.selection_start is not None:
                end = self.mapToScene(event.position().toPoint())
                rect = QRectF(self.selection_start, end).normalized()
                modifiers = self.selection_modifiers
                if self.object_gesture is not None:
                    dx = self.mapFromScene(end).x() - self.mapFromScene(self.selection_start).x()
                    if self.object_gesture["changed"]:
                        self.editor.update_object_gesture(self.object_gesture,
                                                          end-self.selection_start, dx*.75)
                    elif self.object_gesture["rotate"]:
                        self.editor.face_object_gesture(self.object_gesture, end)
                    else:
                        self.editor.select_at(end)
                    self.editor.finish_object_gesture(self.object_gesture)
                    self.object_gesture = None
                elif (self.mapFromScene(end)-self.mapFromScene(self.selection_start)).manhattanLength() <= 5:
                    self.editor.select_at(end, additive=bool(modifiers & Qt.KeyboardModifier.ShiftModifier))
                else:
                    self.editor.select_rect(rect, additive=bool(modifiers & Qt.KeyboardModifier.ShiftModifier))
                self.selection_start = None
                self.rubber_band.hide()
            if self.editor.mode.currentData() == "workshop":
                self.editor.workshop.finish_stroke()
            self.stroke = False
            return
        super().mouseReleaseEvent(event)
        if self.editor.minimap is not None:
            self.editor.minimap.update()

    def use_brush(self, event):
        point = self.mapToScene(event.position().toPoint())
        if self.editor.mode.currentData() == "workshop":
            self.editor.workshop.point(self.editor.world_point(point), self.previous is None)
            self.previous = point
            return
        if self.editor.mode.currentData() == "move":
            x, y = self.editor.world_point(point)
            if self.editor.snap_grid.isChecked():
                step = self.editor.grid_size.value()
                key = round(x/step), round(y/step)
            else:
                key = round(x), round(y)
            if key != self.previous_move_cell:
                self.previous_move_cell = key
                self.editor.click_map(point)
            return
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
                if not tile & 64 and (tile & 15) < len(terrain.tiles):
                    sample = editor.tile_samples.get(terrain.tiles[tile & 15])
                    if sample is not None:
                        painter.drawImage(QRectF(x, row, 1, 1), sample)
                if editor.visibility["blight"].isChecked() and tile & 32:
                    painter.fillRect(QRectF(x, row, 1, 1), QColor(145, 52, 190, 75))
                if editor.visibility["boundary"].isChecked() and tile & 128:
                    painter.fillRect(QRectF(x, row, 1, 1), QColor(255, 90, 35, 90))
        painter.setOpacity(1.)
        if editor.visibility["grid"].isChecked():
            painter.setPen(QPen(QColor(164, 186, 201, 100), 0))
            left, right = max(0, math.floor(rect.left())), min(terrain.width-1, math.ceil(rect.right()))
            top, bottom = max(0, math.floor(rect.top())), min(terrain.height-1, math.ceil(rect.bottom()))
            for x in range(left, right+1):
                painter.drawLine(QPointF(x,top), QPointF(x,bottom))
            for y in range(top, bottom+1):
                painter.drawLine(QPointF(left,y), QPointF(right,y))


def placement_scale_control(value=1.):
    control = QDoubleSpinBox()
    control.setRange(-100000., 100000.)
    control.setDecimals(2)
    control.setSingleStep(10.)
    control.setSuffix(" %")
    control.setValue(value * 100 if math.isfinite(value) else 100.)
    return control


class QuickObjectEditDialog(QDialog):
    """Fast numeric editor for one placement or a selected group."""
    def __init__(self, editor, entries):
        super().__init__(editor)
        self.setWindowTitle("Быстрое редактирование объектов")
        self.setMinimumWidth(360)
        anchor = editor.selected if editor.selected in entries else entries[0]
        x, y = anchor.xy
        kind = editor._placement_kind(anchor)
        obj = editor.db.get_object(kind, anchor.rawcode)
        self.fields = {}
        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs)
        def page(title):
            widget = QWidget()
            tabs.addTab(widget, title)
            return QFormLayout(widget)
        form = page("Общие")
        self.extra = {}
        header = QLabel(obj.display_name if obj else anchor.rawcode)
        if obj and editor.icon_cache and obj.icon_path:
            icon = QLabel()
            def refresh_icon(*_):
                icon.setPixmap(editor.icon_cache.get(obj.icon_path).pixmap(32, 32))
            editor.icon_cache.signals.loaded.connect(refresh_icon)
            self.finished.connect(lambda _: editor.icon_cache.signals.loaded.disconnect(refresh_icon))
            refresh_icon()
            form.addRow(icon, header)
        else:
            form.addRow(header)
        if len(entries) > 1:
            note = QLabel(f"Изменённые параметры применятся к группе ({len(entries)} объектов).")
            note.setWordWrap(True)
            form.addRow(note)
        for key, label, value, limits, decimals in (
            ("x", "X", x, (-100000, 100000), 1),
            ("y", "Y", y, (-100000, 100000), 1),
            ("z", "Высота Z", anchor.z, (-100000, 100000), 1),
            ("angle", "Угол", anchor.angle % 360, (0, 360), 1),
        ):
            control = QDoubleSpinBox()
            control.setRange(*limits)
            control.setDecimals(decimals)
            control.setValue(value if math.isfinite(value) else 0.)
            self.fields[key] = control
            form.addRow(label, control)
        for axis, value in zip("xyz", anchor.scales):
            control = placement_scale_control(value)
            control.setEnabled(not anchor.unit_file or axis == "x")
            self.fields[f"scale_{axis}"] = control
            form.addRow(f"Масштаб {axis.upper()}", control)
        self.owner = QComboBox()
        self.owner.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.owner.setMinimumContentsLength(6)
        self.owner.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.owner.currentTextChanged.connect(self.owner.setToolTip)
        for index in range(editor.owner.count()):
            self.owner.addItem(editor.owner.itemText(index), editor.owner.itemData(index))
        owner_index = self.owner.findData(anchor.owner)
        if owner_index >= 0:
            self.owner.setCurrentIndex(owner_index)
        self.owner.setEnabled(any(entry.unit_file for entry in entries))
        self.owner.setToolTip("Владелец редактируется у юнитов и предметов.")
        form.addRow("Владелец", self.owner)
        self.fields["owner"] = self.owner
        self.variation = QSpinBox()
        self.variation.setRange(0, 255)
        self.variation.setValue(max(0, min(255, anchor.variation)))
        self.fields["variation"] = self.variation
        form.addRow("Вариация", self.variation)
        for key, (label, low, high, value) in anchor.quick_properties(kind).items():
            control = QSpinBox()
            control.setRange(low, high)
            control.setValue(value)
            self.fields[key] = control
            form.addRow(label, control)
        def pick_item():
            from ui.object_list_picker import ObjectListPickerDialog
            picker = ObjectListPickerDialog(editor.db,"item",work_dir=editor.root,parent=self,
                                            multi=False,icon_cache=editor.icon_cache)
            return picker.selected() if picker.exec() else None

        def item_label(raw):
            obj = editor.db.get_object("item",raw.decode("latin1")) if raw else None
            return obj.display_name if obj else (raw.decode("latin1") if raw else "Пусто")

        if kind == "unit":
            acquisition = QDoubleSpinBox()
            acquisition.setRange(-2,100000)
            acquisition.setValue(struct.unpack_from("<f",anchor.raw,anchor._unit_stats_offset()+4)[0])
            self.fields["acquisition"] = acquisition
            form.addRow("Дальность цели (−1 норма, −2 лагерь)",acquisition)
            inventory = page("Предметы")
            slots = dict(anchor.unit_list()[0])
            for slot in range(6):
                key = ("slot",slot)
                self.extra[key] = slots.get(slot)
                box = QHBoxLayout()
                button = QPushButton(item_label(slots.get(slot)))
                clear = QPushButton("×")
                def assign(raw, k=key, btn=button):
                    self.extra[k] = raw
                    btn.setText(item_label(raw))
                def choose(_, apply=assign):
                    item = pick_item()
                    if item:
                        apply(item.encode("ascii"))
                button.clicked.connect(choose)
                clear.clicked.connect(lambda _, apply=assign: apply(None))
                box.addWidget(button)
                box.addWidget(clear)
                inventory.addRow(f"Ячейка {slot+1}",box)
            skills = page("Способности")
            overrides = {raw.decode("latin1"):(active,level)
                         for raw,active,level in anchor.unit_list(True)[0]}
            ids = list(overrides)
            for field in ("uabi","uhab"):
                ids.extend(str(editor.db.effective_value(kind,anchor.rawcode,field) or "").split(","))
            for raw in dict.fromkeys(v.strip() for v in ids):
                if len(raw)!=4:
                    continue
                ability = editor.db.get_object("ability",raw)
                active,level = overrides.get(raw,(0,0))
                toggle = QCheckBox("Активна")
                toggle.setChecked(bool(active))
                if ability and editor.icon_cache and ability.icon_path:
                    toggle.setIcon(editor.icon_cache.get(ability.icon_path))
                rank = QSpinBox()
                rank.setRange(0,max(100,level))
                rank.setValue(level)
                box = QHBoxLayout()
                box.addWidget(toggle)
                box.addWidget(rank)
                skills.addRow(ability.display_name if ability else raw,box)
                key = ("ability",raw)
                self.extra[key] = (bool(active),level)
                def change(_, k=key, check=toggle, spin=rank):
                    self.extra[k] = (check.isChecked(),spin.value())
                toggle.toggled.connect(change)
                rank.valueChanged.connect(change)
        if kind in ("unit","destructable"):
            drops = page("Добыча")
            table,groups,_ = anchor.drop_settings()
            source = QComboBox()
            source.addItem("Нет",-1)
            source.addItem("Свой набор",-2)
            for number,name in editor.db._db.execute(
                    "SELECT table_number,name FROM map_random_table WHERE kind='item' ORDER BY table_number"):
                source.addItem(name or str(number),number)
            if table>=0 and source.findData(table)<0:
                source.addItem(str(table),table)
            source.setCurrentIndex(source.findData(table if table>=0 else -2 if groups else -1))
            drops.addRow("Источник",source)
            items = QListWidget()
            drops.addRow(items)
            def rebuild():
                items.clear()
                for group,rows in enumerate(groups):
                    for index,(raw,chance) in enumerate(rows):
                        item = QListWidgetItem(f"{group+1}. {item_label(raw)} · {chance}%")
                        item.setData(Qt.UserRole,(group,index))
                        items.addItem(item)
                mode = source.currentData()
                self.extra["drops"] = (max(-1,mode),tuple(tuple(row) for row in groups) if mode==-2 else ())
            def add_drop():
                raw = pick_item()
                if not raw:
                    return
                group,ok = QInputDialog.getInt(self,"Добыча","Номер набора",1,1,len(groups)+1)
                if ok:
                    chance,ok = QInputDialog.getInt(self,"Добыча","Вероятность, %",100,1,100)
                if ok:
                    if group>len(groups):
                        groups.append([])
                    groups[group-1].append((raw.encode("ascii"),chance))
                    source.setCurrentIndex(source.findData(-2))
                    rebuild()
            def remove_drop():
                if items.currentItem():
                    g,i = items.currentItem().data(Qt.UserRole)
                    del groups[g][i]
                    if not groups[g]:
                        del groups[g]
                    rebuild()
            add = QPushButton("Добавить предмет")
            remove = QPushButton("Убрать")
            add.clicked.connect(add_drop)
            remove.clicked.connect(remove_drop)
            drops.addRow(add,remove)
            source.currentIndexChanged.connect(lambda _: rebuild())
            rebuild()
        details = QPlainTextEdit()
        details.setReadOnly(True)

        lines = []
        for field in editor.db.list_metadata(kind):
            if field.category_id_int in (2, 9, 13):
                value = editor.db.effective_value(kind, anchor.rawcode, field.field_id,
                                                  level=anchor.variation+1 if field.repeat_val else None)
                if value is not None:
                    lines.append(f"{field.display_name or field.field_name}: {value}")
        details.setPlainText("\n".join(lines))
        tabs.addTab(details,"Графика и пути")
        self.portal = None
        if len(entries) == 1 and kind == "unit" and (
                "Awrp" in portals.abilities(editor.db, anchor.rawcode) or str(anchor.id) in editor.portals["rules"]):
            self.portal = PortalSettings(editor, anchor, self)
            tabs.addTab(self.portal, "Телепортация")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        jump = buttons.addButton("Редактор объекта",QDialogButtonBox.ButtonRole.ActionRole)
        _set_svg_icon(jump,"view")
        def open_definition():
            self.accept()
            QTimer.singleShot(0, editor, editor.focus_object_definition)
        jump.clicked.connect(open_definition)
        layout.addWidget(buttons)
        self.initial_values = self.values()

    def values(self):
        return {key: (control.currentData() if key == "owner"
                      else control.value() / 100 if key.startswith("scale_") else control.value())
                for key, control in self.fields.items()} | self.extra


class _PathSignals(QObject):
    ready = Signal(int, object, object)


class _ObjectPathsJob(QRunnable):
    def __init__(self, generation, size, groups, masks, assets):
        super().__init__()
        self.generation, self.size, self.groups = generation, size, groups
        self.masks, self.assets = dict(masks), assets
        self.signals = _PathSignals()

    def run(self):
        from io import BytesIO
        from PIL import Image
        grid = np.zeros(self.size, np.uint8)
        decks = {}
        for (path, rotation), centers in self.groups.items():
            if path not in self.masks:
                mask = None
                try:
                    data = self.assets.texture(path, (None,None,None), Event())
                    if data:
                        if data.startswith((b"BLP1",b"BLP2")):
                            bitmap = decode_blp(data)
                            rgb = np.frombuffer(bitmap.rgba,np.uint8).reshape(bitmap.height,bitmap.width,4)[::-1]
                        else:
                            with Image.open(BytesIO(data)) as image:
                                rgb = np.asarray(image.convert("RGB"))[::-1]
                        mask = ((rgb[:,:,0] > 127)*PATH_WALK |
                                (rgb[:,:,1] > 127)*PATH_FLY |
                                (rgb[:,:,2] > 127)*PATH_BUILD).astype(np.uint8)
                except (ValueError, OSError, RuntimeError):
                    pass
                self.masks[path] = mask
            mask = self.masks[path]
            if mask is None:
                continue
            mask = np.rot90(mask, -rotation)
            h,w = mask.shape
            for cx,cy,deck in centers:
                x,y = cx-w//2,cy-h//2
                l,b = max(0,x),max(0,y)
                r,t = min(grid.shape[1],x+w),min(grid.shape[0],y+h)
                if r>l and t>b:
                    grid[b:t,l:r] |= mask[b-y:t-y,l-x:r-x]
                    if deck is not None:
                        for row, col in np.argwhere(mask == PATH_BUILD):
                            cell = x + int(col), y + int(row)
                            decks[cell] = max(deck, decks.get(cell, -math.inf))
        self.signals.ready.emit(self.generation, (grid, decks), self.masks)


class _OverviewSignals(QObject):
    finished = Signal(QImage, str)


class _OverviewJob(QRunnable):
    def __init__(self, width, height, points, palette, water_offset, lighting,
                 water, terrain_visible, path_data, blight=True):
        super().__init__()
        self.args = (width, height, points, palette, water_offset, lighting,
                     water, terrain_visible, path_data, blight)
        self.signals = _OverviewSignals()

    def run(self):
        try:
            image = self.make_image(*self.args)
        except Exception as error:
            self.signals.finished.emit(QImage(), str(error))
        else:
            self.signals.finished.emit(image, "")

    @staticmethod
    def make_image(width, height, points_data, palette, water_offset, lighting,
                   water, terrain_visible, path_data, blight=True):
        points = np.frombuffer(points_data,dtype=np.uint8).reshape(height,width,7)
        ids = points[:-1,:-1,4] & 15
        picture = palette[ids].astype(np.float32)
        if blight:
            mask = (points[:-1, :-1, 4] & 32) != 0
            picture[mask] = picture[mask] * .28 + np.array([46, 31, 49])
        levels = (points[:,:,0].astype(np.int32) + points[:,:,1].astype(np.int32)*256
                  + (points[:,:,6] & 15).astype(np.int32)*512)
        relief = (levels[1:,:-1]-levels[:-1,:-1] + levels[:-1,:-1]-levels[:-1,1:]) / 900.
        if lighting:
            picture *= np.clip(1. + relief[:,:,None],.60,1.4)
        water_raw = (points[..., 2].astype(np.int32) + 256 * points[..., 3].astype(np.int32)) & 0x3fff
        water_height = (water_raw - 8192) / (4 * TILE_SIZE) + water_offset
        wet = ((points[:-1,:-1,4] & 64) != 0) & (water_height[:-1,:-1] > tile_heights(points)[:-1,:-1])
        if not water:
            wet.fill(False)
        if not terrain_visible:
            picture[:] = (25, 33, 45)
            wet.fill(False)
        depth = np.maximum(0., water_height[:-1,:-1] - tile_heights(points)[:-1,:-1])
        deep = np.clip(depth / .48, 0., 1.)
        water_color = np.empty((*deep.shape, 3), dtype=np.float32)
        water_color[..., 0] = 51. - 20.*deep
        water_color[..., 1] = 99. - 42.*deep
        water_color[..., 2] = 132. + 58.*deep
        picture[wet] = picture[wet]*.12 + water_color[wet]*.88
        if path_data is not None:
            path = np.frombuffer(path_data,dtype=np.uint8).reshape(height-1,4,width-1,4)
            bits = np.bitwise_or.reduce(np.bitwise_or.reduce(path,axis=3),axis=1)
            for flag,color in ((PATH_WALK,[238,60,92]),(PATH_FLY,[65,175,240]),(PATH_BUILD,[248,183,60]), (1,[25,238,135])):
                mask = bits & flag != 0
                picture[mask] = picture[mask]*.66 + np.array(color)*.34
        pixel = np.ascontiguousarray(np.clip(picture[::-1],0,255).astype(np.uint8))
        return QImage(pixel.data,width-1,height-1,pixel.strides[0], QImage.Format.Format_RGB888).copy()


class MiniMap(QWidget):
    """Clickable overview of the map and the active camera footprint."""
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.setMinimumSize(180, 170)
        self.setMaximumHeight(260)
        self.setMouseTracking(True)
        self._drag_position = None
        self._drag_timer = QTimer(self)
        self._drag_timer.setSingleShot(True)
        self._drag_timer.setInterval(33)
        self._drag_timer.timeout.connect(self._flush_drag)
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#101821"))
        pixmap = self.editor.ground.pixmap() if hasattr(self.editor, "ground") else QPixmap()
        bounds = self.rect().adjusted(4, 4, -4, -4)
        if not pixmap.isNull():
            target = QRectF(bounds)
            source = QRectF(pixmap.rect())
            source_size = source.size()
            scale = min(target.width()/source_size.width(), target.height()/source_size.height())
            target.setSize(source_size * scale)
            target.moveCenter(QPointF(bounds.center()))
            painter.drawPixmap(target, pixmap, source)
            overlay = self.editor.minimap_overlay()
            painter.drawImage(target, overlay, QRectF(overlay.rect()))
            sx, sy = target.width()/source.width(), target.height()/source.height()
            editor = self.editor
            painter.setClipRect(target)
            painter.setPen(Qt.PenStyle.NoPen)
            for entry in editor.units.entries:
                if entry.rawcode == "sloc" and 0 <= entry.owner < len(PLAYER_COLORS):
                    x, y = editor.scene_point(*entry.xy)
                    painter.setBrush(QColor(PLAYER_COLORS[entry.owner]))
                    painter.drawRect(QRectF(target.left()+x*sx-3, target.top()+y*sy-3, 6, 6))
            if editor.marks_visible:
                for mark in editor.marks.values():
                    x, y = editor.scene_point(mark["x"], mark["y"])
                    color = QColor(mark["color"])
                    radius = float(mark.get("radius", 0)) / TILE_SIZE
                    if radius > 0:
                        area_color = QColor(color)
                        area_color.setAlpha(35)
                        painter.setBrush(area_color)
                        painter.setPen(QPen(color, 1))
                        painter.drawEllipse(QPointF(target.left()+x*sx, target.top()+y*sy),
                                            radius*sx, radius*sy)
                    painter.setPen(QPen(QColor("#14191f"), 1))
                    painter.setBrush(QColor(mark["color"]))
                    center = QPointF(target.left()+x*sx, target.top()+y*sy)
                    painter.drawPolygon(QPolygonF([center+QPointF(0, 5), center+QPointF(-4, -1),
                                                   center+QPointF(-4, -4), center+QPointF(0, -8),
                                                   center+QPointF(4, -4), center+QPointF(4, -1)]))
            painter.setPen(QPen(QColor("#ffe08a"), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if editor.views.currentIndex() == 0:
                viewport = editor.viewport3d
                if viewport.view_bounds:
                    painter.drawPolygon(QPolygonF([
                        QPointF(target.left()+x*sx,
                                target.top()+(editor.terrain.height-1-y)*sy)
                        for x, y in viewport.view_bounds]))
                    return
                if viewport.area is None:
                    return
                left, bottom, right, top = viewport.area
                view = QRectF(left, editor.terrain.height-1-top, right-left, top-bottom)
            else:
                view = editor.canvas.mapToScene(editor.canvas.viewport().rect()).boundingRect()
            painter.drawRect(QRectF(target.left()+view.left()*sx, target.top()+view.top()*sy,
                                    view.width()*sx, view.height()*sy))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._navigate(event.position())

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._drag_position = event.position()
            if not self._drag_timer.isActive():
                self._drag_timer.start()

    def _flush_drag(self):
        if self._drag_position is not None:
            self._navigate(self._drag_position)
            self._drag_position = None

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._drag_position is not None:
            self._drag_timer.stop()
            self._drag_position = event.position()
            self._flush_drag()

    def wheelEvent(self, event):
        if event.angleDelta().y():
            self.zoom(1/1.2 if event.angleDelta().y() > 0 else 1.2)
        event.accept()

    def zoom(self, factor):
        if self.editor.views.currentIndex() == 0:
            self.editor.viewport3d.bridge.zoom.emit(factor)
        elif .12 < self.editor.canvas.transform().m11()/factor < 120:
            self.editor.canvas.scale(1/factor, 1/factor)
        self.update()

    def _navigate(self, position):
        pixmap = self.editor.ground.pixmap()
        if pixmap.isNull():
            return
        bounds = self.rect().adjusted(4, 4, -4, -4)
        source = QRectF(pixmap.rect())
        scale = min(bounds.width()/source.width(), bounds.height()/source.height())
        width, height = source.width()*scale, source.height()*scale
        left, top = bounds.center().x()-width/2, bounds.center().y()-height/2
        x = max(0., min(source.width(), (position.x()-left)/scale))
        y = max(0., min(source.height(), (position.y()-top)/scale))
        if self.editor.views.currentIndex() == 0:
            self.editor.viewport3d.navigate(x, self.editor.terrain.height-1-y, reset_zoom=False)
        else:
            self.editor.canvas.centerOn(x, y)
        self.update()


class PlacedObjectListModel(QAbstractListModel):
    def __init__(self, parent):
        super().__init__(parent)
        self.rows = []
        self.loading = False
        self.row_by_entry = {}

    def replace_rows(self, rows, *, loading=False):
        self.beginResetModel()
        self.rows = rows
        self.loading = loading
        self.row_by_entry = {id(entry): index for index, (_, _, entry) in enumerate(rows)}
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else (1 if self.loading else len(self.rows))

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        if self.loading:
            return "Загрузка списка объектов…" if role == Qt.ItemDataRole.DisplayRole else None
        kind, name, entry = self.rows[index.row()]
        if role == Qt.DecorationRole:
            editor = self.parent()
            if editor.icon_cache:
                path = editor._placed_icons.get((kind,entry.rawcode))
                if path:
                    return editor.icon_cache.get(path)
            return editor._kind_icons.get(kind)
        if role == Qt.ItemDataRole.DisplayRole:
            return f"{name} ({entry.rawcode}) · {kind} · #{entry.id}"
        if role == Qt.ItemDataRole.UserRole:
            return entry
        return None


class TerrainEditorDialog(QDialog):
    changesApplied = Signal()
    variantsCreated = Signal()
    CAMERA_HINT = "Alt — игнорировать проходимость · ЛКМ — инструмент · Shift+ЛКМ — добавить к выделению · Ctrl+ЛКМ — повернуть объекты · ПКМ — сдвиг камеры · Ctrl+ПКМ — поворот камеры · колесо — масштаб · Ctrl+колесо — радиус метки (или дальность камеры) · Home/End — масштаб X/Y · PgUp/PgDown — масштаб Z · Ctrl+PgUp/PgDown — высота декораций"

    def __init__(self, session, db, game_archives, parent=None, *, icon_cache=None):
        # A native owner makes Windows minimize this window with the main editor.
        # Keep the editor reference only for navigating to object definitions;
        # MainWindow._tool_windows manages this independent window's lifetime.
        super().__init__(None)
        self._object_editor = parent
        self._path_files = {}
        self._decks = {}
        self._walkable = {}
        self._moving_paths = None
        self._decoration_helpers = {}
        self._path_profiles = {}
        self._placement_rules = {}
        self._radii = {}
        self._placement_error = ""
        self._valid_types = {}
        self._object_paths = None
        self._paths_generation = 0
        self._paths_busy = False
        self.icon_cache = icon_cache
        self.session, self.db = session, db
        self.root = session.extracted_dir
        try:
            margins = json.loads(db.get_map_info().get("unplayable") or "null")
        except (TypeError, ValueError, AttributeError):
            margins = None
        self.playable_margins = margins if (isinstance(margins, list) and len(margins) == 4
                                             and all(isinstance(n, int) and n >= 0 for n in margins)) else [0]*4
        prepared = getattr(session, "_terrain_preloaded", None)
        self.water_art = prepared.get("water_art") if isinstance(prepared, dict) else None
        if isinstance(prepared, dict) and "terrain" in prepared:
            (self.original, self.terrain, self.pathing,
             self.decoration, self.units) = prepared["terrain"]
            self.catalog = prepared.get("catalog", {})
            self.water_offset = prepared.get("water_offset", -.7)
            self._preloaded_tile_decodes = prepared.get("tile_decodes", {})
            # Keep the parsed terrain and decoded atlases on the map session.
            # The dialog is disposable, but reopening it should not repeat the
            # expensive MPQ reads and texture decoding.
            self._preloaded_state = prepared
        else:
            self.original = {name: (self.root / name).read_bytes() for name in FILES}
            self.terrain = Terrain(self.original[FILES[0]])
            self.pathing = Pathing(self.original[FILES[1]], self.terrain)
            self.decoration = Placements(self.original[FILES[2]], False)
            self.units = Placements(self.original[FILES[3]], True)
            self.catalog = None
            self.water_offset = None
            self._preloaded_tile_decodes = {}
            self._preloaded_state = None
        self.terrain.recover_missing_blight(self.pathing)
        self.start_player = None
        self.script = self.read_optional("war3map.j")
        self.wct = self.read_optional("war3map.wct")
        self.wtg = self.read_optional("war3map.wtg")
        self.portals = portals.read_config(self.read_optional(portals.FILE))
        self.portal_pick = None
        self.managed = {}  # New placements since the last Apply, including reused IDs.
        self.archives = [Path(path) for path in game_archives]
        if not self.archives:
            game = Path(r"D:\Games\Warcraft III")
            self.archives = [game / name for name in ("war3patch.mpq", "war3x.mpq", "war3.mpq")
                             if (game / name).is_file()]
        self.assets = shared_assets(self.root, self.archives)
        if self.catalog is None:
            self.catalog = self.load_catalog()
        if self.water_offset is None:
            self.water_offset = self.load_water_offset()
        self.pending_assets = {}
        self._placement_kind_cache = {}
        self._placed_name_cache = {}
        self.colors = {}
        self.tile_samples = {}
        self.tile_atlases = {}
        self.past, self.future = [], []
        self.selected = None
        self.selection = []
        self._selection_baseline = None
        self._object_clipboard = []
        self._clipboard_grouped = False
        self.last_location = ((self.terrain.width-1)/2, (self.terrain.height-1)/2)
        self._stroke_height = None
        self._flatten_tiles = {}
        self.modified = False
        self._minimap_objects = None
        self._overview_dirty = False
        self._overview_running = False
        self._overview_ready = False
        self._scene_ready = False
        self._overview_timer = QTimer(self)
        self._overview_timer.setInterval(25)
        self._overview_timer.setSingleShot(True)
        self._overview_timer.timeout.connect(self._start_overview)
        self.placements_2d_dirty = True
        self.setWindowTitle("Ландшафт карты")
        self._ui_settings = QSettings("wc3tools", "map_editor")
        self._load_marks()
        self.axis_mode = ""
        self._placed_icons = {}
        self._kind_icons = {kind:_svg_icon(icon,QColor("#b0c8e5")) for kind,icon in
                            (("unit","pin"),("item","place"),("doodad","scene"),("destructable","block"))}
        try:
            groups = json.loads(self.read_optional(GROUP_FILE) or b"[]")
            self.groups = [frozenset(g) for g in groups if isinstance(g,list) and len(g)>1]
        except (ValueError,TypeError):
            self.groups = []
        from core.regions import read_regions
        regions_path = self.session.extracted_dir / "war3map.w3r"
        self.region_version, self.regions = read_regions(regions_path.read_bytes() if regions_path.is_file() else b"")
        self.selected_region = None
        self.marks_visible = self._ui_settings.value(
            self._bookmark_setting_key() + "/visible", True, type=bool)
        layers = json.loads(self.read_optional(LAYER_FILE) or b"{}")
        self.layers = layers.get("layers", {})
        self.layer_members = layers.get("members", {})
        self.workshop = None
        self.make_ui()
        area = (parent.screen() if parent else self.screen()).availableGeometry()
        width = min(1210, area.width() - 24)
        self._update_minimap_layout(width)
        self.resize(width, min(800, area.height() - 56))
        self.refresh_palette()
        self.refresh_scene()
        self._make_loading_overlay()
        self.viewport3d.initialProgress.connect(self._update_loading_progress)
        self.viewport3d.initialReady.connect(self._scene_finished)
        self._object_revision = self.db.revision()
        self._object_refresh_timer = QTimer(self)
        self._object_refresh_timer.setInterval(350)
        self._object_refresh_timer.timeout.connect(self._refresh_object_definitions)

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh_object_definitions()
        self._object_refresh_timer.start()
        self._loading_overlay.setGeometry(self.rect())
        if self._loading_overlay.isVisible():
            self._loading_overlay.raise_()
            self._loading_overlay.setFocus()
        self.viewport3d.activate(self.views.currentIndex() == 0)
        if self.views.currentIndex() == 1:
            QTimer.singleShot(0, self.fit)

    def hideEvent(self, event):
        self._object_refresh_timer.stop()
        super().hideEvent(event)

    def _refresh_object_definitions(self):
        revision = self.db.revision()
        if revision[1] or revision == self._object_revision:
            return
        self._object_revision = revision
        self._placement_kind_cache.clear()
        self._decoration_helpers.clear()
        self._placed_name_cache.clear()
        self._placed_icons.clear()
        self._valid_types.clear()
        self._path_profiles.clear()
        self._walkable.clear()
        self._placement_rules.clear()
        self._radii.clear()
        self.viewport3d.descriptions.clear()
        self.viewport3d.description_variants.clear()
        self.library.reload()
        self._update_object_summary()
        self.refresh_placements()

    def read_optional(self, name):
        path = self.root / name
        return path.read_bytes() if path.is_file() else None

    def _make_loading_overlay(self):
        self._loading_overlay = QWidget(self)
        self._loading_overlay.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._loading_overlay.setStyleSheet("background:#101216;")
        layout = QVBoxLayout(self._loading_overlay)
        layout.setContentsMargins(36, 36, 36, 36)
        layout.addStretch(1)
        self._loading_label = QLabel("Загрузка ландшафта и моделей объектов…")
        self._loading_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._loading_label)
        self._loading_bar = QProgressBar()
        self._loading_bar.setRange(0, 0)
        layout.addWidget(self._loading_bar)
        layout.addStretch(1)
        self._loading_overlay.setGeometry(self.rect())
        self._loading_overlay.show()
        self._loading_overlay.raise_()
        self._loading_overlay.setFocus()

    def _update_loading_progress(self, loaded, total):
        if total:
            self._loading_label.setText(f"Загрузка моделей и текстур карты: {loaded} из {total}…")
            self._loading_bar.setRange(0, total)
            self._loading_bar.setValue(loaded)
        else:
            self._loading_label.setText("Отрисовка ландшафта…")
            self._loading_bar.setRange(0, 0)

    def _scene_finished(self):
        self._scene_ready = True
        self._finish_initial_loading()

    def _finish_initial_loading(self):
        if (not self._scene_ready or (self.views.currentIndex() == 1 and not self._overview_ready)
                or self._loading_overlay.isHidden()):
            return
        self._loading_bar.setValue(self._loading_bar.maximum())
        self._loading_overlay.hide()
        self.views.setFocus()
        if self.views.currentIndex() == 0:
            QTimer.singleShot(0, self.viewport3d, self.viewport3d.repaint_scene)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "hint"):
            self.hint.setVisible(event.size().width() >= 1040)
            compact = event.size().width() < 940
            self.minimap_scroll.setMaximumWidth(195 if compact else 280)
            self._update_minimap_layout(event.size().width())
            self.actions_toolbar.setToolButtonStyle(
                Qt.ToolButtonStyle.ToolButtonIconOnly if compact
                else Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            if compact != getattr(self, "_compact_layout", None):
                self._compact_layout = compact
                if compact:
                    dock = self.tool_docks["Объекты"]
                    self.panel_host.resizeDocks([dock], [270], Qt.Orientation.Horizontal)
        if hasattr(self, "_loading_overlay") and self._loading_overlay.isVisible():
            self._loading_overlay.setGeometry(self.rect())
            self._loading_overlay.raise_()

    def _update_minimap_layout(self, width):
        narrow = width < 800
        if narrow == getattr(self, "_narrow_layout", False):
            return
        self._narrow_layout = narrow
        if narrow and not self.minimap_scroll.isHidden():
            self.minimap_scroll.hide()
            self._minimap_hidden_for_width = True
        elif not narrow and getattr(self, "_minimap_hidden_for_width", False):
            self.minimap_scroll.show()
            self._minimap_hidden_for_width = False

    def load_catalog(self):
        catalog = {}
        with TemporaryDirectory(prefix="terrain_catalog_", dir=self.session.work_dir) as tmp:
            for game in reversed(self.assets.archives):
                try:
                    with MPQ(game) as archive:
                        path = archive._extract_via_mpyq(r"TerrainArt\Terrain.slk", Path(tmp), verbose=False)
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
                            table = mpq._extract_via_mpyq(r"TerrainArt\Water.slk", Path(tmp), verbose=False)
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
        root.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.setMinimumSize(550, 320)
        actions = self.actions_toolbar = QToolBar(self)
        actions.setStyleSheet("QToolButton:checked { background:#154f95; color:white; border:1px solid #3986d9; }")
        actions.setMovable(False)
        actions.setFloatable(False)
        actions.setIconSize(QSize(18, 18))
        actions.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        actions.setMinimumHeight(40)

        def add_action(label, icon_name, callback):
            action = QAction(_svg_icon(
                icon_name, actions.palette().color(QPalette.ColorRole.ButtonText)), label, self)
            action.triggered.connect(lambda _checked=False, fn=callback: fn())
            actions.addAction(action)
            return action

        self.mode = QComboBox()
        for label, key in (("Навигация", "pan"), ("Покрытие", "tile"),
                           ("Поднять", "raise"), ("Опустить", "lower"),
                           ("Выровнять", "flatten"), ("Сгладить", "smooth"),
                           ("Вода", "water"), ("Убрать воду", "dry"),
                           ("Добавить порчу", "blight"), ("Убрать порчу", "clear_blight"),
                           ("Граница", "boundary"), ("Убрать границу", "clear_boundary"),
                           ("Блокировать проход", "block"), ("Снять блокировку", "unblock"),
                           ("Разместить объект", "place"), ("Выбрать объект", "select"),
                           ("Начальная позиция игрока", "start"),
                           ("Мастер расстановки", "workshop"), ("Переместить выбранный", "move"), ("Поставить метку", "mark")):
            self.mode.addItem(label, key)
        self.mode.currentIndexChanged.connect(
            lambda: self.canvas.setDragMode(QGraphicsView.DragMode.ScrollHandDrag
                if self.mode.currentData() == "pan" else QGraphicsView.DragMode.NoDrag))
        self.mode.hide()
        self._setup_placement_escape()
        for tool, label in (("pan", "Навигация"), ("select", "Выбор"),
                            ("move", "Переместить"), ("place", "Разместить")):
            action = add_action(label, tool, lambda key=tool:
                                self.pick_object() if key == "place" and not self.rawcode.text()
                                else self.set_tool(key))
            action.setCheckable(True)
            action.setChecked(self.mode.currentData() == tool)
            self.mode.currentIndexChanged.connect(
                lambda _, item=action, key=tool: item.setChecked(self.mode.currentData() == key))
            action.triggered.connect(
                lambda _, item=action, key=tool: item.setChecked(self.mode.currentData() == key))
        actions.addSeparator()
        if hasattr(self.parent(), "_open_scene"):
            from ui.trigger_icons import icon as scene_icon
            montage = actions.addAction(scene_icon("scene"), "Монтаж")
            montage.setToolTip("Открыть катсцену по применённой расстановке карты")
            montage.triggered.connect(self.parent()._open_scene)
        add_action("Вся карта", "fit", self.fit)
        add_action("Отменить", "undo", self.undo)
        add_action("Повторить", "redo", self.redo)
        self.view_menu = QMenu("Вид", self)
        self.view_menu.setIcon(_svg_icon("view", actions.palette().color(QPalette.ColorRole.ButtonText)))
        actions.addAction(self.view_menu.menuAction())
        actions.addSeparator()
        self.view_menu.addAction("Миникарта…", self.open_minimap)
        add_action("Поставить метку", "pin", lambda: self.set_tool("mark"))
        self.view_menu.addAction("Метки карты…", self.open_bookmarks)
        self.view_menu.addAction("Области карты…", self.open_regions)
        self.help_menu = QMenu("Клавиши", self)
        self.help_menu.setIcon(_svg_icon("keyboard", actions.palette().color(QPalette.ColorRole.ButtonText)))
        actions.addAction(self.help_menu.menuAction())
        for menu in (self.view_menu, self.help_menu):
            actions.widgetForAction(menu.menuAction()).setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        root.addWidget(actions)
        self.panel_host = QMainWindow(self)
        # QMainWindow defaults to a top-level window even with a parent;
        # embed it as a normal child so the scene and docks stay in this dialog.
        self.panel_host.setWindowFlags(Qt.WindowType.Widget)
        self.panel_host.setDockOptions(QMainWindow.DockOption.AllowTabbedDocks |
                                       QMainWindow.DockOption.AllowNestedDocks |
                                       QMainWindow.DockOption.AnimatedDocks)
        self.canvas = TerrainCanvas(self)
        self.views = QTabWidget()
        self.views.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.views.setMinimumWidth(185)
        self.viewport3d = TerrainViewport(self)
        self.views.addTab(self.viewport3d, "3D-сцена")
        self.views.addTab(self.canvas, "Обзор карты")
        self.views.currentChanged.connect(self.change_view)
        self.viewport3d.failed.connect(self.status_3d_error)
        workspace = QWidget()
        workspace_layout = QHBoxLayout(workspace)
        workspace_layout.setContentsMargins(0, 0, 0, 0)
        self.minimap_panel = QGroupBox("Миникарта")
        minimap_layout = QVBoxLayout(self.minimap_panel)
        self.minimap = MiniMap(self)
        minimap_layout.addWidget(self.minimap)
        camera_buttons = QHBoxLayout()
        for label, text, factor in (("−", "Отдалить", 1.2), ("+", "Приблизить", 1/1.2)):
            button = QPushButton(label)
            button.setToolTip(text)
            button.setAccessibleName(text)
            button.clicked.connect(lambda _checked=False, step=factor: self.minimap.zoom(step))
            camera_buttons.addWidget(button)
        minimap_layout.addLayout(camera_buttons)
        time_layout = QHBoxLayout()
        time_label = QLabel("Время суток")
        self.preview_time = QTimeEdit(QTime(12, 0), self.minimap_panel)
        self.preview_time.setDisplayFormat("HH:mm")
        time_label.setBuddy(self.preview_time)
        time_menu = QMenu(self.preview_time)
        for label, hour in (("Рассвет", 6), ("Полдень", 12), ("Закат", 18), ("Полночь", 0)):
            time_menu.addAction(label, lambda h=hour: self.preview_time.setTime(QTime(h, 0)))
        presets = QToolButton()
        presets.setText("▾")
        presets.setToolTip("Выбрать время суток")
        presets.setAccessibleName("Выбрать время суток")
        presets.setMenu(time_menu)
        presets.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        time_layout.addWidget(time_label)
        time_layout.addWidget(self.preview_time, 1)
        time_layout.addWidget(presets)
        minimap_layout.addLayout(time_layout)
        self.preview_time.timeChanged.connect(self.viewport3d.send_controls)

        side_lists = QSplitter(Qt.Orientation.Vertical)
        side_lists.setChildrenCollapsible(False)
        self.placed_panel = QGroupBox("Объекты на карте")
        placed_layout = QVBoxLayout(self.placed_panel)
        placed_layout.setContentsMargins(6, 8, 6, 6)
        side_lists.addWidget(self.placed_panel)
        self.mark_panel = QGroupBox("Метки карты")
        mark_layout = QVBoxLayout(self.mark_panel)
        mark_layout.setContentsMargins(6, 8, 6, 6)
        self.marks_visibility = QCheckBox("Показывать метки")
        self.marks_visibility.setChecked(self.marks_visible)
        self.marks_visibility.toggled.connect(self.set_marks_visible)
        mark_layout.addWidget(self.marks_visibility)
        self.mark_list = QListWidget()
        self.mark_list.setMinimumHeight(100)
        self.mark_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.mark_list.currentItemChanged.connect(self._mark_list_selected)
        self.mark_list.itemSelectionChanged.connect(self._mark_list_selection_changed)
        self.mark_list.itemDoubleClicked.connect(lambda item: self._edit_mark_item(item))
        mark_layout.addWidget(self.mark_list, 1)
        mark_buttons = QHBoxLayout()
        edit_mark_button = QPushButton("Изменить")
        edit_mark_button.clicked.connect(self._edit_current_mark)
        delete_mark_button = QPushButton("Удалить")
        delete_mark_button.clicked.connect(self._delete_current_mark)
        mark_buttons.addWidget(edit_mark_button)
        mark_buttons.addWidget(delete_mark_button)
        mark_layout.addLayout(mark_buttons)
        side_lists.addWidget(self.mark_panel)
        side_lists.setStretchFactor(0, 2)
        side_lists.setStretchFactor(1, 1)
        minimap_layout.addWidget(side_lists, 1)
        self._refresh_mark_list()
        self.minimap_scroll = QScrollArea()
        self.minimap_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.minimap_scroll.setWidgetResizable(True)
        self.minimap_scroll.setWidget(self.minimap_panel)
        self.minimap_scroll.setMaximumWidth(280)
        self.minimap_scroll.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Ignored)
        self.minimap_scroll.setMinimumWidth(152)
        workspace_layout.addWidget(self.minimap_scroll)
        workspace_layout.addWidget(self.views, 1)
        self.panel_host.setCentralWidget(workspace)
        common = QWidget()
        brush_form = QFormLayout(common)
        terrain_tools, object_tools, path_tools = QWidget(), QWidget(), QWidget()
        pages = []
        for page, title in ((terrain_tools, "Рельеф"), (object_tools, "Объекты"),
                            (path_tools, "Проходимость")):
            scroll = QScrollArea()
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            scroll.setWidgetResizable(True)
            scroll.setWidget(page)
            pages.append((scroll, title))
        form = QFormLayout(terrain_tools)
        object_form = QFormLayout(object_tools)
        path_form = QFormLayout(path_tools)
        for tools_form in (form, object_form, path_form, brush_form):
            tools_form.setContentsMargins(3, 3, 3, 3)
            tools_form.setSpacing(2)
            tools_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
            tools_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        for page in (terrain_tools, object_tools, path_tools, common):
            page.setStyleSheet("QPushButton,QToolButton,QComboBox,QAbstractSpinBox,QLineEdit "
                               "{ padding: 1px 4px; min-height: 19px; }")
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
        row = QVBoxLayout(tiles)
        row.setContentsMargins(0,0,0,0)
        for label, callback in (("Добавить", lambda: self.choose_tile(False)),
                                ("Заменить", lambda: self.choose_tile(True)),
                                ("BLP…", self.import_tile)):
            button = QPushButton(label)
            _set_svg_icon(button, "place" if label == "Добавить" else
                          "replace" if label == "Заменить" else "map")
            button.clicked.connect(callback)
            row.addWidget(button)
        form.addRow(tiles)
        self.make_tool_group(form, "Высота", (
            ("↑", "Поднять", "raise"), ("↓", "Опустить", "lower"),
            ("═", "Выровнять", "flatten"), ("≈", "Сгладить", "smooth")))
        self.make_tool_group(form, "Вода", (
            ("＋", "Добавить воду", "water"), ("−", "Убрать воду", "dry")))
        self.make_tool_group(form, "Границы и порча", (
            ("＋", "Добавить порчу", "blight"), ("−", "Убрать порчу", "clear_blight"),
            ("▧", "Граница", "boundary"), ("×", "Убрать границу", "clear_boundary")))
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
        brush_form.addRow("Радиус", self.radius)
        brush_form.addRow(brush)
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
        row = QGridLayout(layers)
        row.setContentsMargins(0, 0, 0, 0)
        for index, box in enumerate((self.walk, self.fly, self.build)):
            row.addWidget(box, index // 2, index % 2)
        path_form.addRow("Флаги прохода", layers)
        self.make_tool_group(path_form, "Кисть проходимости", (
            ("＋", "Заблокировать", "block"), ("−", "Разблокировать", "unblock")))
        self.path_overlay = QCheckBox("Пути, коллизии и мосты")
        self.path_overlay.setToolTip("Красный — ходьба, синий — полёт, жёлтый — строительство, зелёный — настил. Alt — свободное размещение.")
        self.path_overlay.toggled.connect(lambda: self.refresh_ground())
        self.path_overlay.toggled.connect(lambda: self.refresh_placements(selection_only=True))
        path_form.addRow(self.path_overlay)
        for name, block in (("Блокировать покрытие", True), ("Разблокировать покрытие", False)):
            button = QPushButton(name)
            button.clicked.connect(lambda _checked=False, value=block: self.apply_tile_pathing(value))
            path_form.addRow(button)
        self.install_view_options()
        actions.insertAction(self.view_menu.menuAction(), self.visibility["grid"])
        self.lock_terrain_action = self.view_menu.addAction("Защитить рельеф от случайных правок")
        self.lock_terrain_action.setCheckable(True)
        self.lock_terrain_action.setChecked(False)
        self.lock_terrain_action.setToolTip("Инструменты кисти не будут менять рельеф, воду и проходимость")
        group_bar = QHBoxLayout()
        for label, action in (("Сгруппировать", self.group_selection), ("Разгруппировать",self.ungroup_selection)):
            button = QPushButton(label)
            button.clicked.connect(action)
            group_bar.addWidget(button)
        object_form.addRow(group_bar)
        self.mixed = QCheckBox("Выбирать все типы объектов")
        self.mixed.toggled.connect(self.viewport3d.send_controls)
        object_form.addRow(self.mixed)
        axis_bar = QHBoxLayout()
        self.axis_buttons = {}
        for key,label in (("move","Перемещение"),("rotate","Поворот"),("scale","Масштаб")):
            button = QToolButton()
            button.setCheckable(True)
            button.setToolTip("Отобразить ось · "+label)
            button.setAccessibleName(label)
            _set_svg_icon(button,key)
            button.clicked.connect(lambda checked,k=key:self.set_axis(k if checked else ""))
            self.axis_buttons[key] = button
            axis_bar.addWidget(button)
        object_form.addRow("Отобразить ось",axis_bar)
        self.kind = QComboBox()
        for name, value in (("Юнит / здание","unit"), ("Предмет","item"), ("Декорация","doodad"),
                            ("Разрушаемый объект","destructable"), ("Область карты","region"),
                            ("Метка карты","mark")):
            self.kind.addItem(name,value)
        self.kind.currentIndexChanged.connect(self._update_owner_editability)
        self.kind.currentIndexChanged.connect(self._change_object_kind)
        type_label = QLabel("Тип объекта")
        type_label.setBuddy(self.kind)
        object_form.insertRow(0, self.kind)
        object_form.insertRow(0, type_label)
        self.kind.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.kind.setMinimumContentsLength(6)
        self.kind.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.kind.currentTextChanged.connect(self.kind.setToolTip)
        self.kind.setToolTip(self.kind.currentText())
        type_menu = QMenu("Тип объекта", self)
        type_group = QActionGroup(type_menu)
        for index in range(self.kind.count()):
            action = type_menu.addAction(self.kind.itemText(index))
            action.setCheckable(True)
            type_group.addAction(action)
            action.triggered.connect(lambda _checked=False, i=index: self.kind.setCurrentIndex(i))
        type_menu.aboutToShow.connect(
            lambda: type_group.actions()[self.kind.currentIndex()].setChecked(True))
        type_menu.setIcon(_svg_icon("select", actions.palette().color(QPalette.ColorRole.ButtonText)))
        actions.insertAction(self.view_menu.menuAction(), type_menu.menuAction())
        actions.widgetForAction(type_menu.menuAction()).setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.object_summary = QLabel()
        self.object_summary.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.object_summary.setStyleSheet("font-weight:bold; padding:4px")
        self.object_summary.setTextFormat(Qt.PlainText)
        object_form.insertRow(0, self.object_summary)
        self.rawcode = QLineEdit()
        self.rawcode.setMaxLength(4)
        object_form.addRow("ID объекта", self.rawcode)
        pick = QPushButton("Найти в библиотеке  ·  Ctrl+F")
        pick.clicked.connect(self.pick_object)
        object_form.addRow(pick)
        definition = QPushButton("Редактор объекта")
        _set_svg_icon(definition, "view")
        definition.clicked.connect(self.focus_object_definition)
        object_form.addRow(definition)
        self.owner = QComboBox()
        owner_label = QLabel("Владелец")
        owner_label.setBuddy(self.owner)
        object_form.addRow(owner_label)
        object_form.addRow(self.owner)
        self.start_menu = QMenu("Начальная позиция игрока", self)
        self.start_button = QPushButton("Начальная позиция игрока")
        self.start_button.setMenu(self.start_menu)
        self.start_button.setToolTip("Выберите игрока и щёлкните по карте. Существующая точка переместится.")
        object_form.addRow(self.start_button)
        self.refresh_players(initial=True)
        self._update_owner_editability()
        self.object_x = QDoubleSpinBox(); self.object_y = QDoubleSpinBox(); self.object_z = QDoubleSpinBox()
        for coordinate in (self.object_x, self.object_y, self.object_z):
            coordinate.setRange(-100000, 100000); coordinate.setDecimals(1); coordinate.setSingleStep(32)
        object_form.addRow("X", self.object_x); object_form.addRow("Y", self.object_y)
        object_form.addRow("Высота Z", self.object_z)
        self.angle = QDoubleSpinBox()
        self.angle.setRange(0,360)
        object_form.addRow("Угол",self.angle)
        self.tilt_panel = QWidget()
        tilt_form = QFormLayout(self.tilt_panel)
        tilt_form.setContentsMargins(0, 0, 0, 0)
        self.tilt_controls = []
        self._tilt_edit = None
        for axis, label in enumerate(("Наклон", "Крен")):
            spin = QDoubleSpinBox()
            spin.setRange(-180, 180)
            spin.setDecimals(1)
            spin.setSuffix("°")
            spin.setKeyboardTracking(False)
            spin.setToolTip("Для выбранных декораций. Одинаковые углы одного типа используют общий вариант.")
            spin.valueChanged.connect(lambda value, i=axis: self._edit_tilt(i, value))
            spin.editingFinished.connect(lambda: setattr(self, "_tilt_edit", None))
            tilt_form.addRow(label, spin)
            self.tilt_controls.append(spin)
        reset_tilt = QPushButton(ui_icon("undo"), "Вернуть наклон типа")
        reset_tilt.clicked.connect(self._reset_tilt)
        tilt_form.addRow(reset_tilt)
        self.tilt_panel.hide()
        object_form.addRow(self.tilt_panel)
        self.scale_values = tuple(placement_scale_control() for _ in "xyz")
        for axis, control in zip("XYZ", self.scale_values):
            control.editingFinished.connect(self.apply_scale_fields)
            object_form.addRow(f"Масштаб {axis}", control)
        self._update_owner_editability()
        self.variation_value = QSpinBox(); self.variation_value.setRange(0, 255)
        object_form.addRow("Вариация", self.variation_value)
        self.placed_filter = QLineEdit()
        self.placed_filter.setPlaceholderText("Найти размещённый объект по имени или ID…")
        self.placed_filter.setClearButtonEnabled(True)
        placed_layout.addWidget(self.placed_filter)
        self.placed_list = QListView()
        self.placed_list_model = PlacedObjectListModel(self)
        self.placed_list.setModel(self.placed_list_model)
        self.placed_list.setIconSize(QSize(22,22))
        if self.icon_cache:
            self.icon_cache.signals.loaded.connect(self.placed_list.viewport().update)
        self.placed_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.placed_list.customContextMenuRequested.connect(self.placed_menu)
        self.placed_list.setUniformItemSizes(True)
        self.placed_list.setMinimumHeight(92)
        self.placed_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        placed_layout.addWidget(self.placed_list, 1)
        self._placed_list_timer = QTimer(self)
        self._placed_list_timer.setSingleShot(True)
        self._placed_list_timer.setInterval(180)
        self._placed_list_timer.timeout.connect(self._refresh_placed_list)
        self._placed_refresh_generation = 0
        self.placed_filter.textChanged.connect(self._schedule_placed_list_refresh)
        self.placed_list.selectionModel().selectionChanged.connect(self._placed_list_selection_changed)
        self.placed_list.doubleClicked.connect(self._edit_placed_item)
        for key in ("Return", "Enter"):
            action = QAction(self.placed_list)
            action.setShortcut(QKeySequence(key))
            action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            action.triggered.connect(self.edit_selection)
            self.placed_list.addAction(action)
        self.snap_grid = QCheckBox("Привязать к сетке")
        self.snap_grid.setChecked(self._ui_settings.value("terrain_snap_enabled", True, type=bool))
        self.snap_grid.toggled.connect(
            lambda checked: self._ui_settings.setValue("terrain_snap_enabled", checked))
        object_form.addRow(self.snap_grid)
        self.grid_size = QSpinBox(); self.grid_size.setRange(1, 4096)
        self.grid_size.setValue(self._ui_settings.value("terrain_grid_size", 32, type=int))
        for coordinate in (self.object_x, self.object_y, self.object_z):
            coordinate.setSingleStep(self.grid_size.value())
        self.grid_size.valueChanged.connect(
            lambda step: [coordinate.setSingleStep(step) for coordinate in
                          (self.object_x, self.object_y, self.object_z)])
        object_form.addRow("Шаг сетки", self.grid_size)
        self.move_step = QSpinBox(); self.move_step.setRange(1, 4096)
        self.move_step.setValue(self._ui_settings.value("terrain_move_step", 32, type=int))
        object_form.addRow("Шаг перемещения", self.move_step)
        self.rotation_step = QSpinBox(); self.rotation_step.setRange(1, 360)
        self.rotation_step.setSuffix("°")
        self.rotation_step.setValue(self._ui_settings.value("terrain_rotation_step", 15, type=int))
        object_form.addRow("Шаг поворота", self.rotation_step)
        self.scale_step = QDoubleSpinBox(); self.scale_step.setRange(.01, 5)
        self.scale_step.setDecimals(2); self.scale_step.setSingleStep(.05)
        self.scale_step.setValue(self._ui_settings.value("terrain_scale_step", .1, type=float))
        object_form.addRow("Шаг масштаба", self.scale_step)
        for widget, key in ((self.grid_size, "terrain_grid_size"),
                            (self.move_step, "terrain_move_step"),
                            (self.rotation_step, "terrain_rotation_step"),
                            (self.scale_step, "terrain_scale_step")):
            widget.valueChanged.connect(lambda value, setting=key: self._ui_settings.setValue(setting, value))
        apply = QPushButton("Применить к объекту")
        _set_svg_icon(apply, "apply")
        apply.setMinimumHeight(24)
        apply.clicked.connect(self.apply_selection)
        object_form.addRow(apply)
        terrain_height = QPushButton("Высота по рельефу")
        terrain_height.setToolTip("Установить выбранным декорациям и разрушаемым объектам высоту поверхности под ними")
        terrain_height.clicked.connect(self.align_decorations_to_terrain)
        object_form.addRow(terrain_height)
        quick_edit = QPushButton("Свойства…")
        _set_svg_icon(quick_edit, "view")
        quick_edit.clicked.connect(self.edit_selection)
        object_form.addRow(quick_edit)
        remove = QPushButton("Удалить объект")
        _set_svg_icon(remove, "close")
        remove.clicked.connect(self.remove_selection)
        object_form.addRow(remove)
        self.selection_label = QLabel()
        self.selection_label.setWordWrap(True)
        object_form.addRow(self.selection_label)
        for panel_form in (object_form, path_form, form, brush_form):
            panel_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        for field in (self.kind, self.owner):
            field.setMinimumWidth(self.fontMetrics().horizontalAdvance("Масштаб XYZ"))
        dock_features = QDockWidget.DockWidgetFeature.DockWidgetClosable
        self.tool_docks = {}
        for content, title in pages:
            dock = QDockWidget(title, self.panel_host)
            dock.setObjectName("terrainToolDock_" + str(len(self.tool_docks)))
            dock.setFeatures(dock_features)
            dock.setWidget(content)
            dock.setMinimumWidth(max(220, content.widget().minimumSizeHint().width()
                                     + content.verticalScrollBar().sizeHint().width() + 4))
            self.panel_host.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
            self.tool_docks[title] = dock
        brush_dock = QDockWidget("Кисть", self.panel_host)
        brush_dock.setObjectName("terrainBrushDock")
        brush_dock.setFeatures(dock_features)
        brush_scroll = QScrollArea()
        brush_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        brush_scroll.setWidgetResizable(True)
        brush_scroll.setWidget(common)
        brush_dock.setWidget(brush_scroll)
        brush_dock.setMinimumWidth(max(220, common.minimumSizeHint().width()
                                      + brush_scroll.verticalScrollBar().sizeHint().width() + 4))
        self.panel_host.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, brush_dock)
        self.tool_docks["Кисть"] = brush_dock
        saved_layout = self._ui_settings.value("terrain_panel_layout_v6")
        restored = bool(saved_layout and self.panel_host.restoreState(saved_layout, 6))
        if not restored or all(dock.isHidden() for dock in self.tool_docks.values()):
            terrain_dock = self.tool_docks["Рельеф"]
            for dock in self.tool_docks.values():
                if dock is not terrain_dock:
                    self.panel_host.tabifyDockWidget(terrain_dock, dock)
            self.panel_host.resizeDocks([terrain_dock], [340], Qt.Orientation.Horizontal)
            terrain_dock.raise_()
        # restoreState() can leave an embedded QMainWindow explicitly hidden
        # when its saved dock state was captured while the dialog was closing.
        self.panel_host.show()
        self._dock_icons = {title:_svg_icon(icon,QColor("#abc5e7")) for title,icon in
            (("Рельеф","hills"),("Объекты","scene"),("Проходимость","block"),("Кисть","brush"))}
        self._dock_timer = QTimer(self)
        self._dock_timer.setSingleShot(True)
        self._dock_timer.timeout.connect(self.update_dock_tabs)
        for dock in self.tool_docks.values():
            dock.visibilityChanged.connect(lambda *_: self._dock_timer.start(0))
            dock.installEventFilter(self)
        self._dock_timer.start(0)
        self.view_menu.addSeparator()
        show_panels = self.view_menu.addAction("Показать все панели")
        show_panels.triggered.connect(self.show_all_panels)
        self.view_menu.addSeparator()
        for dock in self.tool_docks.values():
            self.view_menu.addAction(dock.toggleViewAction())
        self.library = TerrainLibrary(self.db, self.icon_cache, self._kind_icons, self._ui_settings,
                                      self._bookmark_setting_key() + "/library", terrain=self)
        self.library.picked.connect(self._choose_library_object)
        self.workshop = Workshop(self)
        self.library.workshop = self.workshop
        self.library.quickPicked.connect(lambda kind, raw: self._choose_library_object(kind, raw, quick=True))
        self.workshop.install_defaults()
        self.library.tools_button.setText("")
        self.library.tools_button.setIcon(ui_icon("settings"))
        tools = QMenu("Инструменты", self)
        tools.addMenu(self.start_menu)
        tools.addSeparator()
        for index, name in enumerate(Workshop.pages):
            tools.addAction(ui_icon(PAGE_ICONS[index]), name + "…",
                            lambda _=False, i=index: self.workshop.open_page(i))
        tools.addAction(ui_icon("undo"), "Восстановить стартовые наборы",
                        lambda: self.workshop.install_defaults(restore=True))
        tools.addSeparator()
        for keys, title, full in (("I","Пипетка",False), ("Shift+I","Пипетка с параметрами",True)):
            action = tools.addAction(title)
            action.setShortcut(keys)
            action.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            self.views.addAction(action)
            action.triggered.connect(lambda _=False, copy=full: self.sample_object(copy))
        tools.addAction("Миниатюры моделей", self.library.toggle_models)
        tools.actions()[-1].setCheckable(True)
        tools.actions()[-1].setChecked(True)
        actions.insertAction(self.view_menu.menuAction(), tools.menuAction())
        actions.widgetForAction(tools.menuAction()).setPopupMode(QToolButton.InstantPopup)
        self.library.tools_button.setMenu(tools)
        self.library.tools_button.setPopupMode(QToolButton.InstantPopup)
        self.rawcode.textChanged.connect(self._update_object_summary)
        self.kind.currentIndexChanged.connect(self._update_object_summary)
        self._update_object_summary()
        self.library_split = QSplitter(Qt.Vertical)
        self.library_split.addWidget(self.panel_host)
        self.library_split.addWidget(self.library)
        self.library_split.setChildrenCollapsible(False)
        self.library_split.setStretchFactor(0, 1)
        self.library_split.setStretchFactor(1, 0)
        height = self._ui_settings.value("terrain_library_height", 218, type=int)
        self.library_split.setSizes([520, height])
        root.addWidget(self.library_split, 1)
        find = self.view_menu.addAction("Поиск в библиотеке")
        find.setShortcut("Ctrl+F")
        self.addAction(find)
        find.triggered.connect(self.pick_object)
        footer = QHBoxLayout()
        root.addLayout(footer)
        toggle = QToolButton()
        toggle.setText("Библиотека")
        toggle.setToolTip("Свернуть или развернуть библиотеку объектов")
        toggle.clicked.connect(lambda: self.library.setVisible(self.library.isHidden()))
        footer.addWidget(toggle)
        self.active_tool = QLabel(self.mode.currentText())
        self.mode.currentTextChanged.connect(self.active_tool.setText)
        footer.addWidget(self.active_tool)
        self.status = QLabel()
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        footer.addWidget(self.status, 2)
        self.hint = QLabel()
        self.hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.mode.currentIndexChanged.connect(self._update_hint)
        self._update_hint()
        footer.addWidget(self.hint, 1)
        self.finished.connect(self.viewport3d.close_work)
        self.finished.connect(self._save_panel_layout)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Применить к карте")
        buttons.button(QDialogButtonBox.StandardButton.Save).setStyleSheet(
            "background:#1559ac; color:white; border:1px solid #3986d9; padding:5px 12px")
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("Закрыть")
        _set_svg_icon(buttons.button(QDialogButtonBox.StandardButton.Save), "apply")
        _set_svg_icon(buttons.button(QDialogButtonBox.StandardButton.Close), "close")
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        footer.addWidget(buttons)
        for button in buttons.buttons():
            button.setAutoDefault(False)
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
        for key in ("Return", "Enter"):
            action = QAction("Быстро редактировать выбранное", self.views)
            action.setShortcut(QKeySequence(key))
            action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            action.triggered.connect(self.edit_selection)
            self.views.addAction(action)
        edit_mark_action = QAction("Редактировать метку", self)
        edit_mark_action.setData("terrain_shortcut_edit_mark")
        edit_mark_action.setShortcut(QSettings("wc3tools", "map_editor").value(
            "terrain_shortcut_edit_mark", "F2", type=str))
        edit_mark_action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        edit_mark_action.triggered.connect(self.edit_selection)
        self.views.addAction(edit_mark_action)
        self.mark_list.addAction(edit_mark_action)
        self.help_menu.addAction(edit_mark_action)
        delete_mark_action = QAction("Удалить выбранную метку или метки", self.mark_list)
        delete_mark_action.setShortcut(QKeySequence("Delete"))
        delete_mark_action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        delete_mark_action.triggered.connect(self._delete_current_mark)
        self.mark_list.addAction(delete_mark_action)
        self.help_menu.addAction(delete_mark_action)
        shortcuts = (
            ("Ctrl+Alt+Left", "Сдвинуть объект влево на шаг", lambda: self.nudge_object(-self.move_step.value(), 0, 0)),
            ("Ctrl+Alt+Right", "Сдвинуть объект вправо на шаг", lambda: self.nudge_object(self.move_step.value(), 0, 0)),
            ("Ctrl+Alt+Up", "Сдвинуть объект вперёд на шаг", lambda: self.nudge_object(0, self.move_step.value(), 0)),
            ("Ctrl+Alt+Down", "Сдвинуть объект назад на шаг", lambda: self.nudge_object(0, -self.move_step.value(), 0)),
            ("Ctrl+Alt+PageUp", "Поднять объект на шаг", lambda: self.nudge_object(0, 0, self.move_step.value())),
            ("Ctrl+Alt+PageDown", "Опустить объект на шаг", lambda: self.nudge_object(0, 0, -self.move_step.value())),
            ("Ctrl+Alt+Home", "Повернуть против часовой", lambda: self.rotate_object(-self.rotation_step.value())),
            ("Ctrl+Alt+End", "Повернуть по часовой", lambda: self.rotate_object(self.rotation_step.value())),
            ("Ctrl+Alt+Comma", "Уменьшить масштаб объекта / радиус метки", lambda: self.scale_object(-self.scale_step.value())),
            ("Ctrl+Alt+Period", "Увеличить масштаб объекта / радиус метки", lambda: self.scale_object(self.scale_step.value())),
        )
        for keys, label, callback in shortcuts:
            setting_key = "terrain_shortcut_" + keys.replace("+", "_").casefold()
            action = QAction(label, self)
            action.setData(setting_key)
            action.setShortcut(QKeySequence(QSettings("wc3tools", "map_editor").value(
                setting_key, keys, type=str)))
            action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            action.triggered.connect(callback)
            self.addAction(action)
            self.help_menu.addAction(action)
        self._install_classic_shortcuts()
        self.help_menu.addSeparator()
        configure = self.help_menu.addAction("Настроить горячие клавиши…")
        configure.triggered.connect(self.configure_shortcuts)
        self.help_menu.addSeparator()
        shortcut_settings = QSettings("wc3tools", "map_editor")
        copy_action = self.help_menu.addAction("Копировать выделенные объекты")
        copy_action.setData("terrain_shortcut_copy")
        copy_action.setShortcut(shortcut_settings.value("terrain_shortcut_copy", "Ctrl+Shift+C", type=str))
        copy_action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        copy_action.triggered.connect(self.copy_selection)
        paste_action = self.help_menu.addAction("Вставить объекты")
        paste_action.setData("terrain_shortcut_paste")
        paste_action.setShortcut(shortcut_settings.value("terrain_shortcut_paste", "Ctrl+Shift+V", type=str))
        paste_action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        paste_action.triggered.connect(self.paste_selection)
        self.addAction(copy_action)
        self.addAction(paste_action)
        duplicate_action = self.help_menu.addAction("Дублировать выделение")
        duplicate_action.setData("terrain_shortcut_duplicate")
        duplicate_action.setShortcut(shortcut_settings.value("terrain_shortcut_duplicate", "Ctrl+Shift+D", type=str))
        duplicate_action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        duplicate_action.triggered.connect(self.duplicate_selection)
        self.addAction(duplicate_action)

    def _install_classic_shortcuts(self):
        self.classic_shortcuts = {}

        def add(keys, label, callback):
            action = QAction(label, self.views)
            action.setShortcut(QKeySequence.fromString(keys, QKeySequence.SequenceFormat.PortableText))
            action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            action.triggered.connect(callback)
            self.views.addAction(action)
            self.help_menu.addAction(action)
            self.classic_shortcuts[keys] = action

        for number, x, y in ((1, -1, -1), (2, 0, -1), (3, 1, -1), (4, -1, 0),
                             (6, 1, 0), (7, -1, 1), (8, 0, 1), (9, 1, 1)):
            add(f"Num+{number}", "Сдвинуть выделение", lambda _=False, dx=x, dy=y:
                self.nudge_object(dx*self.move_step.value(), dy*self.move_step.value(), 0))
        for keys, direction in (("Num+/", 1), ("Num+*", -1)):
            add(keys, "Повернуть выделение на шаг",
                lambda _=False, sign=direction: self.rotate_object(sign*self.rotation_step.value()))
        for keys, degrees in (("Ctrl+Num+/", 90), ("Ctrl+Num+*", -90)):
            add(keys, "Повернуть выделение на 90°",
                lambda _=False, step=degrees: self.rotate_object(step))
        for keys, sign, label in (("Ctrl+PgUp", 1, "Поднять декорации"),
                                  ("Ctrl+PgDown", -1, "Опустить декорации")):
            add(keys, label, lambda _=False, step=sign: self.nudge_decoration_height(step))
        add("Alt+G", "Подогнать высоту декораций к рельефу", self.align_decorations_to_terrain)
        for keys, sign, axes in (("Num++", 1, (0, 1, 2)), ("Num+-", -1, (0, 1, 2)),
                                 ("Home", 1, (0, 1)), ("End", -1, (0, 1)),
                                 ("PgUp", 1, (2,)), ("PgDown", -1, (2,)),
                                 ("Shift+Home", 1, (0,)), ("Shift+End", -1, (0,)),
                                 ("Alt+Home", 1, (1,)), ("Alt+End", -1, (1,))):
            label = "/".join("XYZ"[axis] for axis in axes)
            add(keys, f"{'Увеличить' if sign > 0 else 'Уменьшить'} масштаб {label} / радиус метки",
                lambda _=False, step=sign, dimensions=axes:
                self.scale_object(step*self.scale_step.value(), dimensions, decorations_only=True))
        add("Ctrl+A", "Выделить объекты активного типа",
            lambda: self._update_selection(self._visible_selectable_entries()))
        add("Ctrl+C", "Копировать выделение", self.copy_selection)
        add("Ctrl+V", "Вставить объекты", self.paste_selection)
        add("Ctrl+X", "Вырезать выделение", self.cut_selection)
        add("D", "Панель декораций", lambda: self._activate_object_layer("doodad"))
        add("U", "Панель войск", lambda: self._activate_object_layer("unit"))
        add("T", "Панель рельефа", lambda: self._activate_terrain_layer())
        add("Ctrl+P", "Показать панель объектов", lambda: self._activate_object_layer(self.kind.currentData()))
        add("F1", "Показать выделение в списке объектов", self.focus_placed_selection)
        add("Ctrl+F1", "Открыть выделенный тип в редакторе объектов", self.focus_object_definition)
        for keys, axis in (("Ctrl+Num++", 0), ("Ctrl+Num+-", 1)):
            add(keys, "Отразить выделение",
                lambda _=False, coordinate=axis: self.reflect_selection(coordinate))

    def _activate_terrain_layer(self):
        panel = self.tool_docks["Рельеф"]
        panel.show()
        panel.raise_()
        self.set_tool("tile")

    def _activate_object_layer(self, kind):
        self.kind.setCurrentIndex(self.kind.findData(kind))
        panel = self.tool_docks["Объекты"]
        panel.show()
        panel.raise_()
        self.set_tool("select")

    def focus_placed_selection(self):
        self.minimap_scroll.show()
        self._schedule_placed_list_refresh()
        self.placed_list.setFocus()

    def focus_object_definition(self):
        parent = self._object_editor
        if self.selected is not None and parent is not None and hasattr(parent, "_select_object"):
            parent._select_object(self._placement_kind(self.selected), self.selected.rawcode)
            if parent.isMinimized():
                parent.setWindowState(parent.windowState() & ~Qt.WindowMinimized)
            parent.raise_()
            parent.activateWindow()

    def cut_selection(self):
        if self.selection:
            self.copy_selection()
            self.remove_selection()

    def reflect_selection(self, axis):
        entries = self._editable_group()
        if not entries:
            return
        self.checkpoint()
        center = sum(entry.xy[axis] for entry in entries)/len(entries)
        for entry in entries:
            coords = list(entry.xy)
            coords[axis] = 2*center-coords[axis]
            z = moved_height(self, entry, entry.xy, tuple(coords), entry.z)
            angle = (180-entry.angle if axis == 0 else -entry.angle) % 360
            entry.set_transform(*coords, z, angle)
        self._sync_transform_properties()
        self.refresh_placements(geometry=True)

    def _save_panel_layout(self, *_):
        if hasattr(self, "panel_host"):
            if not self.library.isHidden():
                self._ui_settings.setValue("terrain_library_height", self.library.height())
            self._ui_settings.setValue("terrain_panel_layout_v6", self.panel_host.saveState(6))
            self._ui_settings.sync()

    def show_all_panels(self):
        self.library.show()
        for dock in self.tool_docks.values():
            dock.show()
        self.tool_docks["Объекты"].raise_()

    def copy_selection(self):
        entries = self._editable_group()
        if not entries:
            return
        self._clipboard_grouped = self.grouped()
        self._object_clipboard = [
            (bytearray(entry.raw), entry.unit_file,
             self._placement_kind(entry) if entry.unit_file else None, entry.tilt)
            for entry in entries]
        self.status.setText(f"Скопировано объектов: {len(self._object_clipboard)}")

    def paste_selection(self):
        if not self._object_clipboard:
            return
        entries = []
        new_managed = {}
        for files, unit_file in ((self.units, True), (self.decoration, False)):
            copied = [record for record in self._object_clipboard if record[1] == unit_file]
            next_id = max((entry.id for entry in files.entries), default=-1) + 1
            for raw, _, kind, tilt in copied:
                clone_raw = bytearray(raw)
                struct.pack_into("<I", clone_raw, len(clone_raw)-4, next_id)
                clone = Placement(clone_raw, unit_file, tilt)
                entries.append(clone)
                if unit_file and kind and clone.rawcode != "sloc":
                    new_managed[next_id] = kind
                next_id += 1
        if not entries:
            return
        center_x = sum(entry.xy[0] for entry in entries)/len(entries)
        center_y = sum(entry.xy[1] for entry in entries)/len(entries)
        target_x, target_y = self.world_point(QPointF(*self.last_location))
        if self.snap_grid.isChecked():
            step = self.grid_size.value()
            target_x, target_y = round(target_x/step)*step, round(target_y/step)*step
        dx, dy = target_x-center_x, target_y-center_y
        if not self._move_allowed(entries, dx, dy):
            return
        self.checkpoint()
        self.managed.update(new_managed)
        for entry in entries:
            files = self.units if entry.unit_file else self.decoration
            files.entries.append(entry)
            x, y = entry.xy
            nx, ny = x+dx, y+dy
            z = moved_height(self, entry, (x,y), (nx,ny), entry.z)
            entry.set_transform(nx, ny, z, entry.angle)
        if self._clipboard_grouped:
            self.groups.append(frozenset(group_key(e) for e in entries))
        self._update_selection(entries)
        self.status.setText(f"Вставлено объектов: {len(entries)}")
        self.refresh_placements()

    def duplicate_selection(self):
        selected = self._editable_group()
        if not selected:
            return
        center_x = sum(entry.xy[0] for entry in selected)/len(selected)
        center_y = sum(entry.xy[1] for entry in selected)/len(selected)
        self.copy_selection()
        self.last_location = self.scene_point(center_x+128, center_y+128)
        self.paste_selection()

    def _bookmark_setting_key(self):
        identity = str(Path(self.session.map_path).resolve()).casefold()
        digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20]
        return "terrain_bookmarks/" + digest

    def _load_marks(self):
        try:
            saved = json.loads(self._ui_settings.value(self._bookmark_setting_key(), "[]", type=str))
        except (ValueError, TypeError):
            saved = []
        self.marks = {}
        for mark in saved if isinstance(saved, list) else []:
            if not isinstance(mark, dict) or not all(key in mark for key in ("name", "x", "y")):
                continue
            if not all(isinstance(mark[axis], (int, float)) and math.isfinite(mark[axis])
                       for axis in ("x", "y")):
                continue
            color = QColor(str(mark.get("color", "#ffb644")))
            try:
                radius = float(mark.get("radius", 256))
            except (TypeError, ValueError):
                radius = 256.0
            if not math.isfinite(radius):
                radius = 256.0
            self.marks[str(len(self.marks))] = dict(
                mark, uid=mark.get("uid") or uuid4().hex, name=str(mark["name"]), comment=str(mark.get("comment", "")),
                radius=max(0.0, radius),
                color=color.name() if color.isValid() else "#ffb644")
        if self.marks:
            self._ui_settings.setValue(self._bookmark_setting_key(),
                                       json.dumps(list(self.marks.values()), ensure_ascii=False))
        self._next_mark = len(self.marks)
        self.selected_mark = None
        self.selected_marks = set()

    @staticmethod
    def mark_tooltip(mark):
        return "\n".join(filter(None, (mark["name"], mark["comment"])))

    def _save_marks(self):
        self._ui_settings.setValue(self._bookmark_setting_key(),
                                   json.dumps(list(self.marks.values()), ensure_ascii=False))
        self._ui_settings.sync()
        self._refresh_mark_list()
        self.refresh_placements()

    def _refresh_mark_list(self):
        if not hasattr(self, "mark_list"):
            return
        current_keys = set(self.selected_marks)
        self.mark_list.blockSignals(True)
        self.mark_list.clear()
        selected_item = None
        for key, mark in self.marks.items():
            item = QListWidgetItem(mark["name"])
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setToolTip(self.mark_tooltip(mark))
            self.mark_list.addItem(item)
            if key in current_keys:
                item.setSelected(True)
                selected_item = item
        self.mark_list.setCurrentItem(selected_item)
        self.mark_list.blockSignals(False)

    def _mark_list_selection_changed(self):
        keys = {item.data(Qt.ItemDataRole.UserRole) for item in self.mark_list.selectedItems()}
        if not keys:
            return
        self.selected_marks = keys
        current = self.mark_list.currentItem()
        self.selected_mark = (current.data(Qt.ItemDataRole.UserRole)
                              if current is not None else next(iter(keys)))
        self.selected_region = None
        self.selection = []
        self.selected = None
        self._selection_baseline = None
        self._update_owner_editability()
        self.selected_marks = keys
        self.selected_mark = current.data(Qt.ItemDataRole.UserRole) if current is not None else next(iter(keys))
        self.selection_label.setText(f"Выбрано меток: {len(keys)}" if len(keys) > 1
                                     else self.mark_tooltip(self.marks[self.selected_mark]))
        self.refresh_placements()

    def set_marks_visible(self, visible):
        self.marks_visible = bool(visible)
        action = getattr(self, "visibility", {}).get("marks")
        if action is not None and action.isChecked() != self.marks_visible:
            action.setChecked(self.marks_visible)
        self._ui_settings.setValue(self._bookmark_setting_key() + "/visible", self.marks_visible)
        self._ui_settings.sync()
        if hasattr(self, "minimap"):
            self.minimap.update()
        if hasattr(self, "viewport3d"):
            self.viewport3d.send_controls()
            self.viewport3d.invalidate(objects=True)
        if hasattr(self, "canvas"):
            self.refresh_placements()

    def _mark_list_selected(self, current, _previous=None):
        if current is None:
            return
        key = current.data(Qt.ItemDataRole.UserRole)
        if key not in self.marks:
            return
        keys = {item.data(Qt.ItemDataRole.UserRole) for item in self.mark_list.selectedItems()}
        self.select_marks(keys or (key,))
        mark = self.marks[key]
        x, y = self.scene_point(mark["x"], mark["y"])
        self.canvas.centerOn(x, y)
        self.viewport3d.navigate(x, self.terrain.height - 1 - y)

    def _edit_mark_item(self, item):
        if item is not None:
            key = item.data(Qt.ItemDataRole.UserRole)
            if key in self.marks:
                self.select_mark(key)
                self.edit_mark(key)

    def _edit_current_mark(self):
        key = self.selected_mark
        if key is None and self.mark_list.currentItem():
            key = self.mark_list.currentItem().data(Qt.ItemDataRole.UserRole)
        if key in self.marks:
            self.edit_mark(key)

    def _delete_current_mark(self):
        keys = set(self.selected_marks)
        key = self.selected_mark
        if key is None and self.mark_list.currentItem():
            key = self.mark_list.currentItem().data(Qt.ItemDataRole.UserRole)
        if not keys and key in self.marks:
            keys.add(key)
        self.remove_marks(keys)

    def select_mark(self, key):
        self.select_marks((key,))

    def select_marks(self, keys, additive=False):
        keys = {str(key) for key in keys if str(key) in self.marks}
        if additive:
            keys |= self.selected_marks
        self.selected_marks = keys
        self.selected_mark = next(iter(keys), None)
        self.selected_region = None
        self._update_selection([])
        self.selected_marks = keys
        self.selected_mark = next(iter(keys), None)
        self.selection_label.setText(f"Выбрано меток: {len(keys)}" if len(keys) > 1
                                     else self.mark_tooltip(self.marks[self.selected_mark]) if keys else "")
        self._refresh_mark_list()
        self.refresh_placements()

    def place_mark(self, point):
        x, y = self.world_point(point)
        key = str(self._next_mark)
        if self.edit_mark(key, dict(x=x, y=y, name="", comment="", color="#ffb644")):
            self._next_mark += 1
            self.set_tool("select")
            self.select_mark(key)

    def edit_mark(self, key, new_mark=None):
        mark = new_mark if new_mark is not None else self.marks[key]
        dialog = QDialog(self)
        dialog.setWindowTitle("Метка карты")
        layout = QFormLayout(dialog)
        name = QLineEdit(mark["name"])
        comment = QPlainTextEdit(mark["comment"])
        radius = QDoubleSpinBox()
        radius.setRange(0, 100000)
        radius.setSingleStep(64)
        radius.setDecimals(0)
        radius.setSuffix(" ед.")
        radius.setSpecialValueText("Выключена")
        radius.setValue(float(mark.get("radius", 256)))
        color = QColor(mark["color"])
        button = QPushButton(color.name())

        def choose_color():
            nonlocal color
            chosen = QColorDialog.getColor(color, dialog, "Цвет метки")
            if chosen.isValid():
                color = chosen
                button.setText(color.name())

        button.clicked.connect(choose_color)
        layout.addRow("Название", name)
        layout.addRow("Комментарий", comment)
        layout.addRow("Радиус области", radius)
        layout.addRow("Цвет", button)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addRow(buttons)
        if not dialog.exec():
            return False
        self.marks[key] = dict(mark, uid=mark.get("uid") or uuid4().hex, name=name.text().strip() or "Метка",
                               comment=comment.toPlainText().strip(),
                               radius=radius.value(), color=color.name())
        self._save_marks()
        return True

    def remove_mark(self, key):
        self.remove_marks((key,))

    def remove_marks(self, keys):
        keys = {str(key) for key in keys if str(key) in self.marks}
        if not keys:
            return
        for key in keys:
            del self.marks[key]
        self.selected_marks -= keys
        if self.selected_mark in keys:
            self.selected_mark = next(iter(self.selected_marks), None)
        self._refresh_mark_list()
        self._save_marks()

    def open_bookmarks(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Метки карты")
        dialog.resize(390, 360)
        layout = QVBoxLayout(dialog)
        listing = QListWidget(dialog)
        layout.addWidget(listing, 1)

        def refresh():
            listing.clear()
            for key, mark in self.marks.items():
                item = QListWidgetItem(mark["name"])
                item.setData(Qt.ItemDataRole.UserRole, key)
                item.setToolTip(self.mark_tooltip(mark))
                listing.addItem(item)

        def use_mark(callback):
            item = listing.currentItem()
            if item:
                callback(item.data(Qt.ItemDataRole.UserRole))
                refresh()

        def go_to(key):
            mark = self.marks[key]
            x, y = self.scene_point(mark["x"], mark["y"])
            self.canvas.centerOn(x, y)
            self.viewport3d.navigate(x, self.terrain.height - 1 - y)
            self.set_tool("select")
            self.select_mark(key)
            dialog.accept()

        row = QHBoxLayout()
        for label, callback in (("Перейти", go_to), ("Изменить", self.edit_mark),
                                ("Удалить", self.remove_mark)):
            button = QPushButton(label)
            button.clicked.connect(lambda _checked=False, action=callback: use_mark(action))
            row.addWidget(button)
        layout.addLayout(row)
        listing.itemDoubleClicked.connect(lambda *_: use_mark(go_to))
        refresh()
        dialog.exec()

    def open_regions(self):
        from ui.region_editor import RegionEditorDialog
        try:
            RegionEditorDialog(self, self).exec()
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Области карты", str(exc))

    def persist_regions(self):
        from core.regions import sync_region_globals, write_regions
        script_path = self.session.extracted_dir / "war3map.j"
        script_before = script_path.read_bytes() if script_path.is_file() else b""
        script_after = sync_region_globals(script_before, self.regions)
        changes = {"war3map.w3r": write_regions(self.regions, self.region_version)}
        if script_after != script_before:
            changes["war3map.j"] = script_after
        self.session.write_terrain_files(changes)
        self.script = script_after
        self.changesApplied.emit()

    def configure_shortcuts(self):
        actions = [action for action in self.actions() if action.data() and
                   str(action.data()).startswith("terrain_shortcut_")]
        dialog = QDialog(self)
        dialog.setWindowTitle("Горячие клавиши объектов")
        form = QFormLayout(dialog)
        edits = {}
        for action in actions:
            edit = QKeySequenceEdit(action.shortcut(), dialog)
            form.addRow(action.text(), edit)
            edits[action] = edit
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel, dialog)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        shortcuts = [edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText).casefold()
                     for edit in edits.values() if not edit.keySequence().isEmpty()]
        if len(shortcuts) != len(set(shortcuts)):
            QMessageBox.warning(self, "Горячие клавиши", "Одно сочетание назначено нескольким действиям.")
            return
        settings = QSettings("wc3tools", "map_editor")
        for action, edit in edits.items():
            sequence = edit.keySequence()
            action.setShortcut(sequence)
            settings.setValue(action.data(), sequence.toString(QKeySequence.SequenceFormat.PortableText))
        settings.sync()

    def nudge_decoration_height(self, direction):
        if self.kind.currentData() in ("doodad", "destructable"):
            self.nudge_object(0, 0, direction*self.move_step.value())

    def align_decorations_to_terrain(self):
        if self.kind.currentData() not in ("doodad", "destructable"):
            return
        entries = [entry for entry in self._editable_group() if not entry.unit_file]
        if not entries:
            return
        self.checkpoint()
        for entry in entries:
            x, y = entry.xy
            entry.set_transform(x, y, self.terrain.height_at(x, y), entry.angle)
        self.selection_label.setText(f"Высота подогнана к рельефу: {len(entries)}")
        self._capture_property_baseline()
        self.refresh_placements(geometry=True)

    def nudge_object(self, dx, dy, dz):
        selected_marks = self.selected_marks or ({self.selected_mark} if self.selected_mark in self.marks else set())
        if selected_marks:
            if dx or dy:
                for key in selected_marks:
                    mark = self.marks[key]
                    self.marks[key] = dict(mark, x=mark["x"]+dx, y=mark["y"]+dy)
                self._save_marks()
            return
        if self.selected_region is not None:
            region = next((item for item in self.regions if item.region_id == self.selected_region), None)
            if region is not None and (dx or dy):
                sx, sy = dx*TILE_SIZE, -dy*TILE_SIZE
                region.left += sx; region.right += sx
                region.bottom += sy; region.top += sy
                self.persist_regions()
                self.refresh_placements()
            return
        entries = self._editable_group()
        if not entries or (dz and any(e.unit_file for e in entries)):
            return
        self.checkpoint()
        for entry in entries:
            x, y = entry.xy
            x += dx; y += dy
            entry.set_transform(x, y, entry.z + dz, entry.angle)
        x, y = self.selected.xy
        self.object_x.setValue(x); self.object_y.setValue(y); self.object_z.setValue(self.selected.z)
        self._capture_property_baseline()
        if dx or dy:
            self.refresh_placements(geometry=True)
        else:
            self.viewport3d.invalidate(objects=True, geometry=True, moving=tuple(entries))

    def rotate_object(self, degrees):
        gesture = self.begin_object_gesture(None, rotate=True)
        if gesture is not None:
            self.update_object_gesture(gesture, QPointF(), degrees)
            self.finish_object_gesture(gesture)

    def scale_object(self, delta, axes=(0, 1, 2), *, decorations_only=False):
        selected_marks = self.selected_marks or ({self.selected_mark} if self.selected_mark in self.marks else set())
        if selected_marks:
            for key in selected_marks:
                mark = self.marks[key]
                radius = max(0., float(mark.get("radius", 256)) + delta*256)
                self.marks[key] = dict(mark, radius=radius)
            self._save_marks()
            return
        if self.selected_region is not None:
            region = next((item for item in self.regions if item.region_id == self.selected_region), None)
            if region is not None:
                cx, cy = (region.left+region.right)/2, (region.bottom+region.top)/2
                half_x = max(0., (region.right-region.left)/2 + delta*256)
                half_y = max(0., (region.top-region.bottom)/2 + delta*256)
                region.left, region.right = cx-half_x, cx+half_x
                region.bottom, region.top = cy-half_y, cy+half_y
                self.persist_regions()
                self.refresh_placements()
            return
        entries = self._editable_group()
        if self.grouped() or not entries or (decorations_only and self.kind.currentData() not in ("doodad", "destructable")):
            return
        self.checkpoint()
        for entry in entries:
            values = list(entry.scales)
            for axis in ((0,) if entry.unit_file else axes):
                sign = -1 if values[axis] < 0 else 1
                values[axis] = sign * max(.001, min(1000., abs(values[axis]) + delta))
            entry.scales = (values[0],)*3 if entry.unit_file else values
        self._sync_transform_properties()
        self.refresh_placements(geometry=True, update_minimap=False, moving=entries)

    def group_selection(self):
        if len(self.selection)<2:
            self.status.setText("Выберите несколько объектов с Shift.")
            return
        self.checkpoint()
        keys = frozenset(group_key(e) for e in self.selection)
        self.groups = [g-keys for g in self.groups if len(g-keys)>1] + [keys]
        self._update_owner_editability()
        self.status.setText(f"Группа · {len(keys)} объектов")

    def ungroup_selection(self):
        keys = {group_key(e) for e in self.selection}
        if any(g & keys for g in self.groups):
            self.checkpoint()
            self.groups = [g for g in self.groups if not g & keys]
            self._update_owner_editability()
            self.status.setText("Группа разобрана")

    def grouped(self):
        keys = {group_key(e) for e in self.selection}
        return len(keys)>1 and any(g <= keys for g in self.groups)

    def set_axis(self,key):
        self.axis_mode = key
        for mode,button in self.axis_buttons.items():
            button.setChecked(mode==key)
        if key:
            self.set_tool("select")
        self.viewport3d.send_controls()

    def available_axes(self,mode,entries):
        if not entries:
            return []
        if mode=="move":
            return [0,1] if any(e.unit_file for e in entries) else [0,1,2]
        if mode=="rotate":
            return [2]
        if mode=="scale" and len(entries)==1 and entries[0].rawcode!="sloc":
            if not entries[0].unit_file:
                return [0,1,2]
            if self._placement_kind(entries[0])=="unit":
                return [0]
        return []

    def update_axis(self,gesture,axis,amount):
        members = gesture["members"]
        if not math.isfinite(amount) or axis not in self.available_axes(self.axis_mode,members):
            return
        mode = self.axis_mode
        if mode=="rotate" and axis==2:
            self.update_object_gesture(gesture,QPointF(),amount)
            return
        if mode=="move" and axis!=2:
            delta = QPointF(amount if axis==0 else 0, -amount if axis==1 else 0)
            gesture["axis"] = axis
            self.update_object_gesture(gesture,delta,0)
            return
        if not gesture["changed"]:
            self.checkpoint()
            gesture["changed"] = True
        for entry,x,y,z,angle in gesture["entries"]:
            if mode=="move":
                entry.set_transform(x,y,z+amount*TILE_SIZE,angle)
            else:
                values = list(gesture["scales"])
                values[axis] *= 2**max(-10,min(10,amount))
                values[axis] = math.copysign(min(1000,max(.001,abs(values[axis]))),values[axis])
                entry.scales = (values[0],)*3 if entry.unit_file else values
        self.refresh_placements(geometry=True,update_minimap=False,moving=members)

    def begin_object_gesture(self, hit, *, rotate=False):
        if hit is not None and not self.layer_allows(hit):
            return None
        if hit is not None and not any(hit is entry for entry in self.selection) and (not rotate or not self.selection):
            self.select_entry(hit)
        members = tuple(self._editable_group())
        if not members:
            return None
        entries = [(entry, *entry.xy, entry.z, entry.angle) for entry in members]
        anchor = hit if hit is not None else self.selected
        return {"entries": entries, "members": members, "anchor": anchor.xy if anchor else members[-1].xy,
                "center":selection_center(members), "scales":members[0].scales,
                "rotate": rotate, "changed": False}

    def update_object_gesture(self, gesture, delta, degrees):
        rotate = gesture["rotate"]
        dx, dy = delta.x()*TILE_SIZE, -delta.y()*TILE_SIZE
        if not all(math.isfinite(value) for value in (dx, dy, degrees)):
            return
        if not rotate and self.snap_grid.isChecked():
            step = self.grid_size.value()
            ax, ay = gesture["anchor"]
            if dx or dy:
                dx, dy = round((ax+dx)/step)*step-ax, round((ay+dy)/step)*step-ay
        if gesture.get("axis")==0:
            dy = 0
        if gesture.get("axis")==1:
            dx = 0
        if rotate and hasattr(self, "terrain"):
            delta_angle = degrees - gesture.get("last_rotation", 0)
            if not self._move_allowed(gesture["members"], 0, 0, delta_angle, gesture["center"]):
                return
            gesture["last_rotation"] = degrees
        if not rotate:
            first, x0, y0, *_ = gesture["entries"][0]
            if not self._move_allowed(gesture["members"], dx+x0-first.xy[0], dy+y0-first.xy[1]):
                return
        if not gesture["changed"]:
            if not (degrees if rotate else (dx or dy)):
                return
            self.checkpoint()
            gesture["changed"] = True
        for entry, x, y, z, angle in gesture["entries"]:
            if rotate:
                nx,ny = rotate_xy(x,y,gesture["center"],degrees)
                if hasattr(self, "terrain"):
                    z = moved_height(self, entry, (x,y), (nx,ny), z)
                entry.set_transform(nx,ny,z,(angle+degrees)%360)
            else:
                nx, ny = x+dx, y+dy
                nz = moved_height(self, entry, (x,y), (nx,ny), z)
                entry.set_transform(nx, ny, nz, angle)
        self.refresh_placements(geometry=True, update_minimap=False, moving=gesture["members"])

    def face_object_gesture(self, gesture, target):
        x, y = self.world_point(target)
        if len(gesture["members"])>1:
            cx,cy = gesture["center"]
            self.update_object_gesture(gesture,QPointF(),
                math.degrees(math.atan2(y-cy,x-cx))-gesture["entries"][-1][-1])
            return
        angles = []
        for entry, px, py, _, angle in gesture["entries"]:
            if math.hypot(x-px, y-py) > 1:
                target_angle = math.degrees(math.atan2(y-py, x-px)) % 360
                if abs((target_angle-angle+180) % 360-180) > 1e-5:
                    angles.append((entry, target_angle))
        if angles:
            if not gesture["changed"]:
                self.checkpoint()
                gesture["changed"] = True
            for entry, angle in angles:
                entry.angle = angle

    def _sync_transform_properties(self):
        if self.selected is None:
            return
        x, y = self.selected.xy
        self.object_x.setValue(x)
        self.object_y.setValue(y)
        self.object_z.setValue(self.selected.z)
        self.angle.setValue(self.selected.angle % 360)
        self._show_placement_scales(self.selected)
        self._capture_property_baseline()

    def finish_object_gesture(self, gesture):
        if gesture["changed"]:
            self._sync_transform_properties()
            self.refresh_placements(geometry=True)

    def toggle_full_screen(self):
        if self.isFullScreen():
            if self._was_maximized:
                self.showMaximized()
            else:
                self.showNormal()
        else:
            self._was_maximized = self.isMaximized()
            self.showFullScreen()

    def _setup_placement_escape(self):
        # An application-wide Python event filter also wraps Qt Quick's internal
        # hover targets in WebEngine, which can crash Shiboken during placement.
        cancel = QAction(self)
        cancel.setShortcut(QKeySequence(Qt.Key.Key_Escape))
        cancel.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        cancel.setAutoRepeat(False)
        cancel.setEnabled(self.mode.currentData() in ("place","workshop","start"))
        cancel.triggered.connect(lambda: self.set_tool("select"))
        self.mode.currentIndexChanged.connect(
            lambda: cancel.setEnabled(self.mode.currentData() in ("place","workshop","start")))
        self.addAction(cancel)

    def update_dock_tabs(self):
        for bar in self.panel_host.findChildren(QTabBar):
            titles = [bar.tabText(i) or bar.tabToolTip(i) for i in range(bar.count())]
            if not titles or any(t not in self._dock_icons for t in titles):
                continue
            compact = sum(bar.fontMetrics().horizontalAdvance(t)+52 for t in titles)>bar.width()
            bar.installEventFilter(self)
            bar.setProperty("compactTools",compact)
            bar.setUsesScrollButtons(False)
            bar.setExpanding(True)
            bar.setElideMode(Qt.ElideRight)
            for i,title in enumerate(titles):
                bar.setTabToolTip(i,title)
                bar.setTabIcon(i,self._dock_icons[title])
            bar.update()

    def eventFilter(self, watched, event):
        # QMainWindow rewrites tabText with the dock title on every layout.
        # Remove the label only while painting, retaining accessibility and tooltips.
        if isinstance(watched,QTabBar) and event.type()==QEvent.Paint and watched.property("compactTools"):
            painter = QStylePainter(watched)
            for i in range(watched.count()):
                option = QStyleOptionTab()
                watched.initStyleOption(option,i)
                option.text = ""
                painter.drawControl(QStyle.CE_TabBarTab,option)
            painter.end()
            return True
        if isinstance(watched,(QDockWidget,QTabBar)) and event.type()==QEvent.Resize and hasattr(self,"_dock_timer"):
            self._dock_timer.start(0)
        return super().eventFilter(watched, event)

    def set_tool(self, key, button=None):
        if key != "mark":
            self.portal_pick = None
        self.mode.setCurrentIndex(self.mode.findData(key))
        self._update_owner_editability()
        if button is not None:
            button.setChecked(True)

    def _update_owner_editability(self, *_):
        if not hasattr(self, "owner"):
            return
        if self.mode.currentData() == "place":
            supported = self.kind.currentData() in ("unit", "item")
        else:
            entries = self._editable_group() if hasattr(self, "selection") else []
            supported = any(entry.unit_file for entry in entries) if entries else True
        self.owner.setEnabled(supported)
        if hasattr(self,"object_z"):
            self.object_z.setEnabled(True)
        if hasattr(self,"axis_buttons"):
            scale_allowed = bool(self.available_axes("scale",self.selection))
            self.axis_buttons["scale"].setEnabled(not self.selection or scale_allowed)
            if self.selection and self.axis_mode=="scale" and not scale_allowed:
                self.set_axis("")
        if hasattr(self, "tilt_panel"):
            self._show_tilt()
        if hasattr(self, "scale_values"):
            for i,control in enumerate(self.scale_values):
                control.setEnabled(not self.grouped() and (not i or not supported))
                control.setToolTip("Независимый масштаб декорации или разрушаемого объекта.")
        self.owner.setToolTip(
            "Владелец сохраняется для юнитов и предметов."
            if supported else "У декораций и разрушаемых объектов владелец не хранится в карте.")

    def make_tool_group(self, form, label, specs):
        box = QGroupBox(label)
        grid = QGridLayout(box)
        grid.setContentsMargins(3, 5, 3, 3)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        for index, (_, description, key) in enumerate(specs):
            button = QToolButton()
            button.setText(description)
            _set_svg_icon(button, key if key in _ICON_PATHS else "apply")
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            button.setMinimumHeight(23)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.setToolTip(
                "Начните на нужной высоте и проведите кистью по уступу. "
                "Выравнивает также уровни обрывов и убирает пандусы."
                if key == "flatten" else description)
            button.setAccessibleName(description)
            button.setCheckable(True)
            button.clicked.connect(lambda _=False, target=button, tool=key: self.set_tool(tool, target))
            self.mode.currentIndexChanged.connect(
                lambda _=0, target=button, tool=key: target.setChecked(self.mode.currentData() == tool))
            grid.addWidget(button, index, 0)
        form.addRow(box)

    def toggle_scene_preview(self, key, enabled):
        if enabled:
            self.views.setCurrentIndex(0)
            self.visibility["heat" if key == "player" else "player"].setChecked(False)
            if key == "player":
                self._previous_tool = self.mode.currentData()
                self.set_tool("pan")
                self._preview_shortcuts = [action for action in self.actions()+self.views.actions()
                                           if action.isEnabled() and not action.shortcut().isEmpty()
                                           and action.shortcut() != QKeySequence("F11")]
                for action in self._preview_shortcuts:
                    action.setEnabled(False)
            self.views.currentWidget().setFocus()
        elif key == "player":
            for action in self._preview_shortcuts:
                action.setEnabled(True)
            if self.mode.currentData() == "pan":
                previous = self._previous_tool
                self.set_tool("select" if previous == "workshop" else previous)
        self.exit_player_view.setEnabled(self.visibility["player"].isChecked())
        self.viewport3d.send_controls()
        self._update_hint()

    def install_view_options(self):
        self.visibility = {}
        self.exit_player_view = QAction(self)
        self.exit_player_view.setEnabled(False)
        self.exit_player_view.setShortcut(QKeySequence(Qt.Key.Key_Escape))
        self.exit_player_view.setAutoRepeat(False)
        self.exit_player_view.triggered.connect(lambda: self.visibility["player"].setChecked(False))
        self.addAction(self.exit_player_view)
        for key, text in (("player", "Глазами игрока"), ("heat", "Тепловая карта производительности")):
            action = self.view_menu.addAction(text)
            action.setCheckable(True)
            action.toggled.connect(lambda enabled, k=key: self.toggle_scene_preview(k, enabled))
            self.visibility[key] = action
        self.mode.currentIndexChanged.connect(
            lambda: self.visibility["player"].setChecked(False) if self.mode.currentData() != "pan" else None)
        self.view_menu.addSeparator()
        for key, label, checked, shortcut in (
            ("terrain", "Рельеф", True, "Ctrl+T"),
            ("doodads", "Декорации", True, "Ctrl+D"),
            ("units", "Войска и предметы", True, "Ctrl+U"),
            ("regions", "Области карты", True, ""),
            ("marks", "Метки карты", self.marks_visible, ""),
            ("helpers", "Блокираторы и платформы", True, ""),
            ("water", "Вода", True, "W"),
            ("shadows", "Тени объектов", True, "S"),
            ("lighting", "Освещение сцены", True, "L"),
            ("localLights", "Локальные источники света", True, ""),
            ("blight", "Порча", True, ""),
            ("boundary", "Границы", True, ""),
            ("ramps", "Пандусы (W3E)", False, ""),
            ("grid", "Сетка", False, "G"),
            ("compatible3d", "Совместимый вывод 3D (Windows)", False, ""),
        ):
            action = self.view_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(checked)
            if key == "compatible3d":
                action.setVisible(sys.platform == "win32")
            action.setShortcut(shortcut)
            action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            self.views.addAction(action)
            self.visibility[key] = action
            if key == "marks":
                action.toggled.connect(self.set_marks_visible)
            elif key in ("shadows", "localLights", "compatible3d"):
                action.toggled.connect(self.viewport3d.send_controls)
            else:
                action.toggled.connect(self.update_view_options)
        self.view_menu.addSeparator()
        path = self.view_menu.addAction("Карта путей (WPM)")
        path.setCheckable(True)
        path.setToolTip("Красный — ходьба, синий — полёт, оранжевый — строительство")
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
        self.minimap.update()
        self.views.setCurrentIndex(1)
        self.canvas.fitInView(self.canvas.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def open_minimap(self):
        self._minimap_hidden_for_width = False
        self.minimap_scroll.setVisible(self.minimap_scroll.isHidden())

    def _change_object_kind(self, *_):
        if self.kind.currentData() in ("region", "mark"):
            self._update_selection([])
            self.selected_mark = None
            self.selected_marks.clear()
            self.selected_region = None
            self.refresh_placements()
            self.viewport3d.send_controls()
            return
        self.select_entry(None)
        self._schedule_placed_list_refresh()
        self.viewport3d.send_controls()
        if not getattr(self, "_quick_pick", False):
            dock = self.tool_docks["Объекты"]
            dock.show()
            dock.raise_()

    def change_view(self, index):
        if index and hasattr(self, "visibility"):
            for key in ("player","heat"):
                self.visibility[key].setChecked(False)
                self.visibility[key].setEnabled(self.views.isTabEnabled(0))
        self.minimap.update()
        self.viewport3d.activate(index == 0)
        self._update_hint()
        if index == 1:
            if self.placements_2d_dirty:
                self.refresh_placements()
            if self.canvas.transform().isIdentity():
                self.fit()

    def status_3d_error(self, reason):
        self.status.setText(reason)
        self.views.setCurrentIndex(1)
        self.views.setTabEnabled(0, False)
        for key in ("player","heat"):
            self.visibility[key].setEnabled(False)
        self._scene_finished()

    def checkpoint(self):
        self._tilt_edit = None
        self._stroke_height = None
        self._flatten_tiles.clear()
        self.past.append(self.snapshot())
        del self.past[:-12]
        self.future.clear()
        self.modified = True

    def snapshot(self):
        files = self.terrain.encode(), self.pathing.encode(), self.decoration.encode(), self.units.encode()
        tilts = {i:e.tilt for i,e in enumerate(self.decoration.entries) if e.tilt is not None}
        return (tuple(zlib.compress(raw, 1) for raw in files), dict(self.managed), dict(self.pending_assets),
                list(self.groups), json.dumps(self.portals), json.dumps([self.layers,self.layer_members]), tilts)

    def restore(self, state):
        self._stroke_height = None
        self._flatten_tiles.clear()
        files, self.managed, self.pending_assets, self.groups, config, layers, tilts = state
        self.layers,self.layer_members = json.loads(layers)
        self.workshop.reset()
        self.workshop.refresh_layers()
        self.portals = json.loads(config)
        self.portal_pick = None
        terrain, path, decoration, units = (zlib.decompress(raw) for raw in files)
        self.terrain = Terrain(terrain)
        self.pathing = Pathing(path, self.terrain)
        self.decoration = Placements(decoration, False)
        for i, angles in tilts.items():
            self.decoration.entries[i].tilt = angles
        self.units = Placements(units, True)
        self.selected = None
        self.selection = []
        self.selection_label.clear()
        self._update_owner_editability()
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
            button.setFixedSize(34, 34)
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
            image = decode_terrain_texture(data)
            if (image.width,image.height) not in ((256,256),(512,256),(512,512),(1024,512)):
                raise ValueError("Выберите атлас покрытия с переходами, а не отдельную текстуру.")
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Импорт покрытия", str(exc))
            return
        self.checkpoint()
        index = self.terrain.add_tile(raw) if separate else self.palette.currentIndex()
        self.pending_assets[self.catalog[raw][1]] = data
        self._preloaded_tile_decodes.pop(raw, None)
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
            texture = self._preloaded_tile_decodes.get(raw)
            if raw not in self._preloaded_tile_decodes:
                data = self.pending_assets.get(path) or self.assets.texture(path, (None,None,None), Event())
                try:
                    texture = decode_terrain_texture(data) if data else None
                except (ValueError, OSError):
                    texture = None
            if texture:
                try:
                    array = np.frombuffer(texture.rgba, dtype=np.uint8).reshape(texture.height,texture.width,4)
                    size = texture.height // 4
                    if size < 1 or texture.width < size * 4:
                        raise ValueError("Invalid terrain atlas")
                    image = QImage(texture.rgba, texture.width, texture.height, texture.width * 4,
                                   QImage.Format.Format_RGBA8888).copy()
                    wide = texture.width >= 2 * texture.height
                    # Terrain tiles use 4x4 cells in a 256x256 atlas and 8x4
                    # cells in a 512x256 atlas. The WebGL texture array has a
                    # fixed 512x256 layer, so pad narrow atlases on the right;
                    # stretching them to 512px changes each tile's UV scale.
                    atlas = QImage(512, 256, QImage.Format.Format_RGBA8888)
                    atlas.fill(Qt.GlobalColor.transparent)
                    painter = QPainter(atlas)
                    source = image.scaled(
                        512 if wide else 256, 256,
                        Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation)
                    painter.drawImage(0, 0, source)
                    painter.end()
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
        self.workshop.overlay = None
        self.canvas.scene().clear()
        self.canvas.scene().setSceneRect(0,0,self.terrain.width-1,self.terrain.height-1)
        self.ground = TerrainSurface(self)
        self.canvas.scene().addItem(self.ground)
        self.refresh_ground()
        self.refresh_placements()

    def refresh_ground(self, *, patch=None):
        self.viewport3d.invalidate(ground_patch=patch)
        self._overview_dirty = True
        if not self._overview_running and not self._overview_timer.isActive():
            self._overview_timer.start(90 if patch else 25)

    def minimap_overlay(self):
        if self._minimap_objects is None:
            def color(entry):
                return decoration_color(self.db, self._placement_kind(entry), entry.rawcode)
            objects = decoration_overlay(self.terrain, self.decoration.entries, color)
            self._minimap_objects = objects, QImage(
                objects.tobytes(), objects.width, objects.height, objects.width*4,
                QImage.Format.Format_RGBA8888).copy()
        return self._minimap_objects[1]

    def _game_minimap(self):
        # Do not use the last asynchronous QPixmap: it can predate the final
        # stroke and may include a pathing overlay or hidden terrain/water.
        t = self.terrain
        image = _OverviewJob.make_image(t.width, t.height, bytes(t.points),
                                        self._overview_palette(), self.water_offset,
                                        True, True, True, None)
        pixels = np.frombuffer(image.constBits(), dtype=np.uint8).reshape(
            image.height(), image.bytesPerLine())[:, :image.width()*3]
        self.minimap_overlay()
        return minimap_blp(t, self.playable_margins, pixels.tobytes(), self._minimap_objects[0])

    def _overview_palette(self):
        palette = np.zeros((16,3),dtype=np.uint8)
        for i, raw in enumerate(self.terrain.tiles):
            color = self.get_tile_color(raw)
            palette[i] = color.red(), color.green(), color.blue()
        return palette

    def _start_overview(self):
        self._overview_dirty = False
        self._overview_running = True
        job = _OverviewJob(
            self.terrain.width, self.terrain.height, bytes(self.terrain.points), self._overview_palette(),
            self.water_offset, self.visibility["lighting"].isChecked(),
            self.visibility["water"].isChecked(), self.visibility["terrain"].isChecked(),
            self.display_pathing() if self.path_overlay.isChecked() else None,
            self.visibility["blight"].isChecked())
        job.signals.finished.connect(self._overview_finished)
        QThreadPool.globalInstance().start(job)

    @Slot(QImage, str)
    def _overview_finished(self, image, error):
        self._overview_running = False
        if self._overview_dirty:
            self._overview_timer.start()
            return
        if error:
            self.status.setText(f"Не удалось построить обзор карты. {error}")
        else:
            self.ground.setPixmap(QPixmap.fromImage(image))
            self.minimap.update()
        self._overview_ready = True
        self._finish_initial_loading()

    def refresh_placements(self, *, geometry=False, selection_only=False, update_minimap=True, moving=()):
        if not selection_only:
            self._object_paths = None
            self._paths_generation += 1
            if not moving:
                self._moving_paths = None
                self.ensure_object_paths()
        self.viewport3d.invalidate(objects=True, geometry=geometry, selection_only=selection_only, moving=moving)
        if not geometry and not selection_only:
            self._schedule_placed_list_refresh()
        if not selection_only:
            self._minimap_objects = None
            if update_minimap:
                self.minimap.update()
        self.placements_2d_dirty = self.views.currentIndex() != 1
        if self.placements_2d_dirty:
            return
        scene = self.canvas.scene()
        for item in scene.items():
            if item != self.ground and item is not self.workshop.overlay:
                scene.removeItem(item)
        for layer, files, color, radius in (
            ("doodads", self.decoration, "#bac8a8", .20), ("units", self.units, "#ffe392", .51)
        ):
            if not self.visibility[layer].isChecked():
                continue
            path = QPainterPath()
            for entry in files.entries:
                if not self.layer_allows(entry, view=True):
                    continue
                x,y = self.scene_point(*entry.xy)
                helper = self.decoration_helper(entry)
                if helper:
                    if self.visibility["helpers"].isChecked():
                        marker = scene.addRect(x-.30, y-.30, .60, .60,
                                               QPen(QColor("#d98cff"), .12))
                        marker.setZValue(1)
                    continue
                if entry.rawcode == "sloc":
                    team_color = PLAYER_COLORS[entry.owner] if 0 <= entry.owner < len(PLAYER_COLORS) else color
                    marker = scene.addPath(start_marker_path(x, y), QPen(QColor("#282020"), .035),
                                           QColor(team_color))
                    marker.setToolTip(f"Исходная позиция · игрок {entry.owner+1}")
                    marker.setZValue(1)
                else:
                    path.addEllipse(QPointF(x,y),radius,radius)
            scene.addPath(path, QPen(Qt.PenStyle.NoPen), QColor(color))
        for entry in self.selection:
            x,y = self.scene_point(*entry.xy)
            active = entry is self.selected
            radius = START_RADIUS + .2 if entry.rawcode == "sloc" else .8
            marker = scene.addEllipse(x-radius,y-radius,2*radius,2*radius,
                QPen(QColor("#fff0a6" if active else "#65d5ff"),.25 if active else .18))
            marker.setZValue(2)
            if self.path_overlay.isChecked() and (radius := self.collision_radius(entry)/TILE_SIZE):
                scene.addEllipse(x-radius, y-radius, 2*radius, 2*radius, QPen(QColor("#55e4ff"), .06)).setZValue(3)
            if target := self.portal_target(entry):
                tx, ty = target[0], self.terrain.height-1-target[1]
                pen = QPen(QColor("#54ecff"), .12)
                scene.addLine(x, y, tx, ty, pen).setZValue(3)
                angle = math.atan2(ty-y, tx-x)
                for a in (angle-.5, angle+.5):
                    scene.addLine(tx, ty, tx-math.cos(a), ty-math.sin(a), pen).setZValue(3)
        for key, mark in self.marks.items():
            if not self.marks_visible:
                break
            x, y = self.scene_point(mark["x"], mark["y"])
            color = QColor(mark["color"])
            radius = float(mark.get("radius", 256)) / TILE_SIZE
            if radius > 0:
                area_color = QColor(color)
                area_color.setAlpha(45)
                outline_color = QColor(color)
                outline_color.setAlpha(190)
                area = scene.addEllipse(x-radius, y-radius, radius*2, radius*2,
                                        QPen(outline_color, 1.5), area_color)
                area.setZValue(2.5)
            hit = scene.addEllipse(-12, -30, 24, 32, QPen(Qt.PenStyle.NoPen),
                                   QColor(color.red(), color.green(), color.blue(), 1))
            hit.setPos(x, y)
            hit.setFlag(hit.GraphicsItemFlag.ItemIgnoresTransformations)
            hit.setZValue(2.9)
            hit.setData(0, key)
            hit.setToolTip(self.mark_tooltip(mark) or "Метка")
            hit.setAcceptHoverEvents(True)
            # Keep the pin a consistent screen size at every map zoom level.
            # Its tip sits on the saved map coordinate; the rounded head makes
            # it read as a location marker instead of another terrain dot.
            pin_shape = QPainterPath()
            pin_shape.moveTo(0, 0)
            pin_shape.cubicTo(-2, -4, -11, -11, -11, -17)
            pin_shape.arcTo(-11, -28, 22, 22, 180, -180)
            pin_shape.cubicTo(11, -11, 2, -4, 0, 0)
            pin_shape.closeSubpath()
            pin = scene.addPath(pin_shape, QPen(
                QColor("#fff0a6" if key == self.selected_mark else "#14191f"), 2), color)
            pin.setPos(x, y)
            pin.setFlag(pin.GraphicsItemFlag.ItemIgnoresTransformations)
            pin.setZValue(3)
            pin.setData(0, key)
            pin.setToolTip(self.mark_tooltip(mark) or "Метка")
            pin.setAcceptHoverEvents(True)
            center_dot = scene.addEllipse(-3, -23, 6, 6, QPen(Qt.PenStyle.NoPen),
                                          QColor("#fff0d2"))
            center_dot.setPos(x, y)
            center_dot.setFlag(center_dot.GraphicsItemFlag.ItemIgnoresTransformations)
            center_dot.setZValue(3.1)
        self.minimap.update()

    def _schedule_placed_list_refresh(self, *_):
        self._placed_refresh_generation += 1
        if hasattr(self, "_placed_list_timer"):
            self._placed_list_timer.start()

    def _refresh_placed_list(self):
        generation = self._placed_refresh_generation
        query = self.placed_filter.text().casefold().replace("ё", "е").strip()
        kind = self.kind.currentData()
        placements = self.units if kind in ("unit", "item") else self.decoration
        self._placed_refresh_state = {
            "generation": generation, "query": query, "kind": kind,
            "source": list(placements.entries), "index": 0, "rows": [],
        }
        selection = self.placed_list.selectionModel()
        blocked = selection.blockSignals(True)
        self.placed_list_model.replace_rows([], loading=True)
        selection.blockSignals(blocked)
        QTimer.singleShot(1, self, lambda: self._continue_placed_list_refresh(generation))

    def _continue_placed_list_refresh(self, generation):
        state = self._placed_refresh_state
        if generation != self._placed_refresh_generation or state["generation"] != generation:
            return
        source = state["source"]
        end = min(len(source), state["index"] + 350)
        kind, query, rows = state["kind"], state["query"], state["rows"]
        for entry in source[state["index"]:end]:
            if not self.layer_allows(entry) or self.selection_kind(entry) != kind:
                continue
            name_key = kind, entry.rawcode
            if name_key not in self._placed_name_cache:
                obj = self.db.get_object(self._placement_kind(entry), entry.rawcode)
                self._placed_icons[name_key] = obj.icon_path if obj else ""
                self._placed_name_cache[name_key] = obj.display_name if obj else entry.rawcode
            name = self._placed_name_cache[name_key]
            if entry.rawcode == "sloc":
                name = f"Начальная позиция · игрок {entry.owner + 1}"
            if not query or query in f"{name} {entry.rawcode} {kind} {entry.id}".casefold().replace("ё", "е"):
                rows.append((kind, name, entry))
        state["index"] = end
        if end < len(source):
            QTimer.singleShot(1, self, lambda: self._continue_placed_list_refresh(generation))
            return
        rows.sort(key=lambda row: (row[1].casefold(), row[2].id))
        selection = self.placed_list.selectionModel()
        blocked = selection.blockSignals(True)
        self.placed_list_model.replace_rows(rows)
        self._sync_placed_list_selection()
        selection.blockSignals(blocked)

    def _sync_placed_list_selection(self):
        model = self.placed_list_model
        selection = self.placed_list.selectionModel()
        blocked = selection.blockSignals(True)
        indexes = QItemSelection()
        rows = sorted(row for entry in self.selection
                      if (row := model.row_by_entry.get(id(entry))) is not None)
        if rows:
            first = last = rows[0]
            for row in rows[1:]:
                if row != last+1:
                    indexes.select(model.index(first, 0), model.index(last, 0))
                    first = row
                last = row
            indexes.select(model.index(first, 0), model.index(last, 0))
        selection.select(indexes, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        selection.blockSignals(blocked)
        self.placed_list.viewport().update()

    def placed_menu(self,pos):
        index = self.placed_list.indexAt(pos)
        entry = index.data(Qt.UserRole)
        if entry is None:
            return
        if entry not in self.selection:
            self.select_entry(entry)
        menu = QMenu(self)
        menu.addAction("Перейти к объекту",lambda: self._navigate_to_placed_item(index))
        menu.addAction("Редактировать…",self.edit_selection)
        menu.addAction("Копировать",self.copy_selection)
        menu.addAction("Редактор объекта",self.focus_object_definition)
        menu.addAction("Удалить",self.remove_selection)
        menu.exec(self.placed_list.viewport().mapToGlobal(pos))

    def _placed_list_selection_changed(self):
        entries = [index.data(Qt.ItemDataRole.UserRole)
                   for index in self.placed_list.selectionModel().selectedIndexes()]
        self._update_selection([entry for entry in entries if entry is not None], sync_list=True)

    def _navigate_to_placed_item(self, item):
        entry = item.data(Qt.ItemDataRole.UserRole)
        if entry is None:
            return
        self.select_entry(entry)
        x, y = self.scene_point(*entry.xy)
        self.canvas.centerOn(x, y)
        self.viewport3d.navigate(x, self.terrain.height-1-y)

    def _edit_placed_item(self, item):
        entry = item.data(Qt.ItemDataRole.UserRole)
        if entry is None:
            return
        if entry not in self.selection:
            self.select_entry(entry)
        x, y = self.scene_point(*entry.xy)
        self.canvas.centerOn(x, y)
        self.viewport3d.navigate(x, self.terrain.height-1-y)
        self.edit_selection()

    def edit_selection(self):
        if self.selected_mark is not None:
            self.edit_mark(self.selected_mark)
            return
        entries = list(self._editable_group())
        if not entries:
            return
        dialog = QuickObjectEditDialog(self, entries)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            if self._apply_quick_edit(entries, dialog.values(), dialog.initial_values) is False:
                return
            panel = dialog.portal
            if panel:
                key = str(panel.entry.id)
                rule = panel.rule()
                if panel.pick:
                    self.portal_pick = key, rule, panel.auto.isChecked()
                    self.set_tool("mark")
                    self.status.setText("Укажите точку выхода портала на карте")
                else:
                    self._set_portal(key, rule, panel.auto.isChecked())

    def _set_portal(self, key, rule, auto):
        if self.portals["rules"].get(key) == rule and self.portals["auto"] == auto:
            return
        self.checkpoint()
        self.portals["auto"] = auto
        if rule:
            self.portals["rules"][key] = rule
        else:
            self.portals["rules"].pop(key, None)
        self.refresh_placements(selection_only=True)

    def portal_target(self, entry):
        if not entry.unit_file:
            return None
        rule = self.portals["rules"].get(str(entry.id))
        if rule:
            try:
                x, y = portals.destination(rule, {e.id:e for e in self.units.entries}, self.regions, self.marks)
                px, py = self.scene_point(x, y)
                return px, self.terrain.height-1-py, self.height_at(x, y)/TILE_SIZE
            except (KeyError, ValueError):
                return None

    def _apply_quick_edit(self, entries, values, baseline):
        anchor = self.selected if self.selected in entries else entries[0]
        x, y = anchor.xy
        changed = {key: values[key] != baseline[key] for key in baseline}
        if not any(changed.values()):
            return
        target_x = values["x"] if changed["x"] else x
        target_y = values["y"] if changed["y"] else y
        if (changed["x"] or changed["y"]) and self.snap_grid.isChecked():
            step = self.grid_size.value()
            target_x = round(target_x / step) * step
            target_y = round(target_y / step) * step
        dx, dy = target_x-x, target_y-y
        dz = values["z"]-anchor.z if changed["z"] else 0.
        turn = values["angle"]-anchor.angle if changed["angle"] else 0
        center = selection_center(entries)
        locked = self.grouped()
        if (dx or dy or turn) and not self._move_allowed(entries, dx, dy, turn, center):
            return False
        self.checkpoint()
        for entry in entries:
            ex, ey = entry.xy
            nx, ny = ex+dx, ey+dy
            if turn:
                nx,ny = rotate_xy(ex,ey,center,turn)
                nx,ny = nx+dx,ny+dy
            nz = moved_height(self, entry, (ex,ey), (nx,ny), entry.z + dz)
            entry.set_transform(nx,ny,nz,(entry.angle+turn)%360 if turn else entry.angle)
            if not locked:
                self._apply_placement_scales(entry, values, changed)
            if changed["owner"] and entry.unit_file:
                entry.owner = values["owner"]
            if changed.get("drops"):
                entry.set_drops(*values["drops"])
            if entry.unit_file:
                if changed.get("acquisition"):
                    struct.pack_into("<f",entry.raw,entry._unit_stats_offset()+4,values["acquisition"])
                for key in changed:
                    if not isinstance(key,tuple) or not changed[key]:
                        continue
                    category,code = key
                    if category=="slot":
                        entry.set_unit_row(code,(values[key],) if values[key] else None)
                    elif category=="ability":
                        entry.set_unit_row(code.encode("latin1"),values[key],True)
            for key in entry.quick_properties(self._placement_kind(entry)):
                if changed.get(key):
                    entry.set_quick_property(key, values[key])
            if changed["variation"]:
                entry.variation = values["variation"]
        self._update_selection(entries)
        self.selection_label.setText(f"Быстро изменено объектов: {len(entries)}")
        self.refresh_placements(geometry=True)
        self.refresh_placements()

    def scene_point(self,x,y):
        t = self.terrain
        return (x-t.x)/TILE_SIZE, t.height-1-(y-t.y)/TILE_SIZE

    def world_point(self,point):
        t = self.terrain
        return t.x+point.x()*TILE_SIZE, t.y+(t.height-1-point.y())*TILE_SIZE

    def show_location(self,point):
        self.last_location = point.x(), point.y()
        x,y = self.world_point(point)
        t = self.terrain
        if self.mode.currentData() == "workshop":
            self.workshop.hover(x,y)
        position = f"X {x:.0f} · Y {y:.0f} · высота {t.height_at(x,y):.0f}"
        if self.path_overlay.isChecked():
            cell = math.floor((x-t.x)/32), math.floor((y-t.y)/32)
            if cell in self._decks:
                position += f" · настил Z {self._decks[cell]:.1f}"
        if self.visibility["ramps"].isChecked():
            col = math.floor((x - t.x) / TILE_SIZE)
            row = math.floor((y - t.y) / TILE_SIZE)
            if 0 <= col < t.width - 1 and 0 <= row < t.height - 1:
                corners = [t.offset(col + dx, row + dy) for dx, dy in
                           ((0, 0), (1, 0), (0, 1), (1, 1))]
                levels = " / ".join(str(t.points[p + 6] & 15) for p in corners)
                ramp = "да" if any(t.points[p + 4] & 16 for p in corners) else "нет"
                position += f" · пандус {ramp} · уровни углов ЮЗ / ЮВ / СЗ / СВ: {levels}"
                sub_x = math.floor((x - t.x) * 4 / TILE_SIZE)
                sub_y = math.floor((y - t.y) * 4 / TILE_SIZE)
                flags = self.pathing.cells[sub_y * self.pathing.width + sub_x]
                denied = ", ".join(name for bit, name in
                                   ((PATH_WALK, "ходьба"), (PATH_FLY, "полёт"),
                                    (PATH_BUILD, "строительство")) if flags & bit)
                position += f" · WPM: {('запрет — ' + denied) if denied else 'без блокировок'}"
        self.status.setText(position)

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
        if mode == "start":
            self.place_start(point)
            return
        if self.lock_terrain_action.isChecked() and mode not in ("select", "place", "move", "pan", "mark"):
            self.status.setText("Рельеф защищён от правок; отключите защиту в меню «Вид»")
            return
        if mode == "select":
            self.select_at(point)
            return
        if mode == "mark":
            if self.portal_pick:
                key, rule, auto = self.portal_pick
                rule["x"], rule["y"] = self.world_point(point)
                self.portal_pick = None
                self._set_portal(key, rule, auto)
                self.set_tool("select")
                return
            self.place_mark(point)
            return
        if mode == "place":
            self.place_at(point)
            return
        if mode == "move":
            entries = self._editable_group()
            if entries:
                anchor = self.selected if any(item is self.selected for item in entries) else entries[0]
                target_x, target_y = self.world_point(point)
                anchor_x, anchor_y = anchor.xy
                dx, dy = target_x-anchor_x, target_y-anchor_y
                if self.snap_grid.isChecked():
                    step = self.grid_size.value()
                    target_x, target_y = round(target_x/step)*step, round(target_y/step)*step
                    dx, dy = target_x-anchor_x, target_y-anchor_y
                if not self._move_allowed(entries, dx, dy):
                    return
                for entry in entries:
                    x, y = entry.xy
                    nx, ny = x+dx, y+dy
                    z = moved_height(self, entry, (x,y), (nx,ny), entry.z)
                    entry.set_transform(nx, ny, z, entry.angle)
                self.object_x.setValue(target_x); self.object_y.setValue(target_y)
                self.object_z.setValue(anchor.z)
                self._capture_property_baseline()
                self.selection_label.setText(f"Выбрано: {len(entries)} · сдвинуто на {dx:.0f}, {dy:.0f}")
                self.refresh_placements()
            return
        x = min(t.width-1, math.floor(point.x()))
        y = max(0, t.height - 2 - math.floor(point.y()))
        r = self.radius.value()-1
        square = self.brush_shape.currentData() == "square"
        left, right = max(0, x-r), min(t.width, x+r+1)
        bottom, top = max(0, y-r), min(t.height, y+r+1)
        if mode == "flatten" and self._stroke_height is None:
            self._stroke_height = t.elevation(x, y)
        heights = None
        if mode == "smooth":
            sample_x, sample_y = max(0, left-1), max(0, bottom-1)
            points = np.frombuffer(t.points, dtype=np.uint8).reshape(t.height, t.width, 7)
            heights = tile_heights(points[sample_y:top+1, sample_x:right+1])
        flags = self.flags()
        raw = self.palette.currentData()
        rules = self.tile_rules() if mode in ("tile", "dry", "flatten") else {}
        block, clear = rules.get(raw, (0, 0))
        block |= self.catalog.get(raw, ("", "", 0))[2] & ~clear
        anchored = []
        if mode in ("raise", "lower", "flatten", "smooth", "water", "dry"):
            for e in (*self.units.entries, *self.decoration.entries):
                if e.unit_file and e.z == 0:
                    continue
                px, py = e.xy
                if left-1 <= (px-t.x)/TILE_SIZE <= right and bottom-1 <= (py-t.y)/TILE_SIZE <= top:
                    anchored.append((e, e.z - self.object_surface(e, px, py)))
        vertices = ((cx, cy) for cy in range(bottom, top) for cx in range(left, right)
                    if square or (cx-x)**2 + (cy-y)**2 <= r*r)
        if mode == "flatten":
            tile_flags = []
            for tile in t.tiles:
                deny, allow = rules.get(tile, (0, 0))
                tile_flags.append(deny | (self.catalog.get(tile, ("", "", 0))[2] & ~allow))
            t.flatten(vertices, self._stroke_height, self.pathing, water_offset=self.water_offset,
                      tile_flags=tile_flags, margins=self.playable_margins, stroke=self._flatten_tiles)
        else:
            for cx, cy in vertices:
                if mode == "tile":
                    old = t.tiles[t.tile(cx, cy)] if t.tile(cx, cy) < len(t.tiles) else None
                    old_block = self.catalog.get(old, ("", "", 0))[2] | rules.get(old, (0, 0))[0]
                    if not t.points[t.offset(cx, cy)+4] & 64:
                        self.pathing.set_tile(cx, cy, old_block & ~block, False)
                    t.set_tile(cx,cy,self.palette.currentIndex())
                    if block:
                        self.pathing.set_tile(cx, cy, block, True)
                    if clear:
                        self.pathing.set_tile(cx, cy, clear, False)
                elif mode in ("raise","lower"):
                    t.set_height(cx,cy,self.step.value()*(4 if mode=="raise" else -4))
                elif mode == "smooth":
                    current = t.height_at(t.x+cx*TILE_SIZE, t.y+cy*TILE_SIZE)
                    row, column = cy-sample_y, cx-sample_x
                    neighbors = heights[max(0, row-1):row+2, max(0, column-1):column+2]
                    goal = (current + float(neighbors.mean()) * TILE_SIZE) / 2
                    t.set_height(cx,cy,round((goal-current)*4))
                elif mode in ("water","dry"):
                    wet = t.points[t.offset(cx, cy)+4] & 64
                    t.set_water(cx, cy, mode == "water", surface_offset=self.water_offset)
                    if mode == "water":
                        self.pathing.set_tile(cx,cy,PATH_WALK|PATH_BUILD,True)
                        self.pathing.set_tile(cx,cy,64,False)
                    elif wet:
                        tile = t.tiles[t.tile(cx,cy)] if t.tile(cx,cy) < len(t.tiles) else None
                        deny, allow = rules.get(tile, (0, 0))
                        deny |= self.catalog.get(tile, ("", "", 0))[2] & ~allow
                        self.pathing.set_tile(cx,cy,PATH_WALK|PATH_BUILD,False)
                        self.pathing.set_tile(cx,cy,64|deny,True)
                elif mode in ("blight", "clear_blight"):
                    t.paint_blight(self.pathing, cx, cy, mode == "blight")
                elif mode in ("boundary", "clear_boundary"):
                    t.set_flag(cx, cy, 128, mode == "boundary")
                elif flags:
                    self.pathing.set_tile(cx,cy,flags,mode=="block")
        for e, offset in anchored:
            e.set_transform(*e.xy, self.object_surface(e, *e.xy) + offset, e.angle)
        if anchored:
            self.refresh_placements(geometry=True)
        if refresh:
            self.refresh_ground()

    def _update_hint(self):
        self.hint.setToolTip(self.CAMERA_HINT)
        if self.visibility["player"].isChecked():
            self.hint.setText("Глазами игрока · перетаскивание или стрелки · Esc — выход")
            return
        if self.visibility["heat"].isChecked():
            self.hint.setText("Наведите курсор на цветную ячейку для оценки нагрузки")
            return
        if self.mode.currentData() == "start" and self.start_player is not None:
            self.hint.setText(f"Старт игрока {self.start_player+1} · ЛКМ — поставить · Esc — отмена")
        elif self.mode.currentData() == "workshop" and self.workshop.direct:
            name = self.workshop.direct.split(":",1)[1]
            self.hint.setText(f"{name} · ЛКМ · Esc — отмена")
        elif self.mode.currentData() == "place":
            self.hint.setText("ЛКМ — разместить · Esc — отмена")
        elif self.views.currentIndex() == 1:
            self.hint.setText("Двойной щелчок — к точке в 3D")
        else:
            self.hint.setText("ПКМ — камера · Колесо — масштаб")

    def pick_object(self):
        self.library.show()
        self.library.search.setFocus()
        self.library.search.selectAll()

    def _update_object_summary(self):
        raw = self.rawcode.text().strip()
        kind = self.placement_definition_kind(raw)
        key = f"{kind}:{raw}"
        obj = self.library.objects.get(key)
        self.object_summary.setVisible(bool(obj))
        self.object_summary.setText(obj.display_name if obj else "")
        self.object_summary.setToolTip(obj.label if obj else "")
        self.library.active = key if obj else None
        self.library.results.viewport().update()
        self.library.quick.viewport().update()

    def _choose_library_object(self, kind, raw, *, quick=False):
        if kind == "destructable":
            entry = Placement(bytearray(64), False)
            entry.raw[:4] = raw.encode("latin1", errors="replace")
            kind = self.selection_kind(entry)
        if self.selection:
            self.select_entry(None)
        if quick:
            self.workshop.hide()
            self._quick_pick = True
            try:
                self.kind.setCurrentIndex(self.kind.findData(kind))
            finally:
                self._quick_pick = False
        else:
            self._activate_object_layer(kind)
        if self.rawcode.text() != raw:
            self.variation_value.setValue(0)
        self.rawcode.setText(raw)
        self.set_tool("place")
        self.views.currentWidget().setFocus()

    def path_profile(self, kind, raw):
        key = kind, raw
        if key not in self._path_profiles:
            field = {"unit":"upat","destructable":"bptx","doodad":"dptx"}.get(kind)
            path = str(self.db.effective_value(kind,raw,field) or "") if field else ""
            move = self.db.effective_value(kind,raw,"umvt") if kind=="unit" else ""
            self._path_profiles[key] = (path if path not in ("_", "-", "none") else "", move)
        return self._path_profiles[key]

    def _deck_height(self, entry):
        if entry.unit_file:
            return None
        kind, raw = self._placement_kind(entry), entry.rawcode
        if (kind, raw) not in self._walkable:
            field = "bwal" if kind == "destructable" else "dwlk"
            self._walkable[kind, raw] = str(self.db.effective_value(kind, raw, field)).lower() in ("1", "true", "1.0")
        return entry.z if self._walkable[kind, raw] else None

    def collision_radius(self, entry):
        if not entry.unit_file or self._placement_kind(entry) != "unit":
            return 0
        raw = entry.rawcode
        if raw not in self._radii:
            try:
                radius = float(self.db.effective_value("unit", raw, "ucol"))
            except (TypeError, ValueError):
                radius = 0
            self._radii[raw] = min(1024, max(0, radius))
        return self._radii[raw]

    def object_surface(self, entry, x, y):
        if not entry.unit_file:
            return self.terrain.height_at(x, y)
        return self.surface_for(self._placement_kind(entry), entry.rawcode, x, y)

    def surface_for(self, kind, raw, x, y):
        t = self.terrain
        if kind not in ("unit", "item"):
            return t.height_at(x, y)
        move = self.path_profile(kind, raw)[1]
        if move in ("float", "amph", "hover", "fly"):
            ix = max(0, min(t.width-1, math.floor((x-t.x)/TILE_SIZE)))
            iy = max(0, min(t.height-1, math.floor((y-t.y)/TILE_SIZE)))
            p = t.offset(ix, iy)
            if t.points[p+4] & 64:
                level = struct.unpack_from("<H", t.points, p+2)[0] & 0x3fff
                water = (level-8192)/4 + self.water_offset*TILE_SIZE
                ground = t.height_at(x, y) if move == "float" else self.height_at(x, y)
                return max(water, ground)
        return self.height_at(x, y)

    def height_at(self, x, y):
        t = self.terrain
        cell = math.floor((x-t.x)/32), math.floor((y-t.y)/32)
        return max(t.height_at(x, y), self._decks.get(cell, -math.inf))

    def _move_allowed(self, entries, dx, dy, turn=0, center=None):
        if QApplication.keyboardModifiers() & Qt.AltModifier:
            return True
        units = [e for e in entries if e.unit_file and e.rawcode != "sloc"]
        if not units:
            return True
        # Keep a fixed collision map throughout a drag, excluding the selection.
        key = tuple(map(id, entries))
        if self._moving_paths is None or self._moving_paths[0] != key:
            if self._object_paths is None:
                self.ensure_object_paths()
                self.status.setText("Загружается карта путей…")
                return False
            grid = self._object_paths
            if any(self.path_profile(self._placement_kind(e), e.rawcode)[0] for e in entries):
                grid = np.zeros_like(grid)
                excluded = set(key)
                for e in (*self.decoration.entries, *self.units.entries):
                    if id(e) in excluded:
                        continue
                    path, _ = self.path_profile(self._placement_kind(e), e.rawcode)
                    mask = self._path_files.get(path)
                    if mask is None:
                        continue
                    mask = np.rot90(mask, -round((e.angle-90)/90))
                    h, w = mask.shape
                    x = math.floor((e.xy[0]-self.terrain.x)/32)-w//2
                    y = math.floor((e.xy[1]-self.terrain.y)/32)-h//2
                    l, b = max(0,x), max(0,y)
                    r, t = min(grid.shape[1],x+w), min(grid.shape[0],y+h)
                    if r>l and t>b:
                        grid[b:t,l:r] |= mask[b-y:t-y,l-x:r-x]
            self._moving_paths = key, grid
        for e in units:
            x, y = rotate_xy(*e.xy, center, turn) if turn else e.xy
            point = QPointF(*self.scene_point(x+dx, y+dy))
            if not self._allowed_at(point, self._placement_kind(e), e.rawcode, e.angle+turn, self._moving_paths[1]):
                self.status.setText(f"{e.rawcode} · {self._placement_error} · Alt для обхода")
                return False
        return True

    def ensure_object_paths(self):
        if self._paths_busy or self._object_paths is not None:
            return
        self._paths_busy = True
        generation = self._paths_generation
        entries = iter((*self.decoration.entries,*self.units.entries))
        groups = {}
        t = self.terrain

        def collect():
            if generation != self._paths_generation:
                self._paths_busy = False
                self.ensure_object_paths()
                return
            # ObjectDB belongs to the UI thread. Resolve definitions in short
            # batches, then decode masks and stamp the complete grid off-thread.
            from time import monotonic
            deadline = monotonic()+.005
            for entry in entries:
                path,_ = self.path_profile(self._placement_kind(entry),entry.rawcode)
                if path and math.isfinite(entry.angle):
                    x,y = entry.xy
                    if math.isfinite(x) and math.isfinite(y):
                        centers = groups.setdefault((path,round((entry.angle-90)/90)%4),[])
                        centers.append((math.floor((x-t.x)/32), math.floor((y-t.y)/32),
                                        self._deck_height(entry)))
                if monotonic() >= deadline:
                    QTimer.singleShot(0,self,collect)
                    return
            path,_ = self.path_profile(self.kind.currentData(),self.rawcode.text().strip())
            if path:
                groups.setdefault((path,0),[])
            job = _ObjectPathsJob(generation,(self.pathing.height,self.pathing.width),
                                  groups,self._path_files,self.assets)
            job.signals.ready.connect(self._paths_ready)
            QThreadPool.globalInstance().start(job)
        QTimer.singleShot(0,self,collect)

    @Slot(int, object, object)
    def _paths_ready(self,generation,grid,masks):
        self._paths_busy = False
        self._path_files.update(masks)
        if generation == self._paths_generation:
            previous = self._decks
            self._object_paths, self._decks = grid
            if previous != self._decks:
                self.viewport3d.invalidate(objects=True, geometry=True)
        else:
            self.ensure_object_paths()
            return
        if self.path_overlay.isChecked():
            self.refresh_ground()
        if self.mode.currentData()=="place" and self.viewport3d.ready and self.last_location:
            x,sy = self.last_location
            self.viewport3d.preview_at(x,self.terrain.height-1-sy,QPointF(x,sy))

    def display_pathing(self):
        self.ensure_object_paths()
        if self._object_paths is None:
            return bytes(self.pathing.cells)
        result = np.frombuffer(self.pathing.cells,np.uint8).reshape(self._object_paths.shape).copy()
        for x, y in self._decks:
            if 0 <= x < self.pathing.width and 0 <= y < self.pathing.height:
                result[y, x] = (int(result[y, x]) & ~PATH_WALK) | 1
        return (result | self._object_paths).tobytes()

    def placement_definition_kind(self,raw):
        kind = self.kind.currentData()
        if kind=="doodad" and re.fullmatch("[A-Za-z0-9_]{4}",raw):
            entry = Placement(bytearray(64),False)
            entry.raw[:4] = raw.encode()
            if self._placement_kind(entry)=="destructable" and self.decoration_helper(entry):
                return "destructable"
        return kind

    def placement_point(self, point):
        if not self.snap_grid.isChecked() or QApplication.keyboardModifiers() & Qt.AltModifier:
            return point
        raw = self.rawcode.text().strip()
        path, _ = self.path_profile(self.placement_definition_kind(raw), raw)
        mask = self._path_files.get(path)
        x, y = self.world_point(point)
        step = self.grid_size.value()
        if mask is not None:
            h, w = np.rot90(mask, -round((self.angle.value()-90)/90)).shape
            # Odd footprints center on a cell, even footprints on an edge.
            step = max(32, round(step/32)*32)
            ox, oy = (w % 2)*16, (h % 2)*16
        else:
            ox = oy = 0
        return QPointF(*self.scene_point(ox + round((x-ox)/step)*step, oy + round((y-oy)/step)*step))

    def placement_allowed(self, point):
        self._placement_error = "Выберите объект"
        raw = self.rawcode.text().strip()
        kind = self.placement_definition_kind(raw)
        key = kind,raw
        if key not in self._valid_types:
            self._valid_types[key] = bool(kind in ("unit","item","doodad","destructable")
                                          and len(raw)==4 and self.db.get_object(kind,raw))
        if not self._valid_types[key]:
            return False
        if QApplication.keyboardModifiers() & Qt.AltModifier:
            return True
        path, _ = self.path_profile(kind,raw)
        if path and path not in self._path_files:
            self._object_paths = None
        self.ensure_object_paths()
        if self._object_paths is None:
            self._placement_error = "Загружаются маски проходимости"
            return False
        return self._allowed_at(point, kind, raw, self.angle.value(), self._object_paths)

    def _allowed_at(self, point, kind, raw, angle, grid):
        path, move = self.path_profile(kind, raw)
        mask = self._path_files.get(path)
        if path and mask is None:
            self._placement_error = f"Нет маски {path}"
            return False
        if mask is not None:
            mask = np.rot90(mask,-(round((angle-90)/90)%4))
        h,w = mask.shape if mask is not None else (1,1)
        x = math.floor(point.x()*4)-w//2
        y = math.floor((self.terrain.height-1-point.y())*4)-h//2
        l,r,b,t = self.playable_margins
        if x<4*l or y<4*b or x+w>self.pathing.width-4*r or y+h>self.pathing.height-4*t:
            self._placement_error = "За игровой границей"
            return False
        terrain = np.frombuffer(self.pathing.cells,np.uint8).reshape(grid.shape)
        flags = terrain[y:y+h,x:x+w] | grid[y:y+h,x:x+w]
        if (x, y) in self._decks and mask is None:
            flags[0, 0] = (int(flags[0, 0]) & ~PATH_WALK) | int(grid[y, x])
        occupied = mask!=0 if mask is not None and mask.any() else np.ones((h,w),bool)
        yy,xx = np.nonzero(occupied)
        terrain_flags = np.frombuffer(self.terrain.points,np.uint8).reshape(
            self.terrain.height,self.terrain.width,7)[(y+yy)//4,(x+xx)//4,4]
        if np.any(terrain_flags & 128):
            self._placement_error = "Закрытая граница ландшафта"
            return False
        if kind=="unit" and raw not in self._placement_rules:
            bits = {"unwalkable":2,"unflyable":4,"unbuildable":8,"blighted":32,
                    "unfloatable":64,"unamph":128}
            def rule(field):
                names = str(self.db.effective_value(kind,raw,field) or "").lower().split(",")
                return sum(bits.get(name,0) for name in set(n.strip() for n in names))
            self._placement_rules[raw] = rule("upap"), rule("upar")
        prevent, require = self._placement_rules.get(raw,(0,0)) if kind=="unit" else (0,0)
        if mask is not None and np.any(grid[y:y+h,x:x+w] & mask):
            self._placement_error = "Пересечение с другим объектом"
            return False
        if not prevent:
            prevent = (PATH_BUILD if mask is not None else
                       {"fly":PATH_FLY,"float":64,"amph":128}.get(move,PATH_WALK))
        checked = flags[occupied]
        if np.any(checked & prevent):
            self._placement_error = "Запрещено картой путей · " + (move or "строительство")
            return False
        if not np.all((checked & require)==require):
            self._placement_error = "Не выполнены условия размещения объекта"
            return False
        self._placement_error = ""
        return True

    def refresh_players(self, *, initial=False):
        limit = slot_limit(self.db.get_map_info())
        players = self.db._db.execute(
            "SELECT internal, name, race FROM map_player ORDER BY player_index").fetchall()
        self.player_races = {slot: race for slot, _, race in players}
        names = {slot: (name or "").strip() for slot, name, _ in players}
        current = self.owner.currentData()
        with QSignalBlocker(self.owner):
            self.owner.clear()
            for slot in range(limit):
                name = names.get(slot) or f"Игрок {slot + 1}"
                self.owner.addItem(f"{slot + 1} — {name}", slot)
            self.owner.addItem("Нейтральный враждебный", limit)
            self.owner.addItem("Нейтральный пассивный", limit + 3)
            self.owner.setCurrentIndex(max(0, self.owner.findData(current)))
        self.start_menu.clear()
        for slot in names:
            if 0 <= slot < limit:
                self.start_menu.addAction(self.owner.itemText(slot), lambda _=False, p=slot: self.begin_start(p))
        self.start_button.setEnabled(bool(self.start_menu.actions()))
        if not initial:
            self.viewport3d.invalidate(objects=True)

    def begin_start(self, player):
        if self.apply_selection() is False:
            return
        self.kind.setCurrentIndex(self.kind.findData("unit"))
        self.start_player = player
        self.set_tool("start")
        self._update_hint()

    def place_start(self, point):
        player = self.start_player
        if player is None:
            return
        x, y = self.world_point(point)
        if self.snap_grid.isChecked():
            step = self.grid_size.value()
            x, y = round(x/step)*step, round(y/step)*step
        t = self.terrain
        gx, gy = math.floor((x-t.x)/TILE_SIZE), math.floor((y-t.y)/TILE_SIZE)
        l, r, b, top = self.playable_margins
        if not (l <= gx < t.width-1-r and b <= gy < t.height-1-top) or t.points[t.offset(gx, gy)+4] & 128:
            self.status.setText("Выберите начальную позицию внутри игровой области")
            return
        starts = [e for e in self.units.entries if e.rawcode == "sloc" and e.owner == player]
        self.checkpoint()
        z = t.height_at(x, y)
        if starts:
            entry = starts[0]
            entry.set_transform(x, y, z, entry.angle)
            for extra in starts[1:]:
                self.units.entries.remove(extra)
                self.layer_members.pop(layer_key(extra), None)
                self.groups = [g-{group_key(extra)} for g in self.groups if len(g-{group_key(extra)})>1]
        else:
            entry = self.units.add("sloc", x, y, z, 0, 1, player)
        self.set_tool("select")
        self.select_entry(entry)
        self.refresh_placements()
        self.status.setText(f"Начальная позиция игрока {player+1} · X {x:.0f} · Y {y:.0f}")

    def place_at(self,point):
        raw = self.rawcode.text().strip()
        kind = self.placement_definition_kind(raw)
        if kind not in ("unit","item","doodad","destructable") or self.db.get_object(kind,raw) is None:
            QMessageBox.warning(self,"Размещение","Выберите существующий объект нужного типа.")
            return
        point = self.placement_point(point)
        if not self.placement_allowed(point):
            self.status.setText(self._placement_error + " · Alt для обхода")
            return
        x,y = self.world_point(point)
        files = self.units if kind in ("unit","item") else self.decoration
        try:
            self.checkpoint()
            entry = files.add(raw,x,y,self.surface_for(kind,raw,x,y),self.angle.value(),
                              self.scale_values[0].value() / 100,self.owner.currentData())
        except ValueError as exc:
            QMessageBox.warning(self,"Размещение",str(exc))
            return
        if not files.unit_file:
            entry.scales = tuple(control.value() / 100 for control in self.scale_values)
        entry.variation = self.variation_value.value()
        if files.unit_file and raw != "sloc":
            self.managed[entry.id] = kind
        self.select_entry(entry)
        self.refresh_placements()

    def select_at(self,point, additive=False):
        for item in self.canvas.items(self.canvas.mapFromScene(point)):
            key = item.data(0)
            if isinstance(key, str) and key in self.marks:
                self.select_mark(key)
                return
        self.select_entry(self.object_at(point), additive=additive)

    def layer_allows(self, entry, *, view=False):
        if not self.layer_members:
            return True
        flags = self.layers.get(self.layer_members.get(layer_key(entry)))
        return not flags or (not flags["hidden"] and (view or not flags["locked"]))

    def walkable_grid(self, move, radius):
        t = self.terrain
        cells = np.frombuffer(self.pathing.cells,np.uint8).reshape(self._object_paths.shape)
        grid = walkable_grid(cells,self._object_paths,move,radius,self._decks)
        boundary = np.frombuffer(t.points,np.uint8).reshape(t.height,t.width,7)[:-1,:-1,4] & 128
        grid[boundary.repeat(4,0).repeat(4,1) != 0] = False
        l,r,b,top = self.playable_margins
        grid[:4*b,:] = False
        grid[:, :4*l] = False
        grid[t.height*4-4-4*top:,:] = False
        grid[:,t.width*4-4-4*r:] = False
        return grid

    def sample_object(self, full):
        if self.views.currentIndex() == 0:
            entry = self.viewport3d.entries.get(getattr(self.viewport3d, "hover_key", ""))
        else:
            entry = self.object_at(QPointF(*self.last_location), all_types=True)
        entry = entry or self.selected
        if entry is None:
            self.status.setText("Наведите указатель на объект")
            return
        key = self._placement_kind(entry) + ":" + entry.rawcode
        if key not in self.library.objects:
            self.status.setText("Объект отсутствует в библиотеке")
            return
        self.library.choose(key)
        if full:
            self.angle.setValue(entry.angle % 360)
            self._show_placement_scales(entry)
            self.variation_value.setValue(entry.variation)
            if entry.unit_file and self.owner.findData(entry.owner) >= 0:
                self.owner.setCurrentIndex(self.owner.findData(entry.owner))

    def object_at(self, point, all_types=False):
        # Hit-test in viewport pixels so objects remain equally easy to click
        # when the map is zoomed far in or out.
        click = self.canvas.mapFromScene(point)

        def distance(entry):
            x, y = self.scene_point(*entry.xy)
            screen = self.canvas.mapFromScene(QPointF(x, y))
            return (screen-click).manhattanLength()

        closest = min(self._visible_selectable_entries(all_types), key=distance, default=None)
        if closest is not None and closest.rawcode == "sloc":
            x, y = self.scene_point(*closest.xy)
            if math.hypot(point.x()-x, point.y()-y) <= START_RADIUS:
                return closest
        return closest if closest is not None and distance(closest) <= 16 else None

    def _visible_selectable_entries(self, all_types=False):
        if not all_types and self.kind.currentData() in ("region", "mark"):
            return []
        entries = []
        for layer, files in (("units", self.units), ("doodads", self.decoration)):
            if not self.visibility[layer].isChecked():
                continue
            for entry in files.entries:
                if not self.layer_allows(entry):
                    continue
                kind = self.selection_kind(entry)
                if not all_types and not self.mixed.isChecked() and kind != self.kind.currentData():
                    continue
                if not self.visibility["helpers"].isChecked() and self.decoration_helper(entry):
                    continue
                entries.append(entry)
        return entries

    def decoration_helper(self, entry):
        if entry.unit_file:
            return None
        kind, raw = self._placement_kind(entry), entry.rawcode
        key = kind, raw
        if key in self._decoration_helpers:
            return self._decoration_helpers[key]
        model = self.viewport3d.describe(entry, kind)[0]
        path, _ = self.path_profile(kind, raw)
        descriptor = re.sub(r"[^a-z0-9]", "", f"{model} {path}".casefold())
        walkable = self.db.effective_value(kind, raw, "bwal" if kind == "destructable" else "dwlk")
        if any(token in descriptor for token in ("losblocker", "lineofsightblocker",
                                                   "pathblocker", "pathingblocker", "sightblocker", "camerablocker")):
            helper = "blocker"
        elif "invisibleplatform" in descriptor or (
                not model and str(walkable).casefold() in ("1", "true", "1.0")):
            helper = "platform"
        else:
            helper = None
        self._decoration_helpers[key] = helper
        return helper

    def selection_kind(self,entry):
        return "doodad" if self.decoration_helper(entry) else self._placement_kind(entry)

    def _placement_kind(self, entry):
        if entry.unit_file and entry.id in self.managed:
            return self.managed[entry.id]
        key = (entry.unit_file, entry.rawcode)
        if key not in self._placement_kind_cache:
            if entry.unit_file:
                self._placement_kind_cache[key] = (
                    "item" if self.db.get_object("item", entry.rawcode) else "unit")
            else:
                self._placement_kind_cache[key] = (
                    "destructable" if self.db.get_object("destructable", entry.rawcode) else "doodad")
        return self._placement_kind_cache[key]

    def select_rect(self, rect, additive=False):
        found = [entry for entry in self._visible_selectable_entries()
                 if rect.contains(QPointF(*self.scene_point(*entry.xy)))]
        self._update_selection(found, additive)

    def select_entry(self, entry, additive=False):
        self._update_selection([entry] if entry is not None else [], additive)

    def _update_selection(self, entries, additive=False, *, sync_list=True):
        if self.kind.currentData() not in ("mark", "region"):
            self.selected_mark = None
            self.selected_marks.clear()
            self.selected_region = None
            self._refresh_mark_list()
        kind = self.kind.currentData()
        entries = list(entries)
        keys = {group_key(e) for e in entries}
        if keys and self.groups:
            previous = {group_key(e) for e in self.selection}
            expand = set()
            for group in self.groups:
                if keys & group and (additive or len(keys)>1 or not group <= previous):
                    expand.update(group)
            if expand:
                missing = expand-keys
                entries = [e for files in (self.units,self.decoration) for e in files.entries
                           if group_key(e) in missing] + entries
        selected = {id(entry): entry for entry in self.selection} if additive else {}
        selected.update((id(entry), entry) for entry in entries if self.layer_allows(entry))
        self.selection = list(selected.values())
        self.selected = self.selection[-1] if self.selection else None
        if self.selected:
            e = self.selected
            self.angle.setValue(e.angle % 360)
            self._show_placement_scales(e)
            owner = self.owner.findData(e.owner)
            if owner >= 0:
                self.owner.setCurrentIndex(owner)
            x, y = e.xy
            self.object_x.setValue(x); self.object_y.setValue(y); self.object_z.setValue(e.z)
            self.variation_value.setValue(max(0, min(255, e.variation)))
            self.selection_label.setText(f"Выбрано: {len(self.selection)} · {e.rawcode} · запись {e.id}")
        else:
            self.selection_label.clear()
        self._update_owner_editability()
        self._capture_property_baseline()
        self.refresh_placements(selection_only=True)
        if sync_list:
            self._sync_placed_list_selection()

    def _tilt_selection(self):
        return [e for e in self._editable_group() if not e.unit_file]

    def _angles(self, entry):
        if entry.tilt is not None:
            return entry.tilt
        return angles_for(self.db, self._placement_kind(entry), entry.rawcode)

    def _show_tilt(self):
        self._tilt_edit = None
        entries = self._tilt_selection()
        self.tilt_panel.setVisible(bool(entries))
        if entries:
            for spin, value in zip(self.tilt_controls, self._angles(entries[-1])):
                with QSignalBlocker(spin):
                    spin.setValue(value)

    def _edit_tilt(self, axis, value):
        entries = self._tilt_selection()
        if not entries:
            return
        if self._tilt_edit != axis:
            self.checkpoint()
            self._tilt_edit = axis
        for entry in entries:
            angles = list(self._angles(entry))
            angles[axis] = value
            entry.tilt = tuple(angles)
        self.refresh_placements(geometry=True, update_minimap=False)

    def _reset_tilt(self):
        entries = self._tilt_selection()
        parents = {(kind,raw):source for kind,raw,source,_ in variants(self.db)}
        changes = []
        for entry in entries:
            kind = self._placement_kind(entry)
            source = parents.get((kind,entry.rawcode),entry.rawcode)
            angles = angles_for(self.db,kind,source)
            if angles != self._angles(entry):
                changes.append((entry,angles))
        if changes:
            self.checkpoint()
            for entry,angles in changes:
                entry.tilt = angles
            self._show_tilt()
            self.refresh_placements(geometry=True, update_minimap=False)

    def _show_placement_scales(self, entry):
        for control, value in zip(self.scale_values, entry.scales):
            control.setValue(value * 100 if math.isfinite(value) else 100.)

    @staticmethod
    def _apply_placement_scales(entry, values, changed):
        if entry.unit_file:
            if changed["scale_x"]:
                entry.scales = (values["scale_x"],) * 3
            return
        axes = ("scale_x", "scale_y", "scale_z")
        if any(changed[axis] for axis in axes):
            entry.scales = tuple(values[axis] if changed[axis] else previous
                                 for axis, previous in zip(axes, entry.scales))

    def _property_values(self):
        return {
            "x": self.object_x.value(), "y": self.object_y.value(),
            "z": self.object_z.value(), "angle": self.angle.value(),
            **{f"scale_{axis}": control.value() / 100 for axis, control in zip("xyz", self.scale_values)},
            "owner": self.owner.currentData(),
            "variation": self.variation_value.value(),
        }

    def _capture_property_baseline(self):
        if hasattr(self, "object_x") and self.selected is not None:
            self._selection_baseline = self._property_values()
        else:
            self._selection_baseline = None

    def _editable_group(self):
        return self.selection or ([self.selected] if self.selected is not None else [])

    def apply_scale_fields(self):
        if self.grouped():
            return
        entries = self._editable_group()
        baseline = self._selection_baseline
        if not entries or baseline is None:
            return
        values = {f"scale_{axis}": control.value() / 100
                  for axis, control in zip("xyz", self.scale_values)}
        changed = {key: value != baseline[key] for key, value in values.items()}
        if not any(changed.values()):
            return
        self.checkpoint()
        for entry in entries:
            self._apply_placement_scales(entry, values, changed)
        baseline.update(values)
        self.refresh_placements(geometry=True, update_minimap=False, moving=entries)

    def apply_selection(self):
        entries = self._editable_group()
        if not entries:
            return
        current = self._property_values()
        baseline = self._selection_baseline or current
        changed = {key: (current[key] != baseline[key]) for key in current}
        if not any(changed.values()):
            return
        anchor = self.selected if any(item is self.selected for item in entries) else entries[0]
        move_xy = changed["x"] or changed["y"]
        x, y = anchor.xy
        target_x = current["x"] if changed["x"] else x
        target_y = current["y"] if changed["y"] else y
        if move_xy and self.snap_grid.isChecked():
            step = self.grid_size.value()
            target_x, target_y = round(target_x / step) * step, round(target_y / step) * step
        dx, dy = target_x-x, target_y-y
        dz = current["z"]-anchor.z if changed["z"] else 0
        turn = current["angle"]-anchor.angle if changed["angle"] else 0
        center = selection_center(entries)
        locked = self.grouped()
        if (dx or dy or turn) and not self._move_allowed(entries, dx, dy, turn, center):
            return False
        self.checkpoint()
        for entry in entries:
            ex, ey = entry.xy
            nx, ny = ex+dx, ey+dy
            if turn:
                nx,ny = rotate_xy(ex,ey,center,turn)
                nx,ny = nx+dx,ny+dy
            nz = moved_height(self, entry, (ex,ey), (nx,ny), entry.z + dz)
            entry.set_transform(nx,ny,nz,(entry.angle+turn)%360 if turn else entry.angle)
            if not locked:
                self._apply_placement_scales(entry, current, changed)
            if changed["owner"] and entry.unit_file:
                entry.owner = current["owner"]
            if changed["variation"]:
                entry.variation = current["variation"]
        anchor_x, anchor_y = anchor.xy
        if changed["x"]: self.object_x.setValue(anchor_x)
        if changed["y"]: self.object_y.setValue(anchor_y)
        self.object_z.setValue(anchor.z)
        self.selection_label.setText(f"Применено к объектам: {len(entries)}")
        self._capture_property_baseline()
        self.refresh_placements()

    def remove_selection(self):
        if self.selected_marks:
            self.remove_marks(self.selected_marks)
            return
        if self.selected_mark is not None:
            self.remove_mark(self.selected_mark)
            return
        if self.selected_region is not None:
            return
        entries = self._editable_group()
        if not entries:
            return
        self.checkpoint()
        removed = {group_key(e) for e in entries}
        self.groups = [g-removed for g in self.groups if len(g-removed)>1]
        for e in entries:
            self.layer_members.pop(layer_key(e),None)
            if e.unit_file:
                self.units.entries.remove(e)
                self.portals["rules"] = {k: v for k,v in self.portals["rules"].items()
                                         if k != str(e.id) and not (v["kind"] == "unit" and v["target"] == e.id)}
                self.managed.pop(e.id,None)
            else:
                self.decoration.entries.remove(e)
        self.selection = []
        self.selected = None
        self._selection_baseline = None
        self._update_owner_editability()
        self.selection_label.setText(f"Удалено объектов: {len(entries)}")
        self.refresh_placements()

    def reject(self):
        if self.past and QMessageBox.question(
                self, "Ландшафт", "Отменить несохранённые изменения ландшафта?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel
        ) != QMessageBox.StandardButton.Yes:
            return
        if self.past and self._preloaded_state is not None:
            # Discarded edits mutated the cached parser objects. Rebuild the
            # cache from the files that remain on disk the next time it opens.
            self.session._terrain_preloaded = None
        super().reject()

    def save(self):
        # Property controls are intentionally editable before pressing their
        # local Apply button. Commit that pending edit when applying the map or
        # starting a test, so scale/owner changes cannot be silently skipped.
        if self.apply_selection() is False:
            return False
        try:
            plan = TiltPlan(self.db, self.decoration, self._placement_kind)
        except (ValueError, sqlite3.Error) as exc:
            QMessageBox.critical(self, "Наклон декораций", str(exc))
            return False
        payloads = dict(zip(FILES,(self.terrain.encode(),self.pathing.encode(),
                                   plan.decorations.encode(),self.units.encode())))
        units_changed = payloads[FILES[3]] != self.original[FILES[3]]
        decorations_changed = payloads[FILES[2]] != self.original[FILES[2]]
        try:
            terrain_changed = decorations_changed or payloads[FILES[0]] != self.original[FILES[0]]
            if not terrain_changed and payloads[FILES[1]] != self.original[FILES[1]]:
                old = np.frombuffer(self.original[FILES[1]], np.uint8, offset=16)
                current = np.frombuffer(self.pathing.cells, np.uint8)
                terrain_changed = bool(np.any((old ^ current) & 32))
            if terrain_changed or units_changed:
                overrides = imported_minimaps(self.root)
                if terrain_changed and "war3mapmap.blp" not in overrides:
                    if decorations_changed:
                        self._minimap_objects = None
                    payloads["war3mapMap.blp"] = self._game_minimap()
                if "war3map.mmp" not in overrides:
                    payloads["war3map.mmp"] = minimap_icons(
                        self.terrain, self.playable_margins, self.units.entries, self.db)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Сохранение миникарты", str(exc))
            return False
        if units_changed or decorations_changed:
            previous = Placements(self.original[FILES[3]], True).entries
            decorations = None
            if decorations_changed and b"CreateAllDestructables" in (self.script or b""):
                decorations = (Placements(self.original[FILES[2]], False).entries, plan.decorations.entries)
            try:
                script, wct = synchronize_placements(
                    self.script, self.wct, previous, self.units.entries, added=self.managed,
                    surface=self.object_surface, decorations=decorations)
            except ValueError as exc:
                QMessageBox.critical(self, "Сохранение ландшафта", str(exc))
                return False
            if script != self.script:
                payloads["war3map.j"] = script
            if wct != self.wct:
                payloads["war3map.wct"] = wct
        changed_starts = {}
        if units_changed:
            original_starts = Counter((entry.owner, *entry.xy)
                                      for entry in previous if entry.rawcode == "sloc")
            counts = Counter(e.owner for e in self.units.entries if e.rawcode == "sloc")
            for entry in self.units.entries:
                if entry.rawcode != "sloc":
                    continue
                placement = (entry.owner, *entry.xy)
                if original_starts[placement]:
                    original_starts[placement] -= 1
                else:
                    if counts[entry.owner] > 1:
                        QMessageBox.warning(self, "Начальная позиция",
                            f"У игрока {entry.owner+1} несколько стартов. Выберите его в меню "
                            "«Начальная позиция игрока» и укажите одну точку.")
                        return False
                    changed_starts.setdefault(entry.owner, entry.xy)
            script = payloads.get("war3map.j", self.script)
            updated = update_start_locations(script, changed_starts)
            if updated != script:
                payloads["war3map.j"] = updated
        remap = lambda key: plan.replaced.get(key,key)
        groups = [frozenset(map(remap,group)) for group in self.groups]
        members = {remap(k):v for k,v in self.layer_members.items()}
        if self.layers or self.read_optional(LAYER_FILE):
            payloads[LAYER_FILE] = json.dumps(dict(layers=self.layers, members=members)).encode()
        if self.groups or self.read_optional(GROUP_FILE):
            payloads[GROUP_FILE] = json.dumps([sorted(g) for g in groups]).encode()
        if self.portals["rules"] or not self.portals["auto"] or self.read_optional(portals.FILE):
            from utils.settings import AppSettings
            try:
                if self.read_optional("war3map.wtg") != self.wtg:
                    raise ValueError("Триггеры изменились. Переоткройте ландшафт.")
                if self.portals["auto"]:
                    sources = {str(e.id): e.rawcode for e in self.units.entries}
                    for key in self.portals["rules"]:
                        if key not in sources or "Awrp" not in portals.abilities(self.db, sources[key]):
                            raise ValueError(f"Портал #{key} отсутствует или не имеет способности Awrp")
                td = AppSettings().trigger_data(self.session.work_dir) if self.portals["auto"] else b""
                payloads.update(portals.update(self.portals, self.units.entries, self.regions, self.marks,
                                payloads.get("war3map.j", self.script), self.wtg,
                                payloads.get("war3map.wct", self.wct), td))
            except (OSError, ValueError, KeyError, TypeError) as exc:
                QMessageBox.warning(self, "PortalSystem", str(exc))
                return False
        payloads.update(self.pending_assets)
        changes = {name:data for name,data in payloads.items() if self.read_optional(name)!=data}
        try:
            if any(self.read_optional(name)!=before for name,before in self.original.items()):
                raise ValueError("Файлы ландшафта изменились с момента открытия редактора.")
            if ("war3map.j" in changes or "war3map.wct" in changes) and (self.read_optional("war3map.j")!=self.script
                    or self.read_optional("war3map.wct")!=self.wct):
                raise ValueError("Скрипт карты изменился с момента открытия редактора.")
            if changed_starts:
                changes["war3map.w3i"] = update_player_positions(
                    self.read_optional("war3map.w3i"), changed_starts)

            if changed_starts or plan.created:
                def save_definitions():
                    with self.db._db as conn:
                        plan.write()
                        for player, (x, y) in changed_starts.items():
                            cursor = conn.execute("UPDATE map_player SET start_x=?, start_y=? WHERE internal=?",
                                                  (x, y, player))
                            if cursor.rowcount != 1:
                                raise ValueError(f"Не найден игрок {player+1} в сценарии карты.")
                self.session.write_map_files(changes, update_db=save_definitions)
            else:
                self.session.write_terrain_files(changes)
        except (OSError,ValueError,sqlite3.Error) as exc:
            QMessageBox.critical(self,"Сохранение ландшафта",str(exc))
            return False
        if plan.decorations is not self.decoration:
            self.groups, self.layer_members = groups, members
            for entry, saved in zip(self.decoration.entries, plan.decorations.entries):
                entry.raw[:4] = saved.raw[:4]
                entry.tilt = None
            self._refresh_object_definitions()
            self._show_tilt()
            if self.selected:
                self.selection_label.setText(f"Выбрано: {len(self.selection)} · {self.selected.rawcode} · запись {self.selected.id}")
            self.refresh_placements()
            if plan.created:
                self.variantsCreated.emit()
        self.original = {name: payloads[name] for name in FILES}
        self.script = payloads.get("war3map.j", self.script)
        self.wct = payloads.get("war3map.wct", self.wct)
        self.wtg = payloads.get("war3map.wtg", self.wtg)
        if portals.FILE in payloads:
            self.portals = json.loads(payloads[portals.FILE])
        self.managed.clear()
        self.pending_assets.clear()
        self.past.clear()
        self.future.clear()
        if self._preloaded_state is not None:
            raw = dict(self._preloaded_state["terrain"][0])
            raw.update({name: payloads[name] for name in FILES})
            self._preloaded_state["terrain"] = (
                raw, self.terrain, self.pathing, self.decoration, self.units)
        self.status.setText("Изменения применены к открытой карте" if changes else "Изменений нет")
        if changes:
            self.modified = True
            self.changesApplied.emit()
        return True
