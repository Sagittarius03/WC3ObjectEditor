"""Build a separate, verified map release without changing the open source map."""
from __future__ import annotations

import logging
import json
import os
import shutil
import sqlite3
import struct
import tempfile
from io import BytesIO
from pathlib import Path

from .mpq import MPQ, open_mpyq_archive
from .release_optimizer import (
    PROTECTED_TRIGGER_STUB, is_editor_only_file,
    read_import_table, transform_release_files, verify_extraction, write_import_table,
)
from .mpq_writer import write_mpq
from .trigger_project import verify_game_script

logger = logging.getLogger(__name__)

_WAR3_MAP_HEADER_SIZE = 512
_WAR3_MAP_MAGIC = b"HM3W"


def _war3_map_header(source_map: Path, w3i_path: Path, wts_path: Path) -> bytes:
    """Build the 512-byte Warcraft map header from final W3I metadata."""
    header = bytearray(_WAR3_MAP_HEADER_SIZE)
    try:
        with source_map.open("rb") as stream:
            source_header = stream.read(_WAR3_MAP_HEADER_SIZE)
        if len(source_header) == _WAR3_MAP_HEADER_SIZE and source_header[:4] == _WAR3_MAP_MAGIC:
            header[:] = source_header
    except OSError:
        logger.debug("Could not read source Warcraft map header", exc_info=True)

    old_end = header.find(b"\0", 8)
    # Empty/legacy names still reserve the four-byte unknown field after the
    # first eight bytes, so flags follow the name terminator.
    old_flags_offset = old_end + 1 if old_end >= 8 else 8
    old_flags = (struct.unpack_from("<I", header, old_flags_offset)[0]
                 if old_flags_offset + 4 <= len(header) else 0)

    from .map_to_db import WtsResolver, parse_w3i, parse_wts
    wts = parse_wts(wts_path.read_bytes()) if wts_path.is_file() else {}
    parsed = parse_w3i(w3i_path.read_bytes(), WtsResolver(wts))
    info = parsed["info"]
    name = str(info.get("name") or "").encode("utf-8")
    values_offset = 8 + len(name) + 1
    if values_offset + 8 > _WAR3_MAP_HEADER_SIZE:
        raise ValueError("Название карты слишком длинное для заголовка HM3W.")

    header[:4] = _WAR3_MAP_MAGIC
    header[8:values_offset] = name + b"\0"
    flags = info.get("flags")
    if flags is None:
        flags = old_flags
    struct.pack_into("<II", header, values_offset,
                     int(flags), len(parsed["players"]))
    return bytes(header)


def _wrap_war3_map(output_map: Path, source_map: Path,
                   w3i_path: Path, wts_path: Path) -> None:
    """Write the Warcraft header before the MPQ payload."""
    header = _war3_map_header(source_map, w3i_path, wts_path)
    wrapped = output_map.with_name(f".{output_map.name}.container.tmp")
    try:
        with output_map.open("rb") as source, wrapped.open("wb") as destination:
            magic = source.read(4)
            source.seek(_WAR3_MAP_HEADER_SIZE if magic == _WAR3_MAP_MAGIC else 0)
            if source.read(4) != b"MPQ\x1a":
                raise RuntimeError("Не найден MPQ в контейнере карты.")
            source.seek(-4, os.SEEK_CUR)
            destination.write(header)
            shutil.copyfileobj(source, destination, 1024 * 1024)
            destination.flush()
            os.fsync(destination.fileno())
        os.replace(wrapped, output_map)
    except Exception:
        wrapped.unlink(missing_ok=True)
        raise

_MAP_STANDARD_FILES = {
    "war3map.w3e", "war3map.wpm", "war3map.doo", "war3mapunits.doo",
    "war3map.w3r", "war3map.w3c", "war3map.w3s", "war3map.w3f",
    "war3map.w3o", "war3map.shd", "war3mapmap.blp", "war3mapmapsh.blp",
    "war3mapmapdisable.blp", "war3mappreview.tga", "war3mappath.tga",
    "war3mapmisc.txt", "war3mapskin.txt", "war3mapextra.txt", "war3map.mmp",
    "war3map.imp", "war3map.wtg", "war3map.wct", "war3map.j",
    "war3map.ai", "war3map.pld", "war3map.db", "war3map.lua",
    "Scripts\\war3map.j", "Scripts\\war3map.lua",
}


