# mpq.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
mpq.py — кроссплатформенная обёртка над MPQEditor.exe (Ladik's MPQ Editor).

Поведение MPQEditor 3.6.0.868:
  • add <arc> <file> <target>            — перезаписывает; target обязателен.
  • add <arc> <folder> "\" /r            — на большой папке (400+ файлов,
                                            длинные пути) может удалить архив
                                            и вернуть rc=0. → В repack()
                                            НЕ ИСПОЛЬЗУЕМ.
  • extract <arc> <name> <dir>           — работает (открывает архив сам).
                                            НО: name интерпретируется как
                                            glob-паттерн, а [brackets] —
                                            как character class. Для файлов
                                            вида [Stone]_Big(a).mdx extract
                                            по имени НЕ НАХОДИТ файл.
  • list <arc>                           — ТРЕБУЕТ предварительного open;
                                            без него выдаёт "Failed to open".
                                            → НЕ ИСПОЛЬЗУЕМ в list().
  • delete <arc> <name>                  — одиночный (wildcard нет).
  • rename / move / htsize / flush       — работают.
  • script <file>                        — N команд = 1 subprocess.

Стратегия extract_all():
  • bulk `extract <arc> * <dir> /fp` — быстрый путь;
  • сверка с (listfile): недостающие извлекаем _extract_file_robust():
      - сначала MPQEditor extract (работает для обычных имён);
      - если файл содержит [brackets] (MPQEditor путает их с маской) —
        читаем через mpyq (точный hash от имени, без pattern-matching).

Стратегия repack():
  1) sanity: архив не пуст (иначе — из .bak или RuntimeError);
  2) drop_missing: удалить файлы, которых нет в extracted/;
     ИСКЛЮЧЕНИЕ: файлы с [brackets] в имени не удаляем никогда
     (MPQEditor может путать их с wildcard);
  3) добавить поштучно ТОЛЬКО: also_add (war3map.db, .imp, .w3i, .w3u, …)
     + новые файлы (есть в extracted/, нет в архиве);
  4) verify через extract.

