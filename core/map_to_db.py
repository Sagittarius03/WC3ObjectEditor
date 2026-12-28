#!/usr/bin/env python3
"""
map_to_db.py — карта (.w3x/.w3m) → SQLite.

Заменяет: wts2json.py, w3i2json.py, object2json.py.

Формат объекта (соответствует object2json.py):
    baseID   (4)   — oldid, базовый объект
    objectID (4)   — newid, идентификатор в карте
    n_fields (u32)
    [поля...]

Семантика:
    • objectID — ключ объекта. Если пустой — это битые данные,
      baseID тоже = None (как в object2json.py).
    • Для original-блока:   objectID == baseID (стандартный ID).
    • Для custom-блока:     baseID = стандартный, objectID = кастомный.

ВАЖНО: все TRIGSTR_* разрешаются СРАЗУ при импорте в реальный текст
из war3map.wts и хранятся в БД как plain text. Таблицы map_string
нет. Если строка-ссылка не найдена в WTS — она остаётся как есть
(и попадает в счётчик "unresolved").

Дубликаты objectID внутри блока дедуплицируются (last wins — как в
object2json.py, где используется dict). Один и тот же ID в original
и custom разрешены (UNIQUE включает is_custom).

Использование:
    python map_to_db.py --map map.w3x --db wc3_metadata.db
"""
from __future__ import annotations
import argparse
import json
import sqlite3
import struct
import sys
import tempfile
from pathlib import Path

try:
    from mpq import MPQ
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from mpq import MPQ


#: Ожидаемая версия схемы БД.
REQUIRED_SCHEMA_VERSION = 3

OBJECT_KINDS = {
    "w3u": "unit", "w3t": "item", "w3b": "destructable",
    "w3d": "doodad", "w3a": "ability", "w3h": "buff", "w3q": "upgrade",
}
LEVELED = {"w3d", "w3a", "w3q"}

MAP_FILES = ["war3map.w3i", "war3map.wts"] + [f"war3map.{k}" for k in OBJECT_KINDS]


# ─────────────────── утилиты чтения ───────────────────
def _u32(b, o):  return struct.unpack_from("<I", b, o)[0], o + 4
def _i32(b, o):  return struct.unpack_from("<i", b, o)[0], o + 4
def _f32(b, o):  return round(struct.unpack_from("<f", b, o)[0], 6), o + 4
def _s4(b, o):   return b[o:o + 4], o + 4


def _cstr(b, o, max_len=None):
    end = b.find(b"\x00", o)
    if end == -1: end = len(b)
    raw = b[o:end]
    if max_len: raw = raw[:max_len]
    return raw.decode("utf-8", errors="replace"), end + 1


def _id4(raw: bytes) -> str:
    """4-байтовый ID → строка без trailing NUL."""
    return raw.rstrip(b"\x00").decode("utf-8", errors="replace")


# ─────────────────── TRIGSTR-резолвер ───────────────────
class WtsResolver:
    """
    Подменяет TRIGSTR_<digits> на текст из war3map.wts.

    Правила:
      • строгое совпадение: строка должна быть ровно "TRIGSTR_" + цифры;
      • если id нет в WTS — оставляем значение как есть (unresolved++);
      • если строка не похожа на TRIGSTR — возвращаем как есть.
    """
    PREFIX = "TRIGSTR_"

    def __init__(self, wts: dict[int, str] | None = None):
        self.wts = wts or {}
        self.resolved = 0
        self.unresolved = 0

    def resolve(self, value):
        if not isinstance(value, str):
            return value
        if not value.startswith(self.PREFIX):
            return value
        num = value[len(self.PREFIX):]
        if not num.isdigit():
            self.unresolved += 1
            return value
        sid = int(num)
        if sid in self.wts:
            self.resolved += 1
            return self.wts[sid]
        self.unresolved += 1
        return value


