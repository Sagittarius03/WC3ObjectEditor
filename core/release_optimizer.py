"""Internal, non-interactive optimization and protection for Warcraft maps."""
from __future__ import annotations

import hashlib
import logging
import re
import struct
from collections import deque
from pathlib import Path

from .mpq import MPQ

logger = logging.getLogger(__name__)

EDITOR_ONLY_FILES = {
    "war3map.db",
    "war3map.wtg",
    "war3map.wct",
}
# SLK files can contain custom game data. Regions (.w3r) and cameras (.w3c)
# are also referenced by runtime trigger natives, so none are safe to strip.
EDITOR_ONLY_SUFFIXES: set[str] = set()
_TOKEN_BYTE = set(b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")
_JOINING_OPERATORS = {
    b"++", b"--", b"//", b"/*", b"*/", b"==", b"!=", b"<=", b">=",
    b"&&", b"||", b"+=", b"-=", b"*=", b"/=", b"->",
}
_JASS_IDENTIFIER_BYTE = set(b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")
_JASS_MULTI_OPERATORS = (b"==", b"!=", b"<=", b">=", b"&&", b"||", b"++", b"--")
_JASS_NUMBER = re.compile(
    rb"(?:0[xX][0-9a-fA-F]+|(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)")
_NAME_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789"
_REFERENCE_BOUNDARY = set(b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.")
_REFERENCE_SCAN_SUFFIXES = {
    ".j", ".ai", ".pld", ".mdl", ".mdx", ".txt", ".slk", ".fdf",
    ".toc", ".ini", ".lua", ".wts", ".w3i", ".w3u", ".w3t", ".w3b",
    ".w3d", ".w3a", ".w3h", ".w3q", ".w3o", ".w3f", ".w3r", ".w3c",
    ".w3s", ".wtg", ".wct", ".db",
}
_WTS_ENTRY = re.compile(
    rb"(?m)^STRING[ \t]+([0-9]+)[ \t]*\r?\n"
    rb"(?:(?:[ \t]*//[^\r\n]*|[ \t]*)\r?\n)*"
    rb"\{[ \t]*\r?\n(.*?)^\}[ \t]*(?:\r?\n|$)",
    re.DOTALL | re.IGNORECASE,
)
_TRIGSTR = re.compile(rb"(?i)^TRIGSTR_([0-9]+)$")


def read_wts(path: Path) -> dict[bytes, bytes]:
    """Read WTS entries while preserving their original text bytes."""
    if not path.is_file():
        return {}
    payload = path.read_bytes().removeprefix(b"\xef\xbb\xbf")
    values: dict[bytes, bytes] = {}
    cursor = 0
    for match in _WTS_ENTRY.finditer(payload):
        if payload[cursor:match.start()].strip():
            raise ValueError("war3map.wts содержит данные вне блока STRING.")
        values[match.group(1)] = match.group(2).rstrip(b"\r\n")
        cursor = match.end()
    if payload[cursor:].strip():
        raise ValueError("Не удалось полностью разобрать war3map.wts.")
    return values


def inline_wts_strings(source: bytes, values: dict[bytes, bytes]) -> tuple[bytes, int]:
    """Expand WTS references only when they are complete JASS string literals."""
    if not values:
        return source, 0
    output = bytearray()
    i = 0
    replaced = 0
    while i < len(source):
        if source[i:i + 2] == b"//":
            end = source.find(b"\n", i)
            if end < 0:
                output.extend(source[i:])
                break
            output.extend(source[i:end + 1])
            i = end + 1
            continue
        if source[i] != 0x22:
            output.append(source[i])
            i += 1
            continue
        end = i + 1
        token = bytearray()
        while end < len(source):
            current = source[end]
            if current == 0x5C and end + 1 < len(source):
                token.extend(source[end:end + 2])
                end += 2
                continue
            if current == 0x22:
                break
            token.append(current)
            end += 1
        match = _TRIGSTR.fullmatch(token)
        wts_value = values.get(match.group(1)) if match else None
        if wts_value is None or end >= len(source):
            output.extend(source[i:min(end + 1, len(source))])
        else:
            escaped = (wts_value.replace(b"\\", b"\\\\")
                       .replace(b'"', b'\\"')
                       .replace(b"\r\n", b"|n").replace(b"\r", b"|n")
                       .replace(b"\n", b"|n"))
            output.append(0x22)
            output.extend(escaped)
            output.append(0x22)
            replaced += 1
        i = min(end + 1, len(source))
    return bytes(output), replaced


def minify_jass(source: bytes) -> bytes:
    """Remove ordinary line comments and redundant whitespace without token changes.

    String literals and //! preprocessor directives are copied byte-for-byte.
    Identifiers and operators are kept separated where joining would change
    tokenization. This intentionally does not rename JASS symbols.
    """
    output = bytearray()
    i = 0
    pending_space = False
    while i < len(source):
        char = source[i]
        if char in (0x20, 0x09, 0x0A, 0x0D):
            pending_space = True
            i += 1
            continue
        if char == 0x2F and i + 1 < len(source) and source[i + 1] == 0x2F:
            end = source.find(b"\n", i)
            if end < 0:
                end = len(source)
            comment = source[i:end]
            if comment.startswith(b"//!"):
                if pending_space and output and output[-1] not in (0x0A, 0x20):
                    output.append(0x20)
                output.extend(comment.rstrip(b"\r"))
                if end < len(source):
                    output.append(0x0A)
                pending_space = False
                i = end + (end < len(source))
                continue
            pending_space = True
            i = end
            continue
        if pending_space and output:
            previous = output[-1]
            pair = bytes((previous, char))
            if ((previous in _TOKEN_BYTE and char in _TOKEN_BYTE)
                    or pair in _JOINING_OPERATORS):
                output.append(0x20)
        pending_space = False
        if char in (0x22, 0x27):  # JASS strings and rawcodes
            quote = char
            output.append(char)
            i += 1
            while i < len(source):
                current = source[i]
                output.append(current)
                i += 1
                if current == 0x5C and i < len(source):
                    output.append(source[i])
                    i += 1
                elif current == quote:
                    break
            continue
        output.append(char)
        i += 1
    compact = bytes(output).strip()
    if _jass_token_signature(source) != _jass_token_signature(compact):
        raise ValueError("Минификация изменила последовательность токенов скрипта.")
    return compact


def _jass_token_signature(source: bytes) -> tuple[bytes, ...]:
    """Tokenize JASS-like source for a lexical-preservation postcondition.

    Comments and insignificant whitespace are ignored. Strings, rawcodes,
    numeric literals, identifiers, preprocessor directives and operators stay
    distinct so that accidental token joins are detected before release.
    """
    result: list[bytes] = []
    cursor = 0
    while cursor < len(source):
        char = source[cursor]
        if char in (0x20, 0x09, 0x0A, 0x0D):
            cursor += 1
            continue
        if source[cursor:cursor + 2] == b"//":
            end = source.find(b"\n", cursor)
            end = len(source) if end < 0 else end
            comment = source[cursor:end].rstrip(b"\r")
            if comment.startswith(b"//!"):
                result.append(comment)
            cursor = end + (end < len(source))
            continue
        if char in (0x22, 0x27):  # Strings and JASS rawcodes.
            quote = char
            end = cursor + 1
            while end < len(source):
                current = source[end]
                if current == 0x5C and end + 1 < len(source):
                    end += 2
                    continue
                end += 1
                if current == quote:
                    break
            result.append(source[cursor:end])
            cursor = end
            continue
        number = _JASS_NUMBER.match(source, cursor)
        if number:
            result.append(number.group())
            cursor = number.end()
            continue
        if char in _JASS_IDENTIFIER_BYTE and not 0x30 <= char <= 0x39:
            end = cursor + 1
            while end < len(source) and source[end] in _JASS_IDENTIFIER_BYTE:
                end += 1
            result.append(source[cursor:end])
            cursor = end
            continue
        operator = next((candidate for candidate in _JASS_MULTI_OPERATORS
                         if source.startswith(candidate, cursor)), None)
        if operator:
            result.append(operator)
            cursor += len(operator)
            continue
        result.append(source[cursor:cursor + 1])
        cursor += 1
    return tuple(result)


def read_import_table(path: Path) -> tuple[int, list[tuple[int, str]]]:
    payload = path.read_bytes()
    if len(payload) < 8:
        raise ValueError("war3map.imp повреждён: заголовок короче 8 байт.")
    version, count = struct.unpack_from("<II", payload)
    if version not in (0, 1):
        raise ValueError(f"Неизвестная версия war3map.imp: {version}.")
    offset = 8
    entries: list[tuple[int, str]] = []
    for _ in range(count):
        if offset >= len(payload):
            raise ValueError("war3map.imp обрезан перед записью импорта.")
        flags = payload[offset]
        offset += 1
        end = payload.find(b"\0", offset)
        if end < 0:
            raise ValueError("war3map.imp содержит незавершённый путь импорта.")
        try:
            name = payload[offset:end].decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("В war3map.imp найден путь не в UTF-8.") from exc
        entries.append((flags, name))
        offset = end + 1
    if offset != len(payload):
        raise ValueError("war3map.imp содержит неизвестные данные в конце файла.")
    return version, entries


def _write_import_table(path: Path, version: int,
                        entries: list[tuple[int, str]]) -> None:
    result = bytearray(struct.pack("<II", version, len(entries)))
    for flags, name in entries:
        result.append(flags)
        result.extend(name.encode("utf-8"))
        result.append(0)
    path.write_bytes(result)


def _hidden_name(original: str, used: set[str]) -> str:
    normalized = original.replace("/", "\\")
    parent, separator, leaf = normalized.rpartition("\\")
    stem, dot, extension = leaf.rpartition(".")
    if not dot:
        stem, extension = leaf, ""
    if not stem:
        raise ValueError(f"Не удалось скрыть короткое имя ресурса: {original}")
    for salt in range(10000):
        digest = hashlib.shake_256(
            f"{normalized.casefold()}:{salt}".encode("utf-8")).digest(len(stem))
        token = "".join(_NAME_ALPHABET[b % len(_NAME_ALPHABET)]
                        for b in digest[:len(stem)])
        hidden_leaf = token + (dot + extension if dot else "")
        result = (parent + separator if separator else "") + hidden_leaf
        if result.casefold() not in used:
            used.add(result.casefold())
            return result
    raise ValueError(f"Не удалось подобрать уникальное скрытое имя для {original}.")


def _build_reference_replacer(replacements: dict[bytes, bytes]):
    """Build an Aho-Corasick matcher for one-pass scans of reference-bearing files."""
    transitions: list[dict[int, int]] = [{}]
    failures = [0]
    outputs: list[list[tuple[bytes, bytes]]] = [[]]
    for needle, replacement in replacements.items():
        needle = needle.lower()
        if not needle:
            continue
        state = 0
        for char in needle:
            next_state = transitions[state].get(char)
            if next_state is None:
                next_state = len(transitions)
                transitions[state][char] = next_state
                transitions.append({})
                failures.append(0)
                outputs.append([])
            state = next_state
        outputs[state].append((needle, replacement))

    queue = deque(transitions[0].values())
    while queue:
        state = queue.popleft()
        for char, next_state in transitions[state].items():
            queue.append(next_state)
            failure = failures[state]
            while failure and char not in transitions[failure]:
                failure = failures[failure]
            failures[next_state] = transitions[failure].get(char, 0)
            outputs[next_state].extend(outputs[failures[next_state]])

    def replace(payload: bytes) -> bytes:
        lowered = payload.lower()
        matches: list[tuple[int, int, bytes]] = []
        state = 0
        for index, char in enumerate(lowered):
            while state and char not in transitions[state]:
                state = failures[state]
            state = transitions[state].get(char, 0)
            for needle, replacement in outputs[state]:
                start = index + 1 - len(needle)
                end = index + 1
                if (start == 0 or payload[start - 1] not in _REFERENCE_BOUNDARY):
                    if end == len(payload) or payload[end] not in _REFERENCE_BOUNDARY:
                        matches.append((start, end, replacement))
        if not matches:
            return payload
        matches.sort(key=lambda item: (item[0], -(item[1] - item[0])))
        output = bytearray()
        cursor = 0
        for start, end, replacement in matches:
            if start < cursor:
                continue
            output.extend(payload[cursor:start])
            output.extend(replacement)
            cursor = end
        output.extend(payload[cursor:])
        return bytes(output)

    return replace


def _rename_imports_and_references(root: Path) -> tuple[dict[str, str], set[str]]:
    imp = root / "war3map.imp"
    if not imp.is_file():
        from .mpq import _write_imp
        _write_imp(root)
    version, entries = read_import_table(imp)
    used = {path.relative_to(root).as_posix().replace("/", "\\").casefold()
            for path in root.rglob("*") if path.is_file()}
    mapping: dict[str, str] = {}
    source_files: dict[str, Path] = {}
    actual_files = {
        path.relative_to(root).as_posix().replace("/", "\\").casefold(): path
        for path in root.rglob("*") if path.is_file()
    }
    for _, internal_name in entries:
        normalized = internal_name.replace("/", "\\").lstrip("\\")
        if normalized.casefold() == "war3map.db":
            continue
        source = actual_files.get(normalized.casefold())
        if source is None:
            raise ValueError(f"Не найден импортируемый ресурс: {internal_name}")
        try:
            internal_name.encode("ascii")
        except UnicodeEncodeError as exc:
            raise ValueError(
                f"Нельзя безопасно скрыть имя с кириллицей: {internal_name}") from exc
        hidden = _hidden_name(internal_name, used)
        mapping[normalized.casefold()] = hidden
        source_files[normalized.casefold()] = source

    if not mapping:
        return {}, set()

    replacements: dict[bytes, bytes] = {}
    basename_counts: dict[str, int] = {}
    for key, source in source_files.items():
        basename = source.name.casefold()
        basename_counts[basename] = basename_counts.get(basename, 0) + 1
    for key, source in source_files.items():
        old = key.encode("ascii")
        new = mapping[key].encode("ascii")
        if len(old) != len(new):
            raise AssertionError("Hidden import path changed its byte length")
        variants = {old, old.replace(b"\\", b"/")}
        for variant in variants:
            replacement = new.replace(b"\\", b"/" if b"/" in variant else b"\\")
            replacements[variant.lower()] = replacement
        # A few model and script formats store a path relative to the import
        # root. Replace a basename only when it is unique in the import table.
        if basename_counts[source.name.casefold()] == 1:
            old_base = source.name.encode("ascii")
            new_base = Path(mapping[key].replace("\\", "/")).name.encode("ascii")
            replacements[old_base.lower()] = new_base

    changed_files: set[str] = set()
    replace_references = _build_reference_replacer(replacements)
    for file_path in (item for item in root.rglob("*") if item.is_file()):
        if file_path.suffix.casefold() not in _REFERENCE_SCAN_SUFFIXES:
            continue
        payload = file_path.read_bytes()
        rewritten_payload = replace_references(payload)
        if rewritten_payload != payload:
            file_path.write_bytes(rewritten_payload)
            changed_files.add(file_path.relative_to(root).as_posix().replace("/", "\\"))

    rewritten: list[tuple[int, str]] = []
    for flags, internal_name in entries:
        key = internal_name.replace("/", "\\").lstrip("\\").casefold()
        rewritten.append((flags, mapping.get(key, internal_name)))
    _write_import_table(imp, version, rewritten)
    changed_files.add("war3map.imp")
    for key, source in source_files.items():
        destination_name = mapping[key]
        destination = root.joinpath(*destination_name.split("\\"))
        destination.parent.mkdir(parents=True, exist_ok=True)
        source.rename(destination)
    logger.info("Obfuscated %d imported resource names", len(mapping))
    return mapping, changed_files


def transform_release_files(root: Path, *, optimize_scripts: bool,
                            optimize_other_scripts: bool = False,
                            protect_editor_data: bool,
                            protect_scripts_and_names: bool) -> tuple[set[str], dict[str, str]]:
    """Apply release transformations to an extracted staging directory."""
    if not root.is_dir():
        raise FileNotFoundError(f"Нет staging-папки карты: {root}")
    changed: set[str] = set()
    removed: set[str] = set()
    wts_values = read_wts(root / "war3map.wts") if optimize_scripts else {}
    inlined_wts = 0
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        internal = path.relative_to(root).as_posix().replace("/", "\\")
        lower = internal.casefold()
        if (protect_editor_data and (
                ("\\" not in internal and lower in EDITOR_ONLY_FILES)
                or path.suffix.casefold() in EDITOR_ONLY_SUFFIXES)):
            removed.add(internal)
            path.unlink()
            continue
        suffix = path.suffix.casefold()
        is_main_script = suffix == ".j"
        is_other_script = optimize_other_scripts and suffix == ".ai"
        if (is_main_script and (optimize_scripts or protect_scripts_and_names)
                or is_other_script):
            original = path.read_bytes()
            if is_main_script and optimize_scripts:
                original, count = inline_wts_strings(original, wts_values)
                inlined_wts += count
            compact = minify_jass(original)
            if compact != original:
                path.write_bytes(compact)
                changed.add(internal)

    mapping, renamed_files = (_rename_imports_and_references(root)
                              if protect_scripts_and_names else ({}, set()))
    if protect_scripts_and_names and mapping:
        changed.update(mapping.values())
        changed.update(renamed_files)
    changed.update(removed)
    logger.info("Internal map transformations: optimized_scripts=%s "
                "optimized_other_scripts=%s "
                "wts_references_inlined=%d editor_files_removed=%d "
                "imported_names_obfuscated=%d",
                optimize_scripts, optimize_other_scripts, inlined_wts,
                len(removed), len(mapping))
    return changed, mapping


def compact_map(archive_path: Path) -> None:
    """Compact an MPQ in place without invoking the GUI optimizer."""
    archive = MPQ(archive_path)
    entries = archive.listfile(refresh=True, verbose=False)
    if not entries:
        logger.info("MPQ has no internal listfile; skip hash-table resize")
        entries = []
    target_hash_size = max(1024, 1 << (((len(entries) * 3 + 1) // 2 - 1).bit_length()))
    if entries:
        resized = False
        for candidate_size in (target_hash_size, target_hash_size * 2,
                               target_hash_size * 4, target_hash_size * 8):
            rc, stdout, stderr = archive._run(
                ["htsize", str(archive_path), str(candidate_size)])
            logger.info(
                "MPQ hash table resize: entries=%d target=%d candidate=%d rc=%d "
                "stdout=%r stderr=%r", len(entries), target_hash_size,
                candidate_size, rc, stdout[-2000:], stderr[-2000:])
            if rc == 0:
                resized = True
                break
        if not resized:
            logger.warning("MPQEditor refused all automatic hash-table sizes; "
                           "compacting with the existing table")
    rc, stdout, stderr = archive._run(["compact", str(archive_path)])
    logger.info("MPQ compact: rc=%d size=%d stdout=%r stderr=%r", rc,
                archive_path.stat().st_size if archive_path.is_file() else -1,
                stdout[-2000:], stderr[-2000:])
    if rc != 0:
        raise RuntimeError("Не удалось компактно перепаковать MPQ-архив.")


def verify_extraction(entries: list[str], root: Path) -> None:
    """Refuse to repack if any original member was not extracted."""
    missing: list[str] = []
    for internal in entries:
        if internal.casefold() in {"(listfile)", "(attributes)", "(signature)"}:
            continue
        relative = internal.replace("\\", "/").lstrip("/")
        candidates = (root.joinpath(*relative.split("/")),
                      root / Path(relative).name)
        if not any(candidate.is_file() for candidate in candidates):
            missing.append(internal)
    if missing:
        raise RuntimeError(
            "Внутренняя обработка остановлена: не удалось извлечь файлы "
            f"карты ({len(missing)}). Первые: {missing[:5]}")
