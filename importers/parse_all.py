"""
parse_all.py — заливает metadata из meta/*.slk.

ВАЖНО (исправление):
  Раньше в COLUMN_MAP отсутствовали ключи "category" и "type" — из-за
  этого raw.get("type") всегда возвращал None, metadata.type_id
  заполнялся NULL, и редактор показывал ВСЕ поля как "string"
  (открывался color_picker вместо спинбокса/иконки/обозревателя).

  Теперь "category" и "type" добавлены. Плюс диагностика в конце
  проверяет, что type_id не NULL у большинства строк.
"""
import argparse
from contextlib import nullcontext
import sqlite3
from pathlib import Path


def _find_project_data(sub: str) -> Path:
    """Ищет data/<sub> или <sub> относительно корня проекта."""
    base = Path(__file__).resolve().parent.parent
    for cand in (base / "data" / sub, base / sub):
        if cand.exists():
            return cand
    return base / "data" / sub


HERE = Path(__file__).resolve().parent
FOLDER = _find_project_data("meta")
DB_PATH = HERE.parent / "wc3_metadata.db"
ENCODING = "utf-8"
HEADER_ROW = 1

ORIGIN_MAP = {
    "abilitybuffmetadata.slk": "buff",
    "abilitymetadata.slk": "ability",
    "destructablemetadata.slk": "destructable",
    "doodadmetadata.slk": "doodad",
    "miscmetadata.slk": "misc",
    "unitmetadata.slk": "unit",
    "upgrademetadata.slk": "upgrade",
}

COLUMN_MAP = {
    "appendIndex": "appendIndex", "canBeEmpty": "canBeEmpty",
    "caseSens": "caseSens", "changeFlags": "changeFlags",
    "data": "data", "displayName": "displayName",
    "effectIndex": "effectIndex", "effectType": "effectType",
    "field": "field", "forceNonNeg": "forceNonNeg",
    "ID": "ID", "importType": "importType", "InBeta": "InBeta",
    "index": "index", "maxVal": "maxVal", "minVal": "minVal",
    "notSpecific": "notSpecific", "repeat": "repeat",
    "section": "section", "slk": "slk", "sort": "sort",
    "stringExt": "stringExt", "useBuilding": "useBuilding",
    "useCreep": "useCreep", "useHero": "useHero", "useItem": "useItem",
    "useSpecific": "useSpecific", "useUnit": "useUnit", "version": "version",
    # ⚠️ ИСПРАВЛЕНИЕ: эти два ключа отсутствовали — из-за этого
    # type_id и category_id всегда были NULL.
    "category": "category",
    "type":     "type",
}

INSERT_SQL = """
INSERT INTO metadata (
    origin, origin_file, id_code, field, slk, section, sort,
    display_name, display_name_raw, category_id, type_id,
    index_val, string_ext, min_val, max_val_raw, max_val,
    data, repeat_val, append_index, effect_index,
    can_be_empty, case_sens, force_non_neg, in_beta,
    use_building, use_creep, use_hero, use_item, use_unit, version,
    change_flags, effect_type, import_type, not_specific, use_specific
) VALUES (
    :origin, :origin_file, :id_code, :field, :slk, :section, :sort,
    :display_name, :display_name_raw, :category_id, :type_id,
    :index_val, :string_ext, :min_val, :max_val_raw, :max_val,
    :data, :repeat_val, :append_index, :effect_index,
    :can_be_empty, :case_sens, :force_non_neg, :in_beta,
    :use_building, :use_creep, :use_hero, :use_item, :use_unit, :version,
    :change_flags, :effect_type, :import_type, :not_specific, :use_specific
)
"""


def split_fields(line: str):
    fields, buf, in_q, i = [], [], False, 0
    while i < len(line):
        c = line[i]
        if c == '"':
            if in_q and i + 1 < len(line) and line[i + 1] == '"':
                buf.append('""'); i += 2; continue
            in_q = not in_q; buf.append(c)
        elif c == ';' and not in_q:
            fields.append(''.join(buf)); buf = []
        else:
            buf.append(c)
        i += 1
    fields.append(''.join(buf))
    return fields


def _unquote(v: str) -> str:
    if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
        return v[1:-1].replace('""', '"')
    return v