# ─────────────────── w3i ───────────────────
def parse_w3i(raw: bytes, resolver: WtsResolver, *, start_offsets=None) -> dict:
    def count(offset, minimum_record_size):
        value, next_offset = _u32(raw, offset)
        if value > (len(raw) - next_offset) // minimum_record_size:
            raise ValueError("war3map.w3i: число записей превышает размер файла.")
        return value, next_offset

    off = 0
    fmt, off = _u32(raw, off)
    if fmt >= 39:
        raise ValueError(f"Формат war3map.w3i {fmt} пока не поддерживается.")
    saves, off = _u32(raw, off)
    editor_ver, off = _u32(raw, off)
    d: dict = {
        "format_version": fmt, "saves": saves, "editor_version": editor_ver,
        "game_major": None, "game_minor": None, "game_patch": None, "game_build": None,
        "name": "", "author": "", "description": "", "recommended_players": "",
        "camera_bounds": None, "unplayable": None,
        "width": None, "height": None, "flags": None, "tileset": None,
        "loading_screen_background": None, "loading_screen_path": None,
        "loading_screen_text": None, "loading_screen_title": None,
        "loading_screen_subtitle": None, "game_data_set": None,
        "prologue_path": None, "prologue_text": None,
        "prologue_title": None, "prologue_subtitle": None,
        "fog": None, "weather": None, "sound_environment": None,
        "light_environment": None, "water_tint": None,
        "script_language": None, "supported_modes": None, "game_data_version": None,
    }

    if fmt >= 27:
        d["game_major"], off = _u32(raw, off)
        d["game_minor"], off = _u32(raw, off)
        d["game_patch"], off = _u32(raw, off)
        d["game_build"], off = _u32(raw, off)

    name, off        = _cstr(raw, off, 109); d["name"] = resolver.resolve(name)
    author, off      = _cstr(raw, off, 97);  d["author"] = resolver.resolve(author)
    descr, off       = _cstr(raw, off, 769); d["description"] = resolver.resolve(descr)
    rec, off         = _cstr(raw, off, 49);  d["recommended_players"] = resolver.resolve(rec)

    d["camera_bounds"] = list(struct.unpack_from("<8f", raw, off)); off += 32
    if fmt >= 14:
        d["unplayable"] = list(struct.unpack_from("<4i", raw, off)); off += 16
    d["width"], off = _u32(raw, off)
    d["height"], off = _u32(raw, off)
    flags_offset = None
    if fmt >= 2:
        if fmt <= 8: off += 4
        flags_offset = off
        d["flags"], off = _u32(raw, off)
    if fmt >= 8:
        d["tileset"] = chr(raw[off]); off += 1
    if fmt >= 17:
        d["loading_screen_background"], off = _u32(raw, off)
    if fmt >= 10 and fmt not in (18, 19):
        d["loading_screen_path"], off = _cstr(raw, off, 260)
    if fmt >= 10:
        lst, off = _cstr(raw, off, 6145); d["loading_screen_text"] = resolver.resolve(lst)
    if fmt >= 11:
        lst_t, off = _cstr(raw, off, 97);  d["loading_screen_title"] = resolver.resolve(lst_t)
        lst_s, off = _cstr(raw, off, 145); d["loading_screen_subtitle"] = resolver.resolve(lst_s)
    if fmt >= 17:
        d["game_data_set"], off = _u32(raw, off)
    if fmt >= 13 and fmt not in (18, 19):
        d["prologue_path"], off = _cstr(raw, off, 260)
    if fmt >= 13:
        pt, off  = _cstr(raw, off, 6145); d["prologue_text"] = resolver.resolve(pt)
        pti, off = _cstr(raw, off, 97);   d["prologue_title"] = resolver.resolve(pti)
        psu, off = _cstr(raw, off, 145);  d["prologue_subtitle"] = resolver.resolve(psu)
    if fmt >= 23:
        fog_type, off = _u32(raw, off)
        fog_start, off = _f32(raw, off)
        fog_end, off = _f32(raw, off)
        fog_density, off = _f32(raw, off)
        r, g, bl, a = raw[off:off + 4]; off += 4
        d["fog"] = {"type": fog_type, "start": fog_start, "end": fog_end,
                    "density": fog_density, "color": [r, g, bl, a]}
    if fmt >= 25:
        d["weather"] = raw[off:off + 4].decode("ascii", errors="replace"); off += 4
    if fmt >= 23:
        d["sound_environment"], off = _cstr(raw, off, 32)
    if fmt >= 23:
        d["light_environment"] = chr(raw[off]); off += 1
    if fmt >= 23:
        d["water_tint"] = list(raw[off:off + 4]); off += 4
    if fmt >= 28:
        d["script_language"], off = _u32(raw, off)
    if fmt >= 31:
        d["supported_modes"], off = _u32(raw, off)
        d["game_data_version"], off = _u32(raw, off)

    extensions_start = off
    if fmt >= 32:
        off += 8
    if fmt >= 33:
        off += 4
    extensions = raw[extensions_start:off]

    n_players, off = count(off, 41 if fmt >= 31 else 33)
    players = []
    player_offsets = []
    for _ in range(n_players):
        player_offsets.append(off)
        internal, off = _u32(raw, off)
        ptype, off = _u32(raw, off)
        race, off = _u32(raw, off)
        fixed_start, off = _u32(raw, off)
        pname, off = _cstr(raw, off, 96)
        if start_offsets is not None:
            start_offsets[internal] = off
        sx, off = _f32(raw, off)
        sy, off = _f32(raw, off)
        ally_low, off = _u32(raw, off)
        ally_high, off = _u32(raw, off)
        enemy_low = enemy_high = 0
        if fmt >= 31:
            enemy_low, off = _u32(raw, off)
            enemy_high, off = _u32(raw, off)
        players.append({
            "internal": internal, "type": ptype, "race": race,
            "fixed_start": fixed_start, "name": resolver.resolve(pname),
            "start_x": sx, "start_y": sy,
            "ally_low": ally_low, "ally_high": ally_high,
            "enemy_low": enemy_low, "enemy_high": enemy_high,
        })

    n_forces, off = count(off, 9)
    forces = []
    for _ in range(n_forces):
        flags, off = _u32(raw, off)
        mask, off = _u32(raw, off)
        fname, off = _cstr(raw, off, 96)
        forces.append({"flags": flags, "player_mask": mask,
                       "name": resolver.resolve(fname)})

    after_forces = off
    upgs, techs, tables = [], [], []

    def result(tail, *, missing_counts=0):
        return {"info": d, "players": players, "forces": forces,
                "upgrades": upgs, "tech": techs, "tables": tables,
                "tail": tail, "extensions": extensions,
                "flags_offset": flags_offset, "player_offsets": player_offsets,
                # Offsets allow replacing just the drop tables, including in
                # maps that omit one or more empty sections at the end.
                "item_span": (item_start, off), "missing_counts": missing_counts}

    item_start = off
    if off == len(raw) or raw[off:] == b"\xff":
        off = len(raw)
        return result(raw[after_forces:], missing_counts=3)

    n_upg, off = count(off, 16)
    for _ in range(n_upg):
        pmask, off = _u32(raw, off)
        rawcode = raw[off:off + 4].decode("ascii", errors="replace"); off += 4
        level, off = _u32(raw, off)
        avail, off = _u32(raw, off)
        upgs.append({"player_mask": pmask, "id": rawcode,
                     "level": level, "available": avail})

    if off == len(raw):
        item_start = off
        return result(b"", missing_counts=2)
    n_tech, off = count(off, 8)
    for _ in range(n_tech):
        pmask, off = _u32(raw, off)
        rawcode = raw[off:off + 4].decode("ascii", errors="replace"); off += 4
        techs.append({"player_mask": pmask, "id": rawcode})

    tail = raw[off:]
    if not tail:
        item_start = off
        return result(tail, missing_counts=1)

    if fmt >= 15:
        n_t, off = count(off, 13)
        for _ in range(n_t):
            num, off = _u32(raw, off)
            nm, off = _cstr(raw, off)
            n_p, off = count(off, 4)
            positions = list(struct.unpack_from(f"<{n_p}I", raw, off))
            off += 4 * n_p
            n_rows, off = count(off, 4 * (n_p + 1))
            off += n_rows * 4 * (n_p + 1)
            tables.append({"kind": "unit", "number": num,
                           "name": resolver.resolve(nm), "positions": positions})
    item_start = off
    if fmt >= 24 and off < len(raw):
        n_t, off = count(off, 9)
        for _ in range(n_t):
            num, off = _u32(raw, off)
            name_start = off
            nm, off = _cstr(raw, off)
            raw_name = raw[name_start:off - 1]
            n_sets, off = count(off, 4)
            sets = []
            for _ in range(n_sets):
                n_items, off = count(off, 8)
                # W3I stores chance first. DOO uses the opposite order.
                sets.append([(code.decode("latin1"), chance) for chance, code in
                             struct.iter_unpack("<i4s", raw[off:off + n_items * 8])])
                off += n_items * 8
            tables.append({"kind": "item", "number": num,
                           "name": resolver.resolve(nm), "raw_name": raw_name,
                           "sets": sets, "positions": [len(group) for group in sets]})
    return result(tail)