def _rebuild_unlisted_snapshot(session, output: Path, work: Path,
                               only: set[str], *, delete_loading=False) -> Path:
    """Rebuild a protected source map when it has no internal (listfile)."""
    source = Path(session._source_snapshot)
    source_mpq = MPQ(source)
    extracted = Path(session.extracted_dir)
    staging = work / "rebuilt_source"
    shutil.copytree(extracted, staging, dirs_exist_ok=True)

    # Use the live SQLite document as the source of editable object data.
    from . import db_to_map, map_to_db
    written = db_to_map.build_files(session.db_path, extracted, only=only)
    session._store_hashes()
    for path in written:
        destination = staging / path.name
        shutil.copy2(path, destination)
    for relative in getattr(session, "_terrain_changes", set()):
        candidate = extracted / relative
        if candidate.is_file():
            shutil.copy2(candidate, staging / relative)

    existing_files = {
        path.relative_to(staging).as_posix().replace("/", "\\").casefold(): path
        for path in staging.rglob("*") if path.is_file()
    }
    known_names = _MAP_STANDARD_FILES | set(map_to_db.MAP_FILES)
    removed = {name.casefold() for name in getattr(session, "_deleted_imports", ())}
    for name in sorted(known_names, key=str.casefold):
        if name.casefold() in existing_files or name.casefold() in removed:
            continue
        found = source_mpq._extract_file_robust(name, work / "known_map_files",
                                                verbose=False)
        if found:
            target = staging / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(found, target)
            existing_files[name.casefold()] = target

    imp = existing_files.get("war3map.imp")
    if imp is None:
        found = source_mpq._extract_file_robust(
            "war3map.imp", work / "known_map_files", verbose=False)
        if found:
            imp = staging / "war3map.imp"
            shutil.copy2(found, imp)
    if not (staging / "war3map.w3i").is_file() or not (staging / "war3map.w3e").is_file():
        raise RuntimeError("Не удалось восстановить обязательные war3map.w3i/w3e из карты без listfile.")

    if imp and imp.is_file():
        _, imports = read_import_table(imp)
        missing: list[tuple[int, str, Path]] = []
        for flags, internal_name in imports:
            normalized = internal_name.replace("/", "\\").lstrip("\\")
            if any(part in ("", ".", "..") for part in normalized.split("\\")):
                raise RuntimeError(f"Недопустимый путь импорта в war3map.imp: {internal_name}")
            key = normalized.casefold()
            target = staging.joinpath(*normalized.split("\\"))
            current = existing_files.get(key)
            if current is not None and current.is_file():
                continue
            missing.append((flags, normalized, target))

        if missing:
            fallback_root = work / "recovered_imports_fallback"
            with open_mpyq_archive(source) as reader:
                for _, name, target in missing:
                    try:
                        data = reader.read_file(name)
                    except Exception:
                        logger.debug("mpyq could not extract import %s; trying MPQEditor",
                                     name, exc_info=True)
                        data = None
                    if data is not None:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(data)
                        continue
                    fallback = source_mpq._extract_file_robust(
                        name, fallback_root, verbose=False)
                    if fallback is None:
                        from .loading_screen import is_generated_loading_asset
                        if delete_loading and is_generated_loading_asset(name):
                            continue  # Stale IMP entry, removed from staging below.
                        raise RuntimeError(
                            f"Не удалось восстановить импортируемый файл {name}.")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(fallback, target)

    pack_files: list[tuple[str, Path]] = []
    for item in staging.rglob("*"):
        if not item.is_file():
            continue
        internal = item.relative_to(staging).as_posix().replace("/", "\\")
        if internal.casefold() in {"(listfile)", "(attributes)", "(signature)"}:
            continue
        pack_files.append((internal, item))
    if not pack_files:
        raise RuntimeError("Не удалось восстановить файлы карты без listfile.")
    write_mpq(pack_files, output)

    # Read back every packed member and compare uncompressed bytes before it
    # can be used as the source for any release transformations.
    with open_mpyq_archive(output, listfile=True) as archive:
        expected = {name.replace("/", "\\").casefold(): (name, path)
                    for name, path in pack_files}
        available = {name.decode("utf-8", errors="replace").replace("/", "\\").casefold()
                     for name in archive.files}
        missing_names = set(expected) - available
        if missing_names:
            raise RuntimeError(
                f"Новый MPQ не содержит {len(missing_names)} восстановленных файлов.")
        for key, (name, path) in expected.items():
            restored = archive.read_file(name)
            if restored != path.read_bytes():
                raise RuntimeError(f"Не совпали данные после перепаковки: {name}")
    logger.info("Rebuilt protected map from %d verified files: %s",
                len(pack_files), output)
    return staging