war3map.imp собирается из extracted/ и НЕ включает стандартные файлы
карты (war3map.w3i/w3e/…, war3mapMap.blp, war3mapMisc.txt и т.п.) —
они читаются движком напрямую из корня архива.
"""
from __future__ import annotations

import argparse
import bz2
from contextlib import contextmanager
import fnmatch
import logging
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path, PurePosixPath
from typing import Iterable

logger = logging.getLogger(__name__)

try:
    import mpyq as _mpyq_module
    HAS_MPYQ = True

    class MpyqArchive(_mpyq_module.MPQArchive):
        def get_hash_table_entry(self, filename):
            if isinstance(filename, str):
                filename = filename.replace("/", "\\").encode("utf-8")
            if not hasattr(self, "_entries_by_hash"):
                self._entries_by_hash = {}
                for entry in self.hash_table:
                    if entry.block_table_index < len(self.block_table):
                        self._entries_by_hash.setdefault((entry.hash_a, entry.hash_b), entry)
            return self._entries_by_hash.get((self._hash(filename, "HASH_A"),
                                              self._hash(filename, "HASH_B")))

        def read_file(self, filename, force_decompress=False):
            entry = self.get_hash_table_entry(filename)
            if entry is None:
                return None
            block = self.block_table[entry.block_table_index]
            flags = block.flags
            if flags & _mpyq_module.MPQ_FILE_EXISTS and block.size == 0:
                return b""
            if (not flags & _mpyq_module.MPQ_FILE_EXISTS or not block.archived_size
                    or flags & (_mpyq_module.MPQ_FILE_IMPLODE | _mpyq_module.MPQ_FILE_ENCRYPTED
                                | _mpyq_module.MPQ_FILE_SINGLE_UNIT)):
                return super().read_file(filename, force_decompress)

            self.file.seek(self.header["offset"] + block.offset)
            data = self.file.read(block.archived_size)
            if len(data) != block.archived_size:
                raise EOFError("Truncated MPQ block")
            if not flags & _mpyq_module.MPQ_FILE_COMPRESS:
                # Raw blocks have no sector offset table.
                if len(data) != block.size:
                    raise ValueError("Invalid size for an uncompressed MPQ block")
                return data

            sector_size = 512 << self.header["sector_size_shift"]
            count = (block.size + sector_size - 1) // sector_size
            table_size = 4 * (count + 1 + bool(flags & _mpyq_module.MPQ_FILE_SECTOR_CRC))
            if table_size > len(data):
                raise ValueError("Truncated MPQ sector table")
            offsets = struct.unpack_from(f"<{count + 1}I", data)
            if offsets[0] < table_size or offsets[-1] > len(data):
                raise ValueError("Invalid MPQ sector offsets")
            result = bytearray()
            for index, (start, end) in enumerate(zip(offsets, offsets[1:])):
                expected = min(sector_size, block.size - index * sector_size)
                if end <= start or end - start > expected:
                    raise ValueError("Invalid MPQ sector size")
                sector = data[start:end]
                # A compressed block can contain raw sectors. Measure each
                # sector against its own expected size, including the last one.
                if force_decompress or len(sector) < expected:
                    method, payload = sector[0], sector[1:]
                    if method == 2:
                        sector = zlib.decompress(payload)
                    elif method == 16:
                        sector = bz2.decompress(payload)
                    else:
                        raise RuntimeError(f"Unsupported MPQ compression type: {method}")
                if len(sector) != expected:
                    raise ValueError("Invalid decoded MPQ sector size")
                result.extend(sector)
            return bytes(result)

except ImportError:
    _mpyq_module = None
    HAS_MPYQ = False
    MpyqArchive = None

VERBOSE = os.environ.get("MPQ_VERBOSE") == "1"
DEFAULT_TIMEOUT = 120
BULK_TIMEOUT = 1800
USE_FULL_PATHS = True
SERVICE_FILES = {"(listfile)", "(attributes)", "(signature)"}
MAP_REQUIRED = {"war3map.w3i", "war3map.w3e"}
HTSIZE_CANDIDATES = (1024, 2048, 4096, 8192, 16384, 32768)
NEW_FILES_WARN_THRESHOLD = 50
_BAD_PREFIXES = ("2%A\\", "2%A/", "2%E\\", "2%E/", "%A\\", "%A/",
                 "%E\\", "%E/", "\x00", "\x02")

#: Стандартные файлы карты в КОРНЕ архива, которые НЕ должны попадать в
#: war3map.imp (движок читает их по имени) и которые нельзя считать
#: «импортированными пользователем». Все в lower-case.
_STANDARD_MAP_NAMES_LOWER = {
    "war3mapmap.blp",
    "war3mapmapsh.blp",
    "war3mapmapdisable.blp",
    "war3mappreview.tga",
    "war3mappath.tga",
    "war3mapmisc.txt",
    "war3mapskin.txt",
    "war3mapextra.txt",
    "war3mapunits.doo",
}

#: Символы в имени файла, при наличии которых мы НЕ удаляем файл из
#: архива в drop_missing. Причина: MPQEditor может интерпретировать
#: такие имена как wildcard-паттерны, а цена ошибки (потеря
#: пользовательского ресурса) слишком высока.
_PROTECTED_FROM_DELETE_CHARS = ("[", "]")


# ─────────────────────── поиск редактора ───────────────────────

def find_editor() -> Path | None:
    candidates: list[Path] = []
    # PyInstaller: __file__ = путь к временной копии (onefile)
    # или к директории exe (onedir). Надёжнее — рядом с sys.executable.
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "MPQEditor.exe")
        candidates.append(Path(sys.executable).parent / "MPQEditor.exe")
    here = Path(__file__).resolve().parent
    candidates.extend([
        here / "MPQEditor.exe",
        Path.cwd() / "MPQEditor.exe",
        Path(r"C:\Program Files\MPQEditor\MPQEditor.exe"),
        Path(r"C:\Program Files (x86)\MPQEditor\MPQEditor.exe"),
        Path.home() / ".wine/drive_c/Program Files/MPQEditor/MPQEditor.exe",
        Path.home() / ".wine/drive_c/Program Files (x86)/MPQEditor/MPQEditor.exe",
    ])
    for c in candidates:
        if c.is_file():
            return c
    return None


def is_windows() -> bool:
    return os.name == "nt"


def wine_prefix_for(editor: Path) -> Path | None:
    parts = editor.resolve().parts
    for i, p in enumerate(parts):
        if p == "drive_c" and i > 0:
            return Path(*parts[:i])
    return None


def unix_to_wine_path(p: Path, prefix: Path | None) -> str:
    p = Path(p).resolve()
    if prefix is not None:
        try:
            rel = p.relative_to(prefix / "drive_c")
            return "C:\\" + str(rel).replace("/", "\\")
        except ValueError:
            pass
    return "Z:" + str(p).replace("/", "\\")


def _clean_stderr(text: str) -> str:
    if not text:
        return ""
    noise = ("wine:", "err:", "fixme:", "warn:")
    return "\n".join(ln for ln in text.splitlines()
                     if not ln.startswith(noise))


class _MPQOffsetView:
    """File view starting at an embedded MPQ payload."""
    def __init__(self, stream, offset: int):
        self.stream = stream
        self.offset = offset
        self.stream.seek(offset)

    def seek(self, offset: int, whence: int = 0):
        if whence == 0:
            return self.stream.seek(self.offset + offset, 0)
        if whence == 1:
            return self.stream.seek(offset, 1)
        return self.stream.seek(offset, 2)

    def read(self, size: int = -1):
        return self.stream.read(size)


@contextmanager
def open_mpyq_archive(path: Path | str, *, listfile: bool = False):
    """Open regular MPQs, Warcraft maps, and MPQ payloads appended to stubs."""
    if not HAS_MPYQ:
        raise RuntimeError("mpyq is not installed")
    stream = Path(path).open("rb")
    try:
        magic = stream.read(4)
        view = stream
        if magic in (b"MPQ\x1a", b"MPQ\x1b"):
            stream.seek(0)
        else:
            stream.seek(0)
            stream.seek(0, os.SEEK_END)
            file_size = stream.tell()
            scan_at = 0
            offset = None
            chunk_size = 1024 * 1024
            while scan_at < file_size and offset is None:
                stream.seek(scan_at)
                chunk = stream.read(min(chunk_size, file_size - scan_at))
                for sig in (b"MPQ\x1a", b"MPQ\x1b"):
                    search = 0
                    while True:
                        local = chunk.find(sig, search)
                        if local < 0:
                            break
                        candidate = scan_at + local
                        stream.seek(candidate + 4)
                        header = stream.read(8)
                        if len(header) == 8:
                            header_size, archive_size = struct.unpack("<II", header)
                            if (32 <= header_size <= 208 and archive_size >= header_size
                                    and candidate + archive_size <= file_size):
                                offset = candidate
                                break
                        search = local + 1
                    if offset is not None:
                        break
                scan_at += max(1, min(chunk_size, file_size - scan_at) - 3)
            if offset is None:
                raise ValueError("MPQ archive header was not found in container")
            view = _MPQOffsetView(stream, offset)
        yield MpyqArchive(view, listfile=listfile)
    finally:
        stream.close()


def _is_clean_internal(name: str) -> bool:
    if not name:
        return False
    low = name.lower()
    for b in _BAD_PREFIXES:
        if low.startswith(b.lower()):
            return False
    return True


def _is_protected_from_delete(name: str) -> bool:
    """Имена с [brackets] не удаляем из архива — см. drop_missing."""
    if not name:
        return False
    return any(c in name for c in _PROTECTED_FROM_DELETE_CHARS)


def _norm_rel(s: str) -> str:
    return s.replace("/", "\\").lower()


# ─────────────────────── класс MPQ ───────────────────────

class MPQ:
    """Обёртка над одним архивом MPQEditor."""

    def __init__(self, archive: Path | str,
                 editor: Path | str | None = None,
                 timeout: int = DEFAULT_TIMEOUT):
        self.archive = Path(archive).resolve()
        self.editor = Path(editor) if editor else find_editor()
        if not self.editor or not self.editor.is_file():
            raise FileNotFoundError("MPQEditor.exe не найден.")
        if not self.archive.is_file():
            raise FileNotFoundError(f"Архив не найден: {self.archive}")
        self.wine = (not is_windows()) and shutil.which("wine") is not None
        self.prefix = wine_prefix_for(self.editor) if self.wine else None
        self.timeout = timeout
        self._listfile_cache: list[str] | None = None

    def __enter__(self) -> "MPQ": return self
    def __exit__(self, *exc) -> None: return None

    def _convert(self, arg: str | Path) -> str:
        if isinstance(arg, Path):
            arg = str(arg)
        if self.wine and arg.startswith("/"):
            return unix_to_wine_path(Path(arg), self.prefix)
        return arg

    def _run(self, args: list[str],
             timeout: int | None = None) -> tuple[int, str, str]:
        prepared = [self._convert(a) for a in args]
        cmd = (["wine", str(self.editor)] if self.wine
               else [str(self.editor)]) + prepared
        logger.debug("MPQ command: %r", cmd)
        t = timeout if timeout is not None else self.timeout
        try:
            r = subprocess.run(
                cmd, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=t,
            )
        except subprocess.TimeoutExpired:
            logger.exception("MPQ command timed out: %r", cmd)
            return -1, "", f"Таймаут {t} сек"
        except OSError as e:
            logger.exception("Could not start MPQ command: %r", cmd)
            return -1, "", f"Не удалось запустить: {e}"
        logger.debug("MPQ result rc=%s stdout=%r stderr=%r",
                     r.returncode, (r.stdout or "")[:16000],
                     _clean_stderr(r.stderr or "")[:16000])
        return (r.returncode, r.stdout or "",
                _clean_stderr(r.stderr or ""))

    @staticmethod
    def _script_quote(value: str) -> str:
        return '"' + value.replace('"', '\\"') + '"'

    def run_script(self, commands: list[str], *,
                   timeout: int = BULK_TIMEOUT) -> bool:
        """Run many archive commands in one MPQEditor/Wine process."""
        if not commands:
            return True
        script_path = None
        try:
            fd, script_name = tempfile.mkstemp(prefix="mpq_batch_", suffix=".txt")
            script_path = Path(script_name)
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
                stream.write("\r\n".join(commands) + "\r\n")
            rc, _, _ = self._run(["script", str(script_path)], timeout=timeout)
            self._invalidate_listfile()
            return rc == 0
        except OSError:
            return False
        finally:
            if script_path is not None:
                try:
                    script_path.unlink()
                except OSError:
                    pass

    def _print_cmd(self, args: list[str]) -> None:
        parts = (["wine"] if self.wine else []) + [str(self.editor)] + args
        print("      $ " + " ".join(parts))

    # ── listfile / list ──

    def listfile(self, out_dir: Path | str | None = None,
                 verbose: bool = VERBOSE,
                 refresh: bool = False) -> list[str]:
        """
        Список файлов через (listfile) — `extract (listfile)`.

        Работает без предварительного `open`. `MPQEditor list <archive>`
        без open возвращает "Failed to open MPQ" → пусто. Поэтому
        для получения списка используем именно `extract (listfile)`.
        """
        if self._listfile_cache is not None and not refresh:
            return list(self._listfile_cache)

        if out_dir is not None:
            local_listfile = Path(out_dir) / "(listfile)"
            if local_listfile.is_file():
                try:
                    names = [line.strip() for line in local_listfile.read_text(
                        encoding="utf-8", errors="replace").splitlines() if line.strip()]
                    if names:
                        self._listfile_cache = names
                        return list(names)
                except OSError:
                    pass

        if HAS_MPYQ:
            try:
                with open_mpyq_archive(self.archive, listfile=True) as archive:
                    if archive.files:
                        names = [name.decode("utf-8", errors="replace")
                                 if isinstance(name, bytes) else str(name)
                                 for name in archive.files if name]
                        self._listfile_cache = names
                        return list(names)
            except Exception:
                pass

        own_tmp = False
        if out_dir is None:
            out_dir = Path(tempfile.mkdtemp(prefix="mpq_lf_"))
            own_tmp = True
        else:
            out_dir = Path(out_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
        try:
            lf_file = out_dir / "(listfile)"
            if lf_file.exists():
                lf_file.unlink()
            self.extract("(listfile)", out_dir, verbose=verbose)
            if not lf_file.is_file():
                self._listfile_cache = []
                return []
            with open(lf_file, "r", encoding="utf-8",
                      errors="replace") as f:
                names = [line.strip() for line in f if line.strip()]
            self._listfile_cache = names
            return list(names)
        finally:
            if own_tmp:
                shutil.rmtree(out_dir, ignore_errors=True)

    def _invalidate_listfile(self) -> None:
        self._listfile_cache = None

    def list(self, verbose: bool = VERBOSE) -> list[str]:
        """
        Список файлов в архиве.
        Алиас listfile(), т.к. MPQEditor `list <archive>` без open
        возвращает пусто в консольном режиме.
        """
        return self.listfile(verbose=verbose)

    # ── extract ──

    def extract(self, internal_name: str, out_dir: Path | str,
                verbose: bool = VERBOSE) -> Path | None:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        flat = out_dir / Path(internal_name.replace("\\", "/")).name
        if flat.exists():
            try:
                flat.unlink()
            except OSError:
                pass
        if HAS_MPYQ:
            try:
                with open_mpyq_archive(self.archive) as archive:
                    # Empty maps lack most optional members. Avoid starting Wine
                    # for each exact ASCII name known to be absent.
                    if (internal_name.isascii() and not any(c in internal_name for c in "*?[]")
                            and archive.get_hash_table_entry(internal_name) is None):
                        return None
                    data = archive.read_file(internal_name)
                if data is not None:
                    flat.write_bytes(data)
                    return flat
            except Exception:
                pass
        args = ["extract", str(self.archive), internal_name, str(out_dir)]
        if verbose:
            self._print_cmd(args)
        rc, _, err = self._run(args)
        if verbose and rc != 0 and err:
            print(f"      ! rc={rc} {err.strip()[:200]}")
        return flat if flat.is_file() else None

    def _extract_via_mpyq(self, internal_name: str,
                          out_dir: Path,
                          verbose: bool = VERBOSE) -> Path | None:
        """
        Извлекает файл через mpyq — читает по ТОЧНОМУ хешу от имени,
        без glob/character-class интерпретации.

        Нужен для файлов вроде [Stone]_Big(a).mdx: MPQEditor extract
        трактует [] как character class и «не находит» такой файл,
        хотя он есть в архиве и в (listfile).
        """
        if not HAS_MPYQ:
            return None
        try:
            with open_mpyq_archive(self.archive) as archive:
                data = archive.read_file(internal_name)
        except Exception as e:
            if verbose:
                print(f"      ! mpyq: {internal_name}: {e}")
            return None
        if data is None:
            return None
        flat = out_dir / Path(internal_name.replace("\\", "/")).name
        try:
            flat.parent.mkdir(parents=True, exist_ok=True)
            flat.write_bytes(data)
        except OSError as e:
            if verbose:
                print(f"      ! mpyq: не записать {flat}: {e}")
            return None
        if verbose:
            print(f"      → mpyq: извлечён {internal_name} "
                  f"({len(data)} байт)")
        return flat

    def _extract_file_robust(self, internal_name: str,
                             out_dir: Path,
                             verbose: bool = VERBOSE) -> Path | None:
        """
        Извлекает ОДИН файл надёжно:
          1) MPQEditor extract — быстро, работает для обычных имён;
          2) mpyq.read_file   — точный hash, без pattern-matching.
        """
        p = self.extract(internal_name, out_dir, verbose=verbose)
        if p:
            return p
        return self._extract_via_mpyq(internal_name, out_dir,
                                      verbose=verbose)

    def extract_all(self, out_dir: Path | str, mask: str = "*",
                    structure: bool = True,
                    verbose: bool = VERBOSE) -> bool:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        if HAS_MPYQ:
            native = self._extract_all_via_mpyq(out_dir, mask=mask)
            if native is True:
                return True
            # If mpyq cannot read a compression method used by this archive,
            # let MPQEditor handle the whole archive in one invocation. Avoid
            # the old listfile + one-process-per-missing-file retry sequence.
        archive_arg = self._script_quote(self._convert(str(self.archive)))
        output_arg = self._script_quote(self._convert(str(out_dir.resolve())))
        bulk_command = (f"extract {archive_arg} {self._script_quote(mask)} "
                        f"{output_arg}" + (" /fp" if USE_FULL_PATHS else ""))
        commands = [bulk_command,
                    f"extract {archive_arg} {self._script_quote('(listfile)')} {output_arg}"]
        ran_batch = self.run_script(commands, timeout=BULK_TIMEOUT)
        if not ran_batch:
            args = ["extract", str(self.archive), mask, str(out_dir)]
            if USE_FULL_PATHS:
                args.append("/fp")
            if verbose:
                self._print_cmd(args)
            rc, _, err = self._run(args, timeout=BULK_TIMEOUT)
            if verbose and rc != 0 and err:
                print(f"      ! rc={rc} {err.strip()[:200]}")
            if rc != 0:
                return False

        if structure:
            self._restore_structure(out_dir, mask=mask, verbose=verbose)
        self._extract_missing_individually(out_dir, mask=mask,
                                           verbose=verbose)
        return True

    def _extract_all_via_mpyq(self, out_dir: Path, *, mask: str = "*") -> bool | None:
        """Extract a complete archive natively; return None if any file fails."""
        try:
            with open_mpyq_archive(self.archive) as archive:
                names = archive.files
                if not names:
                    return None
                normalized_mask = mask.replace("\\", "/").casefold()
                failed = False
                for raw_name in names:
                    try:
                        internal = raw_name.decode("utf-8") if isinstance(raw_name, bytes) else str(raw_name)
                        internal = internal.replace("\\", "/")
                        if not fnmatch.fnmatchcase(internal.casefold(), normalized_mask):
                            continue
                        relative = PurePosixPath(internal)
                        if (not relative.parts or relative.is_absolute()
                                or any(part in ("", ".", "..") for part in relative.parts)
                                or ":" in internal):
                            failed = True
                            continue
                        payload = archive.read_file(raw_name)
                        if payload is None:
                            failed = True
                            continue
                        target = out_dir.joinpath(*relative.parts)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(payload)
                    except Exception:
                        failed = True
                return None if failed else True
        except Exception:
            return None

    def _extract_missing_individually(self, out_dir: Path,
                                      mask: str = "*",
                                      verbose: bool = VERBOSE) -> None:
        """
        Извлекает поштучно файлы, которые bulk-extract пропустил.
        Для файлов с [] — использует mpyq (см. _extract_file_robust).
        """
        try:
            names = self.listfile(out_dir, verbose=False, refresh=True)
        except Exception:
            return
        if not names:
            return

        if mask and mask != "*":
            pattern = mask.replace("\\", "/").lower()
            names = [n for n in names
                     if fnmatch.fnmatch(n.replace("\\", "/").lower(),
                                        pattern)]

        missing: list[str] = []
        for internal in names:
            rel = internal.replace("\\", "/").lstrip("/")
            if not rel or rel in SERVICE_FILES:
                continue
            flat = out_dir / Path(rel).name
            structured = out_dir / rel
            if not flat.is_file() and not structured.is_file():
                missing.append(internal)

        if not missing:
            return

        if verbose:
            print(f"      → fallback: {len(missing)} файлов не извлечены "
                  f"bulk-командой, извлекаю поштучно")

        still_missing: list[str] = []
        for n in missing:
            try:
                p = self._extract_via_mpyq(n, out_dir, verbose=False)
                if not p:
                    still_missing.append(n)
            except Exception:
                still_missing.append(n)

        if still_missing:
            archive_arg = self._script_quote(self._convert(str(self.archive)))
            output_arg = self._script_quote(self._convert(str(out_dir.resolve())))
            commands = [
                f"extract {archive_arg} {self._script_quote(name)} {output_arg} /fp"
                for name in still_missing
            ]
            self.run_script(commands)
            unresolved = []
            for name in still_missing:
                relative = Path(name.replace("\\", "/"))
                candidates = (out_dir / relative,
                              out_dir / relative.name)
                if not any(path.is_file() for path in candidates):
                    unresolved.append(name)
            still_missing = unresolved

        if still_missing:
            print(f"      ! {len(still_missing)} файлов из (listfile) "
                  f"не удалось извлечь: {still_missing[:5]}", file=sys.stderr)
            if len(still_missing) > 5:
                print(f"        ... и ещё {len(still_missing) - 5}",
                      file=sys.stderr)
            print(f"        Файлы остаются в архиве (не удалены — см. "
                  f"drop_missing), но в extracted/ их нет.", file=sys.stderr)

    def _restore_structure(self, out_dir: Path, mask: str = "*",
                           verbose: bool = VERBOSE) -> None:
        names = self.listfile(out_dir, verbose=False, refresh=True)
        if not names:
            return
        if mask and mask != "*":
            pattern = mask.replace("\\", "/").lower()
            names = [n for n in names
                     if fnmatch.fnmatch(n.replace("\\", "/").lower(),
                                        pattern)]
        moved = 0
        for internal in names:
            rel = internal.replace("\\", "/").lstrip("/")
            if not rel or rel in SERVICE_FILES:
                continue
            flat = out_dir / Path(rel).name
            target = out_dir / rel
            if not flat.is_file() or target == flat:
                continue
            if target.is_file():
                try: flat.unlink()
                except OSError: pass
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.move(str(flat), str(target))
                moved += 1
            except OSError as e:
                if verbose:
                    print(f"      ! не переместить {flat} -> {target}: {e}")
        if verbose and moved:
            print(f"      → структура восстановлена: {moved} файлов")

    def extract_many(self, names: list[str], out_dir: Path | str,
                     verbose: bool = VERBOSE) -> dict[str, Path | None]:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        result: dict[str, Path | None] = {}
        parents = {str(Path(n.replace("\\", "/")).parent) for n in names}
        common = parents.pop() if len(parents) == 1 else None
        if common is not None and len(names) > 1:
            mask = (common + "/*") if common not in (".", "") else "*"
            if verbose:
                print(f"      → групповое извлечение: {mask}")
            self.extract_all(out_dir, mask=mask, structure=True,
                             verbose=verbose)
            for n in names:
                rel = n.replace("\\", "/")
                candidates = [out_dir / Path(rel).name, out_dir / rel]
                found = next((c for c in candidates if c.is_file()), None)
                result[n] = found
            missing = [n for n, p in result.items() if p is None]
            for n in missing:
                result[n] = self._extract_file_robust(
                    n, out_dir, verbose=verbose)
            return result
        for n in names:
            result[n] = self._extract_file_robust(
                n, out_dir, verbose=verbose)
        return result

    # ── delete ──

    def delete(self, internal_name: str,
               verbose: bool = VERBOSE) -> bool:
        args = ["delete", str(self.archive), internal_name]
        if verbose:
            self._print_cmd(args)
        rc, _, err = self._run(args)
        if verbose and rc != 0 and err:
            print(f"      ! rc={rc} {err.strip()[:200]}")
        if rc == 0:
            self._invalidate_listfile()
        return rc == 0

    # ── add ──

    def _add_internal(self, local_file: Path, internal_name: str,
                      verbose: bool = VERBOSE) -> bool:
        self.delete(internal_name, verbose=False)

        args = ["add", str(self.archive), str(local_file), internal_name]
        if verbose:
            self._print_cmd(args)
        rc, _, err = self._run(args)
        if rc == 0:
            self._invalidate_listfile()
            return True

        args_auto = args + ["/auto"]
        if verbose:
            self._print_cmd(args_auto)
        rc2, _, _ = self._run(args_auto)
        if rc2 == 0:
            self._invalidate_listfile()
            return True

        low = (err or "").lower()
        if any(m in low for m in ("места", "space", "hash", "full",
                                   "too small", "not enough")):
            for size in HTSIZE_CANDIDATES:
                if self._run(["htsize", str(self.archive),
                              str(size)])[0] != 0:
                    continue
                if self._run(args)[0] == 0:
                    self._invalidate_listfile()
                    return True

        if verbose and err:
            print(f"      ! add: {err[:200]}")
        return False

    def add(self, local_file: Path | str, internal_name: str,
            verbose: bool = VERBOSE) -> bool:
        local_file = Path(local_file).resolve()
        if not local_file.is_file():
            raise FileNotFoundError(
                f"Локальный файл не найден: {local_file}")
        if not internal_name:
            raise ValueError("internal_name обязателен")

        is_db = (local_file.suffix.lower() == ".db"
                 or local_file.name == "war3map.db")
        if is_db:
            tmp_dir = Path(tempfile.mkdtemp(prefix="mpq_add_"))
            try:
                tmp_copy = tmp_dir / local_file.name
                shutil.copy2(local_file, tmp_copy)
                return self._add_internal(tmp_copy, internal_name, verbose)
            finally:
                shutil.rmtree(tmp_dir, ignore_errors=True)
        return self._add_internal(local_file, internal_name, verbose)

    def add_folder(self, folder: Path | str, mask: str = "*",
                   dest: str | None = None, recursive: bool = True,
                   verbose: bool = VERBOSE) -> bool:
        folder = Path(folder).resolve()
        if not folder.is_dir():
            raise FileNotFoundError(f"Папка не найдена: {folder}")
        if not dest:
            dest = folder.name
        args = ["add", str(self.archive), str(folder), dest]
        if recursive:
            args.append("/r")
        if verbose:
            self._print_cmd(args)
        rc, _, err = self._run(args, timeout=BULK_TIMEOUT)
        if verbose and rc != 0 and err:
            print(f"      ! rc={rc} {err.strip()[:200]}")
        if rc == 0:
            self._invalidate_listfile()
        return rc == 0


# ─────────────────────── _write_imp ───────────────────────

def imported_minimaps(root: Path) -> set[str]:
    """Respect custom full-path overrides, including legacy ANSI import tables."""
    path = root / "war3map.imp"
    if not path.is_file():
        return set()
    records = path.read_bytes()[8:].lower().split(b"\0")
    return {name for name in ("war3mapmap.blp", "war3map.mmp")
            if any(row[:1] in (b"\x0a", b"\x0d") and row[1:] == name.encode("ascii")
                   for row in records)}


def _write_imp(tmp_dir: Path, *, destination: Path | None = None) -> None:
    """
    Собирает war3map.imp: список ИМПОРТИРОВАННЫХ пользователем файлов.

    НЕ включает:
      • service-файлы (listfile/attributes/signature) и сам war3map.imp;
      • стандартные w3x-файлы (war3map.w3i, war3map.w3u, war3map.j и т.п.) —
        движок читает их по имени;
      • стандартные файлы карты без точки после "war3map":
        war3mapMap.blp, war3mapMisc.txt, war3mapUnits.doo и т.п.

    Включает:
      • всё остальное — реально импортированные ресурсы
        (war3mapImported/*.mdx, пользовательские текстуры/звуки и т.п.);
      • war3map.db — НАМЕРЕННО, хотя это и war3map.*-файл. Причина:
        World Editor (и JNGP) при сохранении карты пересобирают архив
        и БЕЗУСЛОВНО удаляют файлы, которых нет ни в хардкодном списке
        стандартных, ни в war3map.imp. war3map.db в хардкод не входит →
        без imp-записи БД теряется после сохранения в WE/JNGP.
    """
    # Keep explicit overrides distinguishable from generated minimaps after Save.
    always_include = {"war3map.db"} | imported_minimaps(tmp_dir)
    skip_prefixes = ("war3map.",)
    skip_names_low = {s.lower() for s in SERVICE_FILES} | {"war3map.imp"}
    files: list[str] = []
    for p in tmp_dir.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(tmp_dir).as_posix().replace("/", "\\")
        rel_low = rel.lower()
        name_low = p.name.lower()
        if name_low in skip_names_low:
            continue
        if rel_low in always_include:
            files.append(rel)
            continue
        if name_low in _STANDARD_MAP_NAMES_LOWER:
            continue
        if any(rel_low.startswith(pref) for pref in skip_prefixes):
            continue
        files.append(rel)
    files.sort()
    buf = bytearray()
    buf += struct.pack("<I", 1)
    buf += struct.pack("<I", len(files))
    for rel in files:
        buf += b"\x0D"
        buf += rel.encode("utf-8") + b"\x00"
    (destination if destination is not None else tmp_dir / "war3map.imp").write_bytes(bytes(buf))


# ─────────────────────── helpers ───────────────────────

def _safe_list(mpq: MPQ) -> list[str]:
    try:
        return mpq.listfile(verbose=False, refresh=True)
    except Exception:
        return []


def _archive_has_required_map_files(dst: Path, editor=None) -> bool:
    mpq = MPQ(dst, editor=editor)
    with tempfile.TemporaryDirectory(prefix="mpq_required_") as temp_name:
        temp = Path(temp_name)
        for name in sorted(MAP_REQUIRED):
            extracted = mpq.extract(name, temp, verbose=False)
            if not extracted or not extracted.is_file() or extracted.stat().st_size == 0:
                return False
    return True


def _ensure_archive_ok(dst: Path, editor=None,
                       verbose: bool = VERBOSE,
                       allow_no_listfile: bool = False) -> None:
    names = _safe_list(MPQ(dst, editor=editor))
    if names:
        return
    if allow_no_listfile and _archive_has_required_map_files(dst, editor=editor):
        if verbose:
            print(f"      → {dst.name}: внутренний listfile отсутствует; "
                  "сохраняю неизвестные файлы MPQ без удаления")
        return

    bak = dst.with_name(dst.name + ".bak")
    if bak.is_file():
        bak_names = _safe_list(MPQ(bak, editor=editor))
        if bak_names:
            if verbose:
                print(f"      ! {dst.name} пуст (0 файлов) — "
                      f"восстанавливаю из {bak.name} "
                      f"({len(bak_names)} файлов)")
            shutil.copy2(bak, dst)
            return
        raise RuntimeError(
            f"Архив {dst.name} пуст, и {bak.name} тоже пуст/битый. "
            f"Восстановите карту из исходной копии.")
    raise RuntimeError(
        f"Архив {dst.name} пуст (listfile вернул 0 файлов), .bak нет. "
        f"Восстановите карту из исходной копии.")


# ─────────────────────── repack ───────────────────────

def repack(src_archive: Path | str, tmp_dir: Path | str,
           dst_archive: Path | str | None = None, *,
           update_imp: bool = True, drop_missing: bool = True,
           source_overrides: dict[str, Path] | None = None,
           also_add: Iterable[str] | None = None,
           also_delete: Iterable[str] | None = None,
           editor: Path | str | None = None,
           verbose: bool = VERBOSE,
           warn_new_files: bool = True,
           allow_no_listfile: bool = False) -> Path:
    """
    Пересобирает карту: extracted/ → dst_archive.

    also_add — явный список файлов в КОРНЕ для перезаписи:
        {"war3map.db", "war3map.imp", "war3map.w3i", "war3map.w3u"}

    Помимо also_add добавляются:
      • war3map.imp (если есть в tmp);
      • НОВЫЕ файлы из extracted/ (пользователь добавил через FileBrowser).

    НИКОГДА не вызываем `add folder /r` — на больших папках он может
    стереть архив и вернуть rc=0.

    drop_missing=True удаляет из архива файлы, которых нет в extracted/,
    НО НЕ ТРОГАЕТ:
      • (listfile)/(attributes)/(signature);
      • war3map.w3i / war3map.w3e (MAP_REQUIRED);
      • файлы с [brackets] в имени (MPQEditor может путать их с маской;
        потеря пользовательского ресурса недопустима).
    """
    src = Path(src_archive).resolve()
    tmp = Path(tmp_dir).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Исходная карта не найдена: {src}")
    if not tmp.is_dir():
        raise FileNotFoundError(f"Папка распаковки не найдена: {tmp}")

    dst = (src.with_name(f"{src.stem}_patched{src.suffix}")
           if dst_archive is None else Path(dst_archive).resolve())
    in_place = (dst == src)

    bak = dst.with_name(dst.name + ".bak")
    if in_place:
        if not bak.exists():
            shutil.copy2(src, bak)
            if verbose:
                print(f"      → бэкап: {bak}")
    else:
        shutil.copy2(src, dst)
        if verbose:
            print(f"      → копия: {dst}")

    _ensure_archive_ok(dst, editor=editor, verbose=verbose,
                       allow_no_listfile=allow_no_listfile)

    mpq = MPQ(dst, editor=editor)
    existing = _safe_list(mpq)
    unlisted_archive = not existing
    if unlisted_archive and not allow_no_listfile:
        raise RuntimeError(
            f"Архив {dst.name} всё ещё пуст после проверки. "
            f"Восстановите карту вручную.")
    if unlisted_archive:
        # Without (listfile), a missing local file cannot be distinguished
        # from an unextracted archive member. Preserve all unknown members.
        drop_missing = False
        update_imp = False
    requested_removals = set()
    for internal_name in also_delete or ():
        normalized = str(internal_name).replace("/", "\\").lstrip("\\")
        if any(part in ("", ".", "..") for part in normalized.split("\\")):
            raise ValueError(f"Недопустимый путь MPQ для удаления: {internal_name}")
        requested_removals.add(_norm_rel(normalized))
    if unlisted_archive and requested_removals:
        # New files can also be deleted in the browser before the first save.
        # Check the hash table for exact names without relying on a listfile.
        pending = requested_removals
        if HAS_MPYQ:
            with open_mpyq_archive(dst) as archive:
                pending = {name for name in pending if archive.get_hash_table_entry(name) is not None}
        if pending:
            archive_arg = mpq._script_quote(mpq._convert(str(dst)))
            if HAS_MPYQ:
                mpq.run_script([
                    f"delete {archive_arg} {mpq._script_quote(name)}" for name in sorted(pending)
                ])
                with open_mpyq_archive(dst) as archive:
                    pending = {name for name in pending if archive.get_hash_table_entry(name) is not None}
            for name in sorted(pending):
                if not mpq.delete(name, verbose=verbose):
                    raise RuntimeError(f"Не удалось удалить ресурс из MPQ: {name}")
    if verbose:
        print(f"      → архив: {len(existing)} файлов")

    imp_path = tmp / "war3map.imp"
    if update_imp and not imp_path.is_file():
        _write_imp(tmp)
        if verbose:
            print("      → war3map.imp сгенерирован")

    tmp_files: dict[str, Path] = {}
    for p in tmp.rglob("*"):
        if p.is_file():
            rel = p.relative_to(tmp).as_posix().replace("/", "\\")
            if rel not in SERVICE_FILES:
                tmp_files[rel] = p
    # F9 can supply separate, already compiled/validated versions of members.
    # Both the normal batch and its byte verification must use the same paths.
    if source_overrides:
        tmp_files.update(source_overrides)
    if verbose:
        print(f"      → tmp: {len(tmp_files)} файлов")

    if drop_missing:
        tmp_norm = {_norm_rel(n) for n in tmp_files}
        candidates = [
            n for n in existing
            if _norm_rel(n) not in tmp_norm
            and n not in SERVICE_FILES
            and n not in MAP_REQUIRED
        ]
        to_delete = [n for n in candidates
                     if not _is_protected_from_delete(n) or _norm_rel(n) in requested_removals]
        protected_missing = [n for n in candidates
                             if _is_protected_from_delete(n) and _norm_rel(n) not in requested_removals]

        if to_delete:
            if verbose:
                print(f"      → удаляю отсутствующие: {len(to_delete)}")
            archive_arg = mpq._script_quote(mpq._convert(str(dst)))
            delete_commands = [
                f"delete {archive_arg} {mpq._script_quote(n)}"
                for n in to_delete
            ]
            mpq.run_script(delete_commands)
            existing = _safe_list(mpq)
            still_present = {_norm_rel(name) for name in existing}
            for n in to_delete:
                if _norm_rel(n) in still_present:
                    mpq.delete(n, verbose=False)
            existing = _safe_list(mpq)

        if protected_missing and verbose:
            print(f"      → пропускаю удаление {len(protected_missing)} "
                  f"файлов с [brackets]: {protected_missing[:3]}")

    to_add: list[str] = []
    seen: set[str] = set()

    def want(rel: str) -> None:
        rel_norm = rel.replace("/", "\\")
        key = rel_norm.lower()
        if key in seen or rel_norm not in tmp_files:
            return
        seen.add(key)
        to_add.append(rel_norm)

    for rel in (also_add or ()):
        want(rel)
    if update_imp:
        want("war3map.imp")

    existing_lower = {_norm_rel(n) for n in existing}
    new_files = ([] if unlisted_archive else [
        rel for rel in tmp_files if _norm_rel(rel) not in existing_lower])
    if new_files:
        if verbose:
            print(f"      → новых в extracted (нет в архиве): "
                  f"{len(new_files)}")
        if warn_new_files and len(new_files) > NEW_FILES_WARN_THRESHOLD:
            print(f"      ! ВНИМАНИЕ: {len(new_files)} 'новых' файлов — "
                  f"подозрительно много, возможно архив повреждён. "
                  f"Всё равно добавляю, но проверьте карту.",
                  file=sys.stderr)
        for rel in new_files:
            want(rel)

    if verbose:
        print(f"      → добавляю {len(to_add)} файлов:")
        for r in to_add[:10]:
            print(f"          + {r}")
        if len(to_add) > 10:
            print(f"          ... и ещё {len(to_add) - 10}")

    # Rebuild the hash table before writing, based on the archive's total
    # population rather than the number of changed files. Maps can already
    # have a nearly full table even when a save adds only a few resources;
    # MPQEditor may then return success for a batch while silently skipping
    # individual entries. A larger table also clears tombstones from prior
    # deletions.
    if to_add and not unlisted_archive:
        needed = max(8192, (len(existing) + len(to_add)) * 2)
        hash_size = next((size for size in HTSIZE_CANDIDATES if size >= needed),
                         HTSIZE_CANDIDATES[-1])
        rc, _, err = mpq._run(["htsize", str(dst), str(hash_size)])
        if rc == 0:
            logger.info("Prepared MPQ hash table: %d entries, size %d",
                        len(existing) + len(to_add), hash_size)
        else:
            logger.warning("Could not resize MPQ hash table to %d: %s",
                           hash_size, err[:500])

    db_file = tmp / "war3map.db"
    failed: list[str] = []
    with tempfile.TemporaryDirectory(prefix="mpq_batch_db_") as db_tmp_name:
        db_copy = Path(db_tmp_name) / "war3map.db"
        script_commands: list[str] = []
        archive_arg = mpq._script_quote(mpq._convert(str(dst)))
        for rel in to_add:
            if unlisted_archive or _norm_rel(rel) in existing_lower:
                script_commands.append(
                    f"delete {archive_arg} {mpq._script_quote(rel)}")
        for rel in to_add:
            local = tmp_files[rel]
            if rel.casefold() == "war3map.db" and db_file.is_file():
                shutil.copy2(db_file, db_copy)
                local = db_copy
            source_arg = mpq._script_quote(mpq._convert(str(local.resolve())))
            script_commands.append(
                f"add {archive_arg} {source_arg} {mpq._script_quote(rel)}")

        mpq.run_script(script_commands)
        verify_dir = Path(db_tmp_name) / "verify"
        verify_dir.mkdir()

        def matches_archive(rel: str) -> bool:
            local = (db_copy if rel.casefold() == "war3map.db" and db_copy.is_file()
                     else tmp_files[rel])
            extracted = mpq._extract_file_robust(rel, verify_dir, verbose=False)
            return bool(extracted and extracted.is_file()
                        and extracted.read_bytes() == local.read_bytes())

        # Verify bytes, not merely listfile membership: MPQEditor can leave a
        # stale listfile after a successful batch, while a listed entry may
        # still contain the old resource body.
        failed = [rel for rel in to_add if not matches_archive(rel)]
        for rel in failed:
            local = db_copy if rel.casefold() == "war3map.db" and db_copy.is_file() else tmp_files[rel]
            if not mpq.add(local, rel, verbose=verbose):
                continue
        if failed:
            if unlisted_archive:
                verify_dir = Path(db_tmp_name) / "verify_retry"
                verify_dir.mkdir()
                failed = [rel for rel in failed
                          if not (extracted := mpq._extract_file_robust(
                              rel, verify_dir, verbose=False))
                          or extracted.read_bytes() != (
                              db_copy if rel.casefold() == "war3map.db" and db_copy.is_file()
                              else tmp_files[rel]).read_bytes()]
            else:
                failed = [rel for rel in failed if not matches_archive(rel)]

        if failed and not unlisted_archive:
            # The first rehash may not have been large enough for archives
            # with many names hidden from (listfile). Retry at a larger size
            # before reporting a failed save.
            current_size = hash_size if "hash_size" in locals() else 0
            for size in HTSIZE_CANDIDATES:
                if size <= current_size:
                    continue
                rc, _, err = mpq._run(["htsize", str(dst), str(size)])
                if rc != 0:
                    continue
                logger.info("Retrying %d missing MPQ entries with hash table %d",
                            len(failed), size)
                retry = list(failed)
                for rel in retry:
                    local = (db_copy if rel.casefold() == "war3map.db" and db_copy.is_file()
                             else tmp_files[rel])
                    mpq.add(local, rel, verbose=verbose)
                failed = [rel for rel in retry if not matches_archive(rel)]
                if not failed:
                    break

    if failed:
        raise RuntimeError(
            f"Не удалось добавить {len(failed)} файлов. "
            f"Первые 5: {failed[:5]}")

    if requested_removals and HAS_MPYQ:
        # A partial (listfile) can hide a deleted model or a tile. Check actual
        # archive entries, excluding assets recreated under the same name.
        requested_removals.difference_update(_norm_rel(name) for name in tmp_files)
        with open_mpyq_archive(dst) as archive:
            remaining = [name for name in requested_removals
                         if archive.get_hash_table_entry(name) is not None]
        if remaining:
            for name in remaining:
                mpq.delete(name, verbose=verbose)
            with open_mpyq_archive(dst) as archive:
                remaining = [name for name in remaining if archive.get_hash_table_entry(name) is not None]
            if remaining:
                raise RuntimeError(f"В архиве остались удалённые файлы: {remaining[:5]}")

    if verbose:
        print(f"      ✓ готово: {dst} (added {len(to_add)})")
    return dst


# ─────────────────────── CLI ───────────────────────

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="MPQEditor wrapper — CLI")
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("list"); p.add_argument("archive")
    p = sub.add_parser("add")
    p.add_argument("archive"); p.add_argument("local")
    p.add_argument("internal")
    p.add_argument("-v", "--verbose", action="store_true")
    p = sub.add_parser("extract")
    p.add_argument("archive"); p.add_argument("name")
    p.add_argument("out_dir")
    p.add_argument("-v", "--verbose", action="store_true")
    p = sub.add_parser("delete")
    p.add_argument("archive"); p.add_argument("name")
    p.add_argument("-v", "--verbose", action="store_true")

    a = ap.parse_args()
    if a.cmd is None:
        ap.print_help(); sys.exit(1)

    with MPQ(a.archive) as mpq:
        if a.cmd == "list":
            for n in mpq.listfile(verbose=True, refresh=True):
                print(n)
        elif a.cmd == "add":
            ok = mpq.add(a.local, a.internal, verbose=a.verbose)
            sys.exit(0 if ok else 1)
        elif a.cmd == "extract":
            p = mpq._extract_file_robust(a.name, Path(a.out_dir),
                                         verbose=a.verbose)
            print(p or "FAIL")
        elif a.cmd == "delete":
            ok = mpq.delete(a.name, verbose=a.verbose)
            sys.exit(0 if ok else 1)
