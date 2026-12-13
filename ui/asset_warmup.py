"""Prepare the resource data in game-first order, off the GUI thread."""
import logging
import os
from contextlib import closing
from itertools import zip_longest
from pathlib import Path
import sqlite3
from threading import Event

from PySide6.QtCore import QRunnable

from ui.model_preview import MODEL_EXTS, TEXTURE_EXTS, _internal_path
from utils.asset_cache import prepared_icon
from utils.model_textures import ModelTextureData

_LOG = logging.getLogger(__name__)


def _is_game_icon(path):
    parts = path.casefold().split("/")
    return (parts[-1].startswith(("btn", "disbtn", "pas", "dispas", "atc", "upg"))
            or any("commandbuttons" in part or part.startswith("passivebutton")
                   for part in parts[:-1]))


def _object_assets(db_path):
    assets = {"model": {}, "image": {}}
    try:
        uri = Path(db_path).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
            rows = db.execute(
                "SELECT DISTINCT asset_type, asset_path FROM map_asset_edge "
                "WHERE asset_type IN ('model', 'image')")
            for kind, value in rows:
                path = _internal_path(value)
                if path is not None:
                    assets[kind][path.as_posix().casefold()] = path.as_posix()
    except sqlite3.Error:
        _LOG.debug("Object asset references unavailable for preload", exc_info=True)
    return assets


class AssetWarmup(QRunnable):
    def __init__(self, assets, db_path):
        super().__init__()
        self.assets = assets
        self.db_path = db_path
        self.stop = Event()

    def _icon(self, value, *, game):
        try:
            data = (self.assets.texture(value, (None, None, None), self.stop, game_only=True)
                    if game else Path(value).read_bytes())
            if data and not self.stop.is_set():
                prepared_icon(data)
                return True
        except (OSError, ValueError, RuntimeError):
            pass
        return False

    def _model(self, value, *, game, seen_textures):
        try:
            data, *source = self.assets.model(str(value), self.stop, game_only=game)
        except (OSError, ValueError, RuntimeError):
            return False
        if self.stop.is_set():
            return False
        try:
            paths = (slot.path for slot in ModelTextureData(data).slots if slot.path)
            for path in paths:
                if self.stop.is_set():
                    break
                key = path.replace("\\", "/").casefold(), tuple(source)
                if key in seen_textures:
                    continue
                seen_textures.add(key)
                try:
                    texture = self.assets.texture(path, source, self.stop, game_only=game)
                    if texture and not self.stop.is_set():
                        self.assets.encode_texture(texture)
                except (OSError, ValueError, RuntimeError):
                    continue
        except (ValueError, RuntimeError):
            # The browser may still render models with texture blocks our
            # model editor does not understand. The model bytes remain cached.
            pass
        return True

    def _prepare(self, models, icons, *, game):
        counts = [0, 0]
        seen_textures = set()
        for model, icon in zip_longest(models, icons):
            if self.stop.is_set():
                break
            if model:
                counts[0] += self._model(model, game=game, seen_textures=seen_textures)
            if icon and not self.stop.is_set():
                counts[1] += self._icon(icon, game=game)
        if not self.stop.is_set():
            _LOG.info("Asset preload (%s): %d models, %d icons",
                      "game" if game else "map", *counts)

    def run(self):
        try:
            self._run()
        except Exception:
            _LOG.exception("Asset preload failed")

    def _run(self):
        refs = _object_assets(self.db_path)
        game_catalog = self.assets.game_inventory(self.stop)
        if self.stop.is_set():
            return
        if not self.assets.game_prepared and (self.assets.archives or self.assets.loose):
            game_models = dict.fromkeys(path for path in game_catalog.values()
                                       if path.casefold().endswith(MODEL_EXTS))
            game_icons = dict.fromkeys(path for path in game_catalog.values()
                                      if path.casefold().endswith(TEXTURE_EXTS) and _is_game_icon(path))
            # Reference data also covers archive members omitted from listfile.
            game_models.update(dict.fromkeys(path for key, path in refs["model"].items()
                                            if key not in game_catalog
                                            and not key.startswith("war3mapimported/")))
            game_icons.update(dict.fromkeys(path for key, path in refs["image"].items()
                                           if not key.startswith("war3mapimported/")
                                           and (key not in game_catalog or not _is_game_icon(key))))
            self._prepare(game_models, game_icons, game=True)
            self.assets.game_prepared = not self.stop.is_set()
        if self.stop.is_set() or self.assets.map_root is None:
            return
        models, icons = [], []
        for folder, _, files in os.walk(self.assets.map_root):
            if self.stop.is_set():
                return
            for name in files:
                key = name.casefold()
                if key.endswith(MODEL_EXTS):
                    models.append(Path(folder) / name)
                elif key.endswith(TEXTURE_EXTS):
                    icons.append(Path(folder) / name)
        self._prepare(models, icons, game=False)
