"""Edit W3I item drops without rebuilding the other scenario sections."""
from __future__ import annotations

import base64
from dataclasses import dataclass, field
import re
import struct

from .game_settings import map_strings
from .map_to_db import parse_w3i, write_random_tables

ITEM_CLASSES = {
    "Y": "ANY", "i": "PERMANENT", "j": "CHARGED", "k": "POWERUP",
    "l": "ARTIFACT", "m": "PURCHASABLE", "n": "CAMPAIGN", "o": "MISCELLANEOUS",
}


def random_item(code):
    if len(code) == 4 and code[0] == "Y" and code[1] in ITEM_CLASSES and code[2] == "I":
        return code[1], ord(code[3]) - ord("0")
    return None


@dataclass
class ItemTable:
    number: int
    name: str
    sets: list[list[tuple[str, int]]] = field(default_factory=list)


def item_tables(parsed):
    if parsed["info"]["format_version"] < 24:
        raise ValueError("Эта версия W3I не поддерживает таблицы предметов. "
                         "Пересохраните карту в формате The Frozen Throne.")
    return [ItemTable(t["number"], t["name"], t["sets"])
            for t in parsed["tables"] if t["kind"] == "item"]


def replace_tables(raw, parsed, tables):
    if parsed["info"]["format_version"] < 24:
        raise ValueError("Эта версия W3I не поддерживает таблицы предметов.")
    original = {t["number"]: t for t in parsed["tables"] if t["kind"] == "item"}
    if len({table.number for table in tables}) != len(tables):
        raise ValueError("Номера таблиц предметов должны быть уникальными.")
    start, end = parsed["item_span"]
    payload = bytearray(4 * parsed["missing_counts"])
    payload.extend(struct.pack("<I", len(tables)))
    for table in tables:
        previous = original.get(table.number)
        if previous and table.name == previous["name"]:
            name = previous["raw_name"]  # Preserve TRIGSTR references, even if the sets changed.
        else:
            if not table.name.strip() or "\0" in table.name:
                raise ValueError("Укажите название таблицы предметов.")
            name = table.name.encode("utf-8")
        payload.extend(struct.pack("<I", table.number))
        payload.extend(name + b"\0")
        payload.extend(struct.pack("<I", len(table.sets)))
        for index, group in enumerate(table.sets):
            unchanged = previous and index < len(previous["sets"]) and group == previous["sets"][index]
            if not unchanged and sum(chance for _, chance in group) > 100:
                raise ValueError(f"«{table.name}», набор {index + 1} — сумма вероятностей превышает 100%.")
            payload.extend(struct.pack("<I", len(group)))
            for code, chance in group:
                if len(code) != 4 or (not unchanged and not 0 <= chance <= 100):
                    raise ValueError(f"«{table.name}», набор {index + 1} — неверный ID или вероятность.")
                payload.extend(struct.pack("<i4s", chance, code.encode("latin1")))
    if parsed["missing_counts"] and parsed["info"]["format_version"] in (26, 27):
        payload.extend(bytes(4))
    return raw[:start] + payload + raw[end:]


def _drop_code(sets):
    lines = []
    for index, group in enumerate(sets):
        lines.extend((f"// Item set {index}", "call RandomDistReset()"))
        remaining = 100
        for code, chance in group:
            if random := random_item(code):
                item = f"ChooseRandomItemEx(ITEM_TYPE_{ITEM_CLASSES[random[0]]}, {random[1]})"
            elif re.fullmatch(r"[a-zA-Z0-9_]{4}", code):
                item = f"'{code}'"
            else:
                item = "0x" + code.encode("latin1").hex()
            remaining -= chance
            lines.append(f"call RandomDistAddItem({item}, {chance})")
        if remaining > 0:
            lines.append(f"call RandomDistAddItem(-1, {remaining})")
        lines.extend(("set itemID = RandomDistChoose()", "if (trigUnit != null) then",
                      "    call UnitDropItem(trigUnit, itemID)", "else",
                      "    call WidgetDropItem(trigWidget, itemID)", "endif", ""))
    return "".join(("        " + line if line else "") + "\n" for line in lines)


