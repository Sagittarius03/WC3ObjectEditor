"""One WebGL scene for the object gallery, with local model and terrain sources."""
from __future__ import annotations

import json
from itertools import count
from threading import Event

from PySide6.QtCore import QObject, QThreadPool, Signal, Slot
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ui.model_preview import _ModelLoad, _TextureLoad, animation_tags, local_model_view, shared_assets
from utils.i18n import tr


_TERRAINS = (
    ("Сетка", "", "#283846"),
    ("Трава Лордерона", "TerrainArt/LordaeronSummer/Lords_Grass.blp", "#596438"),
    ("Земля Степей", "TerrainArt/Barrens/Barrens_Dirt.blp", "#845b3e"),
    ("Песок руин", "TerrainArt/Ruins/Ruins_Sand.blp", "#ae9362"),
    ("Снег Нордскола", "TerrainArt/Northrend/North_Snow.blp", "#a9b9c5"),
    ("Каменная мостовая", "TerrainArt/Cityscape/City_SquareTiles.blp", "#777575"),
)


class _SceneBridge(QObject):
    layout = Signal(int, str, bool)
    model = Signal(int, int, str, str)
    texture = Signal(int, int, str, str)
    ground = Signal(int, str, str)
    fit = Signal()
    active = Signal(bool)
    playing = Signal(bool)
    labels = Signal(str)
    ready = Signal()
    request_textures = Signal(int, int, list)
    model_finished = Signal(int, int, bool)
    edit_requested = Signal(int)
    failed = Signal()

    @Slot()
    def pageReady(self):
        self.ready.emit()

    @Slot(int, int, "QVariantList")
    def texturesNeeded(self, generation, key, paths):
        self.request_textures.emit(generation, key, paths)

    @Slot(int, int, bool)
    def modelFinished(self, generation, key, ok):
        self.model_finished.emit(generation, key, ok)

    @Slot(int)
    def editObject(self, row):
        self.edit_requested.emit(row)

    @Slot()
    def sceneError(self):
        self.failed.emit()


