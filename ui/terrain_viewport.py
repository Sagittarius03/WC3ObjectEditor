"""WebGL viewport for editing Warcraft terrain and placed models."""
from __future__ import annotations

import base64
import json
import math
import os
from pathlib import PureWindowsPath
import struct
from collections import defaultdict
from itertools import count
from threading import Event

import numpy as np
from PySide6.QtCore import QObject, QPointF, QThreadPool, QTimer, Signal, Slot, Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from core.terrain import TILE_SIZE
from ui.model_preview import _ModelLoad, _TextureLoad, local_model_view


def packed(data):
    return base64.b64encode(data).decode("ascii")


def tile_heights(points):
    encoded = points[..., 0].astype(np.int32) + 256 * points[..., 1].astype(np.int32)
    cliffs = points[..., 6].astype(np.int32) & 15
    return (encoded - 8192 + (cliffs - 2) * 512) / (4 * TILE_SIZE)


class TerrainBridge(QObject):
    grid = Signal(str)
    gridPatch = Signal(str)
    placements = Signal(str)
    placementTransforms = Signal(str)
    tile = Signal(int, str, str, bool)
    waterArt = Signal(int, int, str)
    model = Signal(int, str, int, str)
    retire = Signal(str)
    texture = Signal(int, str, str)
    controls = Signal(str, int, bool)
    layers = Signal(str)
    camera = Signal(float, float, float, bool)
    visible = Signal(bool)
    renderInitial = Signal()
    zoom = Signal(float)

    def __init__(self, viewport):
        super().__init__(viewport)
        self.viewport = viewport
        self.previous_brush = None
        self.object_gesture = None
        self.map_feature_gesture = None

    @Slot(str)
    def beginMapFeatureGesture(self, key):
        editor = self.viewport.editor
        if key.startswith("m") and key[1:] in editor.marks:
            self.map_feature_gesture = ("mark", key[1:])
        elif key.startswith("r") and key[1:].isdigit():
            region_id = int(key[1:])
            if any(region.region_id == region_id for region in editor.regions):
                self.map_feature_gesture = ("region", region_id)

    @Slot(float, float)
    def updateMapFeatureGesture(self, dx, dy):
        if self.map_feature_gesture is None:
            return
        kind, key = self.map_feature_gesture
        editor = self.viewport.editor
        if kind == "mark" and key in editor.marks:
            mark = editor.marks[key]
            editor.marks[key] = dict(mark, x=mark["x"]+dx*TILE_SIZE,
                                     y=mark["y"]+dy*TILE_SIZE)
            editor.refresh_placements()
        elif kind == "region":
            region = next((r for r in editor.regions if r.region_id == key), None)
            if region is not None:
                shift_x, shift_y = dx*TILE_SIZE, dy*TILE_SIZE
                region.left += shift_x
                region.right += shift_x
                region.bottom += shift_y
                region.top += shift_y
                self.viewport.invalidate(objects=True)

    @Slot()
    def endMapFeatureGesture(self):
        if self.map_feature_gesture and self.map_feature_gesture[0] == "mark":
            self.viewport.editor._save_marks()
        elif self.map_feature_gesture and self.map_feature_gesture[0] == "region":
            try:
                self.viewport.editor.persist_regions()
            except (OSError, ValueError) as exc:
                self.viewport.editor.status.setText(f"Не удалось сохранить область: {exc}")
        self.map_feature_gesture = None

    @Slot(int)
    def scaleMarkWheel(self, direction):
        editor = self.viewport.editor
        if editor.selected_marks or editor.selected_mark in editor.marks:
            editor.scale_object((1 if direction < 0 else -1) * .25)

    @Slot()
    def pageReady(self):
        self.viewport.start()

    @Slot()
    def sceneReady(self):
        self.viewport.scene_ready()

    @Slot()
    def firstFrame(self):
        self.viewport.first_frame()

    @Slot(int)
    def modelReady(self, key):
        self.viewport.model_ready(key)

    @Slot(int, str)
    def modelFailed(self, key, reason):
        self.viewport.model_failed(key, reason)

    @Slot(str, str)
    def textureUploadFailed(self, path, reason):
        viewport = self.viewport
        viewport.missing_assets.add(f"Текстура: {path}: {reason[:180]}")
        if viewport.initial_announced:
            viewport._update_asset_status()

    @Slot(int, str)
    def modelRenderIssue(self, key, reason):
        self.viewport.report_render_issue(key, reason)

    @Slot(int)
    def modelRenderRecovered(self, key):
        self.viewport.report_render_issue(key)

    @Slot(str)
    def engineError(self, reason):
        self.viewport.fail(reason)

    @Slot(float, float, float)
    def region(self, x, y, radius):
        self.viewport.region(x, y, radius)

    @Slot(str)
    def viewBounds(self, encoded):
        try:
            bounds = json.loads(encoded)
        except (TypeError, ValueError):
            return
        self.viewport.view_bounds = bounds if isinstance(bounds, list) and len(bounds) >= 3 and all(isinstance(point, list) and len(point) == 2
                                                       for point in bounds) else None
        if self.viewport.editor.minimap is not None:
            self.viewport.editor.minimap.update()

    @Slot(float, float)
    def hoverTerrain(self, x, y):
        editor = self.viewport.editor
        editor.show_location(QPointF(x, editor.terrain.height - 1 - y))

    @Slot(float, float, bool)
    def editTerrain(self, x, y, begin):
        editor = self.viewport.editor
        point = QPointF(x, editor.terrain.height - 1 - y)
        if not editor.canvas.sceneRect().contains(point):
            return
        mode = editor.mode.currentData()
        if editor.lock_terrain_action.isChecked() and mode not in ("select", "place", "move", "pan", "mark"):
            return
        if mode == "mark":
            if begin:
                QTimer.singleShot(0, editor, lambda: editor.click_map(point))
            return
        if mode in ("select", "move", "place"):
            if begin and mode != "select":
                editor.checkpoint()
            editor.click_map(point)
            return
        if mode == "pan":
            return
        if begin or self.previous_brush is None:
            editor.checkpoint()
            self.previous_brush = point
        previous = self.previous_brush
        steps = min(160, max(1, math.ceil(math.hypot(point.x()-previous.x(), point.y()-previous.y()) * 2)))
        previous_cell = None if begin else (math.floor(previous.x()), math.floor(previous.y()))
        for index in range(1, steps+1):
            position = previous + (point-previous) * (index/steps)
            cell = math.floor(position.x()), math.floor(position.y())
            if cell != previous_cell:
                editor.click_map(position, refresh=False)
                previous_cell = cell
        self.previous_brush = point
        pad = editor.radius.value()+2
        edge = editor.terrain.height-1
        editor.refresh_ground(patch=(
            math.floor(min(previous.x(), point.x()))-pad,
            math.floor(edge-max(previous.y(), point.y()))-pad,
            math.ceil(max(previous.x(), point.x()))+pad,
            math.ceil(edge-min(previous.y(), point.y()))+pad,
        ))

    @Slot(str)
    def objectShortcut(self, keys):
        editor = self.viewport.editor
        action = editor.classic_shortcuts.get(keys)
        if action is not None and editor._loading_overlay.isHidden():
            action.trigger()

    @Slot(str, bool)
    def beginObjectGesture(self, key, rotate):
        editor = self.viewport.editor
        if editor.mode.currentData() == "select":
            self.object_gesture = editor.begin_object_gesture(self.viewport.entries.get(key), rotate=rotate)

    @Slot(float, float, float)
    def updateObjectGesture(self, dx, dy, degrees):
        if self.object_gesture is not None:
            self.viewport.editor.update_object_gesture(self.object_gesture, QPointF(dx, -dy), degrees)

    @Slot(float, float, bool)
    def endObjectGesture(self, x, y, face):
        gesture, self.object_gesture = self.object_gesture, None
        if gesture is not None:
            editor = self.viewport.editor
            if face and math.isfinite(x) and math.isfinite(y):
                editor.face_object_gesture(gesture, QPointF(x, editor.terrain.height-1-y))
            editor.finish_object_gesture(gesture)

    @Slot(str)
    def editObject(self, key):
        editor = self.viewport.editor
        if editor.mode.currentData() != "select":
            return
        if key.startswith("m") and key[1:] in editor.marks:
            editor.select_mark(key[1:])
            QTimer.singleShot(0, editor, editor.edit_selection)
            return
        if key.startswith("r") and key[1:].isdigit():
            region_id = int(key[1:])
            if any(region.region_id == region_id for region in editor.regions):
                from ui.region_editor import RegionEditorDialog
                RegionEditorDialog(editor, editor, selected_key=region_id).exec()
            return
        entry = self.viewport.entries.get(key)
        if entry is not None and editor._placement_kind(entry) == editor.kind.currentData():
            if entry not in editor.selection:
                editor.select_entry(entry)
            QTimer.singleShot(0, editor, editor.edit_selection)

    @Slot(str, bool)
    def selectObjects(self, encoded_keys, additive=False):
        editor = self.viewport.editor
        if editor.mode.currentData() != "select":
            return
        try:
            keys = json.loads(encoded_keys)
        except (TypeError, ValueError):
            return
        mark_keys = [key[1:] for key in keys if key.startswith("m") and key[1:] in editor.marks]
        region_keys = [key[1:] for key in keys if key.startswith("r") and key[1:].isdigit()]
        if mark_keys:
            editor.select_marks(mark_keys, additive=additive)
            return
        if region_keys:
            editor._update_selection([])
            editor.selected_marks.clear()
            editor.selected_mark = None
            editor.selected_region = int(region_keys[-1])
            editor.selection_label.setText(next((r.name for r in editor.regions
                                                 if r.region_id == editor.selected_region), "Область карты"))
            editor.refresh_placements()
            return
        if editor.kind.currentData() == "mark":
            editor.select_marks([], additive=False)
            return
        if editor.kind.currentData() == "region":
            editor.selected_region = None
            editor.selection_label.clear()
            editor.refresh_placements()
            return
        editor._update_selection(
            [self.viewport.entries[key] for key in keys if key in self.viewport.entries],
            additive=additive)

    @Slot(int, "QVariantList")
    def texturesNeeded(self, key, paths):
        self.viewport.load_textures(key, paths)


