"""Minimal MPQ v0 writer for verified Warcraft III release archives."""
from __future__ import annotations

import logging
import math
import os
import shutil
import struct
import zlib
from pathlib import Path
from typing import Iterable

logger = logging.getLogger(__name__)

_HEADER = struct.Struct("<4sIIHHIIII")
_HASH_ENTRY = struct.Struct("<IIHHI")
_BLOCK_ENTRY = struct.Struct("<IIII")
_MPQ_SIGNATURE = b"MPQ\x1a"
_MPQ_FILE_EXISTS = 0x80000000
_MPQ_FILE_COMPRESS = 0x00000200
_MPQ_COMPRESSION_ZLIB = 0x02
_EMPTY_HASH = 0xFFFFFFFF
_CRYPT_TABLE: tuple[int, ...] | None = None


def _crypt_table() -> tuple[int, ...]:
    global _CRYPT_TABLE
    if _CRYPT_TABLE is None:
        table = [0] * 0x500
        seed = 0x00100001
        for first in range(0x100):
            for second in range(5):
                index = first + second * 0x100
                seed = (seed * 125 + 3) % 0x2AAAAB
                high = (seed & 0xFFFF) << 16
                seed = (seed * 125 + 3) % 0x2AAAAB
                table[index] = high | (seed & 0xFFFF)
        _CRYPT_TABLE = tuple(table)
    return _CRYPT_TABLE


def _hash_name(name: str, kind: int) -> int:
    normalized = name.replace("/", "\\").encode("utf-8")
    table = _crypt_table()
    seed1 = 0x7FED7FED
    seed2 = 0xEEEEEEEE
    for value in normalized:
        if 0x61 <= value <= 0x7A:
            value -= 0x20
        seed1 = table[(kind << 8) + value] ^ ((seed1 + seed2) & 0xFFFFFFFF)
        seed2 = (value + seed1 + seed2 + ((seed2 << 5) & 0xFFFFFFFF) + 3) & 0xFFFFFFFF
    return seed1


def _encrypt_words(payload: bytes, key: int) -> bytes:
    if len(payload) % 4:
        raise ValueError("MPQ encrypted tables must be DWORD aligned.")
    table = _crypt_table()
    words = struct.unpack(f"<{len(payload) // 4}I", payload)
    result = bytearray(len(payload))
    seed1 = key & 0xFFFFFFFF
    seed2 = 0xEEEEEEEE
    for index, plain in enumerate(words):
        seed2 = (seed2 + table[0x400 + (seed1 & 0xFF)]) & 0xFFFFFFFF
        cipher = plain ^ ((seed1 + seed2) & 0xFFFFFFFF)
        struct.pack_into("<I", result, index * 4, cipher)
        seed1 = (((~seed1 << 21) + 0x11111111) | (seed1 >> 11)) & 0xFFFFFFFF
        seed2 = (plain + seed2 + ((seed2 << 5) & 0xFFFFFFFF) + 3) & 0xFFFFFFFF
    return bytes(result)


