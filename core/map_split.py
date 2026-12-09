"""Create a system-only Warcraft map and an embedded .mix of its imports."""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from .mix_archive import create_embedded_mix
from .mpq import MPQ, SERVICE_FILES, _STANDARD_MAP_NAMES_LOWER, open_mpyq_archive
from .mpq_writer import write_mpq


_MAP_SYSTEM_NAMES = {
    "war3map.w3i", "war3map.w3e", "war3map.wpm", "war3map.doo",
    "war3mapunits.doo", "war3map.imp", "war3map.db", "war3map.j",
    "war3map.wtg", "war3map.wct", "war3map.wts", "war3map.w3u",
    "war3map.w3t", "war3map.w3b", "war3map.w3d", "war3map.w3a",
    "war3map.w3h", "war3map.w3q", *_STANDARD_MAP_NAMES_LOWER,
}


def _is_map_system_file(internal: str) -> bool:
    normalized = internal.replace("/", "\\").lstrip("\\")
    if normalized.casefold() in {s.casefold() for s in SERVICE_FILES}:
        return True
    if "\\" in normalized:
        return False
    return normalized.casefold() in _MAP_SYSTEM_NAMES


def create_system_only_map(source_map: Path | str, extracted_dir: Path | str,
                           output_map: Path | str, output_mix: Path | str,
                           mix_template: Path | str, *,
                           editor: Path | str | None = None) -> tuple[Path, Path]:
    """Create a new map containing only engine/editor map files plus a .mix.

    The source archive and its extracted working directory are read-only inputs.
    All non-system files are copied into the MIX payload and removed from a
    staged copy of the map. Both destination files must be new paths.
    """
    source = Path(source_map).resolve()
    extracted = Path(extracted_dir).resolve()
    map_out = Path(output_map).resolve()
    mix_out = Path(output_mix).resolve()
    template = Path(mix_template).resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Карта не найдена: {source}")
    if not extracted.is_dir():
        raise FileNotFoundError(f"Распакованная карта не найдена: {extracted}")
    if map_out in (source, mix_out) or mix_out in (source, map_out):
        raise ValueError("Исходная карта и выходные пути должны быть разными.")
    if map_out.exists() or mix_out.exists():
        raise FileExistsError("Файл назначения уже существует; выберите новые имена.")

    map_out.parent.mkdir(parents=True, exist_ok=True)
    mix_out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="map_split_", dir=map_out.parent) as temp_name:
        temp = Path(temp_name)
        staged_map = temp / map_out.name
        staged_mix = temp / mix_out.name
        shutil.copy2(source, staged_map)

        # Start with all files known to the open editor session, then union the
        # archive's listfile so resources the UI did not materialize are kept.
        local_files: dict[str, tuple[Path, str]] = {}
        for item in extracted.rglob("*"):
            if item.is_file():
                rel = item.relative_to(extracted).as_posix().replace("/", "\\")
                if rel.casefold() not in {s.casefold() for s in SERVICE_FILES}:
                    local_files[rel.casefold()] = (item, rel)

        source_mpq = MPQ(source, editor=editor)
        archive_names = source_mpq.listfile(refresh=True, verbose=False)
        known = set(local_files)
        for name in archive_names:
            normalized = name.replace("/", "\\").lstrip("\\")
            if normalized.casefold() in known or normalized in SERVICE_FILES:
                continue
            if _is_map_system_file(normalized):
                continue
            extracted_file = source_mpq._extract_file_robust(
                name, temp / "recovered", verbose=False)
            if extracted_file and extracted_file.is_file():
                local_files[normalized.casefold()] = (extracted_file, normalized)

        move_entries = [
            (path, name)
            for path, name in local_files.values()
            if not _is_map_system_file(name)
        ]
        # Preserve the original archive spelling when it is available.
        original_names = {n.replace("/", "\\").casefold(): n.replace("/", "\\")
                          for n in archive_names}
        move_entries = [(path, original_names.get(name.casefold(), name))
                        for path, name in move_entries]

        create_embedded_mix(template, staged_mix, move_entries, editor=editor)

        # Rebuild the system map instead of deleting entries in-place. This
        # drops obsolete CRC metadata from removed assets and writes a fresh
        # (attributes) table for the retained files.
        empty_imp = temp / "war3map.imp"
        empty_imp.write_bytes(b"\x01\x00\x00\x00\x00\x00\x00\x00")
        system_files = [
            (name, path) for path, name in local_files.values()
            if _is_map_system_file(name)
            and name.casefold() != "war3map.imp"
        ]
        system_files.append(("war3map.imp", empty_imp))
        write_mpq(system_files, staged_map, compress=True, add_attributes=True)
        with open_mpyq_archive(staged_map, listfile=True) as archive:
            if archive.read_file("war3map.imp") != empty_imp.read_bytes():
                raise RuntimeError("В системной карте не очищен war3map.imp.")
            system_names = {name.casefold() for name, _ in system_files}
            actual = {name.decode("utf-8", "replace") if isinstance(name, bytes)
                      else str(name) for name in archive.files or []}
            if not system_names.issubset({name.casefold() for name in actual}):
                raise RuntimeError("В системной карте отсутствуют системные файлы.")

        # Outputs are committed only after both staged artifacts pass checks.
        os.replace(staged_map, map_out)
        try:
            os.replace(staged_mix, mix_out)
        except Exception:
            map_out.unlink(missing_ok=True)
            raise
    return map_out, mix_out
