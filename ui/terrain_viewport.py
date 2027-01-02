"""WebGL viewport for editing Warcraft terrain and placed models."""
from __future__ import annotations

import base64
import json
import math
import os
import re
from pathlib import Path, PurePosixPath, PureWindowsPath
import sys
import struct
from collections import defaultdict
from itertools import count
from threading import Event

import numpy as np
from PySide6.QtCore import QObject, QPointF, QRunnable, QThreadPool, QTimer, Signal, Slot, Qt
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QLabel, QPlainTextEdit,
                               QVBoxLayout, QWidget)

from core.terrain import TILE_SIZE
from ui.model_preview import _under, _ModelLoad, _TextureLoad, local_model_view

START_MODEL = r"Objects\StartLocation\StartLocation.mdx"
START_HALLS = {
    1: r"Buildings\Human\TownHall\TownHall.mdx",
    2: r"Buildings\Orc\GreatHall\GreatHall.mdx",
    3: r"Buildings\Undead\Necropolis\Necropolis.mdx",
    4: r"Buildings\NightElf\TreeofLife\TreeofLife.mdx",
}


def packed(data):
    return base64.b64encode(data).decode("ascii")



def map_light_paths(table, tileset, environment, script=""):
    sections = {"terrainlights": {}, "unitlights": {}}
    section = None
    for line in table.splitlines():
        line = line.strip()
        if line.startswith("[") and "]" in line:
            section = sections.get(line[1:line.index("]")].casefold())
        elif section is not None and "=" in line and not line.startswith("//"):
            key, path = map(str.strip, line.split("=", 1))
            section[key.upper()] = path.strip('"')
    environment = str(environment or "").strip("\x00 ").upper()
    if not environment:
        # A single literal pair can be previewed without executing map script.
        calls = set(re.findall(
            r'^\s*call\s+SetDayNightModels\s*\(\s*"([^"\r\n]*)"\s*,\s*"([^"\r\n]*)"\s*\)',
            script, re.MULTILINE | re.IGNORECASE))
        if len(calls) == 1:
            terrain, units = next(iter(calls))
            return terrain.replace("\\\\", "\\"), units.replace("\\\\", "\\")
    return tuple(options.get(environment or tileset) or options.get("L", "")
                 for options in sections.values())


def tile_heights(points):
    encoded = points[..., 0].astype(np.int32) + 256 * points[..., 1].astype(np.int32)
    cliffs = points[..., 6].astype(np.int32) & 15
    return (encoded - 8192 + (cliffs - 2) * 512) / (4 * TILE_SIZE)


class _GroundSignals(QObject):
    finished = Signal(int, str, bool)


class _GroundPayload(QRunnable):
    """Build and base64-encode a terrain region away from the UI thread."""

    def __init__(self, token, points, path_cells, width, height, path_width, path_height,
                 area, water_offset, full, bounds=None, playable=None):
        super().__init__()
        self.token = token
        self.points = points
        self.path_cells = path_cells
        self.width, self.height = width, height
        self.path_width, self.path_height = path_width, path_height
        self.area, self.water_offset = area, water_offset
        self.full, self.bounds, self.playable = full, bounds, playable
        self.signals = _GroundSignals()

    def run(self):
        try:
            x, y, right, top = self.area
            w, h = right-x+1, top-y+1
            all_points = np.frombuffer(self.points, dtype=np.uint8).reshape(
                self.height, self.width, 7)
            points = all_points[y:top+1, x:right+1]
            elevation = tile_heights(points).astype("<f4")
            water = ((points[..., 2].astype(np.int32) +
                      256 * points[..., 3].astype(np.int32)) & 0x3fff) - 8192
            water = (water / (4 * TILE_SIZE) + self.water_offset).astype("<f4")
            cells = np.zeros((h, w, 4), dtype=np.uint8)
            cells[..., 0] = points[..., 4] & 15
            cells[..., 1] = points[..., 5] & 31
            cells[..., 2] = points[..., 4] & 0xF0
            paths = ""
            if self.path_cells is not None:
                source = np.frombuffer(self.path_cells, dtype=np.uint8).reshape(
                    self.path_height, self.path_width)
                local = source[y*4:(top+1)*4, x*4:(right+1)*4]
                padded = np.zeros((h*4, w*4), dtype=np.uint8)
                padded[:local.shape[0], :local.shape[1]] = local
                paths = packed(padded.tobytes())
            result = {
                "x": x, "y": y, "w": w, "h": h,
                "elevation": packed(elevation.tobytes()),
                "water": packed(water.tobytes()),
                "cells": packed(cells.tobytes()), "paths": paths,
            }
            if self.full:
                result.update(bounds=self.bounds, playable=self.playable)
            self.signals.finished.emit(self.token, json.dumps(
                result, separators=(",", ":")), self.full)
        except Exception as error:
            self.signals.finished.emit(self.token, "!" + str(error), self.full)