# ─────────────────── wts ───────────────────
def parse_wts(raw: bytes) -> dict[int, str]:
    """Возвращает {string_id: value}. Комментарии не нужны."""
    text = raw.decode("utf-8", errors="replace")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if text.startswith("\ufeff"): text = text[1:]
    lines = text.split("\n")
    result: dict[int, str] = {}
    i, n = 0, len(lines)
    while i < n:
        s = lines[i].strip()
        if not s.startswith("STRING"):
            i += 1; continue
        parts = s.split()
        if len(parts) < 2 or not parts[1].isdigit():
            i += 1; continue
        sid = int(parts[1]); i += 1
        while i < n and lines[i].lstrip().startswith("//"):
            i += 1
        while i < n and not lines[i].strip(): i += 1
        if i >= n or lines[i].strip() != "{": continue
        i += 1
        body = []
        while i < n and lines[i].strip() != "}":
            body.append(lines[i]); i += 1
        if i < n: i += 1
        result[sid] = "\n".join(body)
    return result


# ─────────────────── w3u/w3t/… ───────────────────
def parse_object_block(data, cursor, n_objects, leveled, resolver):
    dedup: dict[str, dict] = {}
    dup_count = 0

    for _ in range(n_objects):
        base_raw, cursor = _s4(data, cursor)
        object_raw, cursor = _s4(data, cursor)

        base_id = _id4(base_raw).strip("\x00 ")
        object_id = _id4(object_raw).strip("\x00 ")

        # Защита для старых карт: если один из ID пустой, берем другой.
        if not object_id:
            object_id = base_id
        if not base_id:
            base_id = object_id

        if not object_id:
            base_id = None

        n_fields, cursor = _u32(data, cursor)
        fields = []
        for idx in range(n_fields):
            fid_raw, cursor = _s4(data, cursor)
            fid = _id4(fid_raw)
            ftype, cursor = _u32(data, cursor)
            level = 1
            pointer = 0
            if leveled:
                level, cursor = _u32(data, cursor)
                pointer, cursor = _u32(data, cursor)

            fi = {
                "field_id": fid, "value_type": ftype,
                "level": level, "pointer": pointer,
                "value_int": None, "value_real": None, "value_text": None,
                "field_flags": 0, "ord": idx,
            }
            if ftype == 3:
                end = data.find(b"\x00", cursor)
                if end == -1: end = len(data)
                raw_text = data[cursor:end].decode("utf-8", errors="replace")
                fi["value_text"] = resolver.resolve(raw_text)
                cursor = end + 1
            elif ftype in (1, 2):
                fi["value_real"], cursor = _f32(data, cursor)
            elif ftype == 0:
                fi["value_int"], cursor = _i32(data, cursor)
            else:
                cursor += 4

            flags, cursor = _u32(data, cursor)
            fi["field_flags"] = flags
            fields.append(fi)

        if not object_id: continue
        
        if object_id in dedup:
            dup_count += 1
        dedup[object_id] = {
            "object_id": object_id,
            "origin_id": base_id,
            "fields": fields,
        }

    return cursor, list(dedup.values()), dup_count