def _apply_release_info(db_path: Path, values: dict, work: Path,
                       original_info: Path) -> bytes:
    """Apply release-only map properties to a private W3I."""
    release_db_path = work / "release-info.sqlite"
    source_db = sqlite3.connect(str(db_path))
    release_db = sqlite3.connect(str(release_db_path))
    try:
        source_db.backup(release_db)
        columns = {row[1] for row in release_db.execute("PRAGMA table_info(map_info)")}
        if not values.keys() <= columns - {"pk"}:
            raise ValueError("Неизвестное поле свойств карты.")
        updates = dict(values)
        if updates.get("loading_screen_background") == -1:
            updates["loading_screen_background"] = 0xFFFFFFFF
        fields = ", ".join(f'"{key}"=?' for key in updates)
        release_db.execute(f"UPDATE map_info SET {fields} WHERE pk=1", tuple(updates.values()))
        release_db.commit()
        from .db_to_map import build_w3i
        strings = original_info.with_name("war3map.wts")
        w3i = build_w3i(release_db, original_info.read_bytes(),
                        wts=strings.read_bytes() if strings.is_file() else b"")
    finally:
        release_db.close()
        source_db.close()
    if not w3i:
        raise RuntimeError("Не удалось сформировать war3map.w3i для релиза.")
    w3i_file = work / "war3map.w3i"
    w3i_file.write_bytes(w3i)
    return w3i


def _normalize_loading_screen_asset_paths(staging: Path) -> int:
    """Repair imported texture files extracted at root instead of MDX paths."""
    w3i_path = staging / "war3map.w3i"
    if not w3i_path.is_file():
        return 0
    from .map_to_db import WtsResolver, parse_w3i, parse_wts
    from .loading_screen import (
        _mdx_chunks, _normalize_generated_blp, _restore_template_sequences,
        _texture_paths)
    wts_path = staging / "war3map.wts"
    wts = parse_wts(wts_path.read_bytes()) if wts_path.is_file() else {}
    info = parse_w3i(w3i_path.read_bytes(), WtsResolver(wts))["info"]
    if info.get("loading_screen_background") not in (-1, 0xFFFFFFFF):
        return 0
    model_name = str(info.get("loading_screen_path") or "").strip()
    model_parts = model_name.replace("/", "\\").lstrip("\\").split("\\")
    if any(part in ("", ".", "..") for part in model_parts):
        return 0
    model = staging.joinpath(*model_parts)
    if not model.is_file():
        return 0
    model_bytes = model.read_bytes()
    restored_model = _restore_template_sequences(model_bytes, model_name)
    if restored_model != model_bytes:
        model.write_bytes(restored_model)
    moved = 0
    changed = restored_model != model_bytes
    for texture in _texture_paths(_mdx_chunks(model.read_bytes())):
        parts = texture.replace("/", "\\").lstrip("\\").split("\\")
        if any(part in ("", ".", "..") for part in parts):
            continue
        target = staging.joinpath(*parts)
        if target.is_file():
            texture_bytes = target.read_bytes()
            normalized_texture = _normalize_generated_blp(texture_bytes, texture)
            if normalized_texture != texture_bytes:
                target.write_bytes(normalized_texture)
                changed = True
            continue
        if not parts or parts[0].casefold() != "war3mapimported":
            continue
        flattened = staging.joinpath(*parts[1:])
        if flattened.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            flattened.replace(target)
            texture_bytes = target.read_bytes()
            normalized_texture = _normalize_generated_blp(texture_bytes, texture)
            if normalized_texture != texture_bytes:
                target.write_bytes(normalized_texture)
            moved += 1
    if moved:
        from .mpq import _write_imp
        _write_imp(staging)
        logger.info("Repaired %d flattened loading-screen texture paths", moved)
    return moved or int(changed)