_HANDLER = re.compile(
    rb"(?ms)^function[ \t]+ItemTable(\d+)_DropItems[ \t]+takes nothing returns nothing[ \t]*\r?\n"
    rb"(?:(?!^endfunction).)*?^    if \(canDrop\) then[ \t]*\r?\n"
    rb"((?:(?!^endfunction).)*?)^    endif[ \t]*\r?$")


def update_drop_script(script, before, after):
    """Update only generated JASS blocks that still match the old table exactly."""
    old = {table.number: table.sets for table in before}
    new = {table.number: table.sets for table in after}
    updated = set()

    def normalized(data):
        return [re.sub(rb"[ \t]", b"", line) for line in data.splitlines() if line.strip()]

    def patch(match):
        number = int(match[1])
        if number not in old or number not in new or old[number] == new[number]:
            return match[0]
        if normalized(match[2]) != normalized(_drop_code(old[number]).encode("ascii")):
            return match[0]
        replacement = _drop_code(new[number]).encode("ascii")
        if b"\r\n" in match[0]:
            replacement = replacement.replace(b"\n", b"\r\n")
        updated.add(number)
        return match[0][:match.start(2) - match.start()] + replacement + match[0][match.end(2) - match.start():]

    return _HANDLER.sub(patch, script), updated


def read_tables(root):
    return item_tables(parse_w3i((root / "war3map.w3i").read_bytes(), map_strings(root)))


def save_tables(session, connection, before, after, *, terrain=None, triggers_open=False):
    """Apply to the working copy, keeping the terrain editor's lookup in sync."""
    root = session.extracted_dir
    raw = (root / "war3map.w3i").read_bytes()
    resolver = map_strings(root)
    parsed = parse_w3i(raw, resolver)
    if item_tables(parsed) != before:
        raise ValueError("Таблицы предметов изменились. Откройте редактор заново.")
    removed = {t.number for t in before} - {t.number for t in after}
    if removed:
        from .terrain import Placements
        sources = []
        if terrain is not None:
            sources.extend((terrain.units, terrain.decoration))
        for name, units in (("war3mapUnits.doo", True), ("war3map.doo", False)):
            path = root / name
            if not path.is_file():
                continue
            try:
                sources.append(Placements(path.read_bytes(), units))
            except ValueError:
                continue  # Other DOO versions are outside the classic terrain editor.
        for placements in sources:
            for entry in placements.entries:
                number = entry.drop_settings()[0]
                if number in removed:
                    title = next(t.name for t in before if t.number == number)
                    raise ValueError(f"Таблица «{title}» назначена объекту {entry.rawcode} #{entry.id}. "
                                     "Сначала измените источник добычи в редакторе ландшафта.")
    data = replace_tables(raw, parsed, after)
    result = parse_w3i(data, resolver)
    if item_tables(result) != after:
        raise ValueError("Не удалось проверить записанные таблицы предметов.")
    changes = {"war3map.w3i": data}
    synced = set()
    for script_name in ("war3map.j", "Scripts/war3map.j"):
        script = root / script_name
        if script.is_file():
            source = script.read_bytes()
            replacement, synced = update_drop_script(source, before, after)
            if replacement != source:
                if triggers_open:
                    raise ValueError("Для обновления стандартного обработчика добычи закройте редактор "
                                     "триггеров и повторно нажмите ОК.")
                changes[script_name] = replacement
            break

    def update_index():
        with connection:
            connection.execute("DELETE FROM map_random_position WHERE table_pk IN "
                               "(SELECT pk FROM map_random_table WHERE kind='item')")
            connection.execute("DELETE FROM map_random_table WHERE kind='item'")
            write_random_tables(connection, (t for t in result["tables"] if t["kind"] == "item"))
            connection.execute("INSERT OR REPLACE INTO map_config(key,value) VALUES ('w3i_tail',?)",
                               (base64.b64encode(result["tail"]).decode("ascii"),))

    session.write_map_files(changes, update_db=update_index)
    if "war3map.j" in changes and terrain is not None and terrain.script == source:
        terrain.script = changes["war3map.j"]
    return synced