def parse_object_file(raw: bytes, kind_file: str, resolver) -> dict:
    leveled = kind_file in LEVELED
    cursor = 0
    version, cursor = _u32(raw, cursor)
    n_orig, cursor = _u32(raw, cursor)
    cursor, original, dup_orig = parse_object_block(raw, cursor, n_orig, leveled, resolver)
    n_custom, cursor = _u32(raw, cursor)
    cursor, custom, dup_custom = parse_object_block(raw, cursor, n_custom, leveled, resolver)
    return {
        "version": version,
        "original": original,
        "custom": custom,
        "duplicates": {"original": dup_orig, "custom": dup_custom},
    }


# ─────────────────── запись в БД ───────────────────
def clear_map_tables(db):
    # The reference index is derived from map_object_field; force a rebuild
    # after import_map replaces the map's object records.
    for table in ("map_reference_edge", "map_reference_graph_state",
                  "map_asset_edge", "map_asset_graph_state"):
        try:
            db.execute(f"DELETE FROM {table}")
        except sqlite3.Error:
            pass
    for t in ("map_object_field", "map_object",
              "map_random_position", "map_random_table",
              "map_tech", "map_upgrade", "map_force", "map_player",
              "map_info", "map_config"):
        db.execute(f"DELETE FROM {t}")


