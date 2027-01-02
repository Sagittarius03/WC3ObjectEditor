"""Embedded Warcraft III model preview and its local asset bridge."""
from __future__ import annotations

import base64
import hashlib
from html import escape
import io
import logging
import os
import re
import sys
import tempfile
import struct
import zlib
from collections import OrderedDict
from pathlib import Path, PurePosixPath
from threading import Event, Lock
from weakref import WeakValueDictionary

from PIL import Image
from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QObject, QRunnable, Qt, QThreadPool, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QPushButton,
                                QVBoxLayout, QWidget, QListWidget, QListWidgetItem,
                                QFileDialog, QMessageBox)

from core.mpq import HAS_MPYQ, MPQ, open_mpyq_archive
from utils.blp import decode_blp
from utils import asset_cache
from utils.i18n import tr


MODEL_EXTS = (".mdx", ".mdl")
TEXTURE_EXTS = (".blp", ".dds", ".tga", ".png", ".jpg", ".jpeg", ".bmp")
ARCHIVE_PRIORITY = {"war3xlocal.mpq": 0, "war3local.mpq": 1,
                    "war3patch.mpq": 2, "war3x.mpq": 3, "war3.mpq": 4}

def archive_priority(path):
    suffix = path.suffix.lower()
    if suffix==".w3n" or path.name.lower()=="resources.mpq":
        return -3
    if suffix in (".w3x", ".w3m"):
        return -2
    if suffix == ".mix":
        return -1
    return ARCHIVE_PRIORITY.get(path.name.lower(), 5)

MAX_ASSET_BYTES = 32 * 1024 * 1024
_ASSET_READERS = WeakValueDictionary()
_ASSET_READERS_LOCK = Lock()


class _PreparedMemory:
    def __init__(self, limit):
        self.limit = limit
        self.total = 0
        self.items = OrderedDict()
        self.lock = Lock()

    def get(self, key):
        with self.lock:
            value = self.items.get(key)
            if value is not None:
                self.items.move_to_end(key)
            return value

    def add(self, key, value):
        with self.lock:
            if key not in self.items and len(value) <= self.limit:
                self.items[key] = value
                self.total += len(value)
                while self.total > self.limit:
                    _, expired = self.items.popitem(last=False)
                    self.total -= len(expired)
        return value


_MODELS = _PreparedMemory(96 * 1024 * 1024)
_TEXTURES = _PreparedMemory(32 * 1024 * 1024)


def shared_assets(map_root, game_archives):
    root = Path(map_root).resolve() if map_root else None
    from core.campaign_assets import with_library
    game_archives=with_library(root,game_archives)
    archives = tuple(sorted({Path(path).resolve() for path in game_archives},
                            key=lambda path: (archive_priority(path), str(path).casefold())))
    key = root, tuple(asset_cache.file_stamp(path) or path for path in archives)
    with _ASSET_READERS_LOCK:
        reader = _ASSET_READERS.get(key)
        if reader is None:
            reader = _Assets(root, archives)
            _ASSET_READERS[key] = reader
        return reader


def invalidate_shared_assets(map_root):
    root = Path(map_root).resolve()
    with _ASSET_READERS_LOCK:
        readers = tuple(_ASSET_READERS.values())
    for reader in readers:
        if reader.map_root == root:
            reader.invalidate_map_files()
_LOG = logging.getLogger(__name__)


def animation_tags(value: str) -> frozenset[str]:
    return frozenset(re.findall(r"[^\W_]+", value.casefold()))


def initial_sequence(names: list[str], required: frozenset[str]) -> int:
    """Prefer Stand with the requested Warcraft III animation tags."""
    sequences = [animation_tags(name) for name in names]
    if required:
        matching = [i for i, tags in enumerate(sequences) if required <= tags]
        if matching:
            return min(matching, key=lambda i: (
                "stand" not in sequences[i], len(sequences[i] - required - {"stand"}), i))
    stands = [i for i, tags in enumerate(sequences) if "stand" in tags]
    return min(stands, key=lambda i: (len(sequences[i]), i), default=0)


def _internal_path(value: str) -> PurePosixPath | None:
    path = PurePosixPath(value.replace("\\", "/"))
    if (not path.parts or path.is_absolute() or ".." in path.parts
            or any(c in value for c in ':*?"<>|\0')):
        return None
    return path


def _under(root: Path, name: PurePosixPath) -> Path | None:
    try:
        root = root.resolve()
        path = root.joinpath(*name.parts)
        # Warcraft paths are case-insensitive, while the editor often reads
        # extracted MPQs on case-sensitive filesystems. Resolve each component
        # with a case-folded fallback so map textures still match their MDX.
        if not path.is_file():
            current = root
            for part in name.parts:
                exact = current / part
                if exact.exists():
                    current = exact
                    continue
                try:
                    match = next((entry for entry in current.iterdir()
                                  if entry.name.casefold() == part.casefold()), None)
                except OSError:
                    match = None
                if match is None:
                    return None
                current = match
            path = current
        path = path.resolve()
        if path.is_relative_to(root) and path.is_file():
            return path
    except (OSError, ValueError):
        pass
    return None


