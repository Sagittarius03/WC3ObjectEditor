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
    placements = Signal(str)
    tile = Signal(int, str, str, bool)
    model = Signal(int, str, int, str)
    retire = Signal(str)
    texture = Signal(int, str, str)
    controls = Signal(str, int, bool)
    layers = Signal(str)
    camera = Signal(float, float, float)
    visible = Signal(bool)

    def __init__(self, viewport):
        super().__init__(viewport)
        self.viewport = viewport
        self.previous_brush = None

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
        self.viewport.view_bounds = bounds if isinstance(bounds, list) and len(bounds) == 4 else None
        if self.viewport.editor._minimap_window is not None:
            self.viewport.editor._minimap_window.update()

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
        if editor.lock_terrain_action.isChecked() and mode not in ("select", "place", "move", "pan"):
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
        editor.refresh_ground()

    @Slot(str, bool)
    def selectObject(self, key, additive=False):
        entry = self.viewport.entries.get(key)
        if entry is not None and self.viewport.editor.mode.currentData() == "select":
            editor = self.viewport.editor
            kind = editor._placement_kind(entry)
            check = editor.kind_filters.get(kind)
            if check is None or check.isChecked():
                editor.select_entry(entry, additive=additive)

    @Slot(str)
    def editObject(self, key):
        entry = self.viewport.entries.get(key)
        if entry is not None:
            if entry not in self.viewport.editor.selection:
                self.viewport.editor.select_entry(entry)
            self.viewport.editor.edit_selection()

    @Slot(str, bool)
    def selectObjects(self, encoded_keys, additive=False):
        editor = self.viewport.editor
        if editor.mode.currentData() != "select":
            return
        try:
            keys = json.loads(encoded_keys)
        except (TypeError, ValueError):
            return
        entries = []
        for key in keys:
            entry = self.viewport.entries.get(key)
            if entry is None:
                continue
            kind = editor._placement_kind(entry)
            check = editor.kind_filters.get(kind)
            if check is None or check.isChecked():
                entries.append(entry)
        editor._update_selection(entries, additive=additive)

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
        self.model_ready_keys = set()
        self.initial_pending_models = None
        self.initial_model_total = 0
        self.initial_batch_sealed = False
        self.initial_first_frame = False
        self.initial_announced = False
        self._initial_ready_timer = QTimer(self)
        self._initial_ready_timer.setSingleShot(True)
        self._initial_ready_timer.setInterval(120)
        self._initial_ready_timer.timeout.connect(self._announce_initial_ready)
        self.model_entries = {}
        self.model_paths = {}
        self.model_stops = {}
        self.sources = {}
        self.model_fallbacks = {}
        self.entries = {}
        self.tile_art = {}
        self.buckets = None
        self.area = None
        self.view_bounds = None
        self.ready = False
        self.grid_loaded = False
        self._failed = False
        self.need_ground = self.need_objects = True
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
        if active and self.isVisible() and self.grid_loaded:
            self.status.hide()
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
            self.view.load(url)
        if self.ready:
            self.bridge.visible.emit(active)
            if active:
                self.flush()

    @Slot(bool)
    def page_loaded(self, ok):
        if not ok:
            self.fail("Не удалось открыть сцену Qt WebEngine.")

    def fail(self, reason):
        self._failed = True
        self.ready = False
        self.status.show()
        self.status.setText(f"3D-сцена недоступна. {reason}")
        self.failed.emit(reason)

    def start(self):
        if self.stop.is_set():
            return
        self.ready = True
        self.status.setText("Ожидание данных ландшафта…")
        self.status.show()
        self.send_controls()
        self.navigate(*(self.focus or self.default_focus()))
        self.bridge.visible.emit(self.isVisible())

    def scene_ready(self):
        self.grid_loaded = True

    def first_frame(self):
        self.initial_first_frame = True
        self._check_initial_ready()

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

    def _check_initial_ready(self):
        if (self.initial_announced or not self.initial_batch_sealed
                or not self.initial_first_frame or self.initial_pending_models):
            return
        if not self._initial_ready_timer.isActive():
            self._initial_ready_timer.start()

    def _announce_initial_ready(self):
        if (self.initial_announced or not self.initial_batch_sealed
                or not self.initial_first_frame or self.initial_pending_models):
            return
        self.initial_announced = True
        if self.missing_assets:
            self.status.setText(f"Сцена загружена; ресурсов не найдено: {len(self.missing_assets)}")
            self.status.setToolTip("\n".join(sorted(self.missing_assets)))
            self.status.show()
        else:
            self.status.hide()
        self.initialReady.emit()

    def default_focus(self):
        terrain = self.editor.terrain
        start = next((entry for entry in self.editor.units.entries if entry.rawcode == "sloc"), None)
        if start is not None:
            x, y = start.xy
            if math.isfinite(x) and math.isfinite(y):
                return (x - terrain.x) / TILE_SIZE, (y - terrain.y) / TILE_SIZE
        return (terrain.width - 1) / 2, (terrain.height - 1) / 2

    def navigate(self, x, y):
        terrain = self.editor.terrain
        x = max(0.01, min(terrain.width - 1.01, x))
        y = max(0.01, min(terrain.height - 1.01, y))
        self.focus = (x, y)
        if self.editor._minimap_window is not None:
            self.editor._minimap_window.update()
        if self.ready:
            z = terrain.height_at(terrain.x + TILE_SIZE*x, terrain.y + TILE_SIZE*y)
            self.bridge.camera.emit(x, y, z / TILE_SIZE)
            self.region(x, y, 34)

    def region(self, x, y, radius):
        if self.stop.is_set() or not all(math.isfinite(value) for value in (x, y, radius)):
            return
        terrain = self.editor.terrain
        x = max(0., min(terrain.width - 1., x))
        y = max(0., min(terrain.height - 1., y))
        self.focus = x, y
        if self.editor._minimap_window is not None:
            self.editor._minimap_window.update()
        cx, cy = round(x), round(y)
        radius = max(18, min(112, math.ceil(radius)))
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
                key: action.isChecked() for key, action in editor.visibility.items()
            }))

    def invalidate(self, *, objects=False):
        if objects:
            self.buckets = None
            self.need_objects = True
        else:
            self.need_ground = True
        if self.ready and self.isVisible() and not self.timer.isActive():
            self.timer.start()

    def flush(self):
        if not self.ready or not self.area or self.stop.is_set():
            return
        if self.need_ground:
            self.need_ground = False
            self.send_ground()
        if self.need_objects:
            self.need_objects = False
            self.send_placements()

    def send_ground(self):
        editor = self.editor
        terrain = editor.terrain
        x, y, right, top = self.area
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
        cells[..., 2] = points[..., 4] & 64
        if editor.path_overlay.isChecked():
            path = np.frombuffer(editor.pathing.cells, dtype=np.uint8).reshape(
                terrain.height-1, 4, terrain.width-1, 4)[y:top, :, x:right, :]
            cells[:-1, :-1, 3] = np.bitwise_or.reduce(np.bitwise_or.reduce(path, axis=3), axis=1)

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
            "x": x, "y": y, "w": w, "h": h,
            "bounds": [terrain.width - 1, terrain.height - 1],
            "elevation": packed(elevation.tobytes()), "water": packed(water.tobytes()),
            "cells": packed(cells.tobytes()),
        }, separators=(",", ":")))

    def location_buckets(self):
        if self.buckets is None:
            self.buckets = defaultdict(list)
            self.entries.clear()
            editor = self.editor
            for prefix, placements in (("d", editor.decoration), ("u", editor.units)):
                for number, entry in enumerate(placements.entries):
                    x, ys = editor.scene_point(*entry.xy)
                    y = editor.terrain.height - 1 - ys
                    if not math.isfinite(x) or not math.isfinite(y):
                        continue
                    key = f"{prefix}{number}"
                    self.entries[key] = entry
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
            path, label, scale, replacement = "", raw, 1., (0, "")
            variations = 0
            if obj is not None:
                path = db.preview_model_paths([obj]).get((obj.kind, raw), "")
                scale = db.preview_object_scale(obj.kind, raw)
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
            self.descriptions[identity] = path, label, scale, replacement, variations
        path, label, scale, replacement, variations = self.descriptions[identity]
        if variations > 1 and path and not entry.unit_file:
            model = PureWindowsPath(path)
            path = str(model.with_name(
                f"{model.stem}{variant % variations}{model.suffix or '.mdx'}")) + "|" + path
        result = path, label, scale, replacement
        self.description_variants[variant_key] = result
        return result

    def send_placements(self):
        x, y, right, top = self.area
        buckets = self.location_buckets()
        fx, fy = self.focus
        nearby = [
            (px, py, key, entry)
            for i in range(x//12, right//12+1)
            for j in range(y//12, top//12+1)
            for px, py, key, entry in buckets[i, j]
            if x <= px <= right and y <= py <= top
        ]
        nearby.sort(key=lambda value: ((value[0]-fx)**2+(value[1]-fy)**2))
        visible = []
        show_helpers = self.editor.visibility["helpers"].isChecked()
        for px, py, key, entry in nearby:
            description = self.describe(entry)
            path = description[0].casefold()
            if not show_helpers and (entry.rawcode == "sloc" or "losblocker" in path
                                     or "pathblocker" in path or "camerablocker" in path):
                continue
            visible.append((px, py, key, entry, description))
        # Eagerly load every distinct model referenced anywhere on the map.
        # Previously only the nearest 200 assets were requested; as the camera
        # moved, models outside that set appeared later as gray placeholders.
        all_entries = [item for bucket in buckets.values() for item in bucket]
        all_identities = []
        for _, _, _, entry in all_entries:
            path, _, _, replacement = self.describe(entry)
            path = path.casefold()
            if not self.editor.visibility["helpers"].isChecked() and (
                    entry.rawcode == "sloc" or any(
                        token in path for token in ("losblocker", "pathblocker", "camerablocker"))):
                continue
            if not path:
                self.missing_assets.add(f"{entry.rawcode}: путь модели отсутствует в данных объекта")
                continue
            identity = (path, replacement)
            if identity not in all_identities:
                all_identities.append(identity)
        requested = all_identities
        keep = set(requested)
        retired = []
        for identity in list(self.models):
            if identity not in keep:
                old_key = self.models.pop(identity)
                self.model_entries.pop(old_key, None)
                self.model_paths.pop(old_key, None)
                self.model_stops.pop(old_key).set()
                self.sources.pop(old_key, None)
                self.model_fallbacks.pop(old_key, None)
                retired.append(old_key)
        if retired:
            self.bridge.retire.emit(json.dumps(retired))
        manifest = []
        selected_entries = {id(entry) for entry in self.editor.selection}
        initial_model_keys = []
        if not self.initial_batch_sealed:
            initial_model_keys = [self.queue_model(identity) for identity in requested]
        for px, py, key, entry, (path, name, scale, replacement) in visible:
            world = self.editor.terrain
            z = struct.unpack_from("<f", entry.raw, 16)[0]
            if not math.isfinite(z) or (entry.unit_file and z == 0):
                z = world.height_at(*entry.xy)
            identity = path, replacement
            selected = id(entry) in selected_entries
            model = self.queue_model(identity, selected=selected) if identity in keep else -1
            manifest.append([
                px, py, z / TILE_SIZE, model, key, name, entry.owner,
                entry.angle if math.isfinite(entry.angle) else 0.,
                min(25, max(.01, abs(entry.scale * scale))) if math.isfinite(entry.scale) else 1.,
                selected,
            ])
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
        self.bridge.placements.emit(json.dumps(manifest, ensure_ascii=True, separators=(",", ":")))

    def queue_model(self, identity, *, selected=False):
        key = self.models.get(identity)
        if key is not None:
            return key
        key = next(self.keys)
        self.models[identity] = key
        path, replacement = identity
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
        self.stop.set()
        for stop in self.model_stops.values():
            stop.set()
        self.ready = False
        self.timer.stop()
        self._initial_ready_timer.stop()
        self.pool.clear()
        if self.view is not None:
            self.view.stop()
            self.view.deleteLater()