def write_w3i(db, parsed: dict):
    info = parsed["info"]
    scalar = {k: v for k, v in info.items()
              if k not in ("camera_bounds", "unplayable", "fog", "water_tint")}
    db.execute("""
        INSERT OR REPLACE INTO map_info (
            pk, format_version, saves, editor_version,
            game_major, game_minor, game_patch, game_build,
            name, author, description, recommended_players,
            camera_bounds, unplayable,
            width, height, flags, tileset,
            loading_screen_background, loading_screen_path,
            loading_screen_text, loading_screen_title, loading_screen_subtitle,
            game_data_set, prologue_path, prologue_text,
            prologue_title, prologue_subtitle,
            fog, weather, sound_environment, light_environment, water_tint,
            script_language, supported_modes, game_data_version,
            imported_at
        ) VALUES (
            1, :format_version, :saves, :editor_version,
            :game_major, :game_minor, :game_patch, :game_build,
            :name, :author, :description, :recommended_players,
            :camera_bounds, :unplayable,
            :width, :height, :flags, :tileset,
            :loading_screen_background, :loading_screen_path,
            :loading_screen_text, :loading_screen_title, :loading_screen_subtitle,
            :game_data_set, :prologue_path, :prologue_text,
            :prologue_title, :prologue_subtitle,
            :fog, :weather, :sound_environment, :light_environment, :water_tint,
            :script_language, :supported_modes, :game_data_version,
            datetime('now')
        )
    """, {**scalar,
          "camera_bounds": json.dumps(info["camera_bounds"]) if info["camera_bounds"] is not None else None,
          "unplayable":    json.dumps(info["unplayable"])    if info["unplayable"]    is not None else None,
          "fog":           json.dumps(info["fog"])           if info["fog"]           is not None else None,
          "water_tint":    json.dumps(info["water_tint"])    if info["water_tint"]    is not None else None})

    for idx, p in enumerate(parsed["players"]):
        db.execute("""INSERT INTO map_player
            (player_index, internal, player_type, race, fixed_start, name,
             start_x, start_y, ally_low, ally_high, enemy_low, enemy_high)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (idx, p["internal"], p["type"], p["race"], p["fixed_start"], p["name"],
             p["start_x"], p["start_y"], p["ally_low"], p["ally_high"],
             p["enemy_low"], p["enemy_high"]))

    for idx, f in enumerate(parsed["forces"]):
        db.execute("""INSERT INTO map_force (force_index, flags, player_mask, name)
                      VALUES (?,?,?,?)""",
                   (idx, f["flags"], f["player_mask"], f["name"]))

    for u in parsed["upgrades"]:
        db.execute("""INSERT INTO map_upgrade (player_mask, id, level, available)
                      VALUES (?,?,?,?)""",
                   (u["player_mask"], u["id"], u["level"], u["available"]))

    for t in parsed["tech"]:
        db.execute("INSERT INTO map_tech (player_mask, id) VALUES (?,?)",
                   (t["player_mask"], t["id"]))

    import base64
    for key in ("tail", "extensions"):
        db.execute("INSERT OR REPLACE INTO map_config (key, value) VALUES (?, ?)",
                   (f"w3i_{key}", base64.b64encode(parsed[key]).decode("ascii")))

    write_random_tables(db, parsed["tables"])


def write_random_tables(db, tables):
    for tbl in tables:
        cur = db.execute("INSERT INTO map_random_table (kind, table_number, name) VALUES (?,?,?)",
                         (tbl["kind"], tbl["number"], tbl["name"]))
        tpk = cur.lastrowid
        for pos in tbl["positions"]:
            db.execute("INSERT INTO map_random_position (table_pk, position_number) VALUES (?,?)",
                       (tpk, pos))


def write_object_file(db, kind: str, parsed: dict):
    db.execute("INSERT OR REPLACE INTO map_config (key, value) VALUES (?,?)",
               (f"{kind}_version", str(parsed["version"])))
    for block, is_custom in (("original", 0), ("custom", 1)):
        for obj in parsed[block]:
            oid = obj["object_id"]
            existing = db.execute(
                "SELECT pk FROM map_object WHERE kind=? AND object_id=? AND is_custom=?",
                (kind, oid, is_custom)).fetchone()
            if existing:
                opk = existing[0]
                db.execute("DELETE FROM map_object_field WHERE object_pk=?", (opk,))
                db.execute("UPDATE map_object SET origin_id=? WHERE pk=?",
                           (obj["origin_id"], opk))
            else:
                opk = db.execute(
                    "INSERT INTO map_object (kind, object_id, origin_id, is_custom) "
                    "VALUES (?,?,?,?)",
                    (kind, oid, obj["origin_id"], is_custom)).lastrowid
            for f in obj["fields"]:
                db.execute("""INSERT INTO map_object_field
                    (object_pk, field_id, value_type, level, pointer,
                     value_int, value_real, value_text, field_flags, ord)
                    VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (opk, f["field_id"], f["value_type"], f["level"], f["pointer"],
                     f["value_int"], f["value_real"], f["value_text"],
                     f["field_flags"], f["ord"]))


