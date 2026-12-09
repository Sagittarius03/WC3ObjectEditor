"""Internal, non-interactive optimization and protection for Warcraft maps."""
from __future__ import annotations

import hashlib
import logging
import re
import struct
from collections import deque
from dataclasses import dataclass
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
_JASS_IDENTIFIER = re.compile(rb"[A-Za-z_][A-Za-z0-9_]*")
_JASS_RESERVED = {
    b"and", b"array", b"call", b"constant", b"debug", b"else", b"elseif",
    b"endfunction", b"endglobals", b"endif", b"endloop", b"exitwhen",
    b"extends", b"false", b"function", b"globals", b"if", b"implements",
    b"local", b"loop", b"mod", b"native", b"not", b"nothing", b"null", b"or",
    b"private", b"public", b"return", b"returns", b"set", b"static",
    b"takes", b"then", b"true", b"type",
}
_JASS_TYPES = {
    b"agent", b"aidifficulty", b"attacktype", b"boolean", b"blendmode",
    b"boolexpr", b"camerafield", b"code", b"conditionfunc", b"damagetype",
    b"destructable", b"dialog", b"dialogevent", b"effect", b"event",
    b"fogmodifier", b"fogstate", b"force", b"gameevent", b"gametype",
    b"group", b"handle", b"hashtable", b"image", b"integer", b"item",
    b"itempool", b"leaderboard", b"lightning", b"limitop", b"location",
    b"mapcontrol", b"mapdensity", b"multiboard", b"multiboarditem", b"player",
    b"playerevent", b"playergameresult", b"playercolor", b"playerunitevent",
    b"playerslotstate", b"placement", b"quest", b"questitem", b"race",
    b"raritycontrol", b"real", b"rect", b"region", b"sound", b"soundtype",
    b"startlocprio", b"string", b"texttag", b"timer", b"timerdialog",
    b"trackable", b"trigger", b"ubersplat", b"unit", b"unitpool", b"unitstate",
    b"unitevent", b"version", b"volumegroup", b"weathereffect", b"weathertype",
    b"weapon", b"weapontype", b"widget", b"widgetevent",
}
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


@dataclass(frozen=True)
class _JassToken:
    value: bytes
    start: int
    end: int
    line: int
    kind: str


def _lex_jass(source: bytes) -> list[_JassToken]:
    """Lex enough JASS to safely identify declarations and references."""
    tokens: list[_JassToken] = []
    cursor = 0
    line = 1
    while cursor < len(source):
        char = source[cursor]
        if char in (0x20, 0x09, 0x0A, 0x0D):
            if char == 0x0A:
                line += 1
            cursor += 1
            continue
        if source[cursor:cursor + 2] == b"//":
            end = source.find(b"\n", cursor)
            end = len(source) if end < 0 else end
            comment = source[cursor:end].rstrip(b"\r")
            if comment.startswith(b"//!"):
                tokens.append(_JassToken(comment, cursor, end, line, "directive"))
            cursor = end
            continue
        start = cursor
        start_line = line
        if char in (0x22, 0x27):
            quote = char
            cursor += 1
            while cursor < len(source):
                current = source[cursor]
                if current == 0x5C and cursor + 1 < len(source):
                    cursor += 2
                    continue
                cursor += 1
                if current == quote:
                    break
            kind = "string" if quote == 0x22 else "rawcode"
        else:
            identifier = _JASS_IDENTIFIER.match(source, cursor)
            number = _JASS_NUMBER.match(source, cursor)
            if identifier:
                cursor = identifier.end()
                kind = "identifier"
            elif number:
                cursor = number.end()
                kind = "number"
            else:
                operator = next((candidate for candidate in _JASS_MULTI_OPERATORS
                                 if source.startswith(candidate, cursor)), None)
                if operator:
                    cursor += len(operator)
                else:
                    cursor += 1
                kind = "symbol"
        value = source[start:cursor]
        tokens.append(_JassToken(value, start, cursor, start_line, kind))
        line += value.count(b"\n")
    return tokens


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
    return tuple(token.value for token in _lex_jass(source))


def _apply_jass_token_replacements(
        source: bytes, tokens: list[_JassToken], replacements: dict[int, bytes]
        ) -> bytes:
    """Rewrite identifier tokens and verify no other lexical token changed."""
    if not replacements:
        return source
    expected = tuple(replacements.get(index, token.value)
                     for index, token in enumerate(tokens))
    result = bytearray(source)
    for index, replacement in sorted(
            replacements.items(), key=lambda item: tokens[item[0]].start,
            reverse=True):
        token = tokens[index]
        if token.kind != "identifier":
            raise ValueError("Переименование JASS затронуло не идентификатор.")
        result[token.start:token.end] = replacement
    rewritten = bytes(result)
    if tuple(token.value for token in _lex_jass(rewritten)) != expected:
        raise ValueError("Переименование JASS изменило структуру токенов.")
    return rewritten


