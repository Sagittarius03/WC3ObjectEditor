# map_db.py
"""
map_db.py — сессия карты.

Принципы:
  • war3map.db ВСЕГДА пишется в архив при save() и содержит актуальное
    состояние всех объектов.
  • При открытии карта — источник истины. Но чтобы:
      – не терять правки, сделанные только в нашей БД (notes,
        folder_path и т.п.), которые не отражаются в w3x;
      – не перечитывать w3x при каждом открытии без нужды, —
    в map_config хранятся sha256-хэши всех w3x-файлов на момент
    последнего save().
      – хэши совпали  → war3map.db из архива актуальна, НЕ перечитываем
        w3x (быстро, правки сохраняются);
      – хэши не совпали / их нет → w3x менялись извне (World Editor)
        или это первое открытие → перечитываем объектные данные
        из w3x и восстанавливаем наши folder_path/даты.
  • extracted/ используется только как scratch: при force_reimport=True
    он полностью пересоздаётся из архива. Никакого состояния,
    критичного для работы, в work/ нет — всё восстанавливается из
    архива карты (w3x + war3map.db).
"""
from __future__ import annotations
import contextlib
import hashlib
import io
import json
import logging
import os
import shutil
import sqlite3
import struct
from zipfile import BadZipFile, ZipFile
from zlib import crc32
from datetime import datetime
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory

from utils.file_access import replace_file
from .mpq import MPQ, open_mpyq_archive, repack, _write_imp
from importers.init_db import init_db, SCHEMA_VERSION
from .object_db import EDITABLE_KINDS
import core.map_to_db as map_to_db
import core.db_to_map as db_to_map


DB_IN_MAP = "war3map.db"
REQUIRED_SCHEMA_VERSION = SCHEMA_VERSION

#: Файлы, чьё изменение (в World Editor или иначе) требует перечитать
#: объектные данные из карты. war3map.wts важен для TRIGSTR-резолва,
#: поэтому тоже включён.
W3X_NAMES = [
    "war3map.w3i",
    "war3map.wts",
] + [f"war3map.{k}" for k in
     ("w3u", "w3t", "w3b", "w3d", "w3a", "w3h", "w3q")]

TEMPLATE_TABLES = [
    "category", "type", "metadata",
    "field_choice", "editor_spec", "effect_field_metadata",
] + list(EDITABLE_KINDS) + ["misc"]

MIN_METADATA_ROWS = 100

HASH_KEY_PREFIX = "_hash_"
# Bump the key when template synchronization behavior changes. Old map DBs
# with a matching file hash may still have incomplete object-table schemas.
TEMPLATE_HASH_KEY = "_template_db_sha256_v2"


def work_dir_for(map_path: Path) -> Path:
    return map_path.with_name(map_path.stem + ".work")


def _sync_player_header(archive: Path, w3i: Path) -> None:
    """Refresh the existing HM3W lobby metadata, preserving the name and MPQ."""
    with archive.open("r+b") as stream:
        header = stream.read(512)
        if len(header) != 512 or not header.startswith(b"HM3W"):
            return
        end = header.find(b"\0", 8)
        if end < 0 or end + 9 > len(header):
            return
        parsed = map_to_db.parse_w3i(w3i.read_bytes(), map_to_db.WtsResolver())
        flags = parsed["info"]["flags"]
        if flags is None:
            return
        stream.seek(end + 1)
        stream.write(struct.pack("<II", flags, len(parsed["players"])))


def find_template_db() -> Path | None:
    here = Path(__file__).resolve().parent
    candidates = [
        here.parent / "wc3_metadata.db",
        here / "wc3_metadata.db",
        Path.cwd() / "wc3_metadata.db",
    ]
    for c in candidates:
        if c.is_file():
            return c
    return None


