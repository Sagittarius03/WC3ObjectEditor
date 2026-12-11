"""Build a reduced Warcraft map and a companion MIX with movable assets."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

from .map_to_db import WtsResolver, parse_w3i, parse_wts
from .mix_archive import create_embedded_mix
from .mpq import MPQ, SERVICE_FILES, open_mpyq_archive
from .mpq_writer import write_mpq
from .release_optimizer import read_import_table, write_import_table

_MOVABLE_ASSET_SUFFIXES = {".mdx", ".mdl", ".blp", ".dds", ".tga", ".png",
                          ".jpg", ".jpeg", ".wav", ".mp3", ".ogg", ".flac"}
_SERVICE_NAMES = {name.casefold() for name in SERVICE_FILES}


def _screen_assets(files: dict[str, tuple[Path, str]]) -> set[str]:
    from .loading_screen import _mdx_chunks, _texture_paths

    wts = parse_wts(files["war3map.wts"][0].read_bytes()) if "war3map.wts" in files else {}
    info = parse_w3i(files["war3map.w3i"][0].read_bytes(), WtsResolver(wts))["info"]
    kept = set()
    for field in ("loading_screen_path", "prologue_path"):
        model_name = (info.get(field) or "").replace("/", "\\").lstrip("\\").casefold()
        if model_name not in files:
            continue
        kept.add(model_name)
        model = files[model_name][0]
        if model.suffix.casefold() == ".mdx":
            try:
                textures = _texture_paths(_mdx_chunks(model.read_bytes()))
            except ValueError:
                textures = []
        else:
            textures = []
        if not textures:
            # Keep textures local if the screen's dependencies cannot be inspected.
            kept.update(name for name, (path, _) in files.items()
                        if path.suffix.casefold() in {".blp", ".dds", ".tga", ".png", ".jpg", ".jpeg"})
        for texture in textures:
            normalized = texture.replace("/", "\\").lstrip("\\").casefold()
            kept.add(normalized)
            parent = model_name.rpartition("\\")[0]
            if parent:
                kept.add(parent + "\\" + normalized)
    return kept


def create_system_only_map(source_map: Path | str, extracted_dir: Path | str,
                           output_map: Path | str, output_mix: Path | str,
                           mix_template: Path | str, *,
                           editor: Path | str | None = None,
                           header_source: Path | None = None,
                           compress: bool = True, add_attributes: bool = True,
                           sector_size: int | str | None = None,
                           use_source_names: bool = True, include_listfile: bool = True) -> tuple[Path, Path]:
    """Keep system files and screen dependencies local, and verify both archives."""
    from .map_release import _wrap_war3_map

    source = Path(source_map).resolve()
    extracted = Path(extracted_dir).resolve()
    map_out = Path(output_map).resolve()
    mix_out = Path(output_mix).resolve()
    template = Path(mix_template).resolve()
    if not extracted.is_dir():
        raise FileNotFoundError(f"Распакованная карта не найдена: {extracted}")
    if len({source, map_out, mix_out, template}) != 4:
        raise ValueError("Исходная карта, шаблон и выходные пути должны быть разными.")
    if map_out.exists() or mix_out.exists():
        raise FileExistsError("Файл назначения уже существует; выберите новые имена.")

    map_out.parent.mkdir(parents=True, exist_ok=True)
    mix_out.parent.mkdir(parents=True, exist_ok=True)
    with (tempfile.TemporaryDirectory(prefix="map_split_", dir=map_out.parent) as map_dir,
          tempfile.TemporaryDirectory(prefix="mix_split_", dir=mix_out.parent) as mix_dir):
        temp = Path(map_dir)
        staged_map = temp / map_out.name
        staged_mix = Path(mix_dir) / mix_out.name
        files: dict[str, tuple[Path, str]] = {}
        for path in extracted.rglob("*"):
            if path.is_file():
                name = path.relative_to(extracted).as_posix().replace("/", "\\")
                if name.casefold() not in _SERVICE_NAMES:
                    files[name.casefold()] = (path, name)

        archive_names = []
        if use_source_names:
            source_mpq = MPQ(source, editor=editor)
            archive_names = source_mpq.listfile(refresh=True, verbose=False)
        for name in archive_names:
            normalized = name.replace("/", "\\").lstrip("\\")
            key = normalized.casefold()
            if key in _SERVICE_NAMES:
                continue
            if key in files:
                files[key] = (files[key][0], normalized)
                continue
            path = source_mpq._extract_file_robust(name, temp / "recovered", verbose=False)
            if path is None:
                raise RuntimeError(f"Не удалось извлечь файл карты: {name}")
            files[key] = (path, normalized)

        retained = _screen_assets(files)
        prefixes = ("war3map.", "war3mapimported\\wc3objecteditor\\loadingscreen\\", "scripts\\", "ui\\", "units\\", "doodads\\",
                    "terrainart\\", "replaceabletextures\\teamcolor\\",
                    "replaceabletextures\\teamglow\\")
        retained.update({"war3mapmap.blp", "war3mapmapsh.blp", "war3mapmapdisable.blp",
                         "war3mappreview.tga", "war3mappath.tga"})
        moved = {
            key for key, (path, _) in files.items()
            if key not in retained and not key.startswith(prefixes)
            and not {"commandbuttons", "commandbuttonsdisabled"}.intersection(key.split("\\"))
            and path.suffix.casefold() in _MOVABLE_ASSET_SUFFIXES
        }
        imp = files.get("war3map.imp")
        if imp:
            version, entries = read_import_table(imp[0])
            filtered = [(flags, name) for flags, name in entries
                        if name.replace("/", "\\").casefold() not in moved
                        and not (flags in (5, 8)
                                 and ("war3mapimported\\" + name.replace("/", "\\")).casefold()
                                 in moved)]
            new_imp = temp / "imports.imp"
            write_import_table(new_imp, version, filtered)
            files["war3map.imp"] = (new_imp, imp[1])

        system_files = [(name, path) for key, (path, name) in files.items() if key not in moved]
        write_mpq(system_files, staged_map, compress=compress, add_attributes=add_attributes,
                  sector_size=sector_size, include_listfile=include_listfile)
        wts_path = files.get("war3map.wts", (temp / "war3map.wts", ""))[0]
        _wrap_war3_map(staged_map, header_source or source, files["war3map.w3i"][0], wts_path)
        with open_mpyq_archive(staged_map, listfile=include_listfile) as archive:
            if include_listfile and set(archive.files) != {name.encode("utf-8") for name, _ in system_files}:
                raise RuntimeError("Не прошла проверка списка файлов системной карты.")
            if not include_listfile and archive.read_file("(listfile)") is not None:
                raise RuntimeError("В защищённой карте остался список файлов MPQ.")
            for name, path in system_files:
                if archive.read_file(name) != path.read_bytes():
                    raise RuntimeError(f"Файл в системной карте отличается: {name}")

        create_embedded_mix(template, staged_mix,
                            (entry for key, entry in files.items() if key in moved),
                            editor=editor)
        os.replace(staged_mix, mix_out)
        try:
            os.replace(staged_map, map_out)
        except Exception:
            mix_out.unlink(missing_ok=True)
            raise
    return map_out, mix_out