class ModelScene(QWidget):
    edit_requested = Signal(int)

    def __init__(self, root, archives, parent=None):
        super().__init__(parent)
        self.assets = shared_assets(root, archives)
        self._bridge = _SceneBridge(self)
        self._bridge.ready.connect(self._ready)
        self._bridge.request_textures.connect(self._request_textures)
        self._bridge.model_finished.connect(self._completed)
        self._bridge.failed.connect(self._failed)
        self._bridge.edit_requested.connect(self.edit_requested)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(3)
        self._ids = count()
        self._generation = 0
        self._terrain_job = -1
        self._stop = Event()
        self._terrain_stop = Event()
        self._model_jobs = {}
        self._texture_jobs = {}
        self._sources = {}
        self._view = None
        self._page_ready = False
        self._engine_failed = False
        self._active = False
        self._entries = ()
        self._rendered_entries = ()

        self.terrain = QComboBox()
        for label, path, color in _TERRAINS:
            self.terrain.addItem(tr(label), (path, color))
        self.terrain.setCurrentIndex(1)
        self.terrain.currentIndexChanged.connect(self._terrain_changed)
        fit = QPushButton(tr("Вписать сцену"))
        fit.clicked.connect(self._bridge.fit)
        self.play = QPushButton(tr("Воспроизвести"))
        self.play.setCheckable(True)
        self.play.setChecked(True)
        self.play.toggled.connect(self._toggle_pause)
        self.status = QLabel()
        toolbar = QHBoxLayout()
        toolbar.addWidget(QLabel(tr("Ландшафт:")))
        toolbar.addWidget(self.terrain)
        toolbar.addWidget(fit)
        toolbar.addWidget(self.play)
        toolbar.addStretch()
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.addLayout(toolbar)
        self._layout.addStretch(1)
        self._layout.addWidget(self.status)
        self._layout.addWidget(QLabel(tr("ЛКМ — вращение · ПКМ — сдвиг · колесо — масштаб · двойной щелчок — редактирование")))

    def set_entries(self, entries):
        self._entries = tuple((row, obj.display_name, obj.object_id, path, animation, scale)
                              for row, (obj, path, animation, scale) in enumerate(entries) if path)
        if self._active and self._page_ready and self._entries != self._rendered_entries:
            self._refresh_layout()

    def _refresh_layout(self):
        current_models = [(row, path, tags) for row, _, _, path, tags, _ in self._entries]
        loaded_models = [(row, path, tags) for row, _, _, path, tags, _ in self._rendered_entries]
        if current_models == loaded_models:
            self._rendered_entries = self._entries
            self._bridge.labels.emit(json.dumps({
                row: {"label": f"{name} ({oid})", "scale": scale}
                for row, name, oid, _, _, scale in self._entries
            }))
        else:
            self._load_scene()

    def set_active(self, active):
        self._active = active
        if active and self._view is None:
            try:
                self._view, url = local_model_view(self, self._bridge, ("scene.html", "scene.js"))
            except ImportError:
                self.status.setText(tr("Для предпросмотра нужен Qt WebEngine."))
                return
            self._layout.removeItem(self._layout.itemAt(1))
            self._layout.insertWidget(1, self._view, 1)
            self._view.page().loadFinished.connect(self._page_loaded)
            self._view.load(url)
        if self._page_ready:
            self._bridge.active.emit(active)
            if active and self._entries != self._rendered_entries:
                self._refresh_layout()

    @Slot(bool)
    def _page_loaded(self, ok):
        if not ok:
            self._failed()

    @Slot()
    def _failed(self):
        self._engine_failed = True
        self.status.setText(tr("Не удалось запустить 3D-просмотр."))

    @Slot()
    def _ready(self):
        self._page_ready = True
        self._bridge.active.emit(self._active)
        self._bridge.playing.emit(not self.play.isChecked())
        self._load_scene()
        self._terrain_changed()

    def _load_scene(self):
        self._stop.set()
        self._stop = Event()
        self._generation += 1
        self._engine_failed = False
        self._model_jobs.clear()
        self._texture_jobs.clear()
        self._sources.clear()
        self._completed_keys = set()
        self._failures = 0
        models = {}
        manifest = []
        for row, name, oid, path, animation, scale in self._entries:
            tags = animation_tags(animation)
            canonical = (path.replace("\\", "/").casefold(), tags)
            key, _, _ = models.setdefault(canonical, (len(models), path, tags))
            manifest.append({"key": key, "row": row, "label": f"{name} ({oid})", "scale": scale})
        self._total = len(models)
        keep_camera = len(self._rendered_entries) == len(self._entries)
        self._rendered_entries = self._entries
        self._bridge.layout.emit(self._generation, json.dumps(manifest), keep_camera)
        self._report()
        for key, path, tags in models.values():
            job_id = next(self._ids)
            self._model_jobs[job_id] = key, sorted(tags)
            job = _ModelLoad(self.assets, path, job_id, self._stop)
            job.result.model.connect(self._loaded)
            self._pool.start(job)

    @Slot(int, str, object, str)
    def _loaded(self, job, encoded, source, error):
        entry = self._model_jobs.pop(job, None)
        if entry is None:
            return
        key, tags = entry
        if error:
            self._completed(self._generation, key, False)
        else:
            self._sources[key] = source
            self._bridge.model.emit(self._generation, key, encoded, json.dumps(tags))

    @Slot(int, int, bool)
    def _completed(self, generation, key, ok):
        if generation == self._generation and key not in self._completed_keys:
            self._completed_keys.add(key)
            self._failures += not ok
            self._report()

    def _report(self):
        if self._engine_failed:
            return
        self.status.setText(tr("Загружено вариантов: {loaded}/{total} · Недоступно: {failed}",
                               loaded=len(self._completed_keys) - self._failures,
                               total=self._total, failed=self._failures))

    @Slot(int, int, list)
    def _request_textures(self, generation, key, paths):
        if generation != self._generation or key not in self._sources:
            return
        paths = list(dict.fromkeys(path for path in paths if isinstance(path, str)))
        if not paths:
            return
        job_id = next(self._ids)
        self._texture_jobs[job_id] = (key, len(paths))
        job = _TextureLoad(self.assets, paths, self._sources[key], job_id, self._stop)
        job.result.texture.connect(self._texture)
        self._pool.start(job, 1)

    @Slot(int, str, str)
    def _texture(self, job, path, encoded):
        if job == self._terrain_job:
            self._bridge.ground.emit(job, self.terrain.currentData()[1], encoded)
            self.terrain.setToolTip("" if encoded else tr("Текстура ландшафта не найдена"))
        elif job in self._texture_jobs:
            key, remaining = self._texture_jobs[job]
            if remaining == 1:
                del self._texture_jobs[job]
            else:
                self._texture_jobs[job] = key, remaining - 1
            self._bridge.texture.emit(self._generation, key, path, encoded)

    @Slot()
    def _terrain_changed(self):
        if not self._page_ready:
            return
        self._terrain_stop.set()
        self._terrain_stop = Event()
        self._terrain_job = next(self._ids)
        path, color = self.terrain.currentData()
        self._bridge.ground.emit(self._terrain_job, color, "")
        self.terrain.setToolTip("")
        if path:
            job = _TextureLoad(self.assets, [path], (None, None, None), self._terrain_job,
                               self._terrain_stop, terrain=True)
            job.result.texture.connect(self._texture)
            self._pool.start(job, 2)

    @Slot(bool)
    def _toggle_pause(self, paused):
        self.play.setText(tr("Воспроизвести") if paused else tr("Пауза"))
        self._bridge.playing.emit(not paused)

    def close_scene(self):
        self._stop.set()
        self._terrain_stop.set()
        self._pool.clear()
        self._model_jobs.clear()
        self._texture_jobs.clear()
        self._terrain_job = -1
        self.set_active(False)