def _sync_detached_screen(staging, info):
    """The editor DB is retained in editable releases. Do not resurrect the old artwork."""
    from contextlib import closing
    path = staging / "war3map.db"
    if not path.is_file():
        return
    with closing(sqlite3.connect(path)) as db, db:
        fields = {k: v for k, v in info.items() if k.startswith("loading_screen_")}
        assignments = ", ".join(f'"{k}"=?' for k in fields)
        db.execute(f"UPDATE map_info SET {assignments} WHERE pk=1", tuple(fields.values()))
        db.execute("DELETE FROM map_config WHERE key='loading_screen_layout_v1'")


def _verify_loading_screen_assets(staging: Path) -> None:
    """Reject custom W3I loading screens with a missing MDX or texture tile."""
    w3i_path = staging / "war3map.w3i"
    if not w3i_path.is_file():
        return
    from .map_to_db import WtsResolver, parse_w3i, parse_wts
    from .loading_screen import _mdx_chunks, _texture_paths

    wts_path = staging / "war3map.wts"
    wts = parse_wts(wts_path.read_bytes()) if wts_path.is_file() else {}
    info = parse_w3i(w3i_path.read_bytes(), WtsResolver(wts))["info"]
    background = info.get("loading_screen_background")
    if background not in (-1, 0xFFFFFFFF):
        return
    model_name = str(info.get("loading_screen_path") or "").strip()
    if not model_name:
        # -1 with an empty model path means the standard multiplayer loading panel.
        return
    normalized = model_name.replace("/", "\\").lstrip("\\")
    if any(part in ("", ".", "..") for part in normalized.split("\\")):
        raise RuntimeError(f"Недопустимый путь модели экрана загрузки: {model_name}")
    files = {
        item.relative_to(staging).as_posix().replace("/", "\\").casefold(): item
        for item in staging.rglob("*") if item.is_file()
    }
    model = files.get(normalized.casefold())
    if model is None:
        raise RuntimeError(f"Не найдена модель экрана загрузки {model_name}.")
    textures = _texture_paths(_mdx_chunks(model.read_bytes()))
    missing = [path for path in textures
               if path.replace("/", "\\").lstrip("\\").casefold() not in files]
    if missing:
        raise RuntimeError(
            "Не найдены текстуры модели экрана загрузки: " + ", ".join(missing[:8]))
    imp_path = staging / "war3map.imp"
    if not imp_path.is_file():
        raise RuntimeError("Для пользовательского экрана загрузки отсутствует war3map.imp.")
    _, imports = read_import_table(imp_path)
    imported = {name.replace("/", "\\").casefold() for _, name in imports}
    not_imported = [name for name in [normalized, *textures]
                    if name.replace("/", "\\").casefold() not in imported]
    if not_imported:
        raise RuntimeError(
            "Файлы экрана загрузки отсутствуют в war3map.imp: "
            + ", ".join(not_imported[:8]))