def _read(path: Path) -> bytes:
    with path.open("rb") as file:
        data = file.read(MAX_ASSET_BYTES + 1)
    if len(data) > MAX_ASSET_BYTES:
        raise ValueError("Asset exceeds the preview size limit")
    return data


class _Assets:
    def __init__(self, map_root: Path | None, game_archives):
        self.map_root = map_root
        self.archive_readers = {}
        self.archive_lock = Lock()
        app_root = (Path(sys.executable).parent if getattr(sys, "frozen", False)
                    else Path(__file__).resolve().parent.parent)
        search_roots = [app_root, Path.cwd()]
        if getattr(sys, "frozen", False):
            search_roots.extend(app_root.parents[:3])
        work = dict.fromkeys(folder / "Work" for folder in search_roots)
        self.loose = [
            folder / archive
            for archive in ARCHIVE_PRIORITY for folder in work
            if (folder / archive).is_dir()
        ]
        self.archives = sorted(map(Path, game_archives),
                               key=archive_priority)
        self._archive_dirs = {path: asset_cache.archive_cache(path) for path in self.archives}
        self._game_inventory = None
        self._inventory_lock = Lock()
        self.game_prepared = False
        self._map_texture_index = None
        self._map_index_generation = 0

    def invalidate_map_files(self):
        self._map_index_generation += 1
        self._map_texture_index = None

    def game_inventory(self, stop):
        with self._inventory_lock:
            if self._game_inventory is None and not stop.is_set():
                result = self._scan_game_inventory(stop)
                if not stop.is_set():
                    self._game_inventory = result
            return self._game_inventory or {}

    def _scan_game_inventory(self, stop):
        result = {}
        for root in self.loose:
            try:
                for folder, _, names in os.walk(root):
                    if stop.is_set():
                        return {}
                    for name in names:
                        if name.casefold().endswith((*MODEL_EXTS, *TEXTURE_EXTS)):
                            path = (Path(folder) / name).relative_to(root).as_posix()
                            result.setdefault(path.casefold(), path)
            except OSError:
                continue
        for archive in self.archives:
            if stop.is_set():
                return {}
            directory = self._archive_dirs[archive]
            cache = directory / "inventory.txt" if directory else None
            data = asset_cache.read_entry(cache)
            if data is None:
                try:
                    names = MPQ(archive).listfile(verbose=False)
                except (OSError, RuntimeError):
                    names = []
                if names:
                    asset_cache.write_entry(cache, "\n".join(names).encode("utf-8"))
            else:
                names = data.decode("utf-8", errors="replace").splitlines()
            for name in names:
                name = name.replace("\\", "/")
                if name.casefold().endswith((*MODEL_EXTS, *TEXTURE_EXTS)):
                    result.setdefault(name.casefold(), name)
        return result

    def _read_model(self, path):
        key = asset_cache.file_stamp(path)
        if key is not None:
            data = _MODELS.get(key)
            if data is not None:
                return data
        data = _read(path)
        return _MODELS.add(key, data) if key is not None else data

    def _find_imported_texture(self, name: PurePosixPath) -> Path | None:
        if self.map_root is None:
            return None
        imported = self.map_root / "war3mapImported"
        for candidate in (imported / Path(*name.parts), imported / name.name):
            found = _under(self.map_root, PurePosixPath(
                candidate.relative_to(self.map_root).as_posix()))
            if found:
                return found
        # Object data and custom models commonly refer to an imported bitmap
        # by basename only. Build this index once, and prefer the conventional
        # import directory to avoid selecting an unrelated same-named texture.
        cached = self._map_texture_index
        if cached is None or cached[0] != self._map_index_generation:
            generation = self._map_index_generation
            index = {}
            try:
                for path in self.map_root.rglob("*"):
                    if path.suffix.lower() in TEXTURE_EXTS and path.is_file():
                        index.setdefault(path.name.casefold(), []).append(path)
            except OSError:
                pass
            self._map_texture_index = generation, index
        else:
            index = cached[1]
        matches = list(index.get(name.name.casefold(), ()))
        if not matches:
            return None
        matches.sort(key=lambda path: (
            "war3mapimported" not in {part.casefold() for part in path.relative_to(self.map_root).parts},
            len(path.parts), path.as_posix().casefold()))
        try:
            result = matches[0].resolve()
            return result if result.is_relative_to(self.map_root.resolve()) else None
        except (OSError, ValueError):
            return None

    def _extract(self, name: PurePosixPath, archives, stop: Event):
        internal = str(name).replace("/", "\\")
        for archive in archives:
            if stop.is_set():
                break
            directory = self._archive_dirs.get(archive)
            path = (asset_cache.cache_entry(
                directory, hashlib.sha256(internal.casefold().encode("utf-8")).hexdigest())
                    if directory else None)
            if path is not None:
                try:
                    data = (self._read_model(path) if name.suffix.lower() in MODEL_EXTS else _read(path))
                    return data, archive
                except (OSError, ValueError):
                    pass
            if not HAS_MPYQ:
                continue
            try:
                with self.archive_lock:
                    if archive not in self.archive_readers:
                        opened = open_mpyq_archive(archive)
                        try:
                            self.archive_readers[archive] = opened, opened.__enter__()
                        except (OSError, ValueError, RuntimeError, struct.error):
                            self.archive_readers[archive] = None
                    cached = self.archive_readers[archive]
                    if cached is None:
                        continue
                    _, reader = cached
                    entry = reader.get_hash_table_entry(internal)
                    if entry is None:
                        continue
                    expected = reader.block_table[entry.block_table_index].size
                    if not 0 < expected <= MAX_ASSET_BYTES:
                        continue
                    try:
                        data = reader.read_file(internal)
                    except (OSError, ValueError, RuntimeError, struct.error, zlib.error):
                        data = None
                if data is not None and len(data) == expected:
                    asset_cache.write_entry(path, data)
                    return data, archive
            except (OSError, ValueError, RuntimeError, struct.error):
                continue

            # Ask the installed Windows extractor only for a known member
            # whose compression or encryption the Python reader cannot handle.
            if sys.platform == "win32" and not stop.is_set():
                with tempfile.TemporaryDirectory(prefix="wc3_preview_") as tmp:
                    try:
                        extracted = MPQ(archive).extract(internal, Path(tmp), verbose=False)
                        if extracted and extracted.stat().st_size == expected:
                            data = _read(extracted)
                            asset_cache.write_entry(path, data)
                            return data, archive
                    except (OSError, RuntimeError):
                        continue
        return None

    def game_data(self, value: str) -> bytes:
        """Read game defaults without applying the map's own overrides."""
        name = _internal_path(value)
        if name is None:
            return b""
        # The patch contains newer data and editor strings than war3xlocal.
        def priority(path):
            return 0 if path.name.lower() == "war3patch.mpq" else 1

        for directory in sorted(self.loose, key=priority):
            path = _under(directory, name)
            if path:
                return _read(path)
        result = self._extract(name, sorted(self.archives, key=priority), Event())
        return result[0] if result else b""

    def model(self, value: str, stop: Event, *, with_path=False, game_only=False):
        disk = Path(value)
        if disk.is_absolute() and disk.suffix.lower() in MODEL_EXTS:
            result = (self._read_model(disk.resolve()), disk.parent, None, None)
            return (*result, disk) if with_path else result
        name = _internal_path(value)
        if name is None:
            raise FileNotFoundError
        suffix = name.suffix.lower()
        if suffix and suffix not in MODEL_EXTS:
            raise FileNotFoundError
        # Object data sometimes points to MDL even when the archive stores MDX.
        names = ([name] if suffix else []) + [
            name.with_suffix(ext) for ext in MODEL_EXTS if ext != suffix]
        roots = ([self.map_root] if self.map_root and not game_only else []) + self.loose
        if len(name.parts) > 1 and name.parts[0].casefold() == "war3mapimported":
            aliases = [PurePosixPath(*candidate.parts[1:]) for candidate in names]
        elif len(name.parts) == 1:
            aliases = [PurePosixPath("war3mapImported") / candidate for candidate in names]
        else:
            aliases = []
        for group in (names, aliases):
            for root in roots:
                for candidate in group:
                    path = _under(root, candidate)
                    if path:
                        result = (self._read_model(path), path.parent, root, None)
                        return (*result, path) if with_path else result
            for candidate in group:
                result = self._extract(candidate, self.archives, stop)
                if result:
                    data, archive = result
                    resolved = (data, None, candidate.parent, archive)
                    return (*resolved, None) if with_path else resolved
        raise FileNotFoundError

    def texture(self, value: str, source, stop: Event, *, game_only=False) -> bytes | None:
        name = _internal_path(value)
        if name is None or (name.suffix and name.suffix.lower() not in TEXTURE_EXTS):
            return None
        folder, root, archive = source
        archives = self.archives + ([archive] if archive else [])
        formats = [name]
        if name.suffix.lower() in ("", ".blp", ".dds", ".tga"):
            formats.extend(name.with_suffix(ext) for ext in (".blp", ".dds", ".tga")
                           if ext != name.suffix.lower())

        for texture in formats:
            candidates = []
            if folder:
                candidates.append((folder, texture))
            if isinstance(root, Path):
                candidates.append((root, texture))
            if self.map_root and not game_only:
                candidates.append((self.map_root, texture))
            candidates.extend((loose, texture) for loose in self.loose)
            for directory, relative in dict.fromkeys(candidates):
                path = _under(directory, relative)
                if path:
                    return _read(path)
            names = [texture]
            if archive and isinstance(root, PurePosixPath):
                names.append(root / texture)
            for relative in dict.fromkeys(names):
                result = self._extract(relative, dict.fromkeys(archives), stop)
                if result:
                    return result[0]
        for texture in formats if not game_only else ():
            imported = self._find_imported_texture(texture)
            if imported:
                return _read(imported)
        return None


    def encode_texture(self, data, *, terrain=False):
        # Distinct models and animation variants often use the same bitmap.
        # Key decoded images by content so replaced imports refresh correctly.
        key = hashlib.blake2b(data, digest_size=16).hexdigest(), terrain
        cached = _TEXTURES.get(key)
        if cached is not None:
            return cached
        path = asset_cache.cache_entry(
            asset_cache.CACHE_ROOT / ("terrain-png" if terrain else "model-png"), key[0])
        png = asset_cache.read_entry(path)
        if png is None:
            encoded = _texture_png(data, terrain=terrain)
            asset_cache.write_entry(path, base64.b64decode(encoded))
        else:
            encoded = base64.b64encode(png).decode("ascii")
        return _TEXTURES.add(key, encoded)


