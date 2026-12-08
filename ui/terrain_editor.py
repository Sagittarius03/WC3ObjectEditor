"""Landscape editor for Warcraft III Classic maps."""
from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import hashlib
import json
import math
import struct
import zlib

import numpy as np

from PySide6.QtCore import QByteArray, QPointF, QRect, QRectF, QSize, Qt, Signal, QSettings, QTimer
from PySide6.QtGui import QAction, QColor, QImage, QIcon, QKeySequence, QPainter, QPainterPath, QPen, QPixmap, QPalette
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QKeySequenceEdit,
    QFileDialog, QFormLayout, QGraphicsPixmapItem, QGraphicsScene, QGraphicsView, QHBoxLayout, QInputDialog,
    QGridLayout, QGroupBox, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QSpinBox, QProgressBar,
    QScrollArea, QSplitter, QTabWidget, QToolButton, QVBoxLayout, QWidget, QListWidget, QListWidgetItem,
    QToolBar, QSizePolicy)
from PySide6.QtWidgets import QRubberBand
from PySide6.QtWidgets import QDockWidget, QMainWindow
from PySide6.QtWidgets import QAbstractItemView
from PySide6.QtSvg import QSvgRenderer

from core.mpq import MPQ
from core.terrain import (FILES, PATH_BUILD, PATH_FLY, PATH_WALK, RUNTIME_CALL, RUNTIME_ID, RUNTIME_ORIGIN,
                          RUNTIME_MARK, TILE_SIZE,
                          Pathing, Placement, Placements, Terrain, read_tile_catalog, update_placement_scripts)
from core.trigger_project import decode, read_wct
from importers.assemble_slk import parse_slk
from ui.model_preview import _Assets
from ui.terrain_viewport import TerrainViewport, tile_heights
from utils.blp import decode_blp


TILE_RULES = "evialTerrainRules.json"


_ICON_PATHS = {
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
        self.selection_modifiers = Qt.KeyboardModifier.NoModifier
        self.rubber_band = QRubberBand(QRubberBand.Shape.Rectangle, self.viewport())

    def wheelEvent(self, event):
        factor = 1.2 if event.angleDelta().y() > 0 else 1 / 1.2
        if 0.12 < self.transform().m11() * factor < 120:
            self.scale(factor, factor)
        event.accept()
        if self.editor._minimap_window is not None:
            self.editor._minimap_window.update()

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
                self.editor.views.setCurrentIndex(0)
                return
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.editor.mode.currentData() == "select":
            self.stroke = True
            self.selection_start = self.mapToScene(event.position().toPoint())
            self.selection_modifiers = event.modifiers()
            self.rubber_band.setGeometry(QRectF(event.position(), event.position()).toRect())
            self.rubber_band.show()
            return
        if event.button() == Qt.MouseButton.LeftButton and self.editor.mode.currentData() != "pan":
            self.stroke = True
            self.previous = None
            self.previous_move_cell = None
            mode = self.editor.mode.currentData()
            locked = (self.editor.lock_terrain_action.isChecked() and
                      mode not in ("select", "place", "move", "pan"))
            if mode != "select" and not locked:
                self.editor.checkpoint()
            self.use_brush(event)
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        point = self.mapToScene(event.position().toPoint())
        self.editor.show_location(point)
        if self.stroke and self.selection_start is not None:
            start = self.mapFromScene(self.selection_start)
            self.rubber_band.setGeometry(QRect(start, event.position().toPoint()).normalized())
            return
        if self.stroke and self.editor.mode.currentData() not in ("select", "place"):
            self.use_brush(event)
            return
        super().mouseMoveEvent(event)
        if self.editor._minimap_window is not None:
            self.editor._minimap_window.update()

    def mouseReleaseEvent(self, event):
        if self.stroke and event.button() == Qt.MouseButton.LeftButton:
            if self.selection_start is not None:
                end = self.mapToScene(event.position().toPoint())
                rect = QRectF(self.selection_start, end).normalized()
                modifiers = self.selection_modifiers
                if rect.width() < .04 and rect.height() < .04:
                    self.editor.select_at(end, additive=bool(modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)))
                else:
                    self.editor.select_rect(rect, additive=bool(modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)))
                self.selection_start = None
                self.rubber_band.hide()
            self.stroke = False
            return
        super().mouseReleaseEvent(event)
        if self.editor._minimap_window is not None:
            self.editor._minimap_window.update()

    def use_brush(self, event):
        point = self.mapToScene(event.position().toPoint())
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


class QuickObjectEditDialog(QDialog):
    """Fast numeric editor for one placement or a selected group."""
    def __init__(self, editor, entries):
        super().__init__(editor)
        self.setWindowTitle("Быстрое редактирование объектов")
        self.setMinimumWidth(360)
        anchor = editor.selected if editor.selected in entries else entries[0]
        x, y = anchor.xy
        self.fields = {}
        form = QFormLayout(self)
        if len(entries) > 1:
            note = QLabel(f"Изменённые параметры применятся к группе ({len(entries)} объектов).")
            note.setWordWrap(True)
            form.addRow(note)
        for key, label, value, limits, decimals in (
            ("x", "X", x, (-100000, 100000), 1),
            ("y", "Y", y, (-100000, 100000), 1),
            ("z", "Высота Z", anchor.z, (-100000, 100000), 1),
            ("angle", "Угол", anchor.angle % 360, (0, 360), 1),
            ("scale", "Масштаб", anchor.scale, (.1, 15), 2),
        ):
            control = QDoubleSpinBox()
            control.setRange(*limits)
            control.setDecimals(decimals)
            control.setValue(value if math.isfinite(value) else 0.)
            self.fields[key] = control
            form.addRow(label, control)
        self.owner = QComboBox()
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
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def values(self):
        return {key: (control.currentData() if key == "owner" else control.value())
                for key, control in self.fields.items()}


