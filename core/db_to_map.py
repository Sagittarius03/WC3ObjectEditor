#!/usr/bin/env python3
"""
db_to_map.py — SQLite → карта (.w3x/.w3m).

Формат объекта при экспорте — соответствует object2json.py:
    baseID   (4)   — oldid
    objectID (4)   — newid
    n_fields (u32)
    [поля...]

Цепочки наследования (v4):
  В БД origin_id кастомного объекта может ссылаться на:
    • стандартный id (не в map_object);
    • модифицированный стандарт (map_object.is_custom=0);
    • другой кастомный объект (map_object.is_custom=1).
  На экспорт такое физически не ложится: в custom-блоке baseID должен
  быть СТАНДАРТНЫМ. Поэтому при экспорте цепочка уплощается:
    baseID = корень цепочки (стандартный id),
    fields = слияние полей по цепочке с приоритетом «дочерний поверх родителя».

  Пример: h002 → h001 → hfoo (hfoo — стандарт).
    В карту уйдёт: baseID=hfoo, objectID=h002, fields = h001_fields ∪ h002_fields
    (h002 перекрывает h001, если поле совпадает).

TRIGSTR_* больше не используются — все строки при импорте разрешены
в реальный текст и хранятся как есть. war3map.wts НЕ ТРОГАЕТСЯ.
"""
from __future__ import annotations
import argparse
import base64
import json
import shutil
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


REQUIRED_SCHEMA_VERSION = 3  # импорт/экспорт не требуют v4-колонок

OBJECT_KINDS = {
    "w3u": "unit", "w3t": "item", "w3b": "destructable",
    "w3d": "doodad", "w3a": "ability", "w3h": "buff", "w3q": "upgrade",
}
LEVELED = {"w3d", "w3a", "w3q"}

ALL_FILES = ["w3i"] + list(OBJECT_KINDS.keys())


# ─────────────────── helpers ───────────────────
def _u32(v): return struct.pack("<I", v or 0)
def _i32(v): return struct.pack("<i", v or 0)
def _f32(v): return struct.pack("<f", v or 0.0)


def _cstr(s, max_len=None):
    b = (s or "").encode("utf-8")
    if b"\x00" in b:
        raise ValueError("Строка war3map.w3i содержит недопустимый нулевой байт.")
    if max_len and len(b) >= max_len:
        b = b[:max_len - 1].decode("utf-8", errors="ignore").encode("utf-8")
    return b + b"\x00"


def _raw4(s):
    if s is None:
        return b"\x00\x00\x00\x00"
    b = s.encode("utf-8")[:4]
    return b.ljust(4, b"\x00")