def _texture_png(data: bytes, *, terrain=False) -> str:
    if data[:4] in (b"BLP1", b"BLP2"):
        image = decode_blp(data, model_texture=not terrain)
        rgba = Image.frombytes("RGBA", (image.width, image.height), image.rgba)
    else:
        with Image.open(io.BytesIO(data)) as image:
            rgba = image.convert("RGBA")
    if terrain:
        tile = min(rgba.width, rgba.height) // 4
        if tile > 0:
            rgba = rgba.crop((3 * tile, 3 * tile, 4 * tile, 4 * tile)).convert("RGB")
    rgba.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    rgba.save(out, "PNG", compress_level=1)
    return base64.b64encode(out.getvalue()).decode("ascii")


class _Result(QObject):
    model = Signal(int, str, object, str)
    texture = Signal(int, str, str)
    texture_issue = Signal(int, str, str)


class _ModelLoad(QRunnable):
    def __init__(self, assets, value, generation, stop, *, with_path=False):
        super().__init__()
        self.assets, self.value = assets, value
        self.generation, self.stop = generation, stop
        self.with_path = with_path
        self.result = _Result()

    def run(self):
        try:
            data, *source = self.assets.model(self.value, self.stop, with_path=self.with_path)
            if self.with_path:
                source.append(data)
            encoded = base64.b64encode(data).decode("ascii")
            payload = encoded, source, ""
        except FileNotFoundError:
            payload = "", None, tr("Модель не найдена.")
        except Exception as exc:
            payload = "", None, str(exc)
        if not self.stop.is_set():
            self.result.model.emit(self.generation, *payload)