def _compile_release_script(staging, warnings):
    """Rebuild in private staging before stripping WCT or transforming JASS."""
    from utils.settings import AppSettings
    from PySide6.QtCore import QSettings

    settings = AppSettings()
    compilers = {k: settings.trigger_compiler_path(k) for k in ("jass", "cjass")}
    scripts = {k: settings.trigger_script_path(k) for k in ("common", "blizzard")}
    script = staging / "war3map.j"
    rebuilt = False
    if (script.is_file() and (staging / "war3map.wct").is_file()
            and (staging / "war3map.wtg").is_file()):
        from ui.trigger_editor import compile_map_script
        language = QSettings("wc3tools", "map_editor").value("trigger/language", "vjass", type=str)
        args = {k: settings.trigger_compiler_args(k) for k in compilers}
        compiled = compile_map_script(staging, language, compilers, args, scripts,
                                      settings.trigger_data(staging.parent))
        if compiled is not None and compiled != script.read_bytes():
            script.write_bytes(compiled)
            rebuilt = True
    if script.is_file() and (not compilers["jass"] or not Path(compilers["jass"]).with_name("pjass.exe").is_file()
                             or not all(Path(path).is_file() for path in scripts.values())):
        warnings.append("pJass или игровые библиотеки недоступны. Проверена только структура JASS.")
    return rebuilt, compilers["jass"], scripts