def _short_jass_names(count: int, occupied: set[bytes]) -> list[bytes]:
    """Make deterministic, short, case-insensitively unique JASS identifiers."""
    alphabet = b"abcdefghijklmnopqrstuvwxyz"
    result: list[bytes] = []
    ordinal = 1
    while len(result) < count:
        value = ordinal
        encoded = bytearray()
        while value:
            value, remainder = divmod(value - 1, len(alphabet))
            encoded.append(alphabet[remainder])
        candidate = bytes(reversed(encoded))
        ordinal += 1
        if candidate in occupied or candidate in _JASS_RESERVED:
            continue
        occupied.add(candidate)
        result.append(candidate)
    return result


def _global_declaration_indices(tokens: list[_JassToken]) -> set[int]:
    indices: set[int] = set()
    type_names = set(_JASS_TYPES)
    for index in range(len(tokens) - 2):
        if (tokens[index].value.lower() == b"type"
                and tokens[index + 1].kind == "identifier"
                and tokens[index + 2].value.lower() == b"extends"):
            type_names.add(tokens[index + 1].value.lower())
    cursor = 0
    while cursor < len(tokens):
        if tokens[cursor].kind != "identifier" or tokens[cursor].value.lower() != b"globals":
            cursor += 1
            continue
        cursor += 1
        in_globals = True
        while cursor < len(tokens) and in_globals:
            value = tokens[cursor].value.lower()
            if value == b"endglobals":
                in_globals = False
                cursor += 1
                break
            type_index = cursor + 1 if value == b"constant" else cursor
            if (type_index < len(tokens) and tokens[type_index].kind == "identifier"
                    and tokens[type_index].value.lower() in type_names):
                name_index = type_index + 1
                if (name_index < len(tokens)
                        and tokens[name_index].value.lower() == b"array"):
                    name_index += 1
                if name_index < len(tokens) and tokens[name_index].kind == "identifier":
                    indices.add(name_index)
                    cursor = name_index + 1
                    continue
            cursor += 1
        if in_globals:
            raise ValueError("В JASS найден блок globals без endglobals.")
    return indices


def _function_scopes(tokens: list[_JassToken]) -> list[tuple[int, int, int]]:
    """Return (function-name token, first token, endfunction token) triples."""
    scopes: list[tuple[int, int, int]] = []
    cursor = 0
    while cursor + 2 < len(tokens):
        if (tokens[cursor].kind != "identifier"
                or tokens[cursor].value.lower() != b"function"
                or tokens[cursor + 1].kind != "identifier"
                or tokens[cursor + 2].value.lower() != b"takes"):
            cursor += 1
            continue
        if cursor and tokens[cursor - 1].value.lower() == b"native":
            cursor += 1
            continue
        end = cursor + 3
        while end < len(tokens):
            if (tokens[end].kind == "identifier"
                    and tokens[end].value.lower() == b"endfunction"):
                scopes.append((cursor + 1, cursor, end))
                break
            end += 1
        if end >= len(tokens):
            raise ValueError(
                f"В JASS нет endfunction для {tokens[cursor + 1].value.decode('ascii', 'replace')}.")
        cursor = end + 1
    return scopes


def _function_variable_indices(tokens: list[_JassToken], start: int,
                               finish: int) -> set[int]:
    indices: set[int] = set()
    takes = next((index for index in range(start + 2, finish)
                  if tokens[index].value.lower() == b"takes"), None)
    if takes is not None:
        returns = next((index for index in range(takes + 1, finish)
                        if tokens[index].value.lower() == b"returns"), finish)
        parameter_group: list[int] = []
        for index in range(takes + 1, returns + 1):
            if index == returns or tokens[index].value == b",":
                if (len(parameter_group) == 2
                        and all(tokens[pos].kind == "identifier"
                                for pos in parameter_group)):
                    indices.add(parameter_group[1])
                parameter_group.clear()
                continue
            parameter_group.append(index)
    for index in range(start, finish - 2):
        if (tokens[index].kind != "identifier"
                or tokens[index].value.lower() != b"local"
                or tokens[index + 1].kind != "identifier"):
            continue
        name_index = index + 2
        if tokens[name_index].value.lower() == b"array":
            name_index += 1
        if name_index < finish and tokens[name_index].kind == "identifier":
            indices.add(name_index)
    return indices