def parse_slk(filepath, encoding: str):
    cells, col_def, row_def = {}, {}, {}
    global_def = None
    max_row = max_col = 0
    last_x, last_y = 0, 1
    with (nullcontext(filepath) if hasattr(filepath, "read")
          else open(filepath, encoding=encoding, errors="replace")) as f:
        for line in f:
            line = line.rstrip("\r\n")
            if not line: continue
            fields = split_fields(line)
            if not fields: continue
            rec = fields[0]
            if rec == "C":
                row = col = val = None
                for fld in fields[1:]:
                    if not fld: continue
                    code, body = fld[0], fld[1:]
                    if code == "Y":
                        try: row = int(body); last_y = row
                        except ValueError: pass
                    elif code == "X":
                        try: col = int(body); last_x = col
                        except ValueError: pass
                    elif code == "K":
                        val = _unquote(body)
                if row is None: row = last_y
                if col is None: col = last_x + 1; last_x = col
                if val is not None:
                    cells[(row, col)] = val
                    max_row = max(max_row, row); max_col = max(max_col, col)
            elif rec == "F":
                row = col = val = None
                for fld in fields[1:]:
                    if not fld: continue
                    code, body = fld[0], fld[1:]
                    if code == "Y":
                        try: row = int(body)
                        except ValueError: pass
                    elif code == "X":
                        try: col = int(body)
                        except ValueError: pass
                    elif code == "D":
                        if body and not body.startswith("G"):
                            val = _unquote(body)
                if val is None: continue
                if col is not None and row is not None:
                    cells.setdefault((row, col), val)
                    max_row = max(max_row, row); max_col = max(max_col, col)
                elif col is not None: col_def[col] = val
                elif row is not None: row_def[row] = val
                else: global_def = val
    return dict(cells=cells, col_defaults=col_def, row_defaults=row_def,
                global_default=global_def, max_row=max_row, max_col=max_col)


def get_cell(parsed, row, col):
    v = parsed["cells"].get((row, col))
    if v is not None: return v
    if col in parsed["col_defaults"]: return parsed["col_defaults"][col]
    if row in parsed["row_defaults"]: return parsed["row_defaults"][row]
    if parsed["global_default"] is not None: return parsed["global_default"]
    return ""


def to_int(v):
    if v is None or v == "": return None
    try: return int(v)
    except (ValueError, TypeError): return None


def to_float(v):
    if v is None or v == "": return None
    try: return float(v)
    except (ValueError, TypeError): return None


_lookup_cache = {"category": {}, "type": {}}


def get_or_create(db, table, code):
    if not code: return None
    code = str(code).strip()
    if not code: return None
    cache = _lookup_cache[table]
    if code in cache: return cache[code]
    row = db.execute(f"SELECT id FROM {table} WHERE code=?", (code,)).fetchone()
    if row:
        cache[code] = row[0]; return row[0]
    db.execute(f"INSERT INTO {table}(code,name) VALUES (?,?)", (code, code))
    new_id = db.execute(f"SELECT id FROM {table} WHERE code=?", (code,)).fetchone()[0]
    cache[code] = new_id
    return new_id


def process_file(db, filepath: Path, encoding: str, origin: str):
    parsed = parse_slk(filepath, encoding)
    header_map = {}
    for c in range(1, parsed["max_col"] + 1):
        h = get_cell(parsed, HEADER_ROW, c)
        if h: header_map[c] = str(h).strip()

    # Диагностика: печатаем, какие заголовки реально нашли в SLK —
    # если тут нет 'type'/'category', значит, имена колонок другие.
    if origin in ("unit", "ability"):
        wanted = {"type", "category", "ID", "field"}
        found = {h for h in header_map.values() if h in wanted}
        missing = wanted - found
        if missing:
            print(f"[HDR] {filepath.name}: не найдены заголовки {sorted(missing)}")

    inserted = skipped = 0
    null_type = 0
    for r in range(HEADER_ROW + 1, parsed["max_row"] + 1):
        raw = {}
        for c, name in header_map.items():
            if name in COLUMN_MAP:
                raw[name] = get_cell(parsed, r, c)
        id_code = (raw.get("ID") or "").strip()
        field = (raw.get("field") or "").strip()
        if not id_code or not field:
            skipped += 1; continue

        type_id = get_or_create(db, "type", raw.get("type"))
        if type_id is None:
            null_type += 1

        p = {
            "origin": origin, "origin_file": filepath.name,
            "id_code": id_code, "field": field,
            "slk": raw.get("slk"), "section": raw.get("section"),
            "sort": raw.get("sort"),
            "display_name": raw.get("displayName"),
            "display_name_raw": raw.get("displayName"),
            "category_id": get_or_create(db, "category", raw.get("category")),
            "type_id": type_id,
            "index_val": to_int(raw.get("index")),
            "string_ext": to_int(raw.get("stringExt")),
            "min_val": to_float(raw.get("minVal")),
            "max_val_raw": raw.get("maxVal"),
            "max_val": to_float(raw.get("maxVal")),
            "data": to_int(raw.get("data")),
            "repeat_val": to_int(raw.get("repeat")),
            "append_index": to_int(raw.get("appendIndex")),
            "effect_index": to_int(raw.get("effectIndex")),
            "can_be_empty": to_int(raw.get("canBeEmpty")),
            "case_sens": to_int(raw.get("caseSens")),
            "force_non_neg": to_int(raw.get("forceNonNeg")),
            "in_beta": to_int(raw.get("InBeta")),
            "use_building": to_int(raw.get("useBuilding")),
            "use_creep": to_int(raw.get("useCreep")),
            "use_hero": to_int(raw.get("useHero")),
            "use_item": to_int(raw.get("useItem")),
            "use_unit": to_int(raw.get("useUnit")),
            "version": to_int(raw.get("version")),
            "change_flags": raw.get("changeFlags"),
            "effect_type": raw.get("effectType"),
            "import_type": raw.get("importType"),
            "not_specific": raw.get("notSpecific"),
            "use_specific": raw.get("useSpecific"),
        }
        db.execute(INSERT_SQL, p)
        inserted += 1
    return inserted, skipped, null_type