class MapSession:
    def __init__(self, map_path, *, work_dir=None):
        self.map_path = Path(map_path).resolve()
        if not self.map_path.is_file():
            raise FileNotFoundError(f"Карта не найдена: {self.map_path}")
        self.work_dir = (Path(work_dir).resolve() if work_dir
                         else work_dir_for(self.map_path))
        self.extracted_dir = self.work_dir / "extracted"
        self.db_path = self.extracted_dir / DB_IN_MAP
        self.log_path: Path | None = None
        self.created_db = False
        self._terrain_changes: set[str] = set()
        self._imports_changed = False
        self._deleted_imports: set[str] = set()
        self._external_imports: set[str] = set()
        self._logger: logging.Logger | None = None
        self._source_snapshot = self.work_dir / "_opened_map_snapshot" / self.map_path.name
        self._source_signature = None
        self._open_cache = self.work_dir / "open-cache-v1.zip"

    def __enter__(self):
        self.open()
        return self

    def __exit__(self, *exc):
        return None

    # ══════════════════════════════════════════════════════
    #  ХЭШИ W3X (детектор «карта менялась извне»)
    # ══════════════════════════════════════════════════════

    def _file_hashes(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for name in W3X_NAMES:
            p = self.extracted_dir / name
            if p.is_file():
                try:
                    out[name] = hashlib.sha256(
                        p.read_bytes()).hexdigest()
                except OSError:
                    out[name] = ""
            else:
                out[name] = ""
        return out

    def _store_hashes(self) -> None:
        """Сохранить sha256 текущих w3x в map_config."""
        if not self.db_path.is_file():
            return
        hashes = self._file_hashes()
        try:
            db = sqlite3.connect(str(self.db_path))
            try:
                for name, val in hashes.items():
                    db.execute(
                        "INSERT OR REPLACE INTO map_config "
                        "(key, value) VALUES (?, ?)",
                        (f"{HASH_KEY_PREFIX}{name}", val))
                db.commit()
            finally:
                db.close()
        except sqlite3.Error as e:
            self.log(f"  ! store hashes: {e}")

    def _hashes_match(self) -> bool:
        """Совпадают ли сохранённые в DB хэши с текущими w3x."""
        if not self.db_path.is_file():
            return False
        try:
            db = sqlite3.connect(str(self.db_path))
            try:
                stored = dict(db.execute(
                    "SELECT key, value FROM map_config "
                    "WHERE key LIKE ?", (f"{HASH_KEY_PREFIX}%",)
                ).fetchall())
            finally:
                db.close()
        except sqlite3.Error:
            return False
        if not stored:
            return False
        current = self._file_hashes()
        for name in W3X_NAMES:
            key = f"{HASH_KEY_PREFIX}{name}"
            if stored.get(key, "<missing>") != current[name]:
                return False
        return True

    # ══════════════════════════════════════════════════════
    #  ОТКРЫТИЕ
    # ══════════════════════════════════════════════════════

    def open(self, *, force_reimport: bool = False, use_cache: bool = False) -> None:
        self.work_dir.mkdir(parents=True, exist_ok=True)
        if self.extracted_dir.is_symlink() or self.extracted_dir.is_junction():
            raise ValueError("Рабочий каталог карты не должен быть ссылкой.")
        self.extracted_dir.mkdir(parents=True, exist_ok=True)
        self._setup_logging()
        self.log(f"=== Открытие карты: {self.map_path}")
        self.log(f"Лог: {self.log_path}")

        before = self._archive_signature(self.map_path)
        cache_key = self._open_cache_key() if use_cache and not force_reimport else None
        cached = False
        if cache_key is not None:
            cached = self._restore_open_cache(cache_key)
        if not cached and (force_reimport or use_cache):
            self._clean_dir(self.extracted_dir)
            if any(self.extracted_dir.iterdir()):
                raise OSError(f"Не удалось очистить каталог карты: {self.extracted_dir}")

        extracted_files = None
        if not any(self.extracted_dir.iterdir()):
            self.log("Распаковка карты...")
            with MPQ(self.map_path) as mpq:
                mpq.extract_all(self.extracted_dir, structure=True)
                for name in (*map_to_db.MAP_FILES, "war3map.db", "war3map.wtg",
                             "war3map.wct", "war3map.j", "war3map.imp",
                             "war3mapMisc.txt", "war3mapSkin.txt"):
                    if not (self.extracted_dir / name).is_file():
                        mpq._extract_file_robust(name, self.extracted_dir, verbose=False)
                extracted_files = {
                    name: path if (path := self.extracted_dir / name).is_file() else None
                    for name in map_to_db.MAP_FILES
                }
            self.log("  распаковка завершена")
        else:
            self.log("extracted/ уже существует — переиспользую")

        if not cached and not (self.extracted_dir / "war3map.imp").is_file():
            with MPQ(self.map_path) as mpq:
                mpq._extract_file_robust(
                    "war3map.imp", self.extracted_dir, verbose=False)

        if not self.db_path.exists() and extracted_files is None:
            self.log("war3map.db нет в extracted/ — пробую извлечь "
                     "из архива по имени")
            with MPQ(self.map_path) as mpq:
                p = mpq.extract("war3map.db", self.extracted_dir,
                                verbose=True)
                if p and Path(p).is_file():
                    self.log(f"  war3map.db извлечён: {p}")
                else:
                    self.log("  war3map.db в архиве не найден")

        if cached:
            self.log("Использую подготовленные файлы и БД из кэша открытия.")
        elif self.db_path.exists():
            self.log(f"war3map.db найден: {self.db_path}")
            init_db(str(self.db_path), reset=False,
                    allow_auto_migrate=True)
            self._check_schema()
            if self._template_needs_refresh():
                self.log("игровая база изменилась или metadata неполна — "
                         "обновляю справочные данные из шаблона")
                self._populate_from_template()
            else:
                self.log("справочные данные соответствуют шаблону — "
                         "копирование пропускаю")

            # Решаем: перечитывать объектные данные из карты или нет.
            if self._hashes_match():
                self.log("  w3x не менялись с последнего сохранения — "
                         "использую war3map.db как источник истины")
            else:
                self.log("  w3x изменились (или хэшей нет) — "
                         "перечитываю объектные данные из карты")
                self._reimport_object_data(extracted_files=extracted_files)
                # _reimport_object_data clears map_config while replacing
                # object records. Restore the template stamp so the new
                # reference database is not copied again on every open.
                self._store_template_signature()
        else:
            self.log("war3map.db отсутствует в архиве — создаю + импорт")
            init_db(str(self.db_path), reset=True)
            self._populate_from_template()
            map_to_db.import_map(self.map_path, self.db_path,
                                 self.work_dir, verbose=False, extracted_files=extracted_files)
            self.created_db = True
            self._store_template_signature()
            # Сразу запоминаем хэши, чтобы следующее открытие
            # без внешних правок прошло без reimport.
            self._store_hashes()
            self.log("  импорт завершён, хэши сохранены")

        # Keep a stable copy of the archive as it looked when this editing
        # session finished opening. It lets Save As recover even if another
        # process locks, replaces or damages the original MPQ later.
        self._source_snapshot.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(self.map_path, self._source_snapshot)
        self._source_signature = self._archive_signature(self.map_path)
        if self._source_signature != before:
            raise RuntimeError("Карта изменилась во время открытия. Откройте её повторно.")
        if cache_key is not None and not cached:
            self._save_open_cache(cache_key)

        # Normalize only the extracted copy, before trigger/terrain editors
        # capture their baselines. The source MPQ stays untouched until Save.
        from .placement_script import repair_legacy_placements
        embedded_db = not self.created_db
        if embedded_db and extracted_files is None:
            # Cached and reused workspaces also contain locally generated DBs.
            # Only infer old deletions if the archive itself was saved here.
            try:
                with open_mpyq_archive(self._source_snapshot) as archive:
                    embedded_db = archive.get_hash_table_entry(DB_IN_MAP) is not None
            except (OSError, ValueError, RuntimeError):
                embedded_db = False
        try:
            repaired = repair_legacy_placements(self.extracted_dir, prune=embedded_db)
        except ValueError as exc:
            self.log(f"Автоматическое восстановление расстановки пропущено: {exc}")
        else:
            if repaired:
                self.write_terrain_files(repaired)
                self.log("Синхронизирована расстановка старой версии редактора с игровым JASS.")

    def _open_cache_key(self):
        with self.map_path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        return {"archive": digest, "template": self._template_signature(),
                "schema": REQUIRED_SCHEMA_VERSION, "version": 2}

    def _restore_open_cache(self, key):
        try:
            with ZipFile(self._open_cache) as baseline:
                if json.loads(baseline.comment) != key:
                    return False
                if DB_IN_MAP not in baseline.namelist():
                    return False
                self._restore_cached_files(baseline)
            self._check_schema()
            return True
        except (OSError, ValueError, RuntimeError, KeyError, BadZipFile, sqlite3.Error):
            self._clean_dir(self.extracted_dir)
            if any(self.extracted_dir.iterdir()):
                raise OSError(f"Не удалось очистить повреждённый кэш: {self.extracted_dir}")
            return False

    def _restore_cached_files(self, baseline):
        members = {info.filename: info for info in baseline.infolist()}
        existing = {}
        safe = not self.extracted_dir.is_symlink() and not self.extracted_dir.is_junction()
        for folder, directories, files in os.walk(self.extracted_dir):
            directory = Path(folder)
            if not safe or any((directory / d).is_symlink() or (directory / d).is_junction()
                               for d in directories):
                safe = False
                break
            for name in files:
                path = directory / name
                relative = path.relative_to(self.extracted_dir).as_posix()
                if relative not in members or path.is_symlink():
                    safe = False
                    break
                existing[relative] = path
            if not safe:
                break
        if not safe:
            self._clean_dir(self.extracted_dir)
            if any(self.extracted_dir.iterdir()):
                raise OSError("Не удалось очистить рабочий каталог перед восстановлением кэша.")
            existing.clear()
        restored = 0
        for name, info in members.items():
            path = existing.get(name)
            if path is not None and path.stat().st_size == info.file_size:
                crc = 0
                with path.open("rb") as stream:
                    for block in iter(lambda: stream.read(1024 * 1024), b""):
                        crc = crc32(block, crc)
                if crc == info.CRC:
                    continue
            baseline.extract(info, self.extracted_dir)
            restored += 1
        self.log(f"Кэш открытия: повторно использовано {len(members)-restored} файлов, восстановлено {restored}.")

    def _save_open_cache(self, key):
        try:
            with TemporaryDirectory(prefix="cache-stage-", dir=self.work_dir) as name:
                stage = Path(name) / "baseline.zip"
                with ZipFile(stage, "w", strict_timestamps=False) as baseline:
                    baseline.comment = json.dumps(key).encode("utf-8")
                    for folder, _, files in os.walk(self.extracted_dir):
                        for file in files:
                            path = Path(folder) / file
                            baseline.write(path, path.relative_to(self.extracted_dir))
                stage.replace(self._open_cache)
        except OSError as exc:
            self.log(f"Кэш открытия недоступен: {exc}")

    @staticmethod
    def _archive_signature(path: Path):
        stat = path.stat()
        return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns

    def adopt_saved_path(self, path: Path | str) -> None:
        """Make a successful Save As result the active document path."""
        self.map_path = Path(path).resolve()
        shutil.copy2(self.map_path, self._source_snapshot)
        self._source_signature = self._archive_signature(self.map_path)
        self._deleted_imports.clear()
        self._imports_changed = False

    def register_imports(self, paths, removed=()) -> None:
        new_names = {name.casefold() for name in paths}
        self._deleted_imports = {name for name in self._deleted_imports
                                 if name.casefold() not in new_names}
        self._deleted_imports.update(name for name in removed if name.casefold() not in new_names)
        self._external_imports.update(paths)
        if paths or removed:
            self._external_imports.add("war3map.imp")

    def _clean_dir(self, path: Path) -> None:
        """Полностью очистить каталог (все файлы и подкаталоги)."""
        if path.is_symlink() or path.is_junction():
            raise ValueError("Рабочий каталог карты не должен быть ссылкой.")
        for p in list(path.iterdir()):
            try:
                if p.is_symlink():
                    p.unlink()
                elif p.is_junction():
                    p.rmdir()
                elif p.is_dir():
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    p.unlink()
            except OSError:
                pass

    def _reimport_object_data(self, *, extracted_files=None) -> None:
        """Перечитать map_object/map_object_field/map_info из карты.

        map_to_db.import_map() полностью очищает map_object,
        map_object_field, map_info, map_player, map_force, map_upgrade,
        map_tech, map_random_* и map_config — и заново заполняет их
        из war3map.w3i/w3u/w3t/… в архиве карты.

        НЕ трогает: map_notes, cleanup_whitelist, field_choice,
        editor_spec, map_folder.

        Наши метаданные (folder_path, created_at, updated_at)
        сохраняются через бэкап и восстанавливаются поверх свежих строк.

        После reimport хэши w3x в map_config сброшены — они заново
        запишутся при следующем save().
        """
        backup: dict[tuple[str, str, int], tuple] = {}
        try:
            db = sqlite3.connect(str(self.db_path))
            try:
                for row in db.execute(
                        "SELECT kind, object_id, is_custom, "
                        "folder_path, created_at, updated_at "
                        "FROM map_object").fetchall():
                    backup[(row[0], row[1], int(row[2]))] = (
                        row[3], row[4], row[5])
            finally:
                db.close()
        except sqlite3.Error as e:
            self.log(f"  ! backup folder info: {e}")
            backup = {}

        self.log(f"  перечитываю объектные данные из карты "
                 f"(backup: {len(backup)} строк)")

        reimport_dir = self.work_dir / "_reimport"
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                map_to_db.import_map(
                    self.map_path, self.db_path, reimport_dir,
                    verbose=False, extracted_files=extracted_files)
        except Exception as e:
            if self._logger is not None and buf.getvalue():
                self._logger.info("--- import_map stdout ---")
                self._logger.info(buf.getvalue())
                self._logger.info("--- end import_map stdout ---")
            raise RuntimeError(
                f"Не удалось перечитать объекты из карты: {e}") from e
        finally:
            shutil.rmtree(reimport_dir, ignore_errors=True)

        if self._logger is not None and buf.getvalue():
            self._logger.info("--- import_map stdout ---")
            self._logger.info(buf.getvalue())
            self._logger.info("--- end import_map stdout ---")

        if backup:
            try:
                db = sqlite3.connect(str(self.db_path))
                try:
                    restored = 0
                    for (kind, oid, is_custom), (fp, ca, ua) in backup.items():
                        cur = db.execute(
                            "UPDATE map_object "
                            "SET folder_path=?, created_at=?, "
                            "updated_at=? "
                            "WHERE kind=? AND object_id=? AND is_custom=?",
                            (fp, ca, ua, kind, oid, is_custom))
                        restored += cur.rowcount
                    db.commit()
                finally:
                    db.close()
                self.log(f"  folder_path/даты восстановлены: {restored}")
            except sqlite3.Error as e:
                self.log(f"  ! restore folder info: {e}")

        self.log("  объектные данные перечитаны из карты")

    # ══════════════════════════════════════════════════════
    #  СОХРАНЕНИЕ
    # ══════════════════════════════════════════════════════

    def write_terrain_files(self, changes: dict[str, bytes]) -> None:
        self.write_map_files(changes)

    def write_map_files(self, changes: dict[str, bytes | None], *, update_db=None) -> None:
        """Stage standard map members and roll back the files if the DB update fails."""
        if not changes:
            return
        root = self.extracted_dir.resolve()
        targets = {}
        for name in changes:
            relative = PureWindowsPath(name)
            target = (root / Path(*relative.parts)).resolve()
            if relative.anchor or not target.is_relative_to(root) or target == root:
                raise ValueError(f"Некорректный путь файла карты: {name}")
            targets[name] = target

        with TemporaryDirectory(dir=self.work_dir) as temp:
            stage = Path(temp)
            originals = {}
            for index, (name, target) in enumerate(targets.items()):
                if target.exists():
                    backup = stage / f"{index}.original"
                    shutil.copyfile(target, backup)
                    originals[name] = backup
                if changes[name] is not None:
                    (stage / str(index)).write_bytes(changes[name])
            installed = []
            try:
                for index, (name, target) in enumerate(targets.items()):
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if changes[name] is None:
                        target.unlink(missing_ok=True)
                    else:
                        os.replace(stage / str(index), target)
                    installed.append(name)
                if update_db:
                    update_db()
            except Exception:
                for name in reversed(installed):
                    if name in originals:
                        os.replace(originals[name], targets[name])
                    else:
                        targets[name].unlink()
                raise
        for name, data in changes.items():
            relative = "/".join(PureWindowsPath(name).parts)
            if data is None:
                self._terrain_changes.discard(relative)
                self._deleted_imports.add(relative)
            else:
                self._terrain_changes.add(relative)
                self._deleted_imports.discard(relative)

    def _normalize_loading_screen_assets(self) -> int:
        """Put custom-screen textures at the exact paths recorded by its MDX."""
        try:
            with sqlite3.connect(str(self.db_path)) as db:
                row = db.execute(
                    "SELECT loading_screen_background, loading_screen_path "
                    "FROM map_info WHERE pk=1").fetchone()
            if not row or row[0] not in (-1, 0xFFFFFFFF) or not row[1]:
                # Reconcile against the archive W3I too: some older releases
                # carried a stale embedded editor DB while W3I still selected
                # an imported loading model.
                w3i = self.extracted_dir / "war3map.w3i"
                if not w3i.is_file():
                    return 0
                from .map_to_db import WtsResolver, parse_w3i, parse_wts
                wts_path = self.extracted_dir / "war3map.wts"
                wts = parse_wts(wts_path.read_bytes()) if wts_path.is_file() else {}
                info = parse_w3i(w3i.read_bytes(), WtsResolver(wts))["info"]
                row = (info.get("loading_screen_background"),
                       info.get("loading_screen_path"))
            if not row or row[0] not in (-1, 0xFFFFFFFF) or not row[1]:
                return 0
            from .loading_screen import (
                _mdx_chunks, _restore_template_sequences, _texture_paths)
            model_rel = PureWindowsPath(str(row[1]).replace("/", "\\"))
            if model_rel.is_absolute() or ".." in model_rel.parts:
                return 0
            model = self.extracted_dir.joinpath(*model_rel.parts)
            if not model.is_file():
                return 0
            model_bytes = model.read_bytes()
            restored_model = _restore_template_sequences(model_bytes, str(row[1]))
            if restored_model != model_bytes:
                model.write_bytes(restored_model)
                self._terrain_changes.add(model_rel.as_posix())
                self.log("  восстановлен диапазон анимации модели экрана загрузки")
            moved = 0
            for value in _texture_paths(_mdx_chunks(model.read_bytes())):
                rel = PureWindowsPath(value.replace("/", "\\"))
                if rel.is_absolute() or ".." in rel.parts:
                    continue
                target = self.extracted_dir.joinpath(*rel.parts)
                if target.is_file():
                    from .loading_screen import _normalize_generated_blp
                    texture_bytes = target.read_bytes()
                    normalized_texture = _normalize_generated_blp(texture_bytes, rel.as_posix())
                    if normalized_texture != texture_bytes:
                        target.write_bytes(normalized_texture)
                        self._terrain_changes.add(rel.as_posix())
                        self.log(f"  нормализована текстура экрана загрузки: {rel.name}")
                    continue
                # Older saves flattened imported texture paths to the map root,
                # while the MDX keeps its explicit war3mapImported\\texture path.
                if rel.parts and rel.parts[0].casefold() == "war3mapimported":
                    flattened = self.extracted_dir / Path(*rel.parts[1:])
                    if flattened.is_file():
                        target.parent.mkdir(parents=True, exist_ok=True)
                        flattened.replace(target)
                        from .loading_screen import _normalize_generated_blp
                        texture_bytes = target.read_bytes()
                        normalized_texture = _normalize_generated_blp(
                            texture_bytes, rel.as_posix())
                        if normalized_texture != texture_bytes:
                            target.write_bytes(normalized_texture)
                        self._terrain_changes.add(rel.as_posix())
                        moved += 1
            if moved:
                self.log(f"  исправлены пути текстур экрана загрузки: {moved}")
            return moved
        except Exception as exc:
            self.log(f"  ! не удалось нормализовать текстуры экрана загрузки: {exc}")
            return 0

    def _clear_missing_loading_screen(self) -> bool:
        """Fall back to Warcraft's standard screen if its custom assets were deleted."""
        try:
            with sqlite3.connect(str(self.db_path)) as db:
                row = db.execute(
                    "SELECT loading_screen_background, loading_screen_path "
                    "FROM map_info WHERE pk=1").fetchone()
                if not row or row[0] not in (-1, 0xFFFFFFFF):
                    w3i = self.extracted_dir / "war3map.w3i"
                    if not w3i.is_file():
                        return False
                    from .map_to_db import WtsResolver, parse_w3i, parse_wts
                    wts_path = self.extracted_dir / "war3map.wts"
                    wts = parse_wts(wts_path.read_bytes()) if wts_path.is_file() else {}
                    info = parse_w3i(w3i.read_bytes(), WtsResolver(wts))["info"]
                    row = (info.get("loading_screen_background"),
                           info.get("loading_screen_path"))
                if not row or row[0] not in (-1, 0xFFFFFFFF):
                    return False
                model_name = str(row[1] or "").strip()
                if not model_name:
                    return False

                def local_path(value: str) -> Path | None:
                    rel = PureWindowsPath(value.replace("/", "\\"))
                    if rel.is_absolute() or ".." in rel.parts or ":" in value:
                        return None
                    return self.extracted_dir.joinpath(*rel.parts)

                model_path = local_path(model_name)
                missing = ([model_name]
                           if model_path is None or not model_path.is_file() else [])
                if model_path is not None and model_path.is_file():
                    try:
                        from .loading_screen import _mdx_chunks, _texture_paths
                        textures = _texture_paths(_mdx_chunks(model_path.read_bytes()))
                        missing.extend(
                            name for name in textures
                            if (path := local_path(name)) is None or not path.is_file())
                    except Exception as exc:
                        self.log(f"  ! не удалось проверить ресурсы экрана загрузки: {exc}")
                        missing.append(model_name)
                if not missing:
                    return False
                db.execute(
                    "UPDATE map_info SET loading_screen_background=1, "
                    "loading_screen_path='' WHERE pk=1")
                self.log(
                    "  пользовательские ресурсы экрана загрузки удалены "
                    f"({', '.join(missing[:3])}); включён стандартный экран")
                return True
        except sqlite3.Error as exc:
            self.log(f"  ! не удалось проверить экран загрузки: {exc}")
        return False

    def save_triggers(self, files: dict[str, bytes]) -> bool:
        """Commit only the editor sources and game script, preserving unrelated work."""
        if set(files) not in ({"war3map.j"}, {"war3map.j", "war3map.wct", "war3map.wtg"}):
            raise ValueError("Неполный набор файлов триггеров.")
        original = self.map_path
        signature = self._source_signature
        if not signature or self._archive_signature(original) != signature:
            raise RuntimeError("Карта изменилась после открытия. Изменения не записаны.")
        # Older versions may have saved only the workspace. Compare with
        # the archive even when the editor buffers have not changed.
        try:
            with open_mpyq_archive(original) as mpq:
                if all(mpq.read_file(name) == data for name, data in files.items()):
                    return False
        except (OSError, ValueError, RuntimeError, NotImplementedError, KeyError):
            # The regular writer also handles archives unsupported by mpyq.
            pass
        # The archive and its backup must be replaced on their own volume.
        with TemporaryDirectory(dir=original.parent, prefix="wc3_triggers_",
                                ignore_cleanup_errors=True) as tmp, TemporaryDirectory(
                dir=self._source_snapshot.parent, ignore_cleanup_errors=True) as snapshot_tmp:
            staging = Path(tmp)
            inputs = staging / "files"
            inputs.mkdir()
            for name, data in files.items():
                (inputs / name).write_bytes(data)
            staged = staging / original.name
            # repack reads each updated member back and compares it byte for byte.
            repack(original, inputs, staged, also_add=files, update_imp=False,
                   drop_missing=False, allow_no_listfile=True, verbose=False)
            backup = staging / (original.name + ".bak")
            shutil.copy2(original, backup)
            snapshot = Path(snapshot_tmp) / "new"
            previous = Path(snapshot_tmp) / "previous"
            shutil.copy2(staged, snapshot)
            new_signature = self._archive_signature(staged)
            if self._archive_signature(original) != signature:
                raise RuntimeError("Карта изменилась во время записи триггеров.")
            replace_file(backup, original.with_name(backup.name))
            replace_file(self._source_snapshot, previous)
            try:
                replace_file(snapshot, self._source_snapshot)
                replace_file(staged, original)
            except OSError:
                replace_file(previous, self._source_snapshot)
                raise
            self._source_signature = new_signature
        return True

    def save(self, *, in_place=True, out_path=None, only=None, prepare_test=None) -> Path:
        """
        Сохранить карту.

        В архив записываются только выбранные форматы. Не выбранные файлы
        остаются в исходном распакованном архиве без изменений.

        В map_config сохраняются sha256-хэши записанных w3x — на
        следующем open по ним поймём, менялась ли карта извне.
        """
        if prepare_test is not None and in_place:
            raise ValueError("Тестовая сборка должна записываться в отдельный файл.")
        if in_place:
            target = self.map_path
        else:
            target = (Path(out_path).resolve() if out_path
                      else self.map_path.with_name(
                          f"{self.map_path.stem}_patched"
                          f"{self.map_path.suffix}"))
        if not in_place and target == self.map_path:
            raise ValueError("Для «Сохранить как» выберите путь, отличный от исходной карты.")
        if in_place:
            try:
                current_signature = self._archive_signature(self.map_path)
            except OSError as exc:
                raise RuntimeError(
                    f"Исходная карта недоступна для записи: {exc}. "
                    "Можно сохранить текущую работу как отдельную карту.") from exc
            if self._source_signature and current_signature != self._source_signature:
                raise RuntimeError(
                    "Исходный MPQ-файл изменился после открытия или занят другой "
                    "программой. Исходная карта оставлена без изменений; "
                    "сохраните текущую работу как отдельный файл.")
        note = f" (форматы: {', '.join(sorted(only))})" if only else ""
        self.log(f"Сохранение → {target}{note}")

        try:
            db = sqlite3.connect(str(self.db_path))
            db.execute("UPDATE map_info SET exported_at=datetime('now') "
                       "WHERE pk=1")
            db.commit()
            db.close()
        except sqlite3.Error as e:
            self.log(f"  ! exported_at: {e}")

        # Обновляем только выбранные форматы, остальные оставляем как есть.
        written = db_to_map.build_files(self.db_path, self.extracted_dir,
                                        only=only)
        # Resolve the test lobby after the current database has produced W3I.
        # Keep the test-only files outside extracted/ and its persistent hashes.
        overrides = prepare_test() if prepare_test is not None else {}
        self.log(f"  записано файлов: {len(written)}")
        for p in written:
            try:
                self.log(f"    + {p.name}  ({p.stat().st_size} байт)")
            except OSError:
                pass

        # Хэши — по записанным w3x в extracted/. Кладём их в DB
        # ДО repack, чтобы они попали в архив.
        self._store_hashes()
        self.log("  хэши w3x сохранены в map_config")

        archive_entries = MPQ(self._source_snapshot).listfile(
            verbose=False, refresh=True)
        unlisted_archive = not archive_entries
        if unlisted_archive and not self._imports_changed:
            self.log("  (listfile) отсутствует — исходный war3map.imp "
                     "оставлен без изменений")
        else:
            _write_imp(self.extracted_dir)
            self.log("  war3map.imp пересобран")

        # ⚠ war3map.db ВСЕГДА добавляем в архив.
        also_add = {"war3map.db"}
        if not unlisted_archive or self._imports_changed or self._external_imports:
            also_add.add("war3map.imp")
        also_add.update(name for name in self._external_imports
                        if self.extracted_dir.joinpath(*PureWindowsPath(name).parts).is_file())
        also_add |= {p.name for p in written}
        scripts = [name for name in ("war3map.wtg", "war3map.wct", "war3map.j")
                   if (self.extracted_dir / name).is_file()]
        # Verify every file that this save intends to update, including the
        # object files rebuilt from SQLite (w3u/w3t/...). This catches a
        # partial MPQ batch before the test map is launched.
        changed_files = {
            name for name in self._terrain_changes
            if self.extracted_dir.joinpath(
                *PureWindowsPath(name.replace("/", "\\")).parts).is_file()
        }
        edited = set(scripts) | changed_files | {p.name for p in written} | set(overrides)
        also_add.update(edited)
        self.log(f"  repack (also_add: {sorted(also_add)})")
        stage_target = (self.work_dir / "_save_stage" / target.name) if in_place else target
        stage_target.parent.mkdir(parents=True, exist_ok=True)
        stage_target.unlink(missing_ok=True)
        archive_source = self._source_snapshot
        try:
            repack(archive_source, self.extracted_dir, stage_target,
                   also_add=also_add, verbose=True,
                   source_overrides=overrides,
                   update_imp=not unlisted_archive,
                   drop_missing=not unlisted_archive,
                   also_delete=self._deleted_imports,
                   allow_no_listfile=unlisted_archive)
            if "war3map.w3i" in edited:
                _sync_player_header(stage_target, overrides.get(
                    "war3map.w3i", self.extracted_dir / "war3map.w3i"))
        except Exception:
            if not in_place:
                stage_target.unlink(missing_ok=True)
            raise
        self.log(f"  repack завершён → {stage_target}")

        try:
            verify_dir = self.work_dir / "_verify_extract"
            try:
                shutil.rmtree(verify_dir, ignore_errors=True)
            except OSError:
                pass
            verify_dir.mkdir(parents=True, exist_ok=True)

            extract_ok: dict[str, bool] = {}
            with MPQ(stage_target) as mpq:
                required = {"war3map.w3i", "war3map.w3e", "war3map.db"}
                for name in sorted(required | edited):
                    p = mpq.extract(name.replace("/", chr(92)), verify_dir, verbose=False)
                    extract_ok[name] = bool(p and p.is_file())
                    if extract_ok[name] and name in edited:
                        expected = overrides.get(name, self.extracted_dir / name)
                        extract_ok[name] = p.read_bytes() == expected.read_bytes()

            try:
                shutil.rmtree(verify_dir, ignore_errors=True)
            except OSError:
                pass

            missing_extract = [n for n, ok in extract_ok.items() if not ok]
            if missing_extract:
                msg = (f"После repack не удалось извлечь из архива: "
                       f"{missing_extract}. Файл: {target}. "
                       f"Возможно, MPQEditor.exe заблокирован.")
                self.log(f"  ! ВНИМАНИЕ: {msg}")
                raise RuntimeError(msg)
            self.log(f"  проверка архива: {list(extract_ok)}")
        except RuntimeError:
            raise
        except Exception as e:
            self.log(f"  ! проверка extract не удалась: {e}")
            raise RuntimeError(f"Не удалось проверить собранный MPQ-файл: {e}") from e

        if in_place:
            try:
                if self._archive_signature(self.map_path) != self._source_signature:
                    raise RuntimeError(
                        "Исходный MPQ-файл изменился во время сохранения. "
                        "Готовая версия оставлена в рабочей папке; исходная карта "
                        "не заменена. Сохраните работу как отдельный файл.")
                backup = self.map_path.with_name(self.map_path.name + ".bak")
                backup_stage = self.work_dir / "_save_stage" / (self.map_path.name + ".bak")
                shutil.copy2(self.map_path, backup_stage)
                os.replace(backup_stage, backup)
                os.replace(stage_target, self.map_path)
            except OSError as exc:
                raise RuntimeError(
                    f"Не удалось безопасно заменить исходный MPQ-файл: {exc}. "
                    "Готовая версия сохранена в рабочей папке; исходная карта "
                    "не повреждена. Сохраните работу как отдельный файл.") from exc
            self._source_signature = self._archive_signature(self.map_path)
            shutil.copy2(self.map_path, self._source_snapshot)
            self._deleted_imports.clear()
            self._imports_changed = False
            target = self.map_path
        else:
            target = stage_target

        return target

    def cleanup(self, *, keep_extracted: bool = False) -> None:
        # Close the per-session log handle before deleting the work tree.
        # On Windows an open FileHandler keeps logs/ (and thus the whole
        # directory) locked even after the database connection is closed.
        if self._logger is not None:
            for handler in list(self._logger.handlers):
                self._logger.removeHandler(handler)
                try:
                    handler.flush()
                finally:
                    handler.close()
            self._logger = None
        if not self.work_dir.exists():
            return

        def remove_readonly(func, path, _exc_info):
            os.chmod(path, 0o700)
            func(path)

        # A draft is the only copy of edits that failed to compile. Keep it
        # across close/reopen, even if the extracted cache has to be discarded.
        retained = {self._open_cache, self.work_dir / "trigger-draft.json",
                    self.work_dir / "trigger-block-backups.json"}
        if any(path.is_file() for path in retained):
            for child in self.work_dir.iterdir():
                if child in retained or (keep_extracted and child == self.extracted_dir):
                    continue
                if child.is_dir():
                    shutil.rmtree(child, onerror=remove_readonly)
                else:
                    child.unlink()
            return
        shutil.rmtree(self.work_dir, onerror=remove_readonly)
        if self.work_dir.exists():
            raise OSError(f"Не удалось полностью удалить рабочую папку: {self.work_dir}")

    def log(self, msg: str) -> None:
        if self._logger is not None:
            self._logger.info(msg)
        print(msg)

    def _setup_logging(self) -> None:
        log_dir = self.work_dir / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.log_path = log_dir / f"{self.map_path.stem}_{ts}.log"
        logger = logging.getLogger(f"mapsession_{id(self)}")
        logger.setLevel(logging.DEBUG)
        for h in list(logger.handlers):
            logger.removeHandler(h)
            try:
                h.close()
            except Exception:
                pass
        fh = logging.FileHandler(self.log_path, encoding="utf-8")
        fh.setFormatter(logging.Formatter(
            "%(asctime)s [%(levelname)s] %(message)s"))
        logger.addHandler(fh)
        self._logger = logger

    def _check_schema(self) -> None:
        db = sqlite3.connect(str(self.db_path))
        v = db.execute("PRAGMA user_version").fetchone()[0]
        db.close()
        if v < REQUIRED_SCHEMA_VERSION:
            raise RuntimeError(
                f"Схема v{v} < v{REQUIRED_SCHEMA_VERSION}. "
                f"Пересоздайте БД (force_reimport=True).")

    def _metadata_is_empty(self) -> bool:
        try:
            db = sqlite3.connect(str(self.db_path))
            try:
                n = db.execute(
                    "SELECT COUNT(*) FROM metadata").fetchone()[0]
                if n < MIN_METADATA_ROWS:
                    return True
                try:
                    null_n = db.execute(
                        "SELECT COUNT(*) FROM metadata "
                        "WHERE type_id IS NULL"
                    ).fetchone()[0]
                except sqlite3.Error:
                    null_n = 0
                if null_n > n * 0.5:
                    self.log(
                        f"  metadata: {null_n}/{n} строк с NULL type_id "
                        f"— перезаливаю из шаблона")
                    return True
                return False
            finally:
                db.close()
        except sqlite3.Error:
            return True

    def _template_signature(self) -> str | None:
        template = find_template_db()
        if template is None or not template.is_file():
            return None
        digest = hashlib.sha256()
        try:
            with template.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
        except OSError as exc:
            self.log(f"  ! не удалось проверить шаблон {template}: {exc}")
            return None
        return digest.hexdigest()

    def _template_needs_refresh(self) -> bool:
        if self._metadata_is_empty():
            return True
        signature = self._template_signature()
        if signature is None:
            return False
        try:
            with contextlib.closing(sqlite3.connect(str(self.db_path))) as db, db:
                row = db.execute(
                    "SELECT value FROM map_config WHERE key=?",
                    (TEMPLATE_HASH_KEY,)).fetchone()
            return not row or row[0] != signature
        except sqlite3.Error:
            # Старые встроенные БД могут ещё не содержать map_config.
            return True

    def _store_template_signature(self) -> None:
        signature = self._template_signature()
        if signature is None:
            return
        try:
            with contextlib.closing(sqlite3.connect(str(self.db_path))) as db, db:
                db.execute(
                    "INSERT OR REPLACE INTO map_config (key, value) "
                    "VALUES (?, ?)", (TEMPLATE_HASH_KEY, signature))
        except sqlite3.Error as exc:
            self.log(f"  ! не удалось сохранить версию шаблона: {exc}")

    def _populate_from_template(self) -> bool:
        template = find_template_db()
        if template is None or not template.is_file():
            self.log("  ⚠ шаблон wc3_metadata.db не найден.")
            self.log("     Запустите: python launcher.py full "
                     "--map <map> --db wc3_metadata.db")
            self.log("     без этого редактор не покажет имена/иконки/поля.")
            return False
        self.log(f"  шаблон: {template}")
        try:
            with contextlib.closing(sqlite3.connect(str(self.db_path))) as dst, dst:
                dst.execute("ATTACH DATABASE ? AS src", (str(template),))
                try:
                    for table in TEMPLATE_TABLES:
                        has_src = dst.execute(
                            "SELECT 1 FROM src.sqlite_master "
                            "WHERE type='table' AND name=?",
                            (table,)).fetchone()
                        if not has_src:
                            continue
                        has_dst = dst.execute(
                            "SELECT 1 FROM main.sqlite_master "
                            "WHERE type='table' AND name=?",
                            (table,)).fetchone()
                        if not has_dst:
                            sql_row = dst.execute(
                                "SELECT sql FROM src.sqlite_master "
                                "WHERE type='table' AND name=?",
                                (table,)).fetchone()
                            if sql_row and sql_row[0]:
                                self.log(f"    создаю таблицу {table}...")
                                dst.execute(sql_row[0])
                        src_info = dst.execute(
                            f'PRAGMA src.table_info("{table}")').fetchall()
                        dst_info = dst.execute(
                            f'PRAGMA main.table_info("{table}")').fetchall()
                        dst_cols = {r[1].lower(): r[1] for r in dst_info}
                        src_cols = [r[1] for r in src_info]

                        # Older embedded map DBs can carry outdated SLK table
                        # schemas even after their metadata rows were copied.
                        # Add missing reference columns before replacing rows.
                        added = 0
                        for info in src_info:
                            src_col = info[1]
                            if src_col.lower() in dst_cols:
                                continue
                            col_type = info[2] or "TEXT"
                            dst.execute(
                                f'ALTER TABLE main."{table}" '
                                f'ADD COLUMN "{src_col}" {col_type}')
                            dst_cols[src_col.lower()] = src_col
                            added += 1
                        if added:
                            self.log(f"    {table}: добавлено колонок {added}")

                        target_cols = [dst_cols[c.lower()] for c in src_cols]
                        if not target_cols:
                            continue
                        target_csv = ",".join(
                            f'"{c}"' for c in target_cols)
                        source_csv = ",".join(
                            f'"{c}"' for c in src_cols)
                        src_n = dst.execute(
                            f"SELECT COUNT(*) FROM src.{table}"
                        ).fetchone()[0]
                        dst.execute(f"DELETE FROM main.{table}")
                        dst.execute(
                            f'INSERT INTO main."{table}" ({target_csv}) '
                            f'SELECT {source_csv} FROM src."{table}"')
                        dst_n = dst.execute(
                            f"SELECT COUNT(*) FROM main.{table}"
                        ).fetchone()[0]
                        self.log(f"    {table}: {dst_n} (src={src_n})")
                finally:
                    try:
                        dst.execute("DETACH DATABASE src")
                    except sqlite3.Error:
                        pass
                dst.commit()
            self._store_template_signature()
            return True
        except sqlite3.Error as e:
            self.log(f"  ! ошибка копирования из шаблона: {e}")
            return False

    def reload_from_template(self) -> bool:
        self.log("Принудительная перезаливка из шаблона")
        return self._populate_from_template()