def _declared_type_names(tokens: list[_JassToken]) -> set[bytes]:
    """Find type identifiers so similarly named values are not rewritten."""
    names: set[bytes] = set()
    for index, token in enumerate(tokens[:-1]):
        if token.kind == "identifier" and token.value.lower() == b"type":
            if tokens[index + 1].kind == "identifier":
                names.add(tokens[index + 1].value.lower())
        if (token.kind == "identifier" and token.value.lower() == b"local"
                and index + 1 < len(tokens)
                and tokens[index + 1].kind == "identifier"):
            names.add(tokens[index + 1].value.lower())
        if token.kind == "identifier" and token.value.lower() == b"returns":
            if tokens[index + 1].kind == "identifier":
                names.add(tokens[index + 1].value.lower())
    for _, start, finish in _function_scopes(tokens):
        takes = next((index for index in range(start + 2, finish)
                      if tokens[index].value.lower() == b"takes"), None)
        if takes is None:
            continue
        returns = next((index for index in range(takes + 1, finish)
                        if tokens[index].value.lower() == b"returns"), finish)
        for index in range(takes + 1, returns):
            if tokens[index].kind == "identifier" and tokens[index].value.lower() not in {b"nothing"}:
                if index + 1 < returns and tokens[index + 1].kind == "identifier":
                    names.add(tokens[index].value.lower())
                    if tokens[index + 1].value != b",":
                        # Parameter types always precede the parameter name.
                        continue
    for name_index in _global_declaration_indices(tokens):
        type_index = name_index - 1
        if tokens[type_index].value.lower() == b"array":
            type_index -= 1
        if type_index >= 0:
            names.add(tokens[type_index].value.lower())
    return names


