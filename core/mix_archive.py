"""Build MPQ payloads embedded in Warcraft ``.mix`` executable stubs."""
from __future__ import annotations

import os
import hashlib
import struct
import tempfile
from pathlib import Path
from typing import Iterable

from .mpq import MPQ, open_mpyq_archive


def _payload_offset(path: Path) -> tuple[int, int]:
    """Return the embedded MPQ offset and its declared byte length."""
    size = path.stat().st_size
    with path.open("rb") as stream:
        pos = 0
        chunk_size = 1024 * 1024
        while pos < size:
            stream.seek(pos)
            chunk = stream.read(min(chunk_size, size - pos))
            for magic in (b"MPQ\x1a", b"MPQ\x1b"):
                scan = 0
                while True:
                    local = chunk.find(magic, scan)
                    if local < 0:
                        break
                    offset = pos + local
                    stream.seek(offset + 4)
                    raw = stream.read(8)
                    if len(raw) == 8:
                        header_size, archive_size = struct.unpack("<II", raw)
                        if (32 <= header_size <= 208 and archive_size >= header_size
                                and offset + archive_size <= size):
                            return offset, archive_size
                    scan = local + 1
            pos += max(1, min(chunk_size, size - pos) - 3)
    raise ValueError(f"В {path.name} не найден встроенный MPQ.")


def create_embedded_mix(template: Path | str, output: Path | str,
                        files: Iterable[tuple[Path | str, str]], *,
                        editor: Path | str | None = None) -> Path:
    """Copy a .mix executable stub and replace its appended MPQ with files.

    ``files`` contains (local_path, archive_path) pairs. The source template
    is never modified. The MPQ payload is built with MPQEditor and verified
    through mpyq before the output is atomically installed.
    """
    template = Path(template).resolve()
    output = Path(output).resolve()
    if not template.is_file():
        raise FileNotFoundError(f"Шаблон MIX не найден: {template}")
    if template == output:
        raise ValueError("Выходной MIX не может совпадать с шаблоном.")
    entries: list[tuple[Path, str]] = []
    seen: set[str] = set()
    for local, name in files:
        local = Path(local).resolve()
        if not local.is_file():
            raise FileNotFoundError(f"Файл для MIX не найден: {local}")
        internal = str(name).replace("/", "\\").lstrip("\\")
        key = internal.casefold()
        if not internal or key in seen:
            raise ValueError(f"Повторный или пустой путь внутри MIX: {name!r}")
        seen.add(key)
        entries.append((local, internal))

    offset, _ = _payload_offset(template)
    with tempfile.TemporaryDirectory(prefix="mix_build_") as temp_name:
        temp = Path(temp_name)
        payload = temp / "payload.mpq"
        verify_dir = temp / "verified"
        verify_dir.mkdir()
        script = temp / "build.txt"
        mpq = MPQ(template, editor=editor)
        payload_arg = mpq._script_quote(mpq._convert(str(payload)))
        commands = [f"new {payload_arg} {max(128, len(entries) + 32)}"]
        for local, internal in entries:
            source_arg = mpq._script_quote(mpq._convert(str(local)))
            commands.append(
                f"add {payload_arg} {source_arg} "
                f"{mpq._script_quote(internal)}")
        verify_arg = mpq._script_quote(mpq._convert(str(verify_dir)))
        commands.append(f"extract {payload_arg} "
                        f"{mpq._script_quote('*')} {verify_arg} /fp")
        commands.append("close")
        script.write_text("\r\n".join(commands) + "\r\n", encoding="utf-8")
        rc, stdout, stderr = mpq._run(
            ["script", mpq._convert(str(script))], timeout=1800)
        if rc != 0 or not payload.is_file():
            details = (stdout + "\n" + stderr).strip()
            raise RuntimeError(details or f"MPQEditor завершился с кодом {rc}.")

        # Verify extracted bytes through MPQEditor. mpyq cannot decode every
        # compression codec MPQEditor may choose for imported assets.
        for local, internal in entries:
            rel = Path(internal.replace("\\", "/"))
            recovered = verify_dir.joinpath(*rel.parts)
            if not recovered.is_file():
                raise RuntimeError(f"MIX не содержит добавленный файл: {internal}")
            if hashlib.sha256(recovered.read_bytes()).digest() != hashlib.sha256(local.read_bytes()).digest():
                raise RuntimeError(f"Файл в MIX отличается от исходного: {internal}")

        # The listfile verifies the full path set independently of compression.
        with open_mpyq_archive(payload, listfile=True) as archive:
            actual = {name.decode("utf-8", "replace") if isinstance(name, bytes) else str(name)
                      for name in archive.files or []}
            expected = {internal for _, internal in entries}
            if not {name.casefold() for name in expected}.issubset(
                    {name.casefold() for name in actual}):
                raise RuntimeError("Встроенный MPQ не содержит ожидаемые пути файлов.")

        output.parent.mkdir(parents=True, exist_ok=True)
        tmp_output = output.with_name(output.name + ".building")
        try:
            with template.open("rb") as source, tmp_output.open("wb") as dest:
                remaining = offset
                while remaining:
                    chunk = source.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise OSError("Шаблон MIX неожиданно закончился.")
                    dest.write(chunk)
                    remaining -= len(chunk)
                with payload.open("rb") as archive_file:
                    while chunk := archive_file.read(1024 * 1024):
                        dest.write(chunk)
                dest.flush()
                os.fsync(dest.fileno())
            tmp_output.replace(output)
        except Exception:
            tmp_output.unlink(missing_ok=True)
            raise

    # Confirm that the copied PE prefix and replacement archive are readable.
    new_offset, new_size = _payload_offset(output)
    if new_offset != offset or new_offset + new_size != output.stat().st_size:
        output.unlink(missing_ok=True)
        raise RuntimeError("Полученный MIX имеет неверную границу MPQ.")
    with open_mpyq_archive(output, listfile=True) as archive:
        actual = {name.decode("utf-8", "replace") if isinstance(name, bytes) else str(name)
                  for name in archive.files or []}
        expected = {internal for _, internal in entries}
        if not {name.casefold() for name in expected}.issubset(
                {name.casefold() for name in actual}):
            output.unlink(missing_ok=True)
            raise RuntimeError("Не прошла проверка списка файлов MIX.")
    return output