class _TextureLoad(QRunnable):
    def __init__(self, assets, paths, source, generation, stop, *, terrain=False):
        super().__init__()
        self.assets, self.paths, self.source = assets, paths, source
        self.terrain = terrain
        self.generation, self.stop = generation, stop
        self.result = _Result()

    def run(self):
        for path in self.paths:
            if self.stop.is_set():
                return
            issue = ""
            try:
                data = self.assets.texture(path, self.source, self.stop)
                if data:
                    encoded = self.assets.encode_texture(data, terrain=self.terrain)
                else:
                    encoded = ""
                    issue = "файл не найден в карте или архивах"
            except Exception as exc:
                encoded = ""
                issue = f"ошибка чтения или декодирования: {exc}"
            if not self.stop.is_set():
                if issue:
                    self.result.texture_issue.emit(self.generation, path, issue)
                self.result.texture.emit(self.generation, path, encoded)


class _Bridge(QObject):
    appearance = Signal(float, list)
    sockets = Signal(int, list)
    accessory = Signal(int, int, int, str)
    accessory_texture = Signal(int, str, str)
    accessory_paths = Signal(int, list)
    accessory_error = Signal(int)

    @Slot(int, "QVariantList")
    def socketsReady(self, generation, items):
        self.sockets.emit(generation, items)

    @Slot(int, "QVariantList")
    def accessoryReady(self, key, paths):
        self.accessory_paths.emit(key, paths)

    @Slot(int)
    def accessoryError(self, key):
        self.accessory_error.emit(key)

    model = Signal(int, str)
    texture = Signal(int, str, str)
    animation = Signal(int)
    playing = Signal(bool)
    reset = Signal()
    ready = Signal()
    parsed = Signal(int, list, list)
    failed = Signal(int)
    capture = Signal(int)
    captured = Signal(int, str)

    @Slot()
    def pageReady(self):
        self.ready.emit()

    @Slot(int, "QVariantList", "QVariantList")
    def modelReady(self, generation, animations, textures):
        self.parsed.emit(generation, animations, textures)

    @Slot(int)
    def modelError(self, generation):
        self.failed.emit(generation)

    @Slot(int, str)
    def snapshotReady(self, generation, data):
        self.captured.emit(generation, data)