def compress_jass_symbols(root: Path) -> tuple[set[str], dict[str, int], str | None]:
    """Shorten statically declared JASS symbols when reflection is absent.

    Any preprocessor directive disables this transformation. Functions are
    retained when ExecuteFunc is present, and globals are retained when
    TriggerRegisterVariableEvent or string references could resolve them by
    name. Locals and parameters are scoped to their function. Every edit is
    checked against the lexed token stream before files are written.
    """
    script_paths = sorted((path for path in root.rglob("*")
                           if path.is_file() and path.suffix.casefold() == ".j"),
                          key=lambda item: item.as_posix().casefold())
    reference_paths = sorted((path for path in root.rglob("*")
                              if path.is_file()
                              and path.suffix.casefold() in {".ai", ".pld"}),
                             key=lambda item: item.as_posix().casefold())
    if not script_paths:
        return set(), {}, "карта не содержит JASS-файлов"
    sources = [path.read_bytes() for path in script_paths]
    reference_sources = [path.read_bytes() for path in reference_paths]
    if any(b"\0" in source for source in sources + reference_sources):
        return set(), {}, "в JASS-файле найден двоичный нулевой байт"
    token_sets = [_lex_jass(source) for source in sources]
    reference_token_sets = [_lex_jass(source) for source in reference_sources]
    if any(token.kind == "directive"
           for tokens in token_sets + reference_token_sets for token in tokens):
        return set(), {}, "обнаружена директива //!; имена оставлены без изменений"

    all_identifiers = {
        token.value.lower()
        for tokens in token_sets + reference_token_sets for token in tokens
        if token.kind == "identifier"
    }
    occupied = all_identifiers | _JASS_RESERVED
    function_occurrences: dict[bytes, list[tuple[int, int]]] = {}
    global_occurrences: dict[bytes, list[tuple[int, int]]] = {}
    local_occurrences: list[tuple[int, int, dict[bytes, list[int]]]] = []
    local_names_all: set[bytes] = set()
    type_names_all: set[bytes] = set()
    function_scopes_by_file: list[list[tuple[int, int, int]]] = []
    has_execute_func = False
    has_variable_event = False
    string_values: list[bytes] = []

    for file_index, tokens in enumerate(token_sets):
        type_names_all.update(_declared_type_names(tokens))
        for token in tokens:
            if token.kind == "identifier":
                has_execute_func |= token.value.lower() == b"executefunc"
                has_variable_event |= token.value.lower() == b"triggerregistervariableevent"
            elif token.kind in {"string", "rawcode"}:
                string_values.append(token.value[1:-1].lower())

        for index in _global_declaration_indices(tokens):
            name = tokens[index].value.lower()
            global_occurrences.setdefault(name, []).append((file_index, index))

        scopes = _function_scopes(tokens)
        function_scopes_by_file.append(scopes)
        for name_index, start, finish in scopes:
            name = tokens[name_index].value.lower()
            function_occurrences.setdefault(name, []).append((file_index, name_index))
            declared_variables = _function_variable_indices(tokens, start, finish)
            by_name: dict[bytes, list[int]] = {}
            for index in declared_variables:
                by_name.setdefault(tokens[index].value.lower(), []).append(index)
            local_names_all.update(by_name)
            local_occurrences.append((file_index, start,
                                      {name: indexes for name, indexes in by_name.items()
                                       if len(indexes) == 1}))

    # AI and preload scripts can call map functions by name or reference map
    # globals. Keep those externally visible names intact; their grammar and
    # scoping rules are not the same as war3map.j.
    external_identifiers: set[bytes] = set()
    for tokens in reference_token_sets:
        for token in tokens:
            if token.kind == "identifier":
                name = token.value.lower()
                if name in function_occurrences or name in global_occurrences:
                    external_identifiers.add(name)
                has_execute_func |= name == b"executefunc"
                has_variable_event |= name == b"triggerregistervariableevent"
            elif token.kind in {"string", "rawcode"}:
                string_values.append(token.value[1:-1].lower())

    function_names = {name for name, occurrences in function_occurrences.items()
                      if len(occurrences) == 1}
    global_names = {name for name, occurrences in global_occurrences.items()
                    if len(occurrences) == 1}
    collisions = function_names & global_names
    function_names -= collisions
    global_names -= collisions
    function_names -= local_names_all | type_names_all
    global_names -= local_names_all | type_names_all
    function_names -= external_identifiers
    global_names -= external_identifiers

    if has_execute_func:
        function_names.clear()
    if has_variable_event:
        global_names.clear()

    def named_in_string(name: bytes) -> bool:
        pattern = re.compile(rb"(?<![A-Za-z0-9_])" + re.escape(name)
                             + rb"(?![A-Za-z0-9_])", re.IGNORECASE)
        return any(pattern.search(value) for value in string_values)

    function_names = {name for name in function_names if not named_in_string(name)}
    global_names = {name for name in global_names if not named_in_string(name)}
    reserved_or_external = set(_JASS_RESERVED) | type_names_all
    all_symbol_count = len(function_names) + len(global_names)
    for _, _, locals_by_name in local_occurrences:
        all_symbol_count += sum(1 for name in locals_by_name
                                if name not in function_names | global_names)
    short_names = iter(_short_jass_names(all_symbol_count, occupied))
    function_mapping = {name: next(short_names) for name in sorted(function_names)}
    global_mapping = {name: next(short_names) for name in sorted(global_names)}
    local_mappings: list[tuple[int, int, dict[bytes, bytes]]] = []
    for file_index, start, locals_by_name in local_occurrences:
        eligible = sorted(name for name in locals_by_name
                          if name not in function_names | global_names
                          and name not in reserved_or_external)
        local_mappings.append((file_index, start,
                               {name: next(short_names) for name in eligible}))

    if not function_mapping and not global_mapping and not any(mapping for _, _, mapping in local_mappings):
        reason = ("нет безопасно переименовываемых символов"
                  if not has_execute_func and not has_variable_event
                  else "обнаружены динамические ссылки на имена")
        return set(), {}, reason

    changed: set[str] = set()
    changed_symbols = {"functions": 0, "globals": 0, "locals": 0}
    for file_index, (path, source, tokens) in enumerate(
            zip(script_paths, sources, token_sets)):
        replacements: dict[int, bytes] = {}
        scopes = function_scopes_by_file[file_index]
        local_scopes = {start: mapping for local_file, start, mapping in local_mappings
                        if local_file == file_index}
        for name_index, start, finish in scopes:
            local_mapping = local_scopes.get(start, {})
            changed_symbols["locals"] += len(local_mapping)
            for index in range(start, finish + 1):
                token = tokens[index]
                if token.kind != "identifier":
                    continue
                name = token.value.lower()
                if name in local_mapping:
                    replacements[index] = local_mapping[name]
                elif name in global_mapping and name not in local_mapping:
                    replacements[index] = global_mapping[name]
                elif name in function_mapping:
                    replacements[index] = function_mapping[name]
        # Globals can be referenced by initialization expressions outside
        # function bodies as well as by functions.
        for index, token in enumerate(tokens):
            if index in replacements or token.kind != "identifier":
                continue
            name = token.value.lower()
            if name in global_mapping:
                replacements[index] = global_mapping[name]
            elif name in function_mapping:
                replacements[index] = function_mapping[name]
        if replacements:
            rewritten = _apply_jass_token_replacements(source, tokens, replacements)
            path.write_bytes(rewritten)
            changed.add(path.relative_to(root).as_posix().replace("/", "\\"))

    changed_symbols["functions"] = len(function_mapping)
    changed_symbols["globals"] = len(global_mapping)
    return changed, changed_symbols, None