def _diagnose(db: sqlite3.Connection) -> None:
    """Проверка целостности после импорта."""
    try:
        total = db.execute("SELECT COUNT(*) FROM metadata").fetchone()[0]
        null_types = db.execute(
            "SELECT COUNT(*) FROM metadata WHERE type_id IS NULL"
        ).fetchone()[0]
        distinct_types = db.execute(
            "SELECT COUNT(DISTINCT type_id) FROM metadata "
            "WHERE type_id IS NOT NULL").fetchone()[0]
    except sqlite3.Error as e:
        print(f"[DIAG] ошибка: {e}")
        return

    print(f"\n[DIAG] metadata: {total} строк")
    print(f"[DIAG] с type_id: {total - null_types}, без type_id: {null_types}")
    print(f"[DIAG] уникальных типов: {distinct_types}")

    if null_types > 0 and total > 0:
        pct = 100.0 * null_types / total
        print(f"[!] {null_types}/{total} ({pct:.1f}%) строк имеют NULL type_id!")
        print("    Редактор будет показывать такие поля как 'string'.")
        print("    Проверьте, что колонки 'type'/'category' есть в SLK.")
    if 0 < distinct_types < 5 and total > 100:
        print(f"[!] всего {distinct_types} уникальных типов — подозрительно мало.")

    # Топ использованных типов
    try:
        rows = db.execute("""
            SELECT t.code, COUNT(*) AS n
            FROM metadata m JOIN type t ON t.id = m.type_id
            GROUP BY t.code ORDER BY n DESC LIMIT 15
        """).fetchall()
    except sqlite3.Error:
        rows = []
    if rows:
        print("[DIAG] топ типов:")
        for code, n in rows:
            print(f"    {code:20s}: {n}")


def main(folder: Path | str = FOLDER, db_path: str | Path = DB_PATH) -> None:
    folder = Path(folder)
    if not folder.is_dir():
        print(f"Папка не найдена: {folder}"); return
    db = sqlite3.connect(str(db_path))
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("DELETE FROM metadata")
    _lookup_cache["category"].clear()
    _lookup_cache["type"].clear()

    total_ins = total_skip = total_null = 0
    for entry in sorted(folder.iterdir()):
        if not (entry.is_file() and entry.suffix.lower() == ".slk"):
            continue
        origin = ORIGIN_MAP.get(entry.name.lower())
        if not origin:
            print(f"[SKIP] {entry.name}: неизвестный тип"); continue
        try:
            ins, skip, null_t = process_file(db, entry, ENCODING, origin)
        except Exception as e:
            print(f"[ERR]  {entry.name}: {e}"); continue
        db.commit()
        total_ins += ins; total_skip += skip; total_null += null_t
        line = f"[OK]   {entry.name} ({origin}): +{ins}, skip {skip}"
        if null_t:
            line += f"  ⚠ без типа: {null_t}"
        print(line)

    print(f"\nВсего: +{total_ins}, skip {total_skip}, без типа {total_null}")
    _diagnose(db)
    db.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(DB_PATH))
    ap.add_argument("--folder", default=str(FOLDER))
    a = ap.parse_args()
    main(a.folder, a.db)