class _LightProfilesSignals(QObject):
    finished = Signal(object, object)


class _LightProfilesLoad(QRunnable):
    """Read optional day/night model profiles without blocking the UI."""

    def __init__(self, assets, root, tileset, environment, stop):
        super().__init__()
        self.assets, self.root = assets, root
        self.tileset, self.environment, self.stop = tileset, environment, stop
        self.signals = _LightProfilesSignals()

    def run(self):
        try:
            table = (Path(__file__).resolve().parent.parent / "assets" / "warcraft3" /
                     "WorldEditData.txt").read_text(encoding="utf-8-sig", errors="replace")
            script = ""
            for relative in ("war3map.j", "Scripts/war3map.j"):
                path = self.root / relative
                if path.is_file():
                    script = path.read_text(encoding="utf-8-sig", errors="replace")
                    break
            paths = map_light_paths(table, self.tileset, self.environment, script)
            models = []
            for name in paths:
                if self.stop.is_set() or not name:
                    models.append("")
                    continue
                try:
                    models.append(packed(self.assets.model(name, self.stop)[0]))
                except (OSError, ValueError, RuntimeError):
                    models.append("")
            self.signals.finished.emit(paths, models)
        except (OSError, ValueError, RuntimeError):
            self.signals.finished.emit(("", ""), ("", ""))


class _SplatSignals(QObject):
    table = Signal(object)


class _SplatCatalog(QRunnable):
    def __init__(self, assets, stop):
        super().__init__()
        self.assets, self.stop = assets, stop
        self.signals = _SplatSignals()

    def run(self):
        name = PurePosixPath("Splats/UberSplatData.slk")
        roots = [self.assets.map_root, *self.assets.loose]
        loose = next((p for root in roots if root and (p := _under(root,name))),None)
        data = loose.read_bytes() if loose else (self.assets._extract(
            name,self.assets.archives,self.stop) or (b"",))[0]
        # Classic SLKs omit X for successive cells. Formatting records can
        # reposition the cursor before the next value.
        rows = {}
        x,y = 0,1
        for line in data.decode("latin1").splitlines():
            if not line.startswith(("F;","C;")):
                continue
            col = re.search(r";X(\d+)",line)
            row = re.search(r";Y(\d+)",line)
            if row:
                y = int(row[1])
            if col:
                x = int(col[1])
            value = re.search(r';K(".*"|[^;]*)$',line)
            if line.startswith("C;") and value:
                rows.setdefault(y,{})[x] = value[1].strip('"')
        catalog = {}
        for row in rows.values():
            try:
                radius = float(row[6])/TILE_SIZE
                if radius>0:
                    catalog[row[1]] = (row[3]+"/"+row[4]+".blp",radius)
            except (KeyError,ValueError):
                continue
        self.signals.table.emit(catalog)