def inline_simple_jass_constants(
        root: Path, *, remove_declarations: bool = False
        ) -> tuple[set[str], dict[str, int], str | None]:
    """Inline literal global constants only when every use is statically safe."""
    script_paths = sorted((path for path in root.rglob("*")
                           if path.is_file() and path.suffix.casefold() == ".j"),
                          key=lambda item: item.as_posix().casefold())
    reference_paths = sorted((path for path in root.rglob("*")
                              if path.is_file()
                              and path.suffix.casefold() in {".ai", ".pld"}),
                             key=lambda item: item.as_posix().casefold())
    if not script_paths:
        return set(), {}, "карта не содержит JASS-файлов"
    sources = [path.read_bytes() for path in script_paths]
    reference_sources = [path.read_bytes() for path in reference_paths]
    if any(b"\0" in source for source in sources + reference_sources):
        return set(), {}, "в скрипте найден двоичный нулевой байт"
    token_sets = [_lex_jass(source) for source in sources]
    reference_tokens = [_lex_jass(source) for source in reference_sources]
    if any(token.kind == "directive"
           for tokens in token_sets + reference_tokens for token in tokens):
        return set(), {}, "обнаружена директива //!; константы оставлены без изменений"

    declarations: dict[bytes, list[tuple[int, int, bytes, int]]] = {}
    for file_index, tokens in enumerate(token_sets):
        global_indices = _global_declaration_indices(tokens)
        for name_index in global_indices:
            if name_index < 2 or name_index + 2 >= len(tokens):
                continue
            line = tokens[name_index].line
            declaration = tokens[name_index - 2:name_index + 3]
            if (tokens[name_index - 2].value.lower() != b"constant"
                    or tokens[name_index + 1].value != b"="
                    or any(token.line != line for token in declaration)
                    or [token for token in tokens if token.line == line] != list(declaration)):
                continue
            value_type = tokens[name_index - 1].value.lower()
            literal = tokens[name_index + 2]
            literal_matches = (
                (value_type == b"integer" and literal.kind in {"number", "rawcode"})
                or (value_type == b"real" and literal.kind == "number")
                or (value_type == b"boolean" and literal.value.lower() in {b"true", b"false"})
                or (value_type == b"string" and literal.kind == "string")
            )
            if literal_matches:
                name = tokens[name_index].value.lower()
                declarations.setdefault(name, []).append(
                    (file_index, name_index, literal.value, line))

    values = {name: found[0][2] for name, found in declarations.items()
              if len(found) == 1}
    if not values:
        return set(), {}, "нет простых глобальных констант"

    string_values: list[bytes] = []
    external_identifiers: set[bytes] = set()
    variable_event = False
    for tokens in token_sets + reference_tokens:
        for token in tokens:
            if token.kind == "identifier":
                variable_event |= token.value.lower() == b"triggerregistervariableevent"
            elif token.kind in {"string", "rawcode"}:
                string_values.append(token.value[1:-1].lower())
    for tokens in reference_tokens:
        external_identifiers.update(token.value.lower() for token in tokens
                                    if token.kind == "identifier")
    values = {
        name: value for name, value in values.items()
        if name not in external_identifiers
        and not variable_event
        and not any(re.search(rb"(?<![A-Za-z0-9_])" + re.escape(name)
                              + rb"(?![A-Za-z0-9_])", value, re.IGNORECASE)
                    for value in string_values)
    }
    if not values:
        return set(), {}, "константы имеют динамические или внешние ссылки"

    declaration_lines: list[dict[int, tuple[bytes, int]]] = [dict()
                                                             for _ in script_paths]
    declaration_name_indices: list[set[int]] = [set() for _ in script_paths]
    removed_token_indices: list[set[int]] = [set() for _ in script_paths]
    for name, found in declarations.items():
        if name not in values:
            continue
        file_index, name_index, value, line = found[0]
        declaration_lines[file_index][line] = (name, name_index)
        declaration_name_indices[file_index].add(name_index)
        if remove_declarations:
            removed_token_indices[file_index].update(
                index for index, token in enumerate(token_sets[file_index])
                if token.line == line)

    scoped_names: list[list[tuple[int, int, set[bytes]]]] = []
    for tokens in token_sets:
        scoped_names.append([
            (start, finish, {tokens[index].value.lower()
                             for index in _function_variable_indices(tokens, start, finish)})
            for _, start, finish in _function_scopes(tokens)
        ])

    changed: set[str] = set()
    inlined_constants = len(values)
    inlined_references = 0
    for file_index, (path, source, tokens) in enumerate(
            zip(script_paths, sources, token_sets)):
        replacements: dict[int, bytes] = {}
        declarations_for_file = declaration_lines[file_index]
        for index, token in enumerate(tokens):
            if (token.kind != "identifier"
                    or index in removed_token_indices[file_index]
                    or index in declaration_name_indices[file_index]):
                continue
            name = token.value.lower()
            if name not in values:
                continue
            shadowed = any(start < index <= finish and name in local_names
                           for start, finish, local_names in scoped_names[file_index])
            if not shadowed:
                replacements[index] = values[name]

        edits: list[tuple[int, int, bytes]] = []
        expected: list[bytes] = []
        for index, token in enumerate(tokens):
            if index in removed_token_indices[file_index]:
                continue
            expected.append(replacements.get(index, token.value))
        for index, replacement in replacements.items():
            edits.append((tokens[index].start, tokens[index].end, replacement))
        if remove_declarations:
            for line in declarations_for_file:
                declaration_token = next(token for token in tokens
                                         if token.line == line)
                start = source.rfind(b"\n", 0, declaration_token.start) + 1
                end = source.find(b"\n", declaration_token.end)
                end = len(source) if end < 0 else end + 1
                edits.append((start, end, b""))

        if not edits:
            continue
        result = bytearray(source)
        for start, end, replacement in sorted(edits, reverse=True):
            result[start:end] = replacement
        rewritten = bytes(result)
        if tuple(token.value for token in _lex_jass(rewritten)) != tuple(expected):
            raise ValueError("Встраивание JASS-констант изменило последовательность токенов.")
        path.write_bytes(rewritten)
        changed.add(path.relative_to(root).as_posix().replace("/", "\\"))
        inlined_references += len(replacements)

    return changed, {"constants": inlined_constants,
                     "references": inlined_references}, None


