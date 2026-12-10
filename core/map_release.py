"""Build a separate, verified map release without changing the open source map."""
from __future__ import annotations

import logging
import json
import os
import shutil
import sqlite3
import struct
import tempfile
from pathlib import Path

from .mpq import MPQ
from .release_optimizer import (
    EDITOR_ONLY_FILES, EDITOR_ONLY_SUFFIXES,
    read_import_table, transform_release_files, verify_extraction,
)
from .mpq_writer import write_mpq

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
    """Prepend the required HM3W container header to an internal MPQ output."""
    header = _war3_map_header(source_map, w3i_path, wts_path)
    wrapped = output_map.with_name(f".{output_map.name}.container.tmp")
    try:
        with output_map.open("rb") as source, wrapped.open("wb") as destination:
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
    "war3map.ai", "war3map.pld", "war3map.db",
}


def _rebuild_unlisted_snapshot(session, output: Path, work: Path,
                               only: set[str]) -> Path:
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
    for name in sorted(known_names, key=str.casefold):
        if name.casefold() in existing_files:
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
            from .mpq import open_mpyq_archive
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
    from .mpq import open_mpyq_archive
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


def _apply_release_info(archive_path: Path, db_path: Path,
                       values: dict[str, str], work: Path) -> bytes:
    """Write the quick-edit strings into a private w3i for this output only."""
    release_db_path = work / "release-info.sqlite"
    source_db = sqlite3.connect(str(db_path))
    release_db = sqlite3.connect(str(release_db_path))
    try:
        source_db.backup(release_db)
        release_db.execute(
            "UPDATE map_info SET name=?, author=?, description=?, "
            "recommended_players=?, loading_screen_background=?, "
            "loading_screen_path=?, loading_screen_title=?, "
            "loading_screen_subtitle=?, loading_screen_text=? WHERE pk=1",
            (values["name"], values["author"], values["description"],
             values["recommended_players"],
             (0xFFFFFFFF if values.get("loading_screen_background") == -1
              else (values.get("loading_screen_background")
                    if values.get("loading_screen_background") not in (None, 0) else 1)),
             values.get("loading_screen_path", ""),
             values.get("loading_screen_title", ""),
             values.get("loading_screen_subtitle", ""),
             values.get("loading_screen_text", "")))
        release_db.commit()
        from .db_to_map import build_w3i
        w3i = build_w3i(release_db)
    finally:
        release_db.close()
        source_db.close()
    if not w3i:
        raise RuntimeError("Не удалось сформировать war3map.w3i для релиза.")
    w3i_file = work / "war3map.w3i"
    w3i_file.write_bytes(w3i)
    return w3i