class TerrainBridge(QObject):
    grid = Signal(str)
    gridPatch = Signal(str)
    placementPreview = Signal(str)
    toolPreview = Signal(str)
    placements = Signal(str)
    placementTransforms = Signal(str)
    sceneLens = Signal(float, float, float, float, float, float, float)
    tile = Signal(int, str, str, bool)
    groundDecal = Signal(str, str)
    waterArt = Signal(int, int, str)
    lightProfiles = Signal(str, str)
    model = Signal(int, str, int, str)
    unavailableModel = Signal(int)
    retire = Signal(str)
    texture = Signal(int, str, str)
    sceneRoutes = Signal(str)
    routeSelected = Signal(int, str)

    @Slot(int, str)
    def jumpScene(self, ms, role):
        self.routeSelected.emit(ms, role)

    showRigs = Signal(str,str)
    rigEdited = Signal(str,bool)

    @Slot(str,bool)
    def commitRig(self, data, changed):
        if len(data) < 2048:
            self.rigEdited.emit(data,changed)

    captureLens = Signal()
    lensReady = Signal(float, float, float, float, float, float, float, float, float)

    @Slot(float, float, float, float, float, float, float, float, float)
    def lensFrame(self, x, y, z, rotation, attack, distance, roll, fov, far):
        values = x, y, z, rotation, attack, distance, roll, fov, far
        if all(math.isfinite(v) for v in values):
            self.lensReady.emit(*values)

    captureScene = Signal()
    sceneFrame = Signal(float,float,float,float,float)

    @Slot(float,float,float,float,float)
    def cameraFrame(self, x,y,distance,pitch,rotation):
        if all(math.isfinite(n) for n in (x,y,distance,pitch,rotation)):
            self.sceneFrame.emit(x,y,distance,pitch,rotation)

    sceneTool = Signal(str)
    scenePicked = Signal(str, float, float)

    @Slot(str, float, float)
    def pickScene(self, key, x, y):
        if math.isfinite(x) and math.isfinite(y):
            self.scenePicked.emit(key, x, y)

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

    @Slot(str)
    def hoverObject(self, key):
        self.viewport.hover_key = key

    @Slot()
    def finishStroke(self):
        self.viewport.editor.workshop.finish_stroke()

    @Slot(float, float)
    def hoverTerrain(self, x, y):
        editor = self.viewport.editor
        point = QPointF(x, editor.terrain.height - 1 - y)
        editor.show_location(point)
        if editor.mode.currentData() == "place":
            self.viewport.preview_at(x, y, point)

    @Slot(float, float, bool)
    def editTerrain(self, x, y, begin):
        editor = self.viewport.editor
        point = QPointF(x, editor.terrain.height - 1 - y)
        if not editor.canvas.sceneRect().contains(point):
            return
        mode = editor.mode.currentData()
        if mode == "workshop":
            editor.workshop.point(editor.world_point(point),begin)
            return
        if mode == "start":
            if begin:
                editor.click_map(point)
            return
        if editor.lock_terrain_action.isChecked() and mode not in ("select", "place", "move", "pan", "mark"):
            return
        if mode == "mark":
            if begin:
                QTimer.singleShot(0, editor, lambda: editor.click_map(point))
            return
        if mode in ("select", "move", "place"):
            if begin and mode == "move":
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

    @Slot(int,float)
    def updateAxis(self,axis,amount):
        if self.object_gesture is not None:
            self.viewport.editor.update_axis(self.object_gesture,axis,amount)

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
        if entry is not None and editor.layer_allows(entry) and (editor.mixed.isChecked() or editor.selection_kind(entry) == editor.kind.currentData()):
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
        self.ground_pool = QThreadPool(self)
        self.ground_pool.setMaxThreadCount(1)
        self.ground_token = 0
        self.stop = Event()
        self.keys = count()
        self.splat_catalog = {}
        self.splat_ids = {}
        self.splat_requested = set()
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
        self.pending_models = {}
        self.moving = ()
        self.scene_poses = {}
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
        self.status.linkActivated.connect(self.show_asset_issues)
        self.status.setStyleSheet("color:#d5e1ec; padding:8px; background:#18222dcc;")
        self.layout.addWidget(self.status)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(35)
        self.timer.timeout.connect(self.flush)
        self.model_timer = QTimer(self)
        self.model_timer.setInterval(16)
        self.model_timer.timeout.connect(self.dispatch_models)
        self.startup_timer = QTimer(self)
        self.startup_timer.setSingleShot(True)
        self.startup_timer.setInterval(30000)
        self.startup_timer.timeout.connect(self.scene_start_timeout)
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
                if self.pending_models and not self.model_timer.isActive():
                    self.model_timer.start()
            else:
                self.model_timer.stop()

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
        self.startup_timer.stop()
        self.ready = False
        self.status.show()
        self.status.setText(f"3D-сцена недоступна. {reason}")
        self.close_work()
        self.failed.emit(reason)

    def start(self):
        if self.stop.is_set():
            return
        self.ready = True
        self.startup_timer.start()
        self.status.setText("Ожидание данных ландшафта…")
        self.status.show()
        splats = _SplatCatalog(self.editor.assets,self.stop)
        splats.signals.table.connect(self._splats_loaded)
        self.pool.start(splats)
        self.send_light_profiles()
        self.send_controls()
        water = self.editor.water_art
        if water is not None:
            self.bridge.waterArt.emit(water.width, water.height, packed(water.rgba))
        self.navigate(*(self.focus or self.default_focus()))
        self.bridge.visible.emit(self.isVisible())

    @Slot(object)
    def _splats_loaded(self, catalog):
        self.splat_catalog = catalog
        self.invalidate(objects=True)

    def ground_decal(self, entry):
        if not entry.unit_file or not self.splat_catalog:
            return None
        raw = entry.rawcode
        if raw not in self.splat_ids:
            self.splat_ids[raw] = self.editor.db.effective_value("unit",raw,"uubs")
        decal = self.splat_catalog.get(self.splat_ids[raw])
        if decal and decal[0] not in self.splat_requested:
            path = decal[0]
            self.splat_requested.add(path)
            job = _TextureLoad(self.editor.assets,[path],(None,None,None),0,self.stop)
            job.result.texture.connect(self._decal_loaded)
            self.pool.start(job)
        return decal

    @Slot(int,str,str)
    def _decal_loaded(self, _, path, encoded):
        if encoded and not self.stop.is_set():
            self.bridge.groundDecal.emit(path,encoded)

    def send_light_profiles(self):
        editor = self.editor
        info = editor.db.get_map_info() or {}
        job = _LightProfilesLoad(
            editor.assets, Path(editor.root),
            editor.terrain.main.decode("ascii", errors="replace"),
            info.get("light_environment"), self.stop)
        job.signals.finished.connect(self.light_profiles_loaded)
        self.pool.start(job)

    @Slot(object, object)
    def light_profiles_loaded(self, paths, models):
        if self.stop.is_set() or not self.ready:
            return
        editor = self.editor
        self.bridge.lightProfiles.emit(*models)
        editor.preview_time.setToolTip("\n".join(
            path if data else f"{path or 'Профиль не задан'} · резервное освещение"
            for path, data in zip(paths, models)))

    def scene_ready(self):
        self.startup_timer.stop()
        self.grid_loaded = True
        self._check_initial_ready()

    def scene_start_timeout(self):
        if not self.grid_loaded and not self.stop.is_set():
            self.fail("3D-сцена не ответила за 30 секунд; открыт 2D-обзор карты.")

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
        self.bridge.unavailableModel.emit(key)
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
        issues = self.asset_issues()
        if issues:
            self.status.setText(f'Сцена загружена. <a href="assets">Проблемы с ресурсами: {len(issues)}</a>')
            self.status.setToolTip("Открыть список путей и причин")
            self.status.show()
        else:
            self.status.hide()

    def asset_issues(self):
        return sorted(self.missing_assets.union(self.render_issues.values()))

    def show_asset_issues(self, _link):
        dialog = QDialog(self)
        dialog.setWindowTitle("Проблемы с ресурсами сцены")
        layout = QVBoxLayout(dialog)
        details = QPlainTextEdit("\n".join(self.asset_issues()), dialog)
        details.setReadOnly(True)
        details.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        layout.addWidget(details)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, parent=dialog)
        copy = buttons.addButton("Копировать список", QDialogButtonBox.ButtonRole.ActionRole)
        copy.clicked.connect(lambda: (details.selectAll(), details.copy()))
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.resize(820, 420)
        dialog.exec()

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
        # Keep the same uploaded grid through small camera moves.
        if self.area is not None:
            left, bottom, right, top = self.area
            if (max(right-left, top-bottom) <= 2*(radius+48)
                    and left <= max(0, x-radius) and right >= min(terrain.width-1, x+radius)
                    and bottom <= max(0, y-radius) and top >= min(terrain.height-1, y+radius)):
                return
        cx, cy = round(x/16)*16, round(y/16)*16
        radius = max(40, min(200, math.ceil(radius)+24))
        area = (max(0, cx-radius), max(0, cy-radius),
                min(terrain.width-1, cx+radius), min(terrain.height-1, cy+radius))
        if self.area != area:
            self.area = area
            self.need_ground = self.need_objects = True
        self.flush()

    def axis_controls(self):
        editor = self.editor
        entries = editor.selection
        mode = editor.axis_mode
        if not mode or not entries:
            return {"axis":""}
        unit = any(e.unit_file for e in entries)
        axes = editor.available_axes(mode,entries)
        points = [editor.scene_point(*e.xy) for e in entries]
        x,y = (sum(axis)/len(entries) for axis in zip(*points))
        z = sum(self.placement_height(e) for e in entries)/len(entries)
        return {"axis":mode,"axes":axes,"uniform":unit and mode=="scale",
                "pivot":[x,editor.terrain.height-1-y,z]}

    def send_controls(self, *_):
        if self.ready:
            editor = self.editor
            self.bridge.controls.emit(editor.mode.currentData(), editor.radius.value(),
                                      editor.brush_shape.currentData() == "square")
            self.bridge.layers.emit(json.dumps({
                **{key: action.isChecked() for key, action in editor.visibility.items()},
                "selectionKind": editor.kind.currentData(),
                "mixed": editor.mixed.isChecked(),
                **self.axis_controls(),
                "windows": sys.platform == "win32",
                "minutes": editor.preview_time.time().hour()*60 + editor.preview_time.time().minute(),
            }))

    def invalidate(self, *, objects=False, geometry=False, selection_only=False, moving=(), ground_patch=None):
        if objects:
            if not selection_only:
                self.moving = moving
                if not moving:
                    self.buckets = None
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
                self.send_ground_payload(area, full=False)
        if self.editor.axis_mode:
            self.send_controls()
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
                scale = self.describe(entry)[2]
                updates.append([key, x, y, self.placement_height(entry),
                                entry.angle if math.isfinite(entry.angle) else 0.,
                                self.scene_scales(entry, scale), *self.scene_poses.get(id(entry), ())])
            elif key is not None and self.area[0] <= x <= self.area[2] and self.area[1] <= y <= self.area[3]:
                self.send_placements()
                return
        if updates:
            self.bridge.placementTransforms.emit(json.dumps(updates, separators=(",", ":")))

    @staticmethod
    def scene_scales(entry, scale):
        if entry.rawcode == "sloc":
            return [1., 1., 1.]
        return [value * scale if math.isfinite(value * scale) else 1. for value in entry.scales]

    def placement_height(self, entry):
        z = entry.z
        if not math.isfinite(z) or (entry.unit_file and z == 0):
            z = self.editor.object_surface(entry, *entry.xy)
        return z / TILE_SIZE

    @staticmethod
    def _uses_world_xy_scale(path):
        model = PureWindowsPath(path.rsplit("|", 1)[-1])
        return model.stem.casefold() == "dungeonwall_empty"

    def send_ground_payload(self, area, *, full):
        editor = self.editor
        terrain = editor.terrain
        pathing = editor.pathing
        # Patches are delivered in order by the single-worker ground pool.
        # Only a new complete grid supersedes earlier, possibly disjoint strokes.
        if full:
            self.ground_token += 1
        job = _GroundPayload(
            self.ground_token, bytes(terrain.points),
            editor.display_pathing() if editor.path_overlay.isChecked() else None,
            terrain.width, terrain.height, pathing.width, pathing.height,
            area, editor.water_offset, full,
            [terrain.width-1, terrain.height-1] if full else None,
            [editor.playable_margins[0], editor.playable_margins[2],
             terrain.width-1-editor.playable_margins[1],
             terrain.height-1-editor.playable_margins[3]] if full else None)
        job.signals.finished.connect(self.ground_payload_ready)
        if full:
            # This complete region supersedes every ground job still waiting to run.
            self.ground_pool.clear()
        self.ground_pool.start(job)

    @Slot(int, str, bool)
    def ground_payload_ready(self, token, encoded, full):
        if token != self.ground_token or self.stop.is_set():
            return
        if encoded.startswith("!"):
            self.fail(f"Не удалось подготовить поверхность: {encoded[1:]}")
            return
        (self.bridge.grid if full else self.bridge.gridPatch).emit(encoded)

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

        self.send_ground_payload(self.area, full=True)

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

    def describe(self, entry, kind_hint=None):
        raw = entry.rawcode
        if raw == "sloc":
            return START_MODEL, raw, 1., (0, ""), "", [1., 1., 1.], None, None
        identity = (entry.unit_file, raw, (kind_hint or self.editor.managed.get(entry.id)) if entry.unit_file else None)
        variant = struct.unpack_from("<I", entry.raw, 4)[0] if not entry.unit_file else 0
        variant_key = identity, variant
        if variant_key in self.description_variants:
            return self.description_variants[variant_key]
        db = self.editor.db
        if identity not in self.descriptions:
            categories = (("item", "unit") if identity[2] == "item" else ("unit", "item")) \
                if entry.unit_file else ("destructable", "doodad")
            obj = next((row for category in categories if (row := db.get_object(category, raw))), None)
            path, label, scale, replacement, animation = "", raw, 1., (0, ""), ""
            variations = 0
            tilt = None
            if obj is not None:
                path = db.preview_model_paths([obj]).get((obj.kind, raw), "")
                # Multiply each placement axis by the model's base scale.
                # Destructable bmis/bmas only constrain placement sizes.
                if obj.kind in ("doodad", "unit", "item"):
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
                prefix = {"doodad": "d", "destructable": "b"}.get(obj.kind)
                if prefix:
                    # Negative limits encode fixed angles in radians. Positive
                    # limits describe terrain alignment, rather than fixed tilt.
                    angles = []
                    for suffix in ("map", "mar"):
                        try:
                            value = float(db.effective_value(obj.kind, raw, prefix + suffix))
                        except (TypeError, ValueError):
                            value = 0.
                        angles.append(value if math.isfinite(value) and value < 0 else 0.)
                    if any(angles):
                        tilt = angles
            self.descriptions[identity] = (path, label, scale, replacement, variations,
                                           animation, obj.kind if obj else None, tilt)
        path, label, scale, replacement, variations, animation, kind, tilt = self.descriptions[identity]
        if variations > 1 and path and not entry.unit_file:
            model = PureWindowsPath(path)
            path = str(model.with_name(
                f"{model.stem}{variant % variations}{model.suffix or '.mdx'}")) + "|" + path
        fields = {
            "unit": ("uclr", "uclg", "uclb"), "item": ("iclr", "iclg", "iclb"),
            "doodad": ("dvr1", "dvg1", "dvb1"), "destructable": ("bvcr", "bvcg", "bvcb"),
        }
        tint = [1., 1., 1.]
        team = None
        if kind in fields:
            for index, field in enumerate(fields[kind]):
                value = db.effective_value(kind, raw, field,
                                           level=variant + 1 if kind == "doodad" else None)
                if value is None and kind == "doodad" and variant:
                    value = db.effective_value(kind, raw, field, level=1)
                try:
                    tint[index] = max(0., min(255., float(value))) / 255.
                except (TypeError, ValueError):
                    pass
            if kind == "unit":
                try:
                    custom = db.effective_value(kind, raw, "utcc")
                    color = int(db.effective_value(kind, raw, "utco"))
                    if str(custom).strip().lower() in ("1", "true") and 0 <= color < 12:
                        team = color
                except (TypeError, ValueError):
                    pass
        result = path, label, scale, replacement, animation, tint, team, tilt
        self.description_variants[variant_key] = result
        return result

    def preview_at(self, x, y, point):
        from core.terrain import Placement
        editor = self.editor
        kind, raw = editor.kind.currentData(), editor.rawcode.text().strip()
        if kind not in ("unit","item","doodad","destructable") or not re.fullmatch("[A-Za-z0-9_]{4}",raw):
            self.bridge.placementPreview.emit("null")
            return
        unit = kind in ("unit","item")
        entry = Placement(bytearray(64), unit)
        entry.raw[:4] = raw.encode("ascii")
        entry.variation = editor.variation_value.value()
        entry.scales = tuple(c.value()/100 for c in editor.scale_values)
        if unit:
            entry.scales = (entry.scales[0],)*3
        path,name,scale,replacement,animation,_,team,tilt = self.describe(entry,kind)
        helper = editor.decoration_helper(entry)
        key = (self.queue_model((path.casefold(),replacement,animation),selected=True)
               if path and not helper else -1)
        point = editor.placement_point(point)
        x, y = point.x(), editor.terrain.height-1-point.y()
        valid = editor.placement_allowed(point)
        if not valid:
            editor.status.setText(editor._placement_error + " · Alt для обхода")
        color = [.35,1,.35] if valid else [1,.18,.16]
        z = editor.surface_for(kind, raw, *editor.world_point(point))/TILE_SIZE
        self.bridge.placementPreview.emit(json.dumps([
            x,y,z,key,"preview",name,editor.owner.currentData(),editor.angle.value(),
            self.scene_scales(entry,scale),False,kind,color,False,None,None,animation,color,team,None,
            helper,tilt,self._uses_world_xy_scale(path)]))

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
            if not self.editor.layer_allows(entry,view=True):
                continue
            description = self.describe(entry)
            helper = self.editor.decoration_helper(entry)
            if not show_helpers and helper:
                continue
            visible.append((px, py, key, entry, description, helper))
        selected_entries = {id(entry) for entry in self.editor.selection}
        # Load every model in the current region, starting with the selection
        # and then the placements nearest the camera.
        ordered = sorted(visible, key=lambda row: id(row[3]) not in selected_entries)
        keep = {}
        halls = {}
        for _, _, _, entry, (path, _, _, replacement, animation, _, _, _), helper in ordered:
            if helper:
                continue
            if entry.rawcode == "sloc":
                race = self.editor.player_races.get(entry.owner)
                hall = START_HALLS.get(race, START_HALLS[1])
                halls[entry.owner] = (hall.casefold(), (0, ""), "")
                keep.setdefault(halls[entry.owner], False)
            if path:
                variant = ("actor", id(entry)) if id(entry) in self.scene_poses else animation
                keep.setdefault((path.casefold(), replacement, variant),
                                id(entry) in selected_entries)
            else:
                self.missing_assets.add(f"{entry.rawcode}: путь модели отсутствует в данных объекта")
        self.retire_models(keep)
        model_keys = {identity: self.queue_model(identity, selected=selected)
                      for identity, selected in keep.items()}
        manifest = []
        for px, py, key, entry, (path, name, scale, replacement, animation, tint, team, tilt), helper in visible:
            if entry.tilt is not None:
                from core.decoration_tilt import radians
                tilt = radians(entry.tilt)
            if entry.rawcode == "sloc":
                name = f"Исходная позиция · игрок {entry.owner+1}"
            variant = ("actor", id(entry)) if id(entry) in self.scene_poses else animation
            identity = path.casefold(), replacement, variant
            selected = id(entry) in selected_entries
            model = -1 if helper else model_keys.get(identity, -1)
            manifest.append([
                px, py, self.placement_height(entry), model, key, name, entry.owner,
                entry.angle if math.isfinite(entry.angle) else 0.,
                self.scene_scales(entry, scale),
                selected, self.editor.selection_kind(entry), None, entry.rawcode == "sloc",
                None, None, animation, tint, team, self.ground_decal(entry), helper, tilt,
                self._uses_world_xy_scale(path),
                self.editor.portal_target(entry) if selected else None,
                self.editor.collision_radius(entry)/TILE_SIZE if selected else 0,
                model_keys[halls[entry.owner]] if entry.rawcode == "sloc" else None,
                *self.scene_poses.get(id(entry), ()),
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
            # Present the nearby geometry first; stream the remaining models
            # and textures while the scene is already usable.
            critical_models = list(model_keys.values())[:12]
            self.initial_model_total = len(critical_models)
            self.initial_pending_models = set(critical_models) - self.model_ready_keys
            self.initial_batch_sealed = True
            self.initialProgress.emit(
                self.initial_model_total-len(self.initial_pending_models),
                self.initial_model_total)
            self._check_initial_ready()

    def retire_models(self, keep):
        # Keep a small warm cache for panning back across a region boundary.
        inactive = [identity for identity in self.models if identity not in keep]
        queued = [identity for identity in inactive if self.models[identity] in self.pending_models]
        warm = [identity for identity in inactive if self.models[identity] not in self.pending_models]
        max_inactive = max(24, 256-len(keep))
        retired = []
        for identity in queued + warm[:max(0, len(warm)-max_inactive)]:
            key = self.models.pop(identity)
            self.pending_models.pop(key, None)
            self.model_entries.pop(key, None)
            self.model_paths.pop(key, None)
            self.model_stops.pop(key).set()
            self.sources.pop(key, None)
            self.model_fallbacks.pop(key, None)
            self.model_ready_keys.discard(key)
            if self.initial_pending_models is not None:
                self.initial_pending_models.discard(key)
            self.render_issues.pop(key, None)
            retired.append(key)
        if retired:
            self.bridge.retire.emit(json.dumps(retired))
            self._check_initial_ready()

    def dispatch_models(self):
        if self.stop.is_set() or not self.isVisible():
            self.model_timer.stop()
            return
        available = self.pool.maxThreadCount() - self.pool.activeThreadCount()
        for _ in range(min(2, max(0, available), len(self.pending_models))):
            key = next(iter(self.pending_models))
            path, fallback, selected = self.pending_models.pop(key)
            self.load_model(key, path, fallback, priority=2 if selected else 0)
        if not self.pending_models:
            self.model_timer.stop()

    def queue_model(self, identity, *, selected=False):
        key = self.models.pop(identity, None)
        if key is not None:
            self.models[identity] = key
            return key
        key = next(self.keys)
        self.models[identity] = key
        path, replacement, _animation = identity
        self.model_entries[key] = replacement
        self.model_paths[key] = path
        self.model_stops[key] = Event()
        variant, _, fallback = path.partition("|")
        self.pending_models[key] = (variant, fallback, selected)
        if not self.model_timer.isActive():
            self.model_timer.start()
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
        job.result.texture_issue.connect(self.texture_issue)
        self.pool.start(job, 1)

    @Slot(int, str, str)
    def texture_loaded(self, key, path, encoded):
        if not self.stop.is_set() and key in self.model_entries:
            self.bridge.texture.emit(key, path, encoded)

    @Slot(int, str, str)
    def texture_issue(self, key, path, reason):
        if self.stop.is_set() or key not in self.model_entries:
            return
        self.missing_assets.add(f"Текстура: {path}: {reason}")
        if self.initial_announced:
            self._update_asset_status()

    def close_work(self):
        if self.stop.is_set():
            return
        self.stop.set()
        for stop in self.model_stops.values():
            stop.set()
        self.ready = False
        self.timer.stop()
        self.model_timer.stop()
        self.pending_models.clear()
        self.pool.clear()
        if self.view is not None:
            view, self.view = self.view, None
            view.stop()
            view.deleteLater()