def convert_jass_rawcodes_to_numbers(root: Path) -> tuple[set[str], int]:
    """Convert simple four-byte JASS rawcodes to equivalent positive integers."""
    changed: set[str] = set()
    converted = 0
    for path in sorted((item for item in root.rglob("*")
                        if item.is_file()
                        and item.suffix.casefold() in {".j", ".ai", ".pld"}),
                       key=lambda item: item.as_posix().casefold()):
        source = path.read_bytes()
        tokens = _lex_jass(source)
        replacements: dict[int, bytes] = {}
        for index, token in enumerate(tokens):
            if token.kind != "rawcode" or len(token.value) != 6:
                continue
            rawcode = token.value[1:-1]
            if (len(rawcode) != 4
                    or any(byte < 0x20 or byte > 0x7E or byte in (0x27, 0x5C)
                           for byte in rawcode)):
                continue
            value = int.from_bytes(rawcode, "big")
            if value > 0x7FFFFFFF:
                continue
            replacements[index] = str(value).encode("ascii")
        if not replacements:
            continue
        expected = tuple(replacements.get(index, token.value)
                         for index, token in enumerate(tokens))
        result = bytearray(source)
        for index, replacement in sorted(
                replacements.items(), key=lambda pair: tokens[pair[0]].start,
                reverse=True):
            token = tokens[index]
            result[token.start:token.end] = replacement
        rewritten = bytes(result)
        if tuple(token.value for token in _lex_jass(rewritten)) != expected:
            raise ValueError("Преобразование равкодов изменило последовательность JASS-токенов.")
        path.write_bytes(rewritten)
        changed.add(path.relative_to(root).as_posix().replace("/", "\\"))
        converted += len(replacements)
    logger.info("JASS rawcode conversion: literals=%d files=%d",
                converted, len(changed))
    return changed, converted


def clean_blp_jpeg_padding(root: Path) -> tuple[set[str], int, int]:
    """Remove only trailing zero padding from BLP1 shared JPEG headers.

    Every mipmap is decoded before and after the edit. If the file is malformed
    or any decoded level changes, it is left byte-for-byte untouched.
    """
    from utils.blp import _decode_blp1

    changed: set[str] = set()
    bytes_saved = 0
    skipped = 0
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix.casefold() != ".blp":
            continue
        source = path.read_bytes()
        if len(source) < 0xA0 or source[:4] != b"BLP1":
            continue
        compression = struct.unpack_from("<I", source, 4)[0]
        if compression != 0:
            continue
        shared_size = struct.unpack_from("<I", source, 0x9C)[0]
        shared_end = 0xA0 + shared_size
        if shared_size <= 0 or shared_end > len(source):
            skipped += 1
            continue
        shared = source[0xA0:shared_end]
        padding = len(shared) - len(shared.rstrip(b"\0"))
        if not padding:
            continue

        offsets = list(struct.unpack_from("<16I", source, 0x1C))
        sizes = struct.unpack_from("<16I", source, 0x5C)
        chunks = [(offset, size) for offset, size in zip(offsets, sizes)
                  if offset or size]
        if (not chunks or any(offset < shared_end or size <= 0
                              for offset, size in chunks)):
            skipped += 1
            continue
        levels = [(index, offset, size) for index, (offset, size)
                  in enumerate(zip(offsets, sizes)) if offset and size]
        try:
            decoded_before = {
                index: _decode_blp1(source, index, model_texture=True)
                for index, _, _ in levels
            }

            def candidate_for(trim: int) -> bytes:
                candidate = bytearray(source[:0xA0] + shared[:-trim]
                                      + source[shared_end:])
                struct.pack_into("<I", candidate, 0x9C, shared_size - trim)
                for index, offset, _ in levels:
                    struct.pack_into("<I", candidate, 0x1C + index * 4,
                                     offset - trim)
                return bytes(candidate)

            # Some trailing zero bytes are actual JPEG table values. Find the
            # largest removable suffix and retain every byte required to keep
            # all decoded mipmaps identical.
            low, high = 0, padding
            best = source
            best_trim = 0
            while low <= high:
                trim = (low + high) // 2
                candidate = candidate_for(trim)
                try:
                    decoded_after = {
                        index: _decode_blp1(candidate, index, model_texture=True)
                        for index, _, _ in levels
                    }
                    valid = decoded_before == decoded_after
                except Exception:
                    valid = False
                if valid:
                    best, best_trim = candidate, trim
                    low = trim + 1
                else:
                    high = trim - 1
            if not best_trim:
                skipped += 1
                continue
            result = best
        except Exception:
            skipped += 1
            logger.debug("Skipping BLP cleanup; validation failed: %s", path,
                         exc_info=True)
            continue

        path.write_bytes(result)
        relative = path.relative_to(root).as_posix().replace("/", "\\")
        changed.add(relative)
        bytes_saved += len(source) - len(result)
    logger.info("BLP JPEG padding cleanup: files=%d bytes_saved=%d skipped=%d",
                len(changed), bytes_saved, skipped)
    return changed, bytes_saved, skipped