def _packed_data(raw: bytes, compress: bool, *, sector_size: int
                 ) -> tuple[bytes, int]:
    if not compress or not raw:
        return raw, 0

    offsets = [4 * ((len(raw) + sector_size - 1) // sector_size + 1)]
    packed_sectors = []
    for offset in range(0, len(raw), sector_size):
        sector = raw[offset:offset + sector_size]
        candidate = bytes((_MPQ_COMPRESSION_ZLIB,)) + zlib.compress(sector, 9)
        stored = candidate if len(candidate) < len(sector) else sector
        packed_sectors.append(stored)
        offsets.append(offsets[-1] + len(stored))
    if offsets[-1] >= len(raw):
        return raw, 0
    return (struct.pack(f"<{len(offsets)}I", *offsets) + b"".join(packed_sectors),
            _MPQ_FILE_COMPRESS)


def write_mpq(files: Iterable[tuple[str, Path]], output: Path | str, *,
              compress: bool = True, hash_table_size: int | None = None,
              add_attributes: bool = False, include_listfile: bool = True,
              sector_size: int | str | None = None) -> Path:
    """Write an unencrypted MPQ v0 containing the given files.

    The output is committed atomically and preserves uncompressed member bytes.
    Omitting (listfile) leaves name-based lookups through the MPQ hash table intact.
    """
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    normalized: list[tuple[str, Path]] = []
    seen: set[str] = set()
    for name, local_path in files:
        internal = name.replace("/", "\\").lstrip("\\")
        if not internal or any(part in ("", ".", "..")
                               for part in internal.split("\\")):
            raise ValueError(f"Недопустимое внутреннее имя MPQ: {name}")
        key = internal.casefold()
        if key in seen:
            raise ValueError(f"Дублирующееся имя MPQ: {internal}")
        source = Path(local_path)
        if not source.is_file():
            raise FileNotFoundError(f"Не найден файл для MPQ: {source}")
        seen.add(key)
        normalized.append((internal, source))
    if seen.intersection({"(listfile)", "(attributes)", "(signature)"}):
        raise ValueError("Служебные файлы MPQ нельзя передавать как содержимое карты.")
    auto_sector_size = sector_size == "auto"
    if auto_sector_size:
        sector_size = None
    if sector_size is not None:
        if not isinstance(sector_size, int):
            raise ValueError("Размер сектора MPQ должен быть числом или значением auto.")
        if (sector_size < 512 or sector_size > 512 * (1 << 15)
                or sector_size & (sector_size - 1)):
            raise ValueError("Размер сектора MPQ должен быть степенью двойки от 512 до 16777216.")
        sector_shift = sector_size.bit_length() - 10
    else:
        sector_shift = 3
    normalized.sort(key=lambda item: item[0].casefold())
    listfile = ("\r\n".join(name for name, _ in normalized) + "\r\n").encode("utf-8")
    entries: list[tuple[str, bytes | Path]] = list(normalized)
    if include_listfile:
        entries.append(("(listfile)", listfile))
    if add_attributes:
        # MPQ attributes v1: version 100, CRC32 flag, then one checksum per
        # block-table entry. The reserved checksum for (attributes) itself is 0.
        checksums = [zlib.crc32(path.read_bytes()) & 0xFFFFFFFF
                     for _, path in normalized]
        if include_listfile:
            checksums.append(zlib.crc32(listfile) & 0xFFFFFFFF)
        checksums.append(0)
        attributes = struct.pack("<II", 100, 1) + struct.pack(
            f"<{len(checksums)}I", *checksums)
        entries.append(("(attributes)", attributes))
    if auto_sector_size:
        if compress:
            candidates = (1024, 2048, 4096, 8192, 16384, 32768)
            scores: list[tuple[int, int, int]] = []
            for candidate in candidates:
                packed_size = 0
                for _, source in entries:
                    raw = source if isinstance(source, bytes) else source.read_bytes()
                    packed_size += len(_packed_data(
                        raw, compress, sector_size=candidate)[0])
                scores.append((packed_size, abs(candidate - 4096), candidate))
            sector_size = min(scores)[2]
        else:
            sector_size = 4096
        sector_shift = sector_size.bit_length() - 10
        logger.info("Automatically selected MPQ sector size: %d bytes", sector_size)
    sector_size = 512 << sector_shift
    table_size = hash_table_size or max(1024, 1 << math.ceil(math.log2(max(2, len(entries) * 2))))
    if table_size < len(entries) or table_size & (table_size - 1):
        raise ValueError("Размер hash table должен быть степенью двойки и вмещать все файлы.")

    temp_output = output.with_name(output.name + ".building")
    try:
        block_entries: list[tuple[int, int, int, int]] = []
        with temp_output.open("wb") as stream:
            stream.write(b"\0" * _HEADER.size)
            for name, source in entries:
                offset = stream.tell()
                if not compress and isinstance(source, Path):
                    # Campaign chapters are already compressed MPQs.
                    with source.open("rb") as member:
                        shutil.copyfileobj(member, stream, length=1024 * 1024)
                    size = stream.tell() - offset
                    block_entries.append((offset, size, size, _MPQ_FILE_EXISTS))
                    continue
                raw = source if isinstance(source, bytes) else source.read_bytes()
                stored, compression_flags = _packed_data(
                    raw, compress, sector_size=sector_size)
                stream.write(stored)
                flags = _MPQ_FILE_EXISTS | compression_flags
                block_entries.append((offset, len(stored), len(raw), flags))

            hash_table_position = stream.tell()
            hash_entries = [(_EMPTY_HASH, _EMPTY_HASH, 0xFFFF, 0xFF, 0xFFFFFFFF)
                            for _ in range(table_size)]
            for block_index, (name, _) in enumerate(entries):
                slot = _hash_name(name, 0) % table_size
                for _ in range(table_size):
                    if hash_entries[slot][0] == _EMPTY_HASH:
                        hash_entries[slot] = (
                            _hash_name(name, 1), _hash_name(name, 2), 0, 0,
                            block_index)
                        break
                    slot = (slot + 1) % table_size
                else:
                    raise RuntimeError("Не удалось разместить имя в MPQ hash table.")
            hash_payload = b"".join(_HASH_ENTRY.pack(*entry) for entry in hash_entries)
            stream.write(_encrypt_words(hash_payload, _hash_name("(hash table)", 3)))

            block_table_position = stream.tell()
            block_payload = b"".join(_BLOCK_ENTRY.pack(*entry) for entry in block_entries)
            stream.write(_encrypt_words(block_payload, _hash_name("(block table)", 3)))
            archive_size = stream.tell()
            stream.seek(0)
            stream.write(_HEADER.pack(
                _MPQ_SIGNATURE, _HEADER.size, archive_size, 0, sector_shift,
                hash_table_position, block_table_position,
                table_size, len(block_entries)))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_output, output)
    except Exception:
        temp_output.unlink(missing_ok=True)
        raise
    logger.info("Created MPQ v0: %s files=%d hash_table=%d bytes=%d",
                output, len(entries), table_size, output.stat().st_size)
    return output