# ─────────────────── main ───────────────────
def _check_schema(db, db_path):
    v = db.execute("PRAGMA user_version").fetchone()[0]
    if v < REQUIRED_SCHEMA_VERSION:
        db.close()
        raise RuntimeError(
            f"DB schema v{v}, требуется v{REQUIRED_SCHEMA_VERSION}. "
            f"Запустите init_db.py (или launcher.py full) — данные будут "
            f"пересозданы."
        )


def import_map(map_path: str | Path, db_path: str | Path,
               work_dir: str | Path | None = None,
               verbose: bool = False, *,
               extracted_files: dict[str, Path | None] | None = None) -> None:
    map_path = Path(map_path).resolve()
    db_path = Path(db_path).resolve()
    if not map_path.is_file():
        raise FileNotFoundError(f"Карта не найдена: {map_path}")
    if not db_path.is_file():
        raise FileNotFoundError(f"DB не найдена: {db_path} (сначала init_db.py)")

    work = Path(work_dir) if work_dir else Path(tempfile.mkdtemp(prefix="map_import_"))
    work.mkdir(parents=True, exist_ok=True)

    if extracted_files is None:
        with MPQ(map_path) as mpq:
            print(f"[MPQ] {map_path.name}")
            extracted = mpq.extract_many(MAP_FILES, work, verbose=verbose)
    else:
        extracted = extracted_files

    for fname, path in extracted.items():
        print(f"  {fname:20s} -> {'OK' if path else 'нет'}")

    db = sqlite3.connect(str(db_path))
    try:
        db.execute("PRAGMA foreign_keys = ON")
        _check_schema(db, db_path)
        clear_map_tables(db)

        # 1) WTS — только для резолва TRIGSTR, в БД не сохраняется
        wts: dict[int, str] = {}
        p = extracted.get("war3map.wts")
        if p and Path(p).is_file():
            wts = parse_wts(Path(p).read_bytes())
            print(f"[WTS] строк для резолва: {len(wts)}")
        else:
            print("[WTS] файла нет — TRIGSTR останется как есть")

        resolver = WtsResolver(wts)

        # 2) w3i (с резолвом внутри)
        p = extracted.get("war3map.w3i")
        if p and Path(p).is_file():
            parsed = parse_w3i(Path(p).read_bytes(), resolver)
            write_w3i(db, parsed)
            print(f"[W3I] fmt={parsed['info']['format_version']}, "
                  f"players={len(parsed['players'])}, forces={len(parsed['forces'])}")

        # 3) w3u / w3t / … (с резолвом внутри)
        for ext, kind in OBJECT_KINDS.items():
            p = extracted.get(f"war3map.{ext}")
            if not (p and Path(p).is_file()):
                continue
            parsed = parse_object_file(Path(p).read_bytes(), ext, resolver)
            write_object_file(db, kind, parsed)
            n_orig = len(parsed["original"])
            n_custom = len(parsed["custom"])
            n_fields = sum(len(o["fields"]) for o in parsed["original"] + parsed["custom"])
            dup_o = parsed["duplicates"]["original"]
            dup_c = parsed["duplicates"]["custom"]
            line = (f"[{ext.upper()}] {kind}: original={n_orig}, custom={n_custom}, "
                    f"fields={n_fields}")
            if dup_o or dup_c:
                line += f"  (дубликатов схлопнуто: original={dup_o}, custom={dup_c})"
            print(line)
        db.commit()
    finally:
        db.close()

    print(f"\n[TRIGSTR] резолвлено: {resolver.resolved}")
    if resolver.unresolved:
        print(f"[TRIGSTR] не найдено в WTS (оставлено как есть): {resolver.unresolved}")
    print(f"\nDB обновлена: {db_path}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", required=True)
    ap.add_argument("--db", required=True)
    ap.add_argument("--work", default=None)
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()
    import_map(a.map, a.db, a.work, a.verbose)