def local_model_view(owner, bridge, files):
    from PySide6.QtWebChannel import QWebChannel
    from PySide6.QtWebEngineCore import (
        QWebEnginePage, QWebEngineProfile, QWebEngineSettings, QWebEngineUrlRequestInterceptor,
    )
    from PySide6.QtWebEngineWidgets import QWebEngineView

    root = Path(__file__).resolve().parent / "model_preview_assets"
    allowed = {root / file for file in (*files, "war3-model-4.0.1.js", "model_geometry.js")}

    class LocalAssetsOnly(QWebEngineUrlRequestInterceptor):
        def interceptRequest(self, request):
            url = request.requestUrl()
            if (url.scheme() == "data"
                    or (url.scheme() == "qrc" and url.path() == "/qtwebchannel/qwebchannel.js")
                    or (url.isLocalFile() and Path(url.toLocalFile()) in allowed)):
                return
            request.block(True)

    class PreviewPage(QWebEnginePage):
        def javaScriptConsoleMessage(self, level, message, line, source):
            _LOG.debug("Model preview %s:%s (%s): %s", source, line, level, message)

    view = QWebEngineView(owner)
    view.profile = QWebEngineProfile(owner)
    view.interceptor = LocalAssetsOnly(view.profile)
    view.profile.setUrlRequestInterceptor(view.interceptor)
    page = PreviewPage(view.profile, view)
    page.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
    channel = QWebChannel(page)
    channel.registerObject("preview", bridge)
    page.setWebChannel(channel)
    view.setPage(page)
    return view, QUrl.fromLocalFile(str(root / files[0]))