def remove_object_editor_suffixes(root: Path) -> tuple[set[str], int]:
    """Drop editor-only suffix fields from Warcraft object modification files."""
    from .map_to_db import WtsResolver, parse_object_file
    from .object_db import SUFFIX_FIELDS

    extensions = {
        ".w3u": "unit", ".w3t": "item", ".w3b": "destructable",
        ".w3d": "doodad", ".w3a": "ability", ".w3h": "buff",
        ".w3q": "upgrade",
    }
    leveled = {".w3d", ".w3a", ".w3q"}
    changed: set[str] = set()
    removed_count = 0

    def read_u32(data: bytes, cursor: int) -> tuple[int, int]:
        if cursor + 4 > len(data):
            raise ValueError("truncated object data")
        return struct.unpack_from("<I", data, cursor)[0], cursor + 4

    def rewrite(source: bytes, extension: str, ids: set[bytes]) -> tuple[bytes, int]:
        cursor = 0
        out = bytearray(source[:4])
        if len(source) < 12:
            raise ValueError("object file header is truncated")
        cursor = 4
        original_count, cursor = read_u32(source, cursor)
        out += struct.pack("<I", original_count)
        removed = 0

        def process_block(count: int, position: int) -> tuple[bytes, int, int]:
            block = bytearray()
            total_removed = 0
            for _ in range(count):
                entry_start = position
                if position + 12 > len(source):
                    raise ValueError("object entry header is truncated")
                prefix = source[position:position + 8]
                position += 8
                field_count, position = read_u32(source, position)
                field_bytes = bytearray()
                kept = 0
                for _ in range(field_count):
                    field_start = position
                    if position + 8 > len(source):
                        raise ValueError("object field header is truncated")
                    field_id = source[position:position + 4].lower()
                    value_type = struct.unpack_from("<I", source, position + 4)[0]
                    position += 8
                    if extension in leveled:
                        if position + 8 > len(source):
                            raise ValueError("leveled object field is truncated")
                        position += 8
                    if value_type == 3:
                        end = source.find(b"\0", position)
                        if end < 0:
                            raise ValueError("object string field is unterminated")
                        position = end + 1
                    elif value_type in (0, 1, 2):
                        if position + 4 > len(source):
                            raise ValueError("object numeric field is truncated")
                        position += 4
                    else:
                        if position + 4 > len(source):
                            raise ValueError("unknown object field data is truncated")
                        position += 4
                    if position + 4 > len(source):
                        raise ValueError("object field flags are truncated")
                    position += 4
                    if field_id in ids:
                        total_removed += 1
                    else:
                        field_bytes.extend(source[field_start:position])
                        kept += 1
                block.extend(prefix)
                block.extend(struct.pack("<I", kept))
                block.extend(field_bytes)
                if position <= entry_start:
                    raise ValueError("object parser did not advance")
            return bytes(block), position, total_removed

        block, cursor, count = process_block(original_count, cursor)
        out.extend(block)
        custom_count, cursor = read_u32(source, cursor)
        out.extend(struct.pack("<I", custom_count))
        block, cursor, count_custom = process_block(custom_count, cursor)
        out.extend(block)
        if cursor != len(source):
            raise ValueError("object file contains trailing bytes")
        return bytes(out), count + count_custom

    for path in root.rglob("*"):
        extension = path.suffix.casefold()
        if not path.is_file() or extension not in extensions:
            continue
        kind = extensions[extension]
        suffix_ids = {field.encode("ascii").lower()
                      for field in SUFFIX_FIELDS.get(kind, ()) if len(field) == 4}
        if not suffix_ids:
            continue
        source = path.read_bytes()
        try:
            result, count = rewrite(source, extension, suffix_ids)
            if not count:
                continue
            resolver = WtsResolver()
            before = parse_object_file(source, extension[1:], resolver)
            after = parse_object_file(result, extension[1:], WtsResolver())
            for block_name in ("original", "custom"):
                for parsed in (before, after):
                    for obj in parsed[block_name]:
                        obj["fields"] = [field for field in obj["fields"]
                                         if field["field_id"].encode("ascii").lower()
                                         not in suffix_ids]
                        for field in obj["fields"]:
                            field.pop("ord", None)
            if before["version"] != after["version"] \
                    or before["original"] != after["original"] \
                    or before["custom"] != after["custom"]:
                raise ValueError("non-suffix object data changed during cleanup")
        except Exception:
            logger.debug("Skipping editor-suffix cleanup; validation failed: %s",
                         path, exc_info=True)
            continue
        path.write_bytes(result)
        changed.add(path.relative_to(root).as_posix().replace("/", "\\"))
        removed_count += count

    logger.info("Object editor suffix cleanup: files=%d fields=%d",
                len(changed), removed_count)
    return changed, removed_count