class TerrainViewport(QWidget):
    failed = Signal(str)
    initialProgress = Signal(int, int)
    initialReady = Signal()

    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.bridge = TerrainBridge(self)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(max(2, min(4, (os.cpu_count() or 4) - 1)))
        self.stop = Event()
        self.keys = count()
        self.descriptions = {}
        self.description_variants = {}
        self.models = {}
        self.missing_assets = set()
        self.render_issues = {}
        self.model_ready_keys = set()
        self.initial_pending_models = None
        self.initial_model_total = 0
        self.initial_batch_sealed = False
        self.initial_render_requested = False
        self.initial_announced = False
        self.model_entries = {}
        self.model_paths = {}
        self.model_stops = {}
        self.sources = {}
        self.model_fallbacks = {}
        self.entries = {}
        self.tile_art = {}
        self.buckets = None
        self.asset_identities = None
        self.moving = ()
        self.keys_by_entry = {}
        self.area = None
        self.view_bounds = None
        self.ready = False
        self.grid_loaded = False
        self._failed = False
        self.need_ground = self.need_objects = True
        self.ground_patch = None
        self.need_transforms = False
        self.visible_placement_keys = set()
        self.focus = None
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.status = QLabel("Загрузка 3D-сцены…", self)
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setStyleSheet("color:#d5e1ec; padding:8px; background:#18222dcc;")
        self.layout.addWidget(self.status)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(35)
        self.timer.timeout.connect(self.flush)
        self.view = None

    def activate(self, active):
        if active and self.isVisible() and self.initial_announced:
            self._update_asset_status()
        elif active and not self._failed:
            self.status.show()
        if active and self.view is None and not self._failed:
            try:
                self.view, url = local_model_view(
                    self, self.bridge, ("terrain.html", "terrain.js"))
            except (ImportError, OSError) as error:
                self.fail(str(error))
                return
            self.layout.insertWidget(0, self.view, 1)
            self.view.loadFinished.connect(self.page_loaded)
            self.view.renderProcessTerminated.connect(self.draw_process_terminated)
            self.view.load(url)
        if self.ready:
            self.bridge.visible.emit(active)
            if active:
                self.flush()

    def repaint_scene(self):
        if self.ready and self.isVisible():
            self.bridge.visible.emit(True)

    @Slot(bool)
    def page_loaded(self, ok):
        if not ok:
            self.fail("Не удалось открыть сцену Qt WebEngine.")

    def draw_process_terminated(self, *_):
        self.fail("Процесс отрисовки 3D-сцены завершился.")

    def fail(self, reason):
        if self._failed or self.stop.is_set():
            return
        self._failed = True
        self.ready = False
        self.status.show()
        self.status.setText(f"3D-сцена недоступна. {reason}")
        self.close_work()
        self.failed.emit(reason)

    def start(self):
        if self.stop.is_set():
            return
        self.ready = True
        self.status.setText("Ожидание данных ландшафта…")
        self.status.show()
        self.send_controls()
        water = self.editor.water_art
        if water is not None:
            self.bridge.waterArt.emit(water.width, water.height, packed(water.rgba))
        self.navigate(*(self.focus or self.default_focus()))
        self.bridge.visible.emit(self.isVisible())

    def scene_ready(self):
        self.grid_loaded = True
        self._check_initial_ready()

    def first_frame(self):
        if self.initial_render_requested and not self.initial_announced and not self._failed:
            self._announce_initial_ready()

    def model_ready(self, key):
        self.model_ready_keys.add(key)
        if self.initial_pending_models is not None:
            self.initial_pending_models.discard(key)
            self.initialProgress.emit(
                self.initial_model_total-len(self.initial_pending_models),
                self.initial_model_total)
        self._check_initial_ready()

    def model_failed(self, key, reason):
        label = self.model_paths.get(key, f"модель {key}")
        self.missing_assets.add(f"{label}: {reason[:180]}")
        self.model_ready(key)
        if self.initial_announced:
            self._update_asset_status()

    def report_render_issue(self, key, reason=None):
        if reason is None:
            self.render_issues.pop(key, None)
        else:
            label = self.model_paths.get(key, f"модель {key}")
            self.render_issues[key] = f"{label}: {reason[:180]}"
        if self.initial_announced:
            self._update_asset_status()

    def _check_initial_ready(self):
        if (self.initial_render_requested or not self.initial_batch_sealed
                or self.initial_pending_models or not self.grid_loaded or self._failed):
            return
        self.initial_render_requested = True
        self.bridge.renderInitial.emit()

    def _announce_initial_ready(self):
        self.initial_announced = True
        self._update_asset_status()
        self.initialReady.emit()

    def _update_asset_status(self):
        issues = self.missing_assets.union(self.render_issues.values())
        if issues:
            self.status.setText(f"Сцена загружена. Проблемы с ресурсами: {len(issues)}")
            self.status.setToolTip("\n".join(sorted(issues)))
            self.status.show()
        else:
            self.status.hide()

    def default_focus(self):
        terrain = self.editor.terrain
        start = next((entry for entry in self.editor.units.entries if entry.rawcode == "sloc"), None)
        if start is not None:
            x, y = start.xy
            if math.isfinite(x) and math.isfinite(y):
                return (x - terrain.x) / TILE_SIZE, (y - terrain.y) / TILE_SIZE
        return (terrain.width - 1) / 2, (terrain.height - 1) / 2

    def navigate(self, x, y, *, reset_zoom=True):
        terrain = self.editor.terrain
        x = max(0.01, min(terrain.width - 1.01, x))
        y = max(0.01, min(terrain.height - 1.01, y))
        self.focus = (x, y)
        self.view_bounds = None
        if self.editor.minimap is not None:
            self.editor.minimap.update()
        if self.ready:
            z = terrain.height_at(terrain.x + TILE_SIZE*x, terrain.y + TILE_SIZE*y)
            self.bridge.camera.emit(x, y, z / TILE_SIZE, reset_zoom)
            if reset_zoom:
                self.region(x, y, 64)

    def region(self, x, y, radius):
        if self.stop.is_set() or not all(math.isfinite(value) for value in (x, y, radius)):
            return
        terrain = self.editor.terrain
        x = max(0., min(terrain.width - 1., x))
        y = max(0., min(terrain.height - 1., y))
        self.focus = x, y
        if self.editor.minimap is not None:
            self.editor.minimap.update()
        cx, cy = round(x), round(y)
        radius = max(32, min(192, math.ceil(radius)))
        area = (max(0, cx-radius), max(0, cy-radius),
                min(terrain.width-1, cx+radius), min(terrain.height-1, cy+radius))
        if self.area != area:
            self.area = area
            self.need_ground = self.need_objects = True
        self.flush()

    def send_controls(self, *_):
        if self.ready:
            editor = self.editor
            self.bridge.controls.emit(editor.mode.currentData(), editor.radius.value(),
                                      editor.brush_shape.currentData() == "square")
            self.bridge.layers.emit(json.dumps({
                **{key: action.isChecked() for key, action in editor.visibility.items()},
                "selectionKind": editor.kind.currentData(),
            }))

    def invalidate(self, *, objects=False, geometry=False, selection_only=False, moving=(), ground_patch=None):
        if objects:
            if not selection_only:
                self.moving = moving
                if not moving:
                    self.buckets = None
            if not geometry and not selection_only:
                self.asset_identities = None
            if moving and self.visible_placement_keys:
                self.need_transforms = True
            else:
                self.need_objects = True
        elif ground_patch is not None and not self.need_ground:
            if self.ground_patch is None:
                self.ground_patch = ground_patch
            else:
                l, b, r, t = self.ground_patch
                x, y, right, top = ground_patch
                self.ground_patch = min(l,x), min(b,y), max(r,right), max(t,top)
        else:
            self.need_ground = True
        if self.ready and self.isVisible() and not self.timer.isActive():
            self.timer.start()

    def flush(self):
        if not self.ready or not self.area or self.stop.is_set():
            return
        patch, self.ground_patch = self.ground_patch, None
        if self.need_ground:
            self.need_ground = False
            self.send_ground()
        elif patch is not None:
            x, y, right, top = patch
            l, b, r, t = self.area
            area = max(l,x), max(b,y), min(r,right), min(t,top)
            if area[0] <= area[2] and area[1] <= area[3]:
                self.bridge.gridPatch.emit(json.dumps(self.ground_payload(area), separators=(",", ":")))
        if self.need_objects:
            self.need_objects = self.need_transforms = False
            self.send_placements()
        elif self.need_transforms:
            self.need_transforms = False
            self.send_placement_transforms()

    def send_placement_transforms(self):
        updates = []
        terrain = self.editor.terrain
        for entry in self.moving:
            key = self.keys_by_entry.get(id(entry))
            x, scene_y = self.editor.scene_point(*entry.xy)
            y = terrain.height-1-scene_y
            if key in self.visible_placement_keys:
                updates.append([key, x, y, self.placement_height(entry),
                                entry.angle if math.isfinite(entry.angle) else 0.])
            elif key is not None and self.area[0] <= x <= self.area[2] and self.area[1] <= y <= self.area[3]:
                self.send_placements()
                return
        if updates:
            self.bridge.placementTransforms.emit(json.dumps(updates, separators=(",", ":")))

    def placement_height(self, entry):
        z = entry.z
        if not math.isfinite(z) or (entry.unit_file and z == 0):
            z = self.editor.terrain.height_at(*entry.xy)
        return z / TILE_SIZE

    def ground_payload(self, area):
        editor = self.editor
        terrain = editor.terrain
        x, y, right, top = area
        w, h = right-x+1, top-y+1
        all_points = np.frombuffer(terrain.points, dtype=np.uint8).reshape(terrain.height, terrain.width, 7)
        points = all_points[y:top+1, x:right+1]
        elevation = tile_heights(points).astype("<f4")
        water = ((points[..., 2].astype(np.int32) + 256 * points[..., 3].astype(np.int32))
                 & 0x3fff) - 8192
        water = (water / (4 * TILE_SIZE) + editor.water_offset).astype("<f4")
        cells = np.zeros((h, w, 4), dtype=np.uint8)
        cells[..., 0] = points[..., 4] & 15
        cells[..., 1] = points[..., 5] >> 3
        cells[..., 2] = points[..., 4] & 0xF0
        if editor.path_overlay.isChecked():
            path = np.frombuffer(editor.pathing.cells, dtype=np.uint8).reshape(
                terrain.height-1, 4, terrain.width-1, 4)[y:top+1, :, x:right+1, :]
            if path.shape[0] and path.shape[2]:
                flags = np.bitwise_or.reduce(np.bitwise_or.reduce(path, axis=3), axis=1)
                cells[:flags.shape[0], :flags.shape[1], 3] = flags
        return {
            "x": x, "y": y, "w": w, "h": h,
            "elevation": packed(elevation.tobytes()), "water": packed(water.tobytes()),
            "cells": packed(cells.tobytes()),
        }

    def send_ground(self):
        editor = self.editor
        terrain = editor.terrain
        for index, raw in enumerate(terrain.tiles):
            color = editor.get_tile_color(raw)
            atlas, wide = editor.tile_atlases.get(raw, (None, False))
            cache = (raw, atlas.cacheKey() if atlas is not None else None)
            if self.tile_art.get(index) == cache:
                continue
            self.tile_art[index] = cache
            art = packed(bytes(atlas.constBits())) if atlas is not None else ""
            self.bridge.tile.emit(index, color.name(), art, wide)

        self.bridge.grid.emit(json.dumps({
            **self.ground_payload(self.area),
            "bounds": [terrain.width - 1, terrain.height - 1],
            "playable": [
                editor.playable_margins[0], editor.playable_margins[2],
                terrain.width-1-editor.playable_margins[1],
                terrain.height-1-editor.playable_margins[3],
            ],
        }, separators=(",", ":")))

    def location_buckets(self):
        if self.buckets is None:
            self.buckets = defaultdict(list)
            self.entries.clear()
            self.keys_by_entry.clear()
            editor = self.editor
            for prefix, placements in (("d", editor.decoration), ("u", editor.units)):
                for number, entry in enumerate(placements.entries):
                    x, ys = editor.scene_point(*entry.xy)
                    y = editor.terrain.height - 1 - ys
                    if not math.isfinite(x) or not math.isfinite(y):
                        continue
                    key = f"{prefix}{number}"
                    self.entries[key] = entry
                    self.keys_by_entry[id(entry)] = key
                    self.buckets[math.floor(x/12), math.floor(y/12)].append((x, y, key, entry))
        return self.buckets

    def describe(self, entry):
        raw = entry.rawcode
        identity = (entry.unit_file, raw, self.editor.managed.get(entry.id) if entry.unit_file else None)
        variant = struct.unpack_from("<I", entry.raw, 4)[0] if not entry.unit_file else 0
        variant_key = identity, variant
        if variant_key in self.description_variants:
            return self.description_variants[variant_key]
        if identity not in self.descriptions:
            db = self.editor.db
            categories = (("item", "unit") if identity[2] == "item" else ("unit", "item")) \
                if entry.unit_file else ("doodad", "destructable")
            obj = next((row for category in categories if (row := db.get_object(category, raw))), None)
            path, label, scale, replacement, animation = "", raw, 1., (0, ""), ""
            variations = 0
            if obj is not None:
                path = db.preview_model_paths([obj]).get((obj.kind, raw), "")
                scale = db.preview_object_scale(obj.kind, raw)
                if obj.kind == "unit":
                    animation = str(db.effective_value("unit", raw, "uani") or "").strip()
                label = obj.display_name or raw
                if obj.kind == "destructable":
                    replacement_path = str(db.effective_value(obj.kind, raw, "btxf") or "")
                    try:
                        replacement_id = int(db.effective_value(obj.kind, raw, "btxi") or 0)
                    except (ValueError, TypeError):
                        replacement_id = 0
                    if replacement_id > 2 and replacement_path not in ("", "_", "-"):
                        if not PureWindowsPath(replacement_path).suffix:
                            replacement_path += ".blp"
                        replacement = replacement_id, replacement_path
                count_field = {"doodad": "dvar", "destructable": "bvar"}.get(obj.kind)
                try:
                    variations = int(db.effective_value(obj.kind, raw, count_field) or 0) if count_field else 0
                except (ValueError, TypeError):
                    variations = 0
            self.descriptions[identity] = path, label, scale, replacement, variations, animation
        path, label, scale, replacement, variations, animation = self.descriptions[identity]
        if variations > 1 and path and not entry.unit_file:
            model = PureWindowsPath(path)
            path = str(model.with_name(
                f"{model.stem}{variant % variations}{model.suffix or '.mdx'}")) + "|" + path
        result = path, label, scale, replacement, animation
        self.description_variants[variant_key] = result
        return result

    @staticmethod
    def is_helper(entry, path):
        return any(
            token in path for token in ("losblocker", "pathblocker", "camerablocker"))

    def send_placements(self):
        x, y, right, top = self.area
        buckets = self.location_buckets()
        fx, fy = self.focus
        moving_ids = {id(entry) for entry in self.moving}
        nearby = [
            (px, py, key, entry)
            for i in range(x//12, right//12+1)
            for j in range(y//12, top//12+1)
            for px, py, key, entry in buckets.get((i, j), ())
            if x <= px <= right and y <= py <= top and id(entry) not in moving_ids
        ]
        for entry in self.moving:
            px, sy = self.editor.scene_point(*entry.xy)
            py = self.editor.terrain.height-1-sy
            key = self.keys_by_entry.get(id(entry))
            if key is not None and x <= px <= right and y <= py <= top:
                nearby.append((px, py, key, entry))
        nearby.sort(key=lambda value: ((value[0]-fx)**2+(value[1]-fy)**2))
        visible = []
        show_helpers = self.editor.visibility["helpers"].isChecked()
        for px, py, key, entry in nearby:
            description = self.describe(entry)
            path = description[0].casefold()
            if not show_helpers and self.is_helper(entry, path):
                continue
            visible.append((px, py, key, entry, description))
        if self.asset_identities is None:
            self.asset_identities = {}
            for bucket in buckets.values():
                for _, _, _, entry in bucket:
                    if entry.rawcode == "sloc":
                        continue
                    path, _, _, replacement, animation = self.describe(entry)
                    path = path.casefold()
                    if not show_helpers and self.is_helper(entry, path):
                        continue
                    if path:
                        self.asset_identities[(path, replacement, animation)] = None
                    else:
                        self.missing_assets.add(f"{entry.rawcode}: путь модели отсутствует в данных объекта")
        keep = self.asset_identities
        retired = []
        for identity in list(self.models):
            if identity not in keep:
                old_key = self.models.pop(identity)
                self.model_entries.pop(old_key, None)
                self.model_paths.pop(old_key, None)
                self.model_stops.pop(old_key).set()
                self.sources.pop(old_key, None)
                self.model_fallbacks.pop(old_key, None)
                self.render_issues.pop(old_key, None)
                retired.append(old_key)
        if retired:
            self.bridge.retire.emit(json.dumps(retired))
            if self.initial_announced:
                self._update_asset_status()
        manifest = []
        selected_entries = {id(entry) for entry in self.editor.selection}
        initial_model_keys = []
        if not self.initial_batch_sealed:
            initial_model_keys = [self.queue_model(identity) for identity in keep]
        for px, py, key, entry, (path, name, scale, replacement, animation) in visible:
            if entry.rawcode == "sloc":
                name = f"Исходная позиция · игрок {entry.owner+1}"
            identity = path.casefold(), replacement, animation
            selected = id(entry) in selected_entries
            model = self.queue_model(identity, selected=selected) if identity in keep else -1
            manifest.append([
                px, py, self.placement_height(entry), model, key, name, entry.owner,
                entry.angle if math.isfinite(entry.angle) else 0.,
                [min(25, max(.01, abs(value * scale))) if math.isfinite(value) else 1.
                 for value in entry.scales],
                selected, self.editor._placement_kind(entry), None, entry.rawcode == "sloc",
                animation,
            ])
        editor = self.editor
        if editor.marks_visible:
            selected_marks = editor.selected_marks
            for key, mark in editor.marks.items():
                px, scene_y = editor.scene_point(mark["x"], mark["y"])
                py = editor.terrain.height-1-scene_y
                z = editor.terrain.height_at(mark["x"], mark["y"])/TILE_SIZE
                rgb = [int(mark["color"][i:i+2], 16)/255 for i in (1, 3, 5)]
                manifest.append([px, py, z+.35, -1, "m"+key, editor.mark_tooltip(mark),
                                 -1, 0, 1, key in selected_marks, "mark", rgb,
                                 False, None, float(mark.get("radius", 0))/TILE_SIZE])
        if editor.visibility["regions"].isChecked():
            selected_region = editor.selected_region
            for region in editor.regions:
                left, top = editor.scene_point(region.left, region.top)
                right, bottom = editor.scene_point(region.right, region.bottom)
                cx, cy = (left+right)/2, (top+bottom)/2
                world_x, world_y = (region.left+region.right)/2, (region.bottom+region.top)/2
                z = editor.terrain.height_at(world_x, world_y)/TILE_SIZE
                rgb = [channel/255 for channel in region.color]
                manifest.append([cx, cy, z+.06, -1, f"r{region.region_id}", region.name,
                                 -1, 0, [1, 1, 1], region.region_id == selected_region,
                                 "region", rgb, False, None,
                                 [min(left, right), min(top, bottom), max(left, right), max(top, bottom)]])
        self.visible_placement_keys = {entry[4] for entry in manifest}
        self.bridge.placements.emit(json.dumps(manifest, ensure_ascii=True, separators=(",", ":")))
        if not self.initial_batch_sealed:
            # Keep the editor covered until every model and texture on the
            # map has either loaded or failed cleanly.
            critical_models = list(dict.fromkeys(initial_model_keys))
            self.initial_model_total = len(critical_models)
            self.initial_pending_models = set(critical_models) - self.model_ready_keys
            self.initial_batch_sealed = True
            self.initialProgress.emit(
                self.initial_model_total-len(self.initial_pending_models),
                self.initial_model_total)
            self._check_initial_ready()

    def queue_model(self, identity, *, selected=False):
        key = self.models.get(identity)
        if key is not None:
            return key
        key = next(self.keys)
        self.models[identity] = key
        path, replacement, _animation = identity
        self.model_entries[key] = replacement
        self.model_paths[key] = path
        self.model_stops[key] = Event()
        variant, _, fallback = path.partition("|")
        self.load_model(key, variant, fallback, priority=2 if selected else 0)
        return key

    def load_model(self, key, path, fallback="", *, priority=0):
        if fallback:
            self.model_fallbacks[key] = fallback
        job = _ModelLoad(self.editor.assets, path, key, self.model_stops[key])
        job.result.model.connect(self.model_loaded)
        self.pool.start(job, priority)

    @Slot(int, str, object, str)
    def model_loaded(self, key, encoded, source, error):
        if self.stop.is_set() or key not in self.model_entries:
            return
        fallback = self.model_fallbacks.pop(key, "")
        if error and fallback:
            self.load_model(key, fallback)
        elif not error:
            self.sources[key] = source
            self.bridge.model.emit(key, encoded, *self.model_entries[key])
        else:
            self.model_failed(key, error)

    def load_textures(self, key, paths):
        if self.stop.is_set() or key not in self.sources:
            return
        unique = list(dict.fromkeys(path for path in paths if isinstance(path, str)))
        job = _TextureLoad(self.editor.assets, unique, self.sources[key], key, self.model_stops[key])
        job.result.texture.connect(self.texture_loaded)
        self.pool.start(job, 1)

    @Slot(int, str, str)
    def texture_loaded(self, key, path, encoded):
        if not self.stop.is_set() and key in self.model_entries:
            if not encoded:
                self.missing_assets.add(f"Текстура: {path}")
            self.bridge.texture.emit(key, path, encoded)

    def close_work(self):
        if self.stop.is_set():
            return
        self.stop.set()
        for stop in self.model_stops.values():
            stop.set()
        self.ready = False
        self.timer.stop()
        self.pool.clear()
        if self.view is not None:
            view, self.view = self.view, None
            view.stop()
            view.deleteLater()