def texture_tooltip(path, encoded=""):
    label = f"<p>{escape(path)}</p>"
    if not encoded:
        return label
    image = QImage.fromData(QByteArray.fromBase64(encoded.encode("ascii")), "PNG")
    if image.isNull():
        return label
    image = image.scaled(160, 160, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    if not image.save(buffer, "PNG"):
        return label
    return label + f'<img src="data:image/png;base64,{bytes(buffer.data().toBase64()).decode("ascii")}">'


class ModelPreview(QWidget):
    snapshot_ready = Signal(str)
    model_saved = Signal(object)
    model_copied = Signal(str, object)

    def __init__(self, root, archives, parent=None, *, snapshot_only=False, orbit=False, embedded=False,
                 edit_textures=False, can_edit_textures=lambda: True):
        super().__init__(parent)
        self._assets = shared_assets(root, archives)
        self._orbit = orbit
        self._appearance = None
        self._generation = 0
        self._stop = Event()
        self._source = None
        self._model_file = None
        self._model_bytes = None
        self._model_value = ""
        self._allow_texture_edit = edit_textures
        self._can_edit_textures = can_edit_textures
        self._texture_icons = {}
        self._page_ready = False
        self._pending = ""
        self._view = None
        self._snapshot = False
        self._animation = frozenset()
        self._texture_paths = []
        self._bridge = _Bridge(self)
        self._bridge.ready.connect(self._page_initialized)
        self._bridge.parsed.connect(self._parsed)
        self._bridge.failed.connect(self._failed)
        self._bridge.captured.connect(self._captured)

        self.status = QLabel(tr("Выберите модель для предпросмотра."))
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.animations = QComboBox()
        self.animations.setAccessibleName(tr("Анимация"))
        self.animations.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.animations.setMinimumContentsLength(12)
        self.animations.currentIndexChanged.connect(self._select_animation)
        self.play = QPushButton(tr("Пауза"))
        self.play.setCheckable(True)
        self.play.toggled.connect(self._toggle_pause)
        self.reset = QPushButton(tr("Сбросить камеру"))
        self.reset.clicked.connect(self._bridge.reset)
        self.texture_list = QListWidget()
        self.texture_list.setMaximumHeight(112)
        self.texture_list.setToolTip(tr("Текстуры модели. Выберите путь и назначьте файл для предпросмотра."))
        texture_buttons = QHBoxLayout()
        self.assign_texture = QPushButton(tr("Назначить текстуру…"))
        self.assign_texture.clicked.connect(self._assign_texture)
        self.reset_texture = QPushButton(tr("Сбросить"))
        self.reset_texture.clicked.connect(self._reset_texture)
        texture_buttons.addWidget(self.assign_texture)
        texture_buttons.addWidget(self.reset_texture)
        self.edit_textures = QPushButton(tr("Изменить пути…"))
        self.edit_textures.setEnabled(False)
        self.edit_textures.setToolTip(tr("Для стандартной модели создайте копию в карте, чтобы редактировать её текстуры."))
        self.edit_textures.clicked.connect(self._edit_texture_paths)
        if edit_textures:
            texture_buttons.addWidget(self.edit_textures)
        self.animations.setEnabled(False)
        self.play.setEnabled(False)
        self.reset.setEnabled(False)

        tools = QHBoxLayout()
        tools.addWidget(self.animations, 1)
        tools.addWidget(self.play)
        tools.addWidget(self.reset)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.addStretch(1)
        if snapshot_only:
            for widget in (self.status, self.animations, self.play, self.reset,
                           self.texture_list, self.assign_texture, self.reset_texture,
                           self.edit_textures):
                widget.setParent(self)
                widget.hide()
            return
        self._layout.addLayout(tools)
        if embedded:
            for widget in (self.texture_list, self.assign_texture, self.reset_texture, self.edit_textures):
                widget.setParent(self)
                widget.hide()
            self.reset.setText(tr("Камера"))
            self.reset.setToolTip(tr("Сбросить камеру"))
            self.animations.setMinimumContentsLength(5)
            self._layout.addWidget(self.status)
            return
        self._accessories = {}
        self._next_key = 0
        self.socket = QComboBox()
        self.socket.setPlaceholderText(tr("Нет точек крепления"))
        self.socket.setToolTip(tr("Точки крепления и кости текущей модели"))
        self.equipment = QComboBox()
        self.equipment.setPlaceholderText(tr("Нет креплений"))
        self.equip = QPushButton(tr("Прикрепить…"))
        self.equip.setEnabled(False)
        self.equip.clicked.connect(self._equip)
        self.unequip = QPushButton(tr("Снять"))
        self.unequip.clicked.connect(self._unequip)
        self.unequip.setEnabled(False)
        row = QHBoxLayout()
        for box, button in ((self.socket, self.equip), (self.equipment, self.unequip)):
            box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            box.setMinimumContentsLength(5)
            row.addWidget(box, 1)
            row.addWidget(button)
        self._layout.addLayout(row)
        self._bridge.sockets.connect(self._sockets)
        self._bridge.accessory_paths.connect(self._accessory_paths)
        self._bridge.accessory_error.connect(self._accessory_error)
        self._layout.addWidget(QLabel(tr("Пути текстур модели:")))
        self._layout.addWidget(self.texture_list)
        self._layout.addLayout(texture_buttons)
        self._layout.addWidget(self.status)
        self.setMinimumWidth(350)

    @Slot(int, list)
    def _sockets(self, generation, items):
        if generation != self._generation:
            return
        self.socket.clear()
        names = {"head": tr("Голова"), "chest": tr("Грудь"), "weapon": tr("Оружие"),
                 "hand left": tr("Левая рука"), "hand right": tr("Правая рука"),
                 "foot left": tr("Левая стопа"), "foot right": tr("Правая стопа"),
                 "origin": tr("Основание"), "overhead": tr("Над головой")}
        for entry in items:
            raw = entry["name"]
            short = raw.lower().removesuffix(" ref").strip()
            self.socket.addItem(names.get(short, raw), entry["id"])
            self.socket.setItemData(self.socket.count()-1, raw, Qt.ToolTipRole)
        if items:
            self.socket.setCurrentIndex(0)
        self.equip.setEnabled(bool(items))

    def _equip(self):
        from ui.model_picker import pick_model
        generation = self._generation
        path = pick_model(self, "", self._assets.map_root, can_edit_textures=lambda: False)
        if not path or generation != self._generation:
            return
        self._next_key += 1
        key = self._next_key
        stop = Event()
        self._accessories[key] = (self.socket.currentData(), stop, None)
        label = self.socket.currentText() + " · " + PurePosixPath(path.replace("\\", "/")).name
        self.equipment.addItem(label, key)
        self.equipment.setCurrentIndex(self.equipment.count() - 1)
        self.unequip.setEnabled(True)
        job = _ModelLoad(self._assets, path, key, stop)
        job.result.model.connect(self._accessory_loaded)
        QThreadPool.globalInstance().start(job)

    @Slot(int, str, object, str)
    def _accessory_loaded(self, key, encoded, source, error):
        if key not in self._accessories:
            return
        if error:
            self._accessory_error(key)
            return
        node, stop, _ = self._accessories[key]
        self._accessories[key] = (node, stop, source)
        self._bridge.accessory.emit(self._generation, key, node, encoded)

    @Slot(int, list)
    def _accessory_paths(self, key, paths):
        if key in self._accessories and paths:
            _, stop, source = self._accessories[key]
            job = _TextureLoad(self._assets, paths, source, key, stop)
            job.result.texture.connect(self._bridge.accessory_texture)
            QThreadPool.globalInstance().start(job)

    @Slot(int)
    def _accessory_error(self, key):
        if key in self._accessories:
            self._remove_accessory(key)
            self.status.setText(tr("Не удалось прикрепить модель."))

    def _unequip(self):
        self._remove_accessory(self.equipment.currentData())

    def _remove_accessory(self, key):
        if key in self._accessories:
            self._accessories.pop(key)[1].set()
            self.equipment.removeItem(self.equipment.findData(key))
            self.unequip.setEnabled(bool(self._accessories))
            self._bridge.accessory.emit(self._generation, key, -1, "")

    def set_appearance(self, scale, rgb):
        """Change the live object preview without restarting the animation."""
        self._appearance = (float(scale), [max(0, min(255, int(c))) / 255 for c in rgb])
        if self._page_ready:
            self._bridge.appearance.emit(*self._appearance)

    def _start_view(self):
        self._view, url = local_model_view(self, self._bridge, ("preview.html", "preview.js"))
        self._view.page().setBackgroundColor(QColor("#141a25"))
        self._view.page().loadFinished.connect(self._page_loaded)
        self._layout.removeItem(self._layout.itemAt(0))
        self._layout.insertWidget(0, self._view, 1)
        self._view.load(url)

    def load(self, value: str, *, animation="", snapshot=False, model_data=None, source=None):
        self.clear()
        self._model_value = value.strip()
        self._snapshot = snapshot
        self._animation = animation_tags(animation)
        if not value.strip():
            return
        if self._view is None:
            try:
                self._start_view()
            except ImportError:
                self.status.setText(tr("Для предпросмотра нужен Qt WebEngine."))
                self._finish_snapshot()
                return
        self.status.setText(tr("Загрузка модели…"))
        if model_data is not None:
            self._loaded(self._generation, base64.b64encode(model_data).decode("ascii"),
                         (*source, None, model_data), "")
            return
        job = _ModelLoad(self._assets, value.strip(), self._generation, self._stop, with_path=True)
        job.result.model.connect(self._loaded)
        QThreadPool.globalInstance().start(job)

    def clear(self):
        self._snapshot = False
        if hasattr(self, "_accessories"):
            for _, stop, _ in self._accessories.values():
                stop.set()
            self._accessories.clear()
            self.socket.clear()
            self.equipment.clear()
            self.equip.setEnabled(False)
            self.unequip.setEnabled(False)
        self._stop.set()
        self._stop = Event()
        self._generation += 1
        self._source = None
        self._model_file = None
        self._model_bytes = None
        self.edit_textures.setEnabled(False)
        self._texture_icons.clear()
        self._pending = ""
        self.animations.clear()
        self.texture_list.clear()
        self._texture_paths = []
        self.animations.setEnabled(False)
        self.play.setChecked(False)
        self.play.setEnabled(False)
        self.reset.setEnabled(False)
        self.status.setText(tr("Выберите модель для предпросмотра."))
        if self._page_ready:
            self._bridge.model.emit(self._generation, "")

    @Slot(bool)
    def _page_loaded(self, ok):
        if not ok:
            self.status.setText(tr("Не удалось запустить 3D-просмотр."))
            self._finish_snapshot()

    @Slot()
    def _page_initialized(self):
        self._page_ready = True
        if self._appearance:
            self._bridge.appearance.emit(*self._appearance)
        if self._orbit:
            self._view.page().runJavaScript("window.orbitPreview=true")
        if self._pending:
            self._bridge.model.emit(self._generation, self._pending)
            self._pending = ""

    @Slot(int, str, object, str)
    def _loaded(self, generation, encoded, source, error):
        if generation != self._generation:
            return
        if error:
            self.status.setText(error)
            self._finish_snapshot()
            return
        self._source = source[:3]
        model_file = source[3]
        self._model_bytes = source[4]
        root = self._assets.map_root
        if model_file is not None and root is not None and self._allow_texture_edit:
            try:
                resolved = model_file.resolve()
                if resolved.is_relative_to(root.resolve()):
                    self._model_file = resolved
            except OSError:
                pass
        self.edit_textures.setEnabled(
            self._allow_texture_edit and self._can_edit_textures()
            and (self._model_file is not None
                 or (self._assets.map_root is not None and self._model_bytes is not None)))
        if self._page_ready:
            self._bridge.model.emit(generation, encoded)
        else:
            self._pending = encoded

    @Slot(int, list, list)
    def _parsed(self, generation, animations, textures):
        if generation != self._generation or self._source is None:
            return
        self.animations.blockSignals(True)
        for name in animations:
            self.animations.addItem(name)
        initial = initial_sequence(animations, self._animation)
        if animations:
            self.animations.setCurrentIndex(initial)
        else:
            self.animations.addItem(tr("Без анимации"))
        self.animations.blockSignals(False)
        self.animations.setEnabled(bool(animations))
        self.play.setEnabled(bool(animations))
        self.reset.setEnabled(True)
        # Loading-screen templates often expose their final assembled image
        # as the last frame of a single Birth sequence. Starting halfway
        # through it makes the file-browser preview look like broken tiles.
        static_birth = (len(animations) == 1
                        and animation_tags(animations[0]) == frozenset({"birth"}))
        self.play.setChecked(static_birth)
        if animations:
            self._bridge.animation.emit(initial)
        if self._snapshot or not animations:
            self._bridge.playing.emit(False)
        paths = list(dict.fromkeys(path for path in textures if isinstance(path, str)))
        self._texture_paths = paths
        self.texture_list.clear()
        for path in paths:
            item = QListWidgetItem(path)
            item.setToolTip(texture_tooltip(path))
            self.texture_list.addItem(item)
            self._texture_icons[path] = item
        self._textures_pending = len(paths)
        self._textures_missing = 0
        self.status.setText(tr("Загрузка текстур…") if paths else self._help())
        if paths:
            job = _TextureLoad(self._assets, paths, self._source, generation, self._stop)
            job.result.texture.connect(self._texture)
            QThreadPool.globalInstance().start(job)
        elif self._snapshot:
            self._bridge.capture.emit(generation)

    @Slot(int, str, str)
    def _texture(self, generation, path, encoded):
        if generation != self._generation or self._source is None:
            return
        self._bridge.texture.emit(generation, path, encoded)
        if not self._snapshot and path in self._texture_icons:
            self._texture_icons[path].setToolTip(texture_tooltip(path, encoded))
        self._textures_pending -= 1
        self._textures_missing += not bool(encoded)
        if not self._textures_pending:
            message = self._help()
            if self._textures_missing:
                message += "\n" + tr("Текстуры не найдены или не прочитаны: {count}.",
                                     count=self._textures_missing)
            self.status.setText(message)
            if self._snapshot:
                self._bridge.capture.emit(generation)

    def _assign_texture(self):
        row = self.texture_list.currentRow()
        if row < 0 or row >= len(self._texture_paths):
            return
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Выбрать текстуру"), "",
            tr("Текстуры (*.blp *.dds *.tga *.png *.jpg *.jpeg *.bmp);;Все файлы (*)"))
        if not path:
            return
        try:
            data = _read(Path(path))
            encoded = _texture_png(data)
            texture_path = self._texture_paths[row]
            self._bridge.texture.emit(self._generation, texture_path, encoded)
            self.texture_list.item(row).setText(f"{texture_path}  ←  {Path(path).name}")
            self.texture_list.item(row).setToolTip(texture_tooltip(path, encoded))
        except Exception as exc:
            self.status.setText(tr("Не удалось загрузить текстуру: {error}", error=str(exc)))

    @Slot(int, str, str)
    def _reset_texture_loaded(self, generation, path, encoded):
        if generation == self._generation:
            self._bridge.texture.emit(generation, path, encoded)
            item = self._texture_icons.get(path)
            if item is not None:
                item.setToolTip(texture_tooltip(path, encoded))

    def _reset_texture(self):
        row = self.texture_list.currentRow()
        if row < 0 or row >= len(self._texture_paths) or not self._source:
            return
        path = self._texture_paths[row]
        job = _TextureLoad(self._assets, [path], self._source, self._generation, self._stop)
        job.result.texture.connect(self._reset_texture_loaded)
        QThreadPool.globalInstance().start(job)
        self.texture_list.item(row).setText(path)
        self.texture_list.item(row).setToolTip(texture_tooltip(path))

    def _edit_texture_paths(self):
        from core.map_file_import import AssetChanges, asset_name
        from ui.model_texture_editor import ModelTextureEditor

        path = self._model_file
        copy_only = path is None
        if self._source is None or not self._can_edit_textures():
            return
        if path is None and (self._assets.map_root is None or self._model_bytes is None):
            return
        if path is None:
            from pathlib import PurePosixPath
            path = Path(*PurePosixPath(self._model_value.replace("\\", "/")).parts)
        try:
            dialog = ModelTextureEditor(path, self._assets, self._source, self,
                                        can_save=self._can_edit_textures,
                                        model_data=self._model_bytes if copy_only else None,
                                        map_root=self._assets.map_root)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("Текстуры модели"), str(exc))
            return
        try:
            dialog.exec()
            if dialog.changed:
                self.model_saved.emit(AssetChanges(added=(
                    asset_name(path, self._assets.map_root.resolve()),)))
                animation = self.animations.currentText()
                self.load(str(path), animation=animation)
            elif dialog.copy_created:
                changes = AssetChanges(added=(dialog.copy_created,))
                self.model_saved.emit(changes)
                self.model_copied.emit(dialog.copy_created, changes)
                animation = self.animations.currentText()
                self.load(dialog.copy_created, animation=animation)
        finally:
            dialog.deleteLater()

    @staticmethod
    def _help():
        return tr("Перетащите для вращения. Колесо меняет масштаб.")

    @Slot(int)
    def _failed(self, generation):
        if generation == self._generation:
            self._stop.set()
            self._source = None
            self.status.setText(tr("Не удалось отобразить модель. Проверьте файл и поддержку WebGL."))
            self.animations.setEnabled(False)
            self.play.setEnabled(False)
            self.reset.setEnabled(False)
            self._finish_snapshot()

    @Slot(int, str)
    def _captured(self, generation, encoded):
        if generation == self._generation:
            self._finish_snapshot(encoded)

    def _finish_snapshot(self, encoded=""):
        if self._snapshot:
            self._snapshot = False
            self.snapshot_ready.emit(encoded)

    @Slot(int)
    def _select_animation(self, index):
        if index >= 0 and self.animations.isEnabled():
            self._bridge.animation.emit(index)

    @Slot(bool)
    def _toggle_pause(self, paused):
        self.play.setText(tr("Воспроизвести") if paused else tr("Пауза"))
        self._bridge.playing.emit(not paused)