def _cfg(db, key, default=None):
    row = db.execute("SELECT value FROM map_config WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


# ─────────────────── w3i ───────────────────
def build_w3i(db, original: bytes | None = None, *, wts: bytes = b"") -> bytes | None:
    row = db.execute("SELECT * FROM map_info WHERE pk=1").fetchone()
    if not row:
        return None
    cols = [d[0] for d in db.execute("SELECT * FROM map_info LIMIT 1").description]
    d = dict(zip(cols, row))
    fmt = d["format_version"] or 25
    if __package__:
        from .map_to_db import parse_w3i, parse_wts, WtsResolver
    else:
        from map_to_db import parse_w3i, parse_wts, WtsResolver
    resolver = WtsResolver(parse_wts(wts))
    previous = None
    if original is not None:
        previous = parse_w3i(original, resolver)
        if fmt != previous["info"]["format_version"]:
            raise ValueError("Формат war3map.w3i нельзя менять при сохранении карты.")
        tail, extensions = previous["tail"], previous["extensions"]
    else:
        tail = base64.b64decode(_cfg(db, "w3i_tail", ""))
        extensions = base64.b64decode(_cfg(db, "w3i_extensions", ""))
        if not tail and db.execute("SELECT 1 FROM map_random_table LIMIT 1").fetchone():
            raise ValueError("Не найдены исходные данные случайных групп war3map.w3i. Откройте карту заново.")
    if fmt >= 39 or len(extensions) != (12 if fmt >= 33 else 8 if fmt >= 32 else 0):
        raise ValueError(f"В базе отсутствуют данные для сохранения формата W3I {fmt}.")

    out = bytearray()
    out += _u32(fmt)
    out += _u32(d["saves"])
    out += _u32(d["editor_version"])
    if fmt >= 27:
        out += _u32(d["game_major"])
        out += _u32(d["game_minor"])
        out += _u32(d["game_patch"])
        out += _u32(d["game_build"])

    out += _cstr(d["name"], 109)
    out += _cstr(d["author"], 97)
    out += _cstr(d["description"], 769)
    out += _cstr(d["recommended_players"], 49)

    cb = json.loads(d["camera_bounds"]) if d["camera_bounds"] else [0.0] * 8
    out += struct.pack("<8f", *cb)
    if fmt >= 14:
        ub = json.loads(d["unplayable"]) if d["unplayable"] else [0, 0, 0, 0]
        out += struct.pack("<4i", *ub)
    out += _u32(d["width"])
    out += _u32(d["height"])
    if fmt >= 2:
        if fmt <= 8:
            out += _u32(0)
        out += _u32(d["flags"])
    if fmt >= 8:
        out += (d["tileset"] or "A").encode("ascii")[:1]
    if fmt >= 17:
        out += _u32(1 if d["loading_screen_background"] is None
                    else d["loading_screen_background"])
    if fmt >= 10 and fmt not in (18, 19):
        out += _cstr(d["loading_screen_path"], 260)
    if fmt >= 10:
        out += _cstr(d["loading_screen_text"], 6145)
    if fmt >= 11:
        out += _cstr(d["loading_screen_title"], 97)
        out += _cstr(d["loading_screen_subtitle"], 145)
    if fmt >= 17:
        out += _u32(d["game_data_set"])
    if fmt >= 13 and fmt not in (18, 19):
        out += _cstr(d["prologue_path"], 260)
    if fmt >= 13:
        out += _cstr(d["prologue_text"], 6145)
        out += _cstr(d["prologue_title"], 97)
        out += _cstr(d["prologue_subtitle"], 145)
    if fmt >= 23:
        fog = json.loads(d["fog"]) if d["fog"] else {
            "type": 0, "start": 0.0, "end": 0.0, "density": 0.0, "color": [0, 0, 0, 0]}
        out += _u32(fog["type"])
        out += _f32(fog["start"])
        out += _f32(fog["end"])
        out += _f32(fog["density"])
        out += bytes(fog["color"][:4]).ljust(4, b"\x00")
    if fmt >= 25:
        w = (d["weather"] or "\x00\x00\x00\x00")
        out += w.encode("ascii", "replace").ljust(4, b"\x00")[:4]
    if fmt >= 23:
        out += _cstr(d["sound_environment"], 32)
    if fmt >= 23:
        out += (d["light_environment"] or "L").encode("ascii")[:1]
    if fmt >= 23:
        wt = json.loads(d["water_tint"]) if d["water_tint"] else [0, 0, 0, 0]
        out += bytes(wt[:4]).ljust(4, b"\x00")
    if fmt >= 28:
        out += _u32(d["script_language"])
    if fmt >= 31:
        out += _u32(d["supported_modes"])
        out += _u32(d["game_data_version"])
    out += extensions

    players = db.execute("SELECT * FROM map_player ORDER BY player_index").fetchall()
    pcols = [c[0] for c in db.execute("SELECT * FROM map_player LIMIT 1").description]
    internal_ids = [p[pcols.index("internal")] for p in players]
    if (len(set(internal_ids)) != len(internal_ids)
            or any(not isinstance(slot, int) or not 0 <= slot < 32 for slot in internal_ids)):
        raise ValueError("war3map.w3i: номера игроков должны быть уникальными и попадать в диапазон 1–32.")
    out += _u32(len(players))
    for p in players:
        pd = dict(zip(pcols, p))
        out += _u32(pd["internal"])
        out += _u32(pd["player_type"])
        out += _u32(pd["race"])
        out += _u32(pd["fixed_start"])
        out += _cstr(pd["name"], 96)
        out += _f32(pd["start_x"])
        out += _f32(pd["start_y"])
        out += _u32(pd["ally_low"])
        out += _u32(pd["ally_high"])
        if fmt >= 31:
            out += _u32(pd["enemy_low"])
            out += _u32(pd["enemy_high"])

    forces = db.execute("SELECT * FROM map_force ORDER BY force_index").fetchall()
    fcols = [c[0] for c in db.execute("SELECT * FROM map_force LIMIT 1").description]
    out += _u32(len(forces))
    for f in forces:
        fd = dict(zip(fcols, f))
        out += _u32(fd["flags"])
        out += _u32(fd["player_mask"])
        out += _cstr(fd["name"], 96)

    upgs = db.execute("SELECT player_mask, id, level, available FROM map_upgrade ORDER BY pk").fetchall()
    techs = db.execute("SELECT player_mask, id FROM map_tech ORDER BY pk").fetchall()
    if tail == b"\xff" and not upgs and not techs:
        out += tail
    else:
        out += _u32(len(upgs))
        for pmask, uid, level, avail in upgs:
            out += _u32(pmask) + _raw4(uid) + _u32(level) + _u32(avail)
        out += _u32(len(techs))
        for pmask, tid in techs:
            out += _u32(pmask) + _raw4(tid)
        if tail and tail != b"\xff":
            out += tail
        else:
            out += bytes(4 * sum((fmt >= 15, fmt >= 24, fmt in (26, 27))))
    result = bytes(out)
    parsed = parse_w3i(result, resolver)
    if [player["internal"] for player in parsed["players"]] != internal_ids:
        raise ValueError("Не удалось проверить данные игроков в собранном war3map.w3i.")
    sections = ("info", "players", "forces", "upgrades", "tech")
    if previous is not None and all(parsed[key] == previous[key] for key in sections):
        return original
    return result


# ─────────────────── w3u / w3t / … ───────────────────
def _write_field(out: bytearray, f: dict, leveled: bool):
    out += _raw4(f["field_id"])
    out += _u32(f["value_type"])
    if leveled:
        out += _u32(f["level"])
        out += _u32(f["pointer"])
    vt = f["value_type"]
    if vt == 3:
        out += (f["value_text"] or "").encode("utf-8") + b"\x00"
    elif vt in (1, 2):
        out += _f32(f["value_real"])
    elif vt == 0:
        out += _i32(f["value_int"])
    out += _u32(f["field_flags"])


def _write_object_block(out: bytearray, objects: list[dict], leveled: bool):
    for obj in objects:
        out += _raw4(obj["origin_id"])
        out += _raw4(obj["object_id"])
        out += _u32(len(obj["fields"]))
        for f in obj["fields"]:
            _write_field(out, f, leveled)


def _fetch_object_fields(db, object_pk) -> list[dict]:
    rows = db.execute("""
        SELECT field_id, value_type, level, pointer,
               value_int, value_real, value_text, field_flags
        FROM map_object_field WHERE object_pk=? ORDER BY ord, pk
    """, (object_pk,)).fetchall()
    return [dict(
        field_id=fid, value_type=vt, level=lv, pointer=pt,
        value_int=vi, value_real=vr, value_text=vx, field_flags=ff,
    ) for fid, vt, lv, pt, vi, vr, vx, ff in rows]


def _drop_legacy_doodad_tints(fields: list[dict]) -> list[dict]:
    """Remove the synthetic 100/120/100 tint written by older builds."""
    channels = {"dvr1": "r", "dvg1": "g", "dvb1": "b"}
    colors: dict[tuple[int, int], dict[str, float]] = {}
    for field in fields:
        channel = channels.get(field["field_id"].lower())
        if channel is None:
            continue
        vt = field["value_type"]
        value = (field["value_real"] if vt in (1, 2)
                 else field["value_int"] if vt == 0 else None)
        if value is not None:
            key = (field["level"], field["pointer"])
            colors.setdefault(key, {})[channel] = value
    bad_keys = {
        key for key, rgb in colors.items()
        if rgb.get("r") == 100 and rgb.get("g") == 120 and rgb.get("b") == 100
    }
    if not bad_keys:
        return fields
    return [
        field for field in fields
        if not (field["field_id"].lower() in channels
                and (field["level"], field["pointer"]) in bad_keys)
    ]


def _walk_origin_chain(db, kind: str, start_id: str) -> tuple[str | None, list[list[dict]]]:
    """
    Возвращает (root_id, chain) — chain это [fields_start, fields_parent, ...].
    root_id = стандартный id, у которого больше нет записи в map_object
              (или self-ref, если это modified standard).
    Если обнаружен цикл без выхода на стандарт — root_id = None.
    """
    chain: list[list[dict]] = []
    seen: set[str] = set()
    current = start_id
    while current:
        if current in seen:
            return None, chain
        seen.add(current)

        # Порядок: сначала ищем кастом (is_custom=1), затем модифицированный
        # стандарт (is_custom=0). Это правильно для цепочки кастомов.
        row = db.execute(
            "SELECT pk, origin_id, is_custom FROM map_object "
            "WHERE kind=? AND object_id=? "
            "ORDER BY is_custom DESC LIMIT 1",
            (kind, current)).fetchone()
        if not row:
            return current, chain  # дошли до чистого стандарта

        pk, origin_id, _is_custom = row
        chain.append(_fetch_object_fields(db, pk))

        if not origin_id or origin_id == current:
            return current, chain  # self-ref → корень цепочки

        current = origin_id

    return None, chain


def _merge_chain(chain: list[list[dict]]) -> list[dict]:
    """
    Слияние полей по цепочке. Приоритет: более глубокий элемент (ребёнок)
    перекрывает родителя. Ключ уникальности — (field_id, level, pointer).
    """
    merged: dict[tuple, dict] = {}
    # chain[0] — сам объект, chain[-1] — ближайший к корню.
    # Идём от корня (глубоко) к ребёнку: reversed(chain).
    for fields in reversed(chain):
        for f in fields:
            key = (f["field_id"], f["level"], f["pointer"])
            merged[key] = f
    return list(merged.values())


def build_object_file(db, ext: str, kind: str) -> bytes | None:
    n = db.execute("SELECT COUNT(*) FROM map_object WHERE kind=?", (kind,)).fetchone()[0]
    if n == 0:
        return None

    version = int(_cfg(db, f"{kind}_version", "2") or "2")
    leveled = ext in LEVELED

    # ── original-блок: только объекты с полями ──
    # Стандарт без overrides (например, только с folder_path) в w3u
    # писать не надо — это фактически пустая запись, раздувает файл
    # и сбивает WC3 WorldEditor.
    orig_rows = db.execute(
        "SELECT pk, object_id, origin_id FROM map_object "
        "WHERE kind=? AND is_custom=0 ORDER BY pk",
        (kind,)).fetchall()
    original: list[dict] = []
    for pk, oid, origin in orig_rows:
        fields = _fetch_object_fields(db, pk)
        if kind == "doodad":
            fields = _drop_legacy_doodad_tints(fields)
        if not fields:
            continue
        original.append({
            "object_id": oid, "origin_id": origin or oid,
            "fields": fields,
        })

    # ── custom-блок: уплощаем цепочки ──
    custom_rows = db.execute(
        "SELECT object_id FROM map_object "
        "WHERE kind=? AND is_custom=1 ORDER BY pk",
        (kind,)).fetchall()
    custom: list[dict] = []
    for (oid,) in custom_rows:
        root_id, chain = _walk_origin_chain(db, kind, oid)
        if not root_id:
            print(f"[!] {kind}/{oid}: цикл в origin_id, объект пропущен")
            continue
        fields = _merge_chain(chain)
        if kind == "doodad":
            fields = _drop_legacy_doodad_tints(fields)
        custom.append({
            "object_id": oid,
            "origin_id": root_id,
            "fields": fields,
        })

    # Ничего валидного не осталось — не пишем файл вовсе.
    if not original and not custom:
        return None

    out = bytearray()
    out += _u32(version)
    out += _u32(len(original))
    _write_object_block(out, original, leveled)
    out += _u32(len(custom))
    _write_object_block(out, custom, leveled)
    return bytes(out)


# ─────────────────── main ───────────────────
def _check_schema(db, db_path):
    v = db.execute("PRAGMA user_version").fetchone()[0]
    if v < REQUIRED_SCHEMA_VERSION:
        db.close()
        raise RuntimeError(
            f"DB schema v{v}, требуется v{REQUIRED_SCHEMA_VERSION}. "
            f"Запустите init_db.py (или launcher.py full)."
        )


def export_map(map_path: str | Path, db_path: str | Path,
               out_path: str | Path | None = None,
               only: set[str] | None = None,
               verbose: bool = False,
               force_create: bool = False) -> Path:
    """
    Экспорт БД в карту.

    force_create=True: даже если в БД нет данных под выбранные файлы,
      всё равно создать out_path (копию исходника) — нужно map_db.save(),
      который затем добавит в карту war3map.db.
    """
    map_path = Path(map_path).resolve()
    db_path = Path(db_path).resolve()
    if not map_path.is_file():
        raise FileNotFoundError(f"Карта не найдена: {map_path}")
    if not db_path.is_file():
        raise FileNotFoundError(f"DB не найдена: {db_path}")

    if only is None:
        only = set(ALL_FILES)

    db = sqlite3.connect(str(db_path))
    _check_schema(db, db_path)

    if out_path is not None:
        dst = Path(out_path).resolve()
    else:
        dst = map_path.with_name(f"{map_path.stem}_patched{map_path.suffix}")

    tmp = Path(tempfile.mkdtemp(prefix="map_export_"))
    written: list[tuple[Path, str]] = []

    if "w3i" in only:
        mpq = MPQ(map_path)
        original = mpq.extract("war3map.w3i", tmp, verbose=False)
        wts = mpq.extract("war3map.wts", tmp, verbose=False)
        data = build_w3i(db, original.read_bytes() if original else None,
                         wts=wts.read_bytes() if wts else b"")
        if data:
            p = tmp / "war3map.w3i"; p.write_bytes(data)
            written.append((p, "war3map.w3i"))

    for ext, kind in OBJECT_KINDS.items():
        if ext not in only:
            continue
        data = build_object_file(db, ext, kind)
        if data:
            p = tmp / f"war3map.{ext}"; p.write_bytes(data)
            written.append((p, f"war3map.{ext}"))

    db.close()

    if not written:
        print("[!] Нечего писать — в DB нет данных под выбранные файлы")
        if force_create and dst != map_path and not dst.exists():
            shutil.copy2(map_path, dst)
        return dst

    if dst == map_path:
        bak = dst.with_name(dst.name + ".bak")
        if not bak.exists():
            shutil.copy2(map_path, bak)
            if verbose:
                print(f"  → бэкап: {bak}")
    else:
        shutil.copy2(map_path, dst)
        if verbose:
            print(f"  → копия: {dst}")

    with MPQ(dst) as mpq:
        for local, internal in written:
            ok = mpq.add(local, internal, verbose=verbose)
            print(f"  {internal:20s} → {'OK' if ok else 'FAIL'}")

    print(f"\nГотово: {dst}")
    return dst

def build_files(db_path: str | Path, folder: str | Path,
                only: set[str] | None = None) -> list[Path]:
    """
    Записывает w3i/w3u/... в УКАЗАННУЮ ПАПКУ (без MPQ).
    Используется MapSession.save() для последующего repack.

    Если в БД нет данных для какого-то типа объектов — соответствующий
    war3map.<ext> удаляется из folder, чтобы repack(drop_missing=True)
    убрал его и из архива. Иначе в архиве остался бы устаревший файл
    (например, удалили все кастомные юниты — а w3u со старым содержимым
    всё ещё лежит в карте).

    w3i НЕ удаляем: он в MAP_REQUIRED, движок без него карту не откроет.

    Возвращает список созданных файлов.
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(db_path))
    _check_schema(db, db_path)
    if only is None:
        only = set(ALL_FILES)
    written: list[Path] = []
    if "w3i" in only:
        p = folder / "war3map.w3i"
        wts = folder / "war3map.wts"
        previous = p.read_bytes() if p.is_file() else None
        data = build_w3i(db, previous,
                         wts=wts.read_bytes() if wts.is_file() else b"")
        if data:
            if data != previous:
                handle = tempfile.NamedTemporaryFile(dir=folder, prefix=".w3i-", delete=False)
                pending = Path(handle.name)
                try:
                    with handle:
                        handle.write(data)
                    pending.replace(p)
                finally:
                    pending.unlink(missing_ok=True)
            written.append(p)
    for ext, kind in OBJECT_KINDS.items():
        if ext not in only:
            continue
        data = build_object_file(db, ext, kind)
        p = folder / f"war3map.{ext}"
        if data:
            p.write_bytes(data)
            written.append(p)
        else:
            if p.exists():
                try:
                    p.unlink()
                    print(f"[db_to_map] удалён устаревший {p.name} "
                          f"(в БД нет данных)")
                except OSError as e:
                    print(f"[db_to_map] не удалить {p.name}: {e}")
    db.close()
    return written

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", required=True)
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--in-place", action="store_true")
    ap.add_argument("--only", default=None)
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()

    only = None
    if a.only:
        only = {x.strip().lower() for x in a.only.split(",") if x.strip()}
        bad = only - set(ALL_FILES)
        if bad:
            print(f"[!] Неизвестные типы: {bad}", file=sys.stderr)
            print(f"    Доступные: {', '.join(ALL_FILES)}", file=sys.stderr)
            sys.exit(2)

    if a.in_place:
        if a.out:
            print("[!] --in-place и --out несовместимы", file=sys.stderr)
            sys.exit(2)
        export_map(a.map, a.db, out_path=a.map, only=only, verbose=a.verbose)
    else:
        export_map(a.map, a.db, out_path=a.out, only=only, verbose=a.verbose)