class MiniMap(QWidget):
    """Clickable overview with a viewport frame, hosted in its own tool window."""
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.setMinimumSize(220, 160)
        self.setMouseTracking(True)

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
            if (self.editor.views.currentIndex() == 0 and
                    self.editor.viewport3d.focus is not None):
                if self.editor.viewport3d.view_bounds is not None:
                    left, map_top, right, map_bottom = self.editor.viewport3d.view_bounds
                    scene_top = self.editor.terrain.height-1-map_bottom
                    view = QRectF(left, scene_top,
                                  max(1, right-left), max(1, map_bottom-map_top))
                elif self.editor.viewport3d.area is not None:
                    left, map_top, right, map_bottom = self.editor.viewport3d.area
                    scene_top = self.editor.terrain.height-1-map_bottom
                    view = QRectF(left, scene_top,
                                  max(1, right-left), max(1, map_bottom-map_top))
                else:
                    fx, fy = self.editor.viewport3d.focus
                    radius = 34
                    view = QRectF(fx-radius, self.editor.terrain.height-1-fy-radius,
                                  radius*2, radius*2)
            else:
                view = self.editor.canvas.mapToScene(self.editor.canvas.viewport().rect()).boundingRect()
            sx, sy = target.width()/source.width(), target.height()/source.height()
            frame = QRectF(target.left()+view.left()*sx, target.top()+view.top()*sy,
                           view.width()*sx, view.height()*sy).intersected(target)
            painter.setPen(QPen(QColor("#ffe08a"), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(frame)
        painter.setPen(QColor("#aab7c5"))
        painter.drawText(bounds.adjusted(4, 4, -4, -4), Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight,
                         "Миникарта")

    def mousePressEvent(self, event):
        self._navigate(event.position())

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._navigate(event.position())

    def wheelEvent(self, event):
        factor = 1.2 if event.angleDelta().y() > 0 else 1/1.2
        if .12 < self.editor.canvas.transform().m11()*factor < 120:
            self.editor.canvas.scale(factor, factor)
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
            self.editor.viewport3d.navigate(x, self.editor.terrain.height-1-y)
        else:
            self.editor.canvas.centerOn(x, y)
        self.update()


class MiniMapWindow(QDialog):
    def __init__(self, editor):
        super().__init__(editor, Qt.WindowType.Tool)
        self.setWindowTitle("Миникарта")
        self.setMinimumSize(240, 190)
        layout = QVBoxLayout(self)
        layout.addWidget(MiniMap(editor))


class TerrainEditorDialog(QDialog):
    changesApplied = Signal()
    CAMERA_HINT = "ЛКМ — кисть · ПКМ или стрелки — сдвиг · Ctrl+ПКМ — поворот · колесо — масштаб · Ctrl+колесо — дальность · СКМ — сброс угла"

    def __init__(self, session, db, game_archives, parent=None):
        super().__init__(parent)
        self.session, self.db = session, db
        self.root = session.extracted_dir
        prepared = getattr(session, "_terrain_preloaded", None)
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
        baseline = getattr(session, "_terrain_unit_runtime_baseline", None)
        if baseline is None:
            baseline = Placements(self.original[FILES[3]], True)
            session._terrain_unit_runtime_baseline = baseline
        self._unit_runtime_baseline = baseline
        self.script = self.read_optional("war3map.j")
        self.wct = self.read_optional("war3map.wct")
        self.refresh_managed()
        runtime_origins = getattr(session, "_terrain_unit_runtime_origins", None)
        if runtime_origins is None:
            runtime_origins = {}
            texts = [decode(self.script or b"")]
            if self.wct:
                try:
                    texts.append(decode(read_wct(self.wct)[2]))
                except (ValueError, IndexError):
                    pass
            for text in texts:
                for match in RUNTIME_ORIGIN.finditer(text):
                    ident, rawcode, x, y, z, angle, scale, owner = match.groups()
                    runtime_origins[int(ident)] = (
                        rawcode, float(x), float(y), float(z), float(angle),
                        float(scale), int(owner))
            session._terrain_unit_runtime_origins = runtime_origins
        self._unit_runtime_origins = runtime_origins
        self.archives = [Path(path) for path in game_archives]
        if not self.archives:
            game = Path(r"D:\Games\Warcraft III")
            self.archives = [game / name for name in ("war3patch.mpq", "war3x.mpq", "war3.mpq")
                             if (game / name).is_file()]
        self.assets = _Assets(self.root, self.archives)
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
        self._minimap_window = None
        self._object_clipboard = []
        self.last_location = ((self.terrain.width-1)/2, (self.terrain.height-1)/2)
        self._stroke_height = None
        self.modified = False
        self.ground_2d_dirty = True
        self.placements_2d_dirty = True
        self.setWindowTitle("Ландшафт карты")
        self.resize(1210, 800)
        self._ui_settings = QSettings("wc3tools", "map_editor")
        self.make_ui()
        self.refresh_palette()
        self.refresh_scene()
        self._make_loading_overlay()
        self.viewport3d.initialProgress.connect(self._update_loading_progress)
        self.viewport3d.initialReady.connect(self._finish_initial_loading)

    def showEvent(self, event):
        super().showEvent(event)
        self._loading_overlay.setGeometry(self.rect())
        if self._loading_overlay.isVisible():
            self._loading_overlay.raise_()
        self.viewport3d.activate(self.views.currentIndex() == 0)
        if self.views.currentIndex() == 1 and self.ground_2d_dirty:
            QTimer.singleShot(0, self.refresh_ground)
        if self.views.currentIndex() == 1:
            QTimer.singleShot(0, self.fit)

    def read_optional(self, name):
        path = self.root / name
        return path.read_bytes() if path.is_file() else None

    def _make_loading_overlay(self):
        self._loading_overlay = QWidget(self)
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

    def _update_loading_progress(self, loaded, total):
        if total:
            self._loading_label.setText(f"Загрузка моделей и текстур карты: {loaded} из {total}…")
            self._loading_bar.setRange(0, total)
            self._loading_bar.setValue(loaded)
        else:
            self._loading_label.setText("Отрисовка ландшафта…")
            self._loading_bar.setRange(0, 0)

    def _finish_initial_loading(self):
        self._loading_bar.setValue(self._loading_bar.maximum())
        self._loading_overlay.hide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_loading_overlay") and self._loading_overlay.isVisible():
            self._loading_overlay.setGeometry(self.rect())
            self._loading_overlay.raise_()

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
        actions = QToolBar(self)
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
            add_action(label, tool, lambda key=tool: self.set_tool(key))
        add_action("2D-обзор", "overview", lambda: (self.views.setCurrentIndex(1), self.fit()))
        add_action("3D-сцена", "scene", lambda: self.views.setCurrentIndex(0))
        actions.addSeparator()
        add_action("Вся карта", "fit", self.fit)
        add_action("Отменить", "undo", self.undo)
        add_action("Повторить", "redo", self.redo)
        menu_button = QToolButton()
        menu_button.setText("Вид")
        _set_svg_icon(menu_button, "view")
        menu_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.view_menu = QMenu(menu_button)
        menu_button.setMenu(self.view_menu)
        actions.addWidget(menu_button)
        actions.addSeparator()
        add_action("Миникарта", "map", self.open_minimap)
        add_action("Метки карты", "pin", self.open_bookmarks)
        add_action("Копировать объекты", "copy", self.copy_selection)
        add_action("Дублировать", "duplicate", self.duplicate_selection)
        add_action("Вставить объекты", "paste", self.paste_selection)
        self.help_button = QToolButton()
        self.help_button.setText("Клавиши")
        _set_svg_icon(self.help_button, "keyboard")
        self.help_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.help_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.help_menu = QMenu(self.help_button)
        self.help_button.setMenu(self.help_menu)
        actions.addWidget(self.help_button)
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
        self.viewport3d = TerrainViewport(self)
        self.views.addTab(self.viewport3d, "3D-сцена")
        self.views.addTab(self.canvas, "Обзор карты")
        self.views.currentChanged.connect(self.change_view)
        self.viewport3d.failed.connect(self.status_3d_error)
        self.panel_host.setCentralWidget(self.views)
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
        self.kind_filters = {}
        filter_widget = QWidget(); filter_row = QHBoxLayout(filter_widget); filter_row.setContentsMargins(0,0,0,0)
        for label, key in (("Юниты", "unit"), ("Предметы", "item"),
                           ("Декорации", "doodad"), ("Разрушаемые", "destructable")):
            check = QCheckBox(label); check.setChecked(True)
            self.kind_filters[key] = check; filter_row.addWidget(check)
        object_form.addRow("Выбирать:", filter_widget)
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
        self.lock_terrain_action = self.view_menu.addAction("Защитить рельеф от случайных правок")
        self.lock_terrain_action.setCheckable(True)
        self.lock_terrain_action.setChecked(False)
        self.lock_terrain_action.setToolTip("Инструменты кисти не будут менять рельеф, воду и проходимость")
        self.make_tool_group(object_form, "Размещение", (
            ("＋", "Разместить", "place"), ("↖", "Выбрать", "select"),
            ("✥", "Переместить", "move")))
        self.kind = QComboBox()
        for name, value in (("Юнит / здание","unit"), ("Предмет","item"), ("Декорация","doodad"),
                            ("Разрушаемый объект","destructable")):
            self.kind.addItem(name,value)
        self.kind.currentIndexChanged.connect(self._update_owner_editability)
        object_form.addRow("Тип", self.kind)
        self.rawcode = QLineEdit()
        self.rawcode.setMaxLength(4)
        object_form.addRow("ID объекта", self.rawcode)
        pick = QPushButton("Выбрать объект…")
        pick.clicked.connect(self.pick_object)
        object_form.addRow(pick)
        self.owner = QComboBox()
        try:
            player_rows = self.db._db.execute(
                "SELECT internal, name FROM map_player ORDER BY player_index").fetchall()
            player_names = {int(internal): (name or "").strip()
                            for internal, name in player_rows}
        except Exception:
            player_names = {}
        for i in range(12):
            name = player_names.get(i) or f"Игрок {i+1}"
            self.owner.addItem(f"{i+1} — {name}", i)
        self.owner.addItem("Нейтральный враждебный", 12)
        self.owner.addItem("Нейтральный пассивный", 15)
        object_form.addRow("Владелец",self.owner)
        self._update_owner_editability()
        self.object_x = QDoubleSpinBox(); self.object_y = QDoubleSpinBox(); self.object_z = QDoubleSpinBox()
        for coordinate in (self.object_x, self.object_y, self.object_z):
            coordinate.setRange(-100000, 100000); coordinate.setDecimals(1); coordinate.setSingleStep(32)
        object_form.addRow("X", self.object_x); object_form.addRow("Y", self.object_y)
        object_form.addRow("Высота Z", self.object_z)
        self.angle = QDoubleSpinBox()
        self.angle.setRange(0,360)
        object_form.addRow("Угол",self.angle)
        self.scale_value = QDoubleSpinBox()
        self.scale_value.setRange(.1,15)
        self.scale_value.setSingleStep(.1)
        self.scale_value.setValue(1.)
        object_form.addRow("Масштаб",self.scale_value)
        self.variation_value = QSpinBox(); self.variation_value.setRange(0, 255)
        object_form.addRow("Вариация", self.variation_value)
        self.placed_filter = QLineEdit()
        self.placed_filter.setPlaceholderText("Найти размещённый объект по имени или ID…")
        self.placed_filter.setClearButtonEnabled(True)
        object_form.addRow(self.placed_filter)
        self.placed_list = QListWidget()
        self.placed_list.setMinimumHeight(150)
        self.placed_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        object_form.addRow("Объекты на карте", self.placed_list)
        self._placed_list_timer = QTimer(self)
        self._placed_list_timer.setSingleShot(True)
        self._placed_list_timer.setInterval(180)
        self._placed_list_timer.timeout.connect(self._refresh_placed_list)
        self._placed_refresh_generation = 0
        self.placed_filter.textChanged.connect(self._schedule_placed_list_refresh)
        self.placed_list.itemSelectionChanged.connect(self._placed_list_selection_changed)
        self.placed_list.itemDoubleClicked.connect(self._edit_placed_item)
        for key in ("Return", "Enter"):
            action = QAction(self.placed_list)
            action.setShortcut(QKeySequence(key))
            action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            action.triggered.connect(self.edit_selection)
            self.placed_list.addAction(action)
        for check in self.kind_filters.values():
            check.toggled.connect(self._schedule_placed_list_refresh)
        self.snap_grid = QCheckBox("Привязка перемещения к сетке")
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
        object_form.addRow("Шаг клавиш перемещения", self.move_step)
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
        apply = QPushButton("Применить к выбранному объекту")
        _set_svg_icon(apply, "apply")
        apply.setMinimumHeight(38)
        apply.clicked.connect(self.apply_selection)
        object_form.addRow(apply)
        quick_edit = QPushButton("Быстро редактировать…")
        _set_svg_icon(quick_edit, "view")
        quick_edit.clicked.connect(self.edit_selection)
        object_form.addRow(quick_edit)
        remove = QPushButton("Удалить выбранный объект")
        _set_svg_icon(remove, "close")
        remove.clicked.connect(self.remove_selection)
        object_form.addRow(remove)
        self.selection_label = QLabel()
        self.selection_label.setWordWrap(True)
        object_form.addRow(self.selection_label)
        dock_features = (QDockWidget.DockWidgetFeature.DockWidgetMovable |
                         QDockWidget.DockWidgetFeature.DockWidgetFloatable |
                         QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.tool_docks = {}
        pages = [(panel.widget(i), title) for i, title in enumerate(("Рельеф", "Объекты", "Проходимость"))]
        for index in range(panel.count()):
            panel.removeTab(0)
        for content, title in pages:
            dock = QDockWidget(title, self.panel_host)
            dock.setObjectName("terrainToolDock_" + str(len(self.tool_docks)))
            dock.setFeatures(dock_features)
            dock.setMinimumWidth(310 if title == "Объекты" else 250)
            dock.setWidget(content)
            self.panel_host.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
            self.tool_docks[title] = dock
        common.setParent(None)
        brush_dock = QDockWidget("Параметры кисти", self.panel_host)
        brush_dock.setObjectName("terrainBrushDock")
        brush_dock.setFeatures(dock_features)
        brush_dock.setMinimumWidth(250)
        brush_dock.setWidget(common)
        self.panel_host.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, brush_dock)
        self.tool_docks["Параметры кисти"] = brush_dock
        saved_layout = self._ui_settings.value("terrain_panel_layout_v3")
        restored = bool(saved_layout and self.panel_host.restoreState(saved_layout, 3))
        if not restored or all(dock.isHidden() for dock in self.tool_docks.values()):
            for dock in self.tool_docks.values():
                dock.show()
        # restoreState() can leave an embedded QMainWindow explicitly hidden
        # when its saved dock state was captured while the dialog was closing.
        self.panel_host.show()
        self.view_menu.addSeparator()
        show_panels = self.view_menu.addAction("Показать все панели")
        show_panels.triggered.connect(self.show_all_panels)
        self.view_menu.addSeparator()
        for dock in self.tool_docks.values():
            self.view_menu.addAction(dock.toggleViewAction())
        root.addWidget(self.panel_host, 1)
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
        self.finished.connect(self._save_panel_layout)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Применить к карте")
        _set_svg_icon(buttons.button(QDialogButtonBox.StandardButton.Save), "apply")
        _set_svg_icon(buttons.button(QDialogButtonBox.StandardButton.Close), "close")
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
        for key in ("Return", "Enter"):
            action = QAction("Быстро редактировать выбранное", self.views)
            action.setShortcut(QKeySequence(key))
            action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            action.triggered.connect(self.edit_selection)
            self.views.addAction(action)
        shortcuts = (
            ("Ctrl+Alt+Left", "Сдвинуть объект влево на шаг", lambda: self.nudge_object(-self.move_step.value(), 0, 0)),
            ("Ctrl+Alt+Right", "Сдвинуть объект вправо на шаг", lambda: self.nudge_object(self.move_step.value(), 0, 0)),
            ("Ctrl+Alt+Up", "Сдвинуть объект вперёд на шаг", lambda: self.nudge_object(0, self.move_step.value(), 0)),
            ("Ctrl+Alt+Down", "Сдвинуть объект назад на шаг", lambda: self.nudge_object(0, -self.move_step.value(), 0)),
            ("Ctrl+Alt+PageUp", "Поднять объект на шаг", lambda: self.nudge_object(0, 0, self.move_step.value())),
            ("Ctrl+Alt+PageDown", "Опустить объект на шаг", lambda: self.nudge_object(0, 0, -self.move_step.value())),
            ("Ctrl+Alt+Home", "Повернуть против часовой", lambda: self.rotate_object(-self.rotation_step.value())),
            ("Ctrl+Alt+End", "Повернуть по часовой", lambda: self.rotate_object(self.rotation_step.value())),
            ("Ctrl+Alt+Comma", "Уменьшить масштаб", lambda: self.scale_object(-self.scale_step.value())),
            ("Ctrl+Alt+Period", "Увеличить масштаб", lambda: self.scale_object(self.scale_step.value())),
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

    def _save_panel_layout(self, *_):
        if hasattr(self, "panel_host"):
            self._ui_settings.setValue("terrain_panel_layout_v3", self.panel_host.saveState(3))
            self._ui_settings.sync()

    def show_all_panels(self):
        for dock in self.tool_docks.values():
            dock.show()
        self.tool_docks["Объекты"].raise_()

    def copy_selection(self):
        entries = self._editable_group()
        if not entries:
            return
        self._object_clipboard = [
            (bytearray(entry.raw), entry.unit_file,
             self.managed.get(entry.id) if entry.unit_file else None)
            for entry in entries]
        self.status.setText(f"Скопировано объектов: {len(self._object_clipboard)}")

    def paste_selection(self):
        if not self._object_clipboard:
            return
        self.checkpoint()
        entries = []
        for files, unit_file in ((self.units, True), (self.decoration, False)):
            copied = [record for record in self._object_clipboard if record[1] == unit_file]
            next_id = max((entry.id for entry in files.entries), default=-1) + 1
            for raw, _, kind in copied:
                clone_raw = bytearray(raw)
                struct.pack_into("<I", clone_raw, len(clone_raw)-4, next_id)
                clone = Placement(clone_raw, unit_file)
                files.entries.append(clone)
                entries.append(clone)
                if unit_file and kind:
                    self.managed[next_id] = kind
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
        for entry in entries:
            x, y = entry.xy
            nx, ny = x+dx, y+dy
            z = entry.z + self.terrain.height_at(nx, ny)-self.terrain.height_at(x, y)
            entry.move(nx, ny, z, entry.angle, entry.scale, entry.owner)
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

    def open_bookmarks(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Метки карты")
        dialog.resize(390, 360)
        layout = QVBoxLayout(dialog)
        listing = QListWidget(dialog)
        layout.addWidget(listing, 1)
        key = self._bookmark_setting_key()
        try:
            bookmarks = json.loads(self._ui_settings.value(key, "[]", type=str))
        except (ValueError, TypeError):
            bookmarks = []

        def refresh():
            listing.clear()
            for entry in bookmarks:
                listing.addItem(f"{entry['name']}   ·   X {entry['x']:.0f}  Y {entry['y']:.0f}")

        def save():
            self._ui_settings.setValue(key, json.dumps(bookmarks, ensure_ascii=False))
            self._ui_settings.sync()

        def add_bookmark():
            name, ok = QInputDialog.getText(dialog, "Новая метка", "Название точки:")
            if not ok or not name.strip():
                return
            x, y = self.world_point(QPointF(*self.last_location))
            bookmarks.append({"name": name.strip(), "x": x, "y": y})
            save(); refresh()

        def go_to_bookmark():
            row = listing.currentRow()
            if row < 0 or row >= len(bookmarks):
                return
            mark = bookmarks[row]
            scene_x, scene_y = self.scene_point(mark["x"], mark["y"])
            self.canvas.centerOn(scene_x, scene_y)
            self.viewport3d.navigate(scene_x, self.terrain.height-1-scene_y)
            if self._minimap_window is not None:
                self._minimap_window.update()

        def remove_bookmark():
            row = listing.currentRow()
            if 0 <= row < len(bookmarks):
                del bookmarks[row]
                save(); refresh()

        buttons = QHBoxLayout()
        for label, callback in (("Добавить текущую", add_bookmark),
                                ("Перейти", go_to_bookmark),
                                ("Удалить", remove_bookmark)):
            button = QPushButton(label, dialog)
            button.clicked.connect(callback)
            buttons.addWidget(button)
        layout.addLayout(buttons)
        listing.itemDoubleClicked.connect(lambda *_: go_to_bookmark())
        refresh()
        dialog.exec()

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

    def nudge_object(self, dx, dy, dz):
        entries = self._editable_group()
        if not entries:
            return
        self.checkpoint()
        for entry in entries:
            x, y = entry.xy
            x += dx; y += dy
            entry.move(x, y, entry.z + dz, entry.angle, entry.scale, entry.owner)
        x, y = self.selected.xy
        self.object_x.setValue(x); self.object_y.setValue(y); self.object_z.setValue(self.selected.z)
        self._capture_property_baseline()
        self.refresh_placements()

    def rotate_object(self, degrees):
        entries = self._editable_group()
        if not entries:
            return
        self.checkpoint()
        positions = [entry.xy for entry in entries]
        center_x = sum(point[0] for point in positions) / len(positions)
        center_y = sum(point[1] for point in positions) / len(positions)
        radians = math.radians(degrees)
        cosine, sine = math.cos(radians), math.sin(radians)
        for entry, (x, y) in zip(entries, positions):
            angle = (entry.angle + degrees) % 360
            ox, oy = x-center_x, y-center_y
            nx = center_x + ox*cosine - oy*sine
            ny = center_y + ox*sine + oy*cosine
            z = entry.z + self.terrain.height_at(nx, ny) - self.terrain.height_at(x, y)
            entry.move(nx, ny, z, angle, entry.scale, entry.owner)
        self.angle.setValue(self.selected.angle % 360)
        self._capture_property_baseline()
        self.refresh_placements()

    def scale_object(self, delta):
        entries = self._editable_group()
        if not entries:
            return
        self.checkpoint()
        for entry in entries:
            x, y = entry.xy
            scale = max(.1, min(15., entry.scale + delta))
            entry.move(x, y, entry.z, entry.angle, scale, entry.owner)
        self.scale_value.setValue(self.selected.scale)
        self._capture_property_baseline()
        self.refresh_placements()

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
        self.owner.setToolTip(
            "Владелец сохраняется для юнитов и предметов."
            if supported else "У декораций и разрушаемых объектов владелец не хранится в карте.")

    def make_tool_group(self, form, label, specs):
        box = QGroupBox(label)
        grid = QGridLayout(box)
        grid.setContentsMargins(8, 10, 8, 8)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        for index, (symbol, description, key) in enumerate(specs):
            button = QToolButton()
            button.setText(description)
            _set_svg_icon(button, key if key in _ICON_PATHS else "apply")
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            button.setMinimumHeight(38)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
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

    def open_minimap(self):
        if self.views.currentIndex() != 1:
            old_index = self.views.currentIndex()
            self.views.setCurrentIndex(1)
            if self.ground_2d_dirty:
                self.refresh_ground()
            self.views.setCurrentIndex(old_index)
        if self._minimap_window is None:
            self._minimap_window = MiniMapWindow(self)
            self._minimap_window.finished.connect(lambda _result: setattr(self, "_minimap_window", None))
        self._minimap_window.show()
        self._minimap_window.raise_()
        self._minimap_window.activateWindow()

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
        self._finish_initial_loading()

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
        self.selection = []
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
            if texture is None:
                data = self.pending_assets.get(path) or self.assets.texture(path, (None,None,None), Event())
                try:
                    texture = decode_blp(data) if data else None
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
        depth = np.maximum(0., water_height[:-1,:-1] - tile_heights(points)[:-1,:-1])
        deep = np.clip(depth / .48, 0., 1.)
        water_color = np.empty((*deep.shape, 3), dtype=np.float32)
        water_color[..., 0] = 51. - 20.*deep
        water_color[..., 1] = 99. - 42.*deep
        water_color[..., 2] = 132. + 58.*deep
        picture[wet] = picture[wet]*.12 + water_color[wet]*.88
        if self.path_overlay.isChecked():
            path = np.frombuffer(self.pathing.cells,dtype=np.uint8).reshape(height-1,4,width-1,4)
            bits = np.bitwise_or.reduce(np.bitwise_or.reduce(path,axis=3),axis=1)
            for flag,color in ((PATH_WALK,[238,60,92]),(PATH_FLY,[65,175,240]),(PATH_BUILD,[248,183,60])):
                mask = bits & flag != 0
                picture[mask] = picture[mask]*.66 + np.array(color)*.34
        pixel = np.ascontiguousarray(np.clip(picture[::-1],0,255).astype(np.uint8))
        image = QImage(pixel.data,width-1,height-1,pixel.strides[0], QImage.Format.Format_RGB888).copy()
        self.ground.setPixmap(QPixmap.fromImage(image))
        if self._minimap_window is not None:
            self._minimap_window.update()

    def refresh_placements(self):
        self.viewport3d.invalidate(objects=True)
        self._schedule_placed_list_refresh()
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
        for entry in self.selection:
            x,y = self.scene_point(*entry.xy)
            active = entry is self.selected
            marker = scene.addEllipse(x-.8,y-.8,1.6,1.6,
                QPen(QColor("#fff0a6" if active else "#65d5ff"),.25 if active else .18))
            marker.setZValue(2)
        if self._minimap_window is not None:
            self._minimap_window.update()

    def _schedule_placed_list_refresh(self, *_):
        self._placed_refresh_generation += 1
        if hasattr(self, "_placed_list_timer"):
            self._placed_list_timer.start()

    def _refresh_placed_list(self):
        if not hasattr(self, "placed_list"):
            return
        generation = self._placed_refresh_generation
        query = self.placed_filter.text().casefold().replace("ё", "е").strip()
        selected_ids = {id(entry) for entry in self.selection}
        source = [*self.units.entries, *self.decoration.entries]
        self._placed_refresh_state = {
            "generation": generation, "query": query, "selected": selected_ids,
            "source": source, "index": 0, "rows": [], "ordered": None, "fill": 0,
        }
        self.placed_list.blockSignals(True)
        self.placed_list.clear()
        self.placed_list.addItem("Загрузка списка объектов…")
        self.placed_list.blockSignals(False)
        QTimer.singleShot(0, lambda: self._continue_placed_list_refresh(generation))

    def _continue_placed_list_refresh(self, generation):
        state = getattr(self, "_placed_refresh_state", None)
        if state is None or state["generation"] != generation:
            return
        if state["ordered"] is None:
            source = state["source"]
            end = min(len(source), state["index"] + 250)
            query = state["query"]
            for entry in source[state["index"]:end]:
                kind = self._placement_kind(entry)
                check = self.kind_filters.get(kind)
                if check is not None and not check.isChecked():
                    continue
                name_key = kind, entry.rawcode
                if name_key not in self._placed_name_cache:
                    obj = self.db.get_object(kind, entry.rawcode)
                    self._placed_name_cache[name_key] = obj.display_name if obj else entry.rawcode
                name = self._placed_name_cache[name_key]
                searchable = f"{name} {entry.rawcode} {kind} {entry.id}".casefold().replace("ё", "е")
                if not query or query in searchable:
                    state["rows"].append((kind, name, entry))
            state["index"] = end
            if end < len(source):
                QTimer.singleShot(0, lambda: self._continue_placed_list_refresh(generation))
                return
            state["rows"].sort(key=lambda row: (row[0], row[1].casefold(), row[2].id))
            state["ordered"] = state["rows"]
            self.placed_list.clear()
        rows = state["ordered"]
        end = min(len(rows), state["fill"] + 250)
        self.placed_list.blockSignals(True)
        for kind, name, entry in rows[state["fill"]:end]:
            item = QListWidgetItem(f"{name} ({entry.rawcode}) · {kind} · #{entry.id}")
            item.setData(Qt.ItemDataRole.UserRole, entry)
            self.placed_list.addItem(item)
            if id(entry) in state["selected"]:
                item.setSelected(True)
        self.placed_list.blockSignals(False)
        state["fill"] = end
        if end < len(rows):
            QTimer.singleShot(0, lambda: self._continue_placed_list_refresh(generation))

    def _placed_list_selection_changed(self):
        entries = [item.data(Qt.ItemDataRole.UserRole)
                   for item in self.placed_list.selectedItems()]
        self._update_selection([entry for entry in entries if entry is not None])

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
        entries = list(self._editable_group())
        if not entries:
            return
        dialog = QuickObjectEditDialog(self, entries)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._apply_quick_edit(entries, dialog.values())

    def _apply_quick_edit(self, entries, values):
        anchor = self.selected if self.selected in entries else entries[0]
        x, y = anchor.xy
        baseline = {
            "x": round(x, 3), "y": round(y, 3), "z": round(anchor.z, 3),
            "angle": round(anchor.angle % 360, 1), "scale": round(anchor.scale, 2),
            "owner": anchor.owner, "variation": anchor.variation,
        }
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
        self.checkpoint()
        for entry in entries:
            ex, ey = entry.xy
            nx, ny = ex+dx, ey+dy
            nz = entry.z + dz
            if changed["x"] or changed["y"]:
                nz += self.terrain.height_at(nx, ny)-self.terrain.height_at(ex, ey)
            entry.move(nx, ny, nz,
                       values["angle"] if changed["angle"] else entry.angle,
                       values["scale"] if changed["scale"] else entry.scale,
                       values["owner"] if changed["owner"] and entry.unit_file else entry.owner)
            if changed["variation"]:
                entry.variation = values["variation"]
        self._update_selection(entries)
        self.selection_label.setText(f"Быстро изменено объектов: {len(entries)}")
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
        if self.lock_terrain_action.isChecked() and mode not in ("select", "place", "move", "pan"):
            self.status.setText("Рельеф защищён от правок; отключите защиту в меню «Вид»")
            return
        if mode == "select":
            self.select_at(point)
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
                for entry in entries:
                    x, y = entry.xy
                    nx, ny = x+dx, y+dy
                    z = entry.z + t.height_at(nx, ny) - t.height_at(x, y)
                    entry.move(nx, ny, z, entry.angle, entry.scale, entry.owner)
                self.object_x.setValue(target_x); self.object_y.setValue(target_y)
                self.object_z.setValue(anchor.z)
                self._capture_property_baseline()
                self.selection_label.setText(f"Выбрано: {len(entries)} · сдвинуто на {dx:.0f}, {dy:.0f}")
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
        entry.variation = self.variation_value.value()
        if files.unit_file:
            self.managed[entry.id] = kind
        self.select_entry(entry)

    def select_at(self,point, additive=False):
        def distance(entry):
            x,y = self.scene_point(*entry.xy)
            return (x-point.x())**2+(y-point.y())**2
        nearby = []
        for entry in self._visible_selectable_entries():
            if distance(entry) < 1.5:
                nearby.append(entry)
        self.select_entry(min(nearby,key=distance) if nearby else None, additive=additive)

    def _visible_selectable_entries(self):
        entries = []
        for layer, files in (("units", self.units), ("doodads", self.decoration)):
            if not self.visibility[layer].isChecked():
                continue
            for entry in files.entries:
                kind = self._placement_kind(entry)
                if self.kind_filters.get(kind) and not self.kind_filters[kind].isChecked():
                    continue
                entries.append(entry)
        return entries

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

    def _update_selection(self, entries, additive=False):
        if additive:
            selected = list(self.selection)
            for entry in entries:
                existing = next((item for item in selected if item is entry), None)
                if existing is not None:
                    selected.remove(existing)
                else:
                    selected.append(entry)
            self.selection = selected
        else:
            self.selection = []
            for entry in entries:
                if not any(item is entry for item in self.selection):
                    self.selection.append(entry)
        self.selected = self.selection[-1] if self.selection else None
        if self.selected:
            e = self.selected
            self.angle.setValue(e.angle % 360)
            self.scale_value.setValue(e.scale)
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
        self.refresh_placements()

    def _property_values(self):
        return {
            "x": self.object_x.value(), "y": self.object_y.value(),
            "z": self.object_z.value(), "angle": self.angle.value(),
            "scale": self.scale_value.value(), "owner": self.owner.currentData(),
            "variation": self.variation_value.value(),
        }

    def _capture_property_baseline(self):
        if hasattr(self, "object_x") and self.selected is not None:
            self._selection_baseline = self._property_values()
        else:
            self._selection_baseline = None

    def _editable_group(self):
        return self.selection or ([self.selected] if self.selected is not None else [])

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
        self.checkpoint()
        for entry in entries:
            ex, ey = entry.xy
            nx, ny = ex+dx, ey+dy
            nz = entry.z + dz
            if move_xy:
                nz += self.terrain.height_at(nx, ny)-self.terrain.height_at(ex, ey)
            entry.move(nx, ny, nz,
                       current["angle"] if changed["angle"] else entry.angle,
                       current["scale"] if changed["scale"] else entry.scale,
                       current["owner"] if changed["owner"] else entry.owner)
            if changed["variation"]:
                entry.variation = current["variation"]
        anchor_x, anchor_y = anchor.xy
        if changed["x"]: self.object_x.setValue(anchor_x)
        if changed["y"]: self.object_y.setValue(anchor_y)
        if changed["z"]: self.object_z.setValue(anchor.z)
        self.selection_label.setText(f"Применено к объектам: {len(entries)}")
        self._capture_property_baseline()
        self.refresh_placements()

    def remove_selection(self):
        entries = self._editable_group()
        if not entries:
            return
        self.checkpoint()
        for e in entries:
            if e.unit_file:
                self.units.entries.remove(e)
                self.managed.pop(e.id,None)
            else:
                self.decoration.entries.remove(e)
        self.selection = []
        self.selected = None
        self._selection_baseline = None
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
        self.apply_selection()
        payloads = dict(zip(FILES,(self.terrain.encode(),self.pathing.encode(),
                                   self.decoration.encode(),self.units.encode())))
        baseline_by_id = {entry.id: entry for entry in self._unit_runtime_baseline.entries}
        runtime_updates = []
        origins_to_save = {}
        for entry in self.units.entries:
            if entry.id in self.managed:
                continue
            kind = self._placement_kind(entry)
            if kind != "unit":
                continue
            origin = self._unit_runtime_origins.get(entry.id)
            if origin is None:
                baseline = baseline_by_id.get(entry.id)
                if baseline is None:
                    continue
                origin = (baseline.rawcode, *baseline.xy, baseline.z,
                          baseline.angle, baseline.scale, baseline.owner)
            (rawcode, origin_x, origin_y, origin_z,
             origin_angle, origin_scale, origin_owner) = origin
            # Rebuild the runtime source placement from the persistent origin
            # marker. The live DOO entry may already contain a previous save.
            source_raw = bytearray(entry.raw)
            source_raw[:4] = rawcode.encode("ascii", errors="replace")
            struct.pack_into("<7f", source_raw, 8, origin_x, origin_y, origin_z,
                             math.radians(origin_angle), origin_scale,
                             origin_scale, origin_scale)
            struct.pack_into("<i", source_raw, 37, origin_owner)
            before = Placement(source_raw, True)
            old_x, old_y = origin_x, origin_y
            new_x, new_y = entry.xy
            changed = (entry.owner != origin_owner
                       or not math.isclose(entry.scale, origin_scale, abs_tol=.0001)
                       or not math.isclose(entry.angle, origin_angle, abs_tol=.001)
                       or not math.isclose(entry.z, origin_z, abs_tol=.001)
                       or not math.isclose(old_x, new_x, abs_tol=.001)
                       or not math.isclose(old_y, new_y, abs_tol=.001))
            if changed:
                runtime_updates.append((before, entry))
                origins_to_save[entry.id] = origin
        has_editor_placement_script = (
            bool(self.managed)
            or bool(runtime_updates)
            or RUNTIME_ID.search(decode(self.script or b"")) is not None
            or RUNTIME_MARK in decode(self.script or b"")
            or RUNTIME_CALL in decode(self.script or b"")
            or b"EvialTerrainPlacements" in (self.wct or b"")
        )
        if ((payloads[FILES[3]] != self.original[FILES[3]] or runtime_updates)
                and has_editor_placement_script):
            try:
                script,wct = update_placement_scripts(
                    self.script or b"", self.wct, self.units.entries, self.managed,
                    runtime_updates=runtime_updates)
            except ValueError as exc:
                QMessageBox.critical(self,"Сохранение ландшафта",str(exc))
                return False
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
            return False
        self._unit_runtime_origins.clear()
        self._unit_runtime_origins.update(origins_to_save)
        self.session._terrain_unit_runtime_origins = self._unit_runtime_origins
        self.original = {name: payloads[name] for name in FILES}
        self.script = payloads.get("war3map.j", self.script)
        self.wct = payloads.get("war3map.wct", self.wct)
        self.refresh_managed()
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