def build_map_release(session, output_map: Path | str, options: dict, *,
                      mix_template: Path | str | None = None,
                      output_mix: Path | str | None = None
                      ) -> tuple[Path, Path | None, list[str]]:
    """Save, optionally optimize/protect, and optionally split imports to MIX.

    Both output files are new paths; the source map and open session remain intact.
    """
    source_map = Path(session.map_path).resolve()
    map_out = Path(output_map).resolve()
    mix_out = Path(output_mix).resolve() if output_mix else None
    if map_out == source_map:
        raise ValueError("Релизную карту нужно сохранить в отдельный файл.")
    if map_out.exists() or (mix_out and mix_out.exists()):
        raise FileExistsError("Файл назначения уже существует; выберите новые имена.")
    if mix_out and (mix_out == source_map or mix_out == map_out):
        raise ValueError("Пути карты и MIX должны быть разными и не совпадать с исходником.")

    cleanup_files = bool(options.get("cleanup"))
    cleanup_objects = bool(options.get("cleanup_objects"))
    from .resource_optimizer import ResourceOptions, ResourceOptimizer
    resources = options.get("resources") or ResourceOptions()
    delete_loading = bool(options.get("delete_loading_assets"))
    should_transform = any(options.get(key) for key in
                           ("optimize_scripts", "optimize_other_scripts", "compress_names", "clean_blp",
                            "remove_editor_suffixes", "clean_slk", "inline_constants", "rawcodes_to_numbers",
                            "protect_editor_data", "remove_map_db",
                            "protect_scripts_and_names"))
    if bool(options.get("pack_mix")) != bool(mix_out):
        raise ValueError("Для упаковки MIX нужно задать отдельный путь .mix.")
    if options.get("pack_mix") and not mix_template:
        mix_template = Path(__file__).resolve().parent.parent / "advanced.mix"

    logger.info("Map release started: source=%s output=%s mix=%s",
                source_map, map_out, mix_out)
    logger.info("Release options: optimize_map=%s mpq_sector_size=%s optimize_scripts=%s "
                "optimize_other_scripts=%s compress_names=%s clean_blp=%s add_attributes=%s "
                "remove_editor_suffixes=%s clean_slk=%s inline_constants=%s rawcodes_to_numbers=%s "
                "protect_editor_data=%s remove_map_db=%s protect_scripts_and_names=%s "
                "pack_mix=%s custom_loading_image=%s",
                options.get("optimize_map"), options.get("mpq_sector_size", 4096),
                options.get("optimize_scripts"),
                options.get("optimize_other_scripts"), options.get("compress_names"),
                options.get("clean_blp"),
                options.get("add_attributes", False),
                options.get("remove_editor_suffixes"),
                options.get("clean_slk"),
                options.get("inline_constants"),
                options.get("rawcodes_to_numbers"),
                options.get("protect_editor_data"), options.get("remove_map_db"),
                options.get("protect_scripts_and_names"), options.get("pack_mix"),
                bool(options.get("loading_screen_image")))

    warnings = []
    map_out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="map_release_", dir=map_out.parent) as name:
        work = Path(name)
        snapshot = work / source_map.name
        edited = work / f"internal{source_map.suffix}"
        only = {"w3i", "w3u", "w3t", "w3b", "w3d", "w3a", "w3h", "w3q"}
        source_archive = Path(getattr(session, "_source_snapshot", source_map))
        source_names = MPQ(source_archive).listfile(refresh=True, verbose=False)
        if source_names:
            session.save(in_place=False, out_path=snapshot, only=only)
        else:
            # Protected maps may deliberately have no (listfile), which makes
            # their original MPQ unwritable in common editors. Rebuild from
            # war3map.imp plus the documented Warcraft map members instead.
            rebuilt_staging = _rebuild_unlisted_snapshot(
                session, snapshot, work, only, delete_loading=delete_loading)
        logger.info("Created release snapshot: %s (%d bytes)", snapshot, snapshot.stat().st_size)

        info = dict(options.get("info", {}))
        if delete_loading:
            info.setdefault("loading_screen_background", 0xFFFFFFFF)
            info["loading_screen_path"] = None
            for key in ("loading_screen_text", "loading_screen_title", "loading_screen_subtitle"):
                info.setdefault(key, None)
        needs_custom_loading_path = (
            (info.get("loading_screen_background") in (-1, 0xFFFFFFFF) and info.get("loading_screen_path"))
            or bool(options.get("loading_screen_image")))
        if needs_custom_loading_path:
            with sqlite3.connect(str(session.db_path)) as source_info_db:
                row = source_info_db.execute(
                    "SELECT format_version FROM map_info WHERE pk=1").fetchone()
            if not row or int(row[0] or 0) < 20 or int(row[0]) in (18, 19):
                raise ValueError(
                    "Формат этой карты не поддерживает путь импортированной модели экрана загрузки. "
                    "Сначала сохраните карту в формате W3I 20 или новее.")
        # Work from extracted files and create the final MPQ internally. This
        # keeps release creation independent from MPQEditor write dialogs and
        # also works for maps that omit their internal (listfile).
        staging = work / "internal_release_files"
        source_mpq = MPQ(snapshot)
        source_entries = source_mpq.listfile(refresh=True, verbose=False)
        if not source_names:
            staging = rebuilt_staging
        elif source_entries:
            staging.mkdir(parents=True, exist_ok=True)
            with open_mpyq_archive(snapshot) as reader:
                for internal_name in source_entries:
                    if internal_name.casefold() in {"(listfile)", "(attributes)", "(signature)"}:
                        continue
                    normalized = internal_name.replace("/", "\\").lstrip("\\")
                    if any(part in ("", ".", "..") for part in normalized.split("\\")):
                        raise RuntimeError(f"Недопустимое имя файла в MPQ: {internal_name}")
                    target = staging.joinpath(*normalized.split("\\"))
                    if target.is_file():
                        continue
                    try:
                        data = reader.read_file(internal_name)
                    except Exception:
                        data = None
                    if data is not None:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(data)
                        continue
                    extracted = source_mpq._extract_file_robust(
                        internal_name, work / "extract_one", verbose=False)
                    if not extracted:
                        raise RuntimeError(f"Не удалось извлечь файл релиза: {internal_name}")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(extracted, target)
            verify_extraction(source_entries, staging)
        else:
            raise RuntimeError("Не удалось прочитать список файлов снимка карты.")

        rebuilt, helper, libraries = _compile_release_script(staging, warnings)
        protect_editor = bool(options.get("protect_editor_data"))
        include_listfile = not (protect_editor or options.get("protect_scripts_and_names"))
        changed_info = bool(info)
        old_prologue = None
        old_model = None
        if delete_loading or options.get("loading_screen_image"):
            from .map_to_db import WtsResolver, parse_w3i
            old_info = parse_w3i((staging / "war3map.w3i").read_bytes(), WtsResolver({}))["info"]
            old_prologue = old_info.get("prologue_path")
            if old_info.get("loading_screen_background") in (-1, 0xFFFFFFFF):
                old_model = old_info.get("loading_screen_path")
        if changed_info:
            info_path = staging / "war3map.w3i"
            w3i = _apply_release_info(Path(session.db_path), info, work, info_path)
            info_path.write_bytes(w3i)

        image_path = options.get("loading_screen_image")
        model_path = info.get("loading_screen_path") or ""
        if delete_loading or (old_model and image_path):
            from .loading_screen import remove_loading_assets
            removed = remove_loading_assets(staging, old_model, custom=delete_loading,
                                             keep=(info.get("prologue_path", old_prologue),))
            logger.info("Removed %d loading assets", len(removed))
        if changed_info and "loading_screen_path" in info and not model_path:
            _sync_detached_screen(staging, info)
        assets = {}
        if image_path:
            from .loading_screen import create_loading_screen_assets
            asset_directory = model_path.replace("/", "\\").rpartition("\\")[0]
            assets = create_loading_screen_assets(
                BytesIO(image_path) if isinstance(image_path, bytes) else image_path,
                options.get("loading_screen_preset", "1024"), model_path)
            if not (options.get("protect_editor_data")
                    or options.get("protect_scripts_and_names")):
                source_image = options.get("loading_screen_source_image") or image_path
                if isinstance(source_image, bytes):
                    assets[asset_directory + "\\source.png"] = source_image
                elif Path(source_image).is_file():
                    assets[asset_directory + "\\source.png"] = Path(source_image).read_bytes()
                layout = options.get("loading_screen_layout")
                if isinstance(layout, dict):
                    assets[asset_directory + "\\layout.json"] = json.dumps(
                        layout, ensure_ascii=False, indent=2).encode("utf-8")
            for internal_path, payload in assets.items():
                normalized = internal_path.replace("/", "\\").lstrip("\\")
                if any(part in ("", ".", "..") for part in normalized.split("\\")):
                    raise RuntimeError(f"Недопустимый путь ресурса: {internal_path}")
                target = staging.joinpath(*normalized.split("\\"))
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(payload)
        if assets:
            imp = staging / "war3map.imp"
            if imp.is_file():
                version, imports = read_import_table(imp)
            else:
                version, imports = 1, []
            seen = {name.replace("/", "\\").casefold() for _, name in imports}
            imports.extend((0x0D, name) for name in assets if name.replace("/", "\\").casefold() not in seen)
            write_import_table(imp, version, imports)

        preview = options.get("lobby_preview")
        if preview is not None:
            target = staging / "war3mapPreview.tga"
            if preview:
                target.write_bytes(preview)
            else:
                target.unlink(missing_ok=True)

        repaired_loading_screen = _normalize_loading_screen_asset_paths(staging)

        if cleanup_files or cleanup_objects:
            from .map_cleanup import clean_release
            removed = clean_release(staging, session.db_path,
                                    remove_files=cleanup_files, remove_objects=cleanup_objects)
            logger.info("Cleanup (objects=%s, files=%s): %d objects, %d files",
                        cleanup_objects, cleanup_files, *removed)

        if should_transform:
            transform_release_files(
                staging,
                optimize_scripts=bool(options.get("optimize_scripts")),
                optimize_other_scripts=bool(options.get("optimize_other_scripts")),
                compress_names=bool(options.get("compress_names")),
                clean_blp=bool(options.get("clean_blp")),
                remove_editor_suffixes=bool(options.get("remove_editor_suffixes")),
                clean_slk=bool(options.get("clean_slk")),
                inline_constants=bool(options.get("inline_constants")),
                rawcodes_to_numbers=bool(options.get("rawcodes_to_numbers")),
                protect_editor_data=protect_editor,
                remove_map_db=bool(options.get("remove_map_db")),
                protect_scripts_and_names=bool(options.get("protect_scripts_and_names")))
        _verify_loading_screen_assets(staging)
        if resources.enabled:
            from .map_split import _screen_assets
            members = {p.relative_to(staging).as_posix().replace("/", "\\").casefold(): (p, p.name)
                       for p in staging.rglob("*") if p.is_file()}
            optimizer = ResourceOptimizer(resources, protected_paths=_screen_assets(members))
            optimizer.run(staging)
            warnings.append(optimizer.summary())
        pack_files = [
            (item.relative_to(staging).as_posix().replace("/", "\\"), item)
            for item in staging.rglob("*")
            if item.is_file() and item.name.casefold() not in {
                "(listfile)", "(attributes)", "(signature)"}
        ]
        expected = {name.casefold(): path for name, path in pack_files}
        for required in ("war3map.w3i", "war3map.w3e"):
            if required not in expected:
                raise RuntimeError(f"В итоговой карте отсутствует {required}.")

        scripts = {"war3map.j", "scripts\\war3map.j", "war3map.lua", "scripts\\war3map.lua"}
        if not scripts.intersection(expected):
            raise RuntimeError("В итоговой карте отсутствует скрипт Warcraft III.")
        if "war3map.j" in expected:
            verify_game_script(staging, helper, libraries)
        elif "scripts\\war3map.j" in expected:
            verify_game_script(expected["scripts\\war3map.j"].parent, helper, libraries)
        if protect_editor:
            if "war3mapunits.doo" in expected:
                warnings.append(
                    "Расстановка юнитов и предметов сохранена: сборщик не подтвердил "
                    "классическую инициализацию карты через CreateAllUnits.")
            stub = expected.get("war3map.wtg")
            if stub is None or stub.read_bytes() != PROTECTED_TRIGGER_STUB:
                raise RuntimeError("В релизе отсутствует блокировка редактора.")
            if any(is_editor_only_file(name) for name in expected if name != "war3map.wtg"):
                raise RuntimeError("В защищённой карте остались данные редактора.")
        if mix_out:
            from .map_split import create_system_only_map
            create_system_only_map(
                snapshot, staging, map_out, mix_out, mix_template,
                header_source=source_map,
                add_attributes=bool(options.get("add_attributes")),
                sector_size=(options.get("mpq_sector_size", "auto")
                             if options.get("optimize_map") else 4096),
                use_source_names=False, include_listfile=include_listfile)
        else:
            optimize_assets = resources.models or resources.textures
            repack = (rebuilt or optimize_assets or cleanup_files or cleanup_objects or should_transform or changed_info
                      or image_path or repaired_loading_screen
                      or preview is not None or not source_names or options.get("optimize_map")
                      or options.get("add_attributes"))
            if repack:
                write_mpq(pack_files, edited, compress=bool(options.get("optimize_map") or optimize_assets),
                          add_attributes=bool(options.get("add_attributes")),
                          include_listfile=include_listfile,
                          sector_size=(options.get("mpq_sector_size", "auto")
                                       if options.get("optimize_map") else 4096))
            else:
                shutil.copy2(snapshot, edited)
            _wrap_war3_map(edited, source_map,
                           staging / "war3map.w3i", staging / "war3map.wts")
            if repack:
                with open_mpyq_archive(edited, listfile=include_listfile) as archive:
                    if include_listfile and set(archive.files) != {
                            name.encode("utf-8") for name, _ in pack_files}:
                        raise RuntimeError("Не прошла проверка списка файлов релизной карты.")
                    if not include_listfile and archive.read_file("(listfile)") is not None:
                        raise RuntimeError("В защищённой карте остался список файлов MPQ.")
                    for name, path in pack_files:
                        if archive.read_file(name) != path.read_bytes():
                            raise RuntimeError(f"Файл в релизной карте отличается: {name}")
            os.replace(edited, map_out)
        if resources.report:
            try:
                report_path = optimizer.save_report(map_out.with_suffix(".resources.json"))
                warnings.append(f"Отчёт: {report_path}")
            except OSError as exc:
                warnings.append(f"Не удалось записать отчёт: {exc}")
    return map_out, mix_out, warnings