def _split_sylk_fields(line: bytes) -> list[bytes] | None:
    """Split one SYLK record without treating semicolons inside quotes as separators."""
    fields: list[bytes] = []
    field = bytearray()
    quoted = False
    cursor = 0
    while cursor < len(line):
        value = line[cursor]
        if value == 0x22:
            if quoted and cursor + 1 < len(line) and line[cursor + 1] == 0x22:
                field.extend(b'""')
                cursor += 2
                continue
            quoted = not quoted
            field.append(value)
        elif value == 0x3B and not quoted:
            fields.append(bytes(field))
            field.clear()
        else:
            field.append(value)
        cursor += 1
    if quoted:
        return None
    fields.append(bytes(field))
    return fields


def clean_explicit_empty_slk_cells(root: Path) -> tuple[set[str], int]:
    """Remove only SYLK cell records explicitly storing an empty K value.

    Zeros, hyphens, formulas, and all unknown record types are retained: they may
    carry runtime gameplay data. A blank cell is equivalent to an absent cell.
    """
    changed: set[str] = set()
    removed = 0
    removed_bytes = 0
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix.casefold() != ".slk":
            continue
        source = path.read_bytes()
        records = source.splitlines(keepends=True)
        kept: list[bytes] = []
        file_removed = 0
        file_removed_bytes = 0
        for record in records:
            line = record.rstrip(b"\r\n")
            fields = _split_sylk_fields(line) if line.startswith(b"C;") else None
            cell_values = [field[1:] for field in fields or ()
                           if field.startswith(b"K")]
            has_formula = any(field.startswith(b"E") for field in fields or ())
            if (fields is not None and len(cell_values) == 1
                    and cell_values[0] == b'""' and not has_formula):
                file_removed += 1
                file_removed_bytes += len(record)
                continue
            kept.append(record)
        if file_removed:
            result = b"".join(kept)
            path.write_bytes(result)
            changed.add(path.relative_to(root).as_posix().replace("/", "\\"))
            removed += file_removed
            removed_bytes += file_removed_bytes
    logger.info("SLK explicit empty-cell cleanup: cells=%d bytes_saved=%d files=%d",
                removed, removed_bytes, len(changed))
    return changed, removed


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
                            compress_names: bool = False,
                            clean_blp: bool = False,
                            remove_editor_suffixes: bool = False,
                            clean_slk: bool = False,
                            inline_constants: bool = False,
                            rawcodes_to_numbers: bool = False,
                            protect_editor_data: bool,
                            protect_scripts_and_names: bool) -> tuple[set[str], dict[str, str]]:
    """Apply release transformations to an extracted staging directory."""
    if not root.is_dir():
        raise FileNotFoundError(f"Нет staging-папки карты: {root}")
    changed: set[str] = set()
    removed: set[str] = set()
    wts_values = read_wts(root / "war3map.wts") if optimize_scripts else {}
    inlined_wts = 0
    if clean_blp:
        blp_changed, _, _ = clean_blp_jpeg_padding(root)
        changed.update(blp_changed)
    if remove_editor_suffixes:
        suffix_changed, _ = remove_object_editor_suffixes(root)
        changed.update(suffix_changed)

    if clean_slk:
        slk_changed, _ = clean_explicit_empty_slk_cells(root)
        changed.update(slk_changed)
    if inline_constants:
        constants_changed, constant_counts, skipped_reason = inline_simple_jass_constants(
            root, remove_declarations=protect_editor_data)
        changed.update(constants_changed)
        logger.info("JASS constant inlining: constants=%d references=%d skipped=%s",
                    constant_counts.get("constants", 0),
                    constant_counts.get("references", 0), skipped_reason)
    if rawcodes_to_numbers:
        rawcode_changed, _ = convert_jass_rawcodes_to_numbers(root)
        changed.update(rawcode_changed)
    if compress_names:
        renamed_scripts, symbol_counts, skipped_reason = compress_jass_symbols(root)
        changed.update(renamed_scripts)
        logger.info("JASS symbol compression: functions=%d globals=%d locals=%d skipped=%s",
                    symbol_counts.get("functions", 0), symbol_counts.get("globals", 0),
                    symbol_counts.get("locals", 0), skipped_reason)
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
        is_other_script = optimize_other_scripts and suffix in {".ai", ".pld"}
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