def _write_import_table(path: Path, version: int,
                        entries: list[tuple[int, str]]) -> None:
    import struct
    result = bytearray(struct.pack("<II", version, len(entries)))
    for flags, name in entries:
        result.append(flags)
        result.extend(name.encode("utf-8"))
        result.append(0)
    path.write_bytes(result)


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
    return moved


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
        raise RuntimeError(
            "Выбран импортированный экран загрузки, но путь к MDX в war3map.w3i пуст.")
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

    should_transform = any(options.get(key) for key in
                           ("optimize_scripts", "optimize_other_scripts", "compress_names", "clean_blp",
                            "remove_editor_suffixes", "clean_slk", "inline_constants", "rawcodes_to_numbers",
                            "protect_editor_data",
                            "protect_scripts_and_names"))
    if bool(options.get("pack_mix")) != bool(mix_out):
        raise ValueError("Для упаковки MIX нужно задать отдельный путь .mix.")
    if options.get("pack_mix") and not mix_template:
        raise FileNotFoundError("Не найден шаблон samples/new.mix для создания MIX.")

    logger.info("Map release started: source=%s output=%s mix=%s",
                source_map, map_out, mix_out)
    logger.info("Release options: optimize_map=%s mpq_sector_size=%s optimize_scripts=%s "
                "optimize_other_scripts=%s compress_names=%s clean_blp=%s add_attributes=%s "
                "remove_editor_suffixes=%s clean_slk=%s inline_constants=%s rawcodes_to_numbers=%s "
                "protect_editor_data=%s protect_scripts_and_names=%s "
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
                options.get("protect_editor_data"),
                options.get("protect_scripts_and_names"), options.get("pack_mix"),
                bool(options.get("loading_screen_image")))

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
            _rebuild_unlisted_snapshot(session, snapshot, work, only)
        logger.info("Created release snapshot: %s (%d bytes)", snapshot, snapshot.stat().st_size)

        info = options.get("info", {})
        needs_custom_loading_path = (
            info.get("loading_screen_background") == -1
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
        if source_entries:
            staging.mkdir(parents=True, exist_ok=True)
            from .mpq import open_mpyq_archive
            with open_mpyq_archive(snapshot) as reader:
                for internal_name in source_entries:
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
            shutil.copytree(Path(session.extracted_dir), staging, dirs_exist_ok=True)
            for required in ("war3map.w3i", "war3map.w3e"):
                target = staging / required
                if not target.is_file():
                    extracted = source_mpq._extract_file_robust(
                        required, work / "known_files", verbose=False)
                    if not extracted:
                        raise RuntimeError(f"Не удалось извлечь {required} из карты.")
                    shutil.copy2(extracted, target)
            imp = staging / "war3map.imp"
            if not imp.is_file():
                extracted = source_mpq._extract_file_robust(
                    "war3map.imp", work / "known_files", verbose=False)
                if extracted:
                    shutil.copy2(extracted, imp)
            if imp.is_file():
                _, imports = read_import_table(imp)
                from .mpq import open_mpyq_archive
                with open_mpyq_archive(snapshot) as reader:
                    for _, internal_name in imports:
                        normalized = internal_name.replace("/", "\\").lstrip("\\")
                        if any(part in ("", ".", "..") for part in normalized.split("\\")):
                            raise RuntimeError(f"Недопустимый импорт: {internal_name}")
                        target = staging.joinpath(*normalized.split("\\"))
                        if target.is_file():
                            continue
                        data = reader.read_file(normalized)
                        if data is None:
                            raise RuntimeError(f"Не удалось извлечь импорт {normalized}.")
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(data)

        before_paths = {
            item.relative_to(staging).as_posix().replace("/", "\\").casefold():
            item.relative_to(staging).as_posix().replace("/", "\\")
            for item in staging.rglob("*") if item.is_file()
        }
        hidden_assets: dict[str, str] = {}
        if any(value is not None for value in info.values()):
            w3i = _apply_release_info(snapshot, Path(session.db_path), info, work)
            (staging / "war3map.w3i").write_bytes(w3i)

        image_path = options.get("loading_screen_image")
        if image_path:
            from .loading_screen import create_loading_screen_assets
            model_path = info.get("loading_screen_path", "").strip()
            asset_directory = model_path.replace("/", "\\").rsplit("\\", 1)[0]
            removed_generated_assets: set[str] = set()
            if asset_directory.casefold().endswith(
                    "war3mapimported\\wc3objecteditor\\loadingscreen"):
                old_root = staging.joinpath(*asset_directory.split("\\"))
                for old_file in old_root.glob("*") if old_root.is_dir() else ():
                    filename = old_file.name.casefold()
                    generated = (filename in {"source.png", "layout.json"}
                                 or (filename.startswith("ls_") and filename.endswith(".mdx"))
                                 or (filename.startswith("loadingscreen")
                                     and filename.endswith(".blp")))
                    if old_file.is_file() and generated:
                        removed_generated_assets.add(
                            old_file.relative_to(staging).as_posix().replace("/", "\\").casefold())
                        old_file.unlink()
            assets = create_loading_screen_assets(
                image_path, options.get("loading_screen_preset", "1024"), model_path)
            if not (options.get("protect_editor_data")
                    or options.get("protect_scripts_and_names")):
                source_image = Path(options.get("loading_screen_source_image") or image_path)
                if source_image.is_file():
                    assets[asset_directory + "\\source.png"] = source_image.read_bytes()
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
            imp = staging / "war3map.imp"
            if imp.is_file():
                version, imports = read_import_table(imp)
            else:
                version, imports = 1, []
            if removed_generated_assets:
                imports = [(flags, name) for flags, name in imports
                           if name.replace("/", "\\").casefold()
                           not in removed_generated_assets]
            seen = {name.replace("/", "\\").casefold() for _, name in imports}
            imports.extend((0x0D, name) for name in assets if name.replace("/", "\\").casefold() not in seen)
            _write_import_table(imp, version, imports)

        _normalize_loading_screen_asset_paths(staging)

        if should_transform:
            changed, hidden_assets = transform_release_files(
                staging,
                optimize_scripts=bool(options.get("optimize_scripts")),
                optimize_other_scripts=bool(options.get("optimize_other_scripts")),
                compress_names=bool(options.get("compress_names")),
                clean_blp=bool(options.get("clean_blp")),
                remove_editor_suffixes=bool(options.get("remove_editor_suffixes")),
                clean_slk=bool(options.get("clean_slk")),
                inline_constants=bool(options.get("inline_constants")),
                rawcodes_to_numbers=bool(options.get("rawcodes_to_numbers")),
                protect_editor_data=bool(options.get("protect_editor_data")),
                protect_scripts_and_names=bool(options.get("protect_scripts_and_names")))
        _verify_loading_screen_assets(staging)
        after_paths = {
            item.relative_to(staging).as_posix().replace("/", "\\").casefold()
            for item in staging.rglob("*") if item.is_file()
        }
        removed_paths = [name for key, name in before_paths.items() if key not in after_paths]
        pack_files = []
        for item in staging.rglob("*"):
            if item.is_file():
                internal = item.relative_to(staging).as_posix().replace("/", "\\")
                if internal.casefold() not in {"(listfile)", "(attributes)", "(signature)"}:
                    pack_files.append((internal, item))
        if not pack_files:
            raise RuntimeError("Не удалось собрать содержимое карты для релиза.")
        write_mpq(pack_files, edited, compress=bool(options.get("optimize_map")),
                  add_attributes=bool(options.get("add_attributes", False)),
                  sector_size=options.get("mpq_sector_size", "auto"))
        final_stage = edited
        if not final_stage.is_file() or final_stage.stat().st_size == 0:
            raise RuntimeError("Внутренняя обработка не создала релизную карту.")

        with MPQ(final_stage) as archive:
            for required in ("war3map.w3i", "war3map.w3e"):
                extracted = archive.extract(required, work / "verify_required", verbose=False)
                if not extracted or not extracted.is_file():
                    stage = "после внутренней обработки" if should_transform else "в снимке карты"
                    raise RuntimeError(f"{stage.capitalize()} отсутствует обязательный файл {required}.")
                logger.info("Verified %s in release stage %s", required, final_stage)

        if options.get("pack_mix"):
            extracted_dir = work / "optimized_contents"
            if not MPQ(final_stage).extract_all(extracted_dir, verbose=False):
                raise RuntimeError("Не удалось прочитать содержимое карты перед упаковкой MIX.")
            from .map_split import create_system_only_map
            create_system_only_map(final_stage, extracted_dir, map_out, mix_out,
                                   mix_template)
        else:
            shutil.copy2(final_stage, map_out)
        _wrap_war3_map(map_out, source_map,
                       staging / "war3map.w3i", staging / "war3map.wts")
        # A readable MPQ is not enough: Warcraft expects the map-container
        # prefix before that MPQ. Verify both the signature/offset and the
        # critical members through an independent archive reader.
        with map_out.open("rb") as stream:
            container = stream.read(_WAR3_MAP_HEADER_SIZE + 4)
        if (len(container) != _WAR3_MAP_HEADER_SIZE + 4
                or container[:4] != _WAR3_MAP_MAGIC
                or container[_WAR3_MAP_HEADER_SIZE:] != b"MPQ\x1a"):
            map_out.unlink(missing_ok=True)
            if mix_out:
                mix_out.unlink(missing_ok=True)
            raise RuntimeError("Итоговая карта не имеет корректного контейнера HM3W/MPQ.")
        from .mpq import open_mpyq_archive
        with open_mpyq_archive(map_out) as reader:
            for required in ("war3map.w3i", "war3map.w3e"):
                if reader.read_file(required) is None:
                    map_out.unlink(missing_ok=True)
                    if mix_out:
                        mix_out.unlink(missing_ok=True)
                    raise RuntimeError(
                        f"В итоговом контейнере Warcraft отсутствует {required}.")
        final_mpq = MPQ(map_out)
        for required in ("war3map.w3i", "war3map.w3e"):
            extracted = final_mpq.extract(required, work / "verify_final", verbose=False)
            if not extracted or not extracted.is_file():
                map_out.unlink(missing_ok=True)
                if mix_out:
                    mix_out.unlink(missing_ok=True)
                raise RuntimeError(f"В итоговом релизе отсутствует {required}.")
        if not mix_out:
            # Open the final archive once: opening it for each of thousands of
            # renamed imports repeats hash-table initialization and dominates
            # release time on large maps.
            from .mpq import open_mpyq_archive
            with open_mpyq_archive(map_out) as final_reader:
                missing_hidden = next((internal_name
                    for internal_name in hidden_assets.values()
                    if final_reader.read_file(internal_name) is None), None)
            if missing_hidden:
                map_out.unlink(missing_ok=True)
                if mix_out:
                    mix_out.unlink(missing_ok=True)
                raise RuntimeError(
                    f"Не прошла проверка скрытого ресурса {missing_hidden}.")
        final_names = final_mpq.listfile(refresh=True, verbose=False)
        initial_archive_names = MPQ(snapshot).listfile(refresh=True, verbose=False)
        if not final_names and initial_archive_names:
            map_out.unlink(missing_ok=True)
            if mix_out:
                mix_out.unlink(missing_ok=True)
            raise RuntimeError("Не прошла проверка состава MPQ релизной карты.")
        if options.get("protect_editor_data"):
            remaining_editor_data = {
                name.replace("/", "\\").rsplit("\\", 1)[-1].casefold()
                for name in final_names
                if name.replace("/", "\\").rsplit("\\", 1)[-1].casefold()
                in EDITOR_ONLY_FILES
                or Path(name).suffix.casefold() in EDITOR_ONLY_SUFFIXES
            }
            if remaining_editor_data:
                map_out.unlink(missing_ok=True)
                if mix_out:
                    mix_out.unlink(missing_ok=True)
                raise RuntimeError(
                    "В защищённой карте остались данные редактора: "
                    + ", ".join(sorted(remaining_editor_data)))
            if not final_names and should_transform:
                output_mpq = MPQ(map_out)
                known_editor_files = {
                    name for name in removed_paths
                    if "\\" not in name and name.casefold() in EDITOR_ONLY_FILES
                    or Path(name).suffix.casefold() in EDITOR_ONLY_SUFFIXES
                }
                still_present = [name for name in known_editor_files
                                 if output_mpq._extract_file_robust(
                                     name, work / "verify_removed_editor",
                                     verbose=False)]
                if still_present:
                    map_out.unlink(missing_ok=True)
                    if mix_out:
                        mix_out.unlink(missing_ok=True)
                    raise RuntimeError(
                        "В карте без listfile остались данные редактора: "
                        + ", ".join(sorted(still_present)))
        if options.get("protect_scripts_and_names"):
            final_names_lower = {name.replace("/", "\\").casefold()
                                 for name in final_names}
            original_hidden = {name.replace("/", "\\").casefold()
                               for name in hidden_assets}
            old_names_remain = bool(final_names_lower.intersection(original_hidden))
            if not final_names and hidden_assets:
                for old_name in hidden_assets:
                    stale = final_mpq._extract_file_robust(
                        old_name, work / "verify_old_imports", verbose=False)
                    if stale:
                        old_names_remain = True
                        break
            if old_names_remain:
                map_out.unlink(missing_ok=True)
                if mix_out:
                    mix_out.unlink(missing_ok=True)
                raise RuntimeError("Часть исходных имён ресурсов осталась в списке MPQ.")
    return map_out, mix_out, []
