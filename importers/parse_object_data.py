from pathlib import Path
# parse_object_data.py
def _find_project_data(sub: str) -> Path:
    """Ищет data/<sub> или <sub> относительно корня проекта."""
    base = Path(__file__).resolve().parent.parent
    for cand in (base / "data" / sub, base / sub):
        if cand.exists():
            return cand
    return base / "data" / sub
"""parse_object_data.py — SLK/TXT → объектные таблицы.

v3 (исправление кавычек):
  • _unquote_value теперь корректно обрабатывает:
      "Простое имя"            → Простое имя
      "Hello, world"           → Hello, world       (запятая внутри — часть значения)
      "A", "B"                 → A, B               (несколько кусков в кавычках)
      "hfoo","hbar"            → hfoo,hbar          (без пробела после запятой)
  • expand_field:
      – если строка ЦЕЛИКОМ в кавычках — НЕ split по запятой (это одно
        значение или набор multi-кусков, но не одно значение на уровень);
      – если repeat>1 и внутри "A", "B" — разбивается на уровни
        через re.findall по кавычкам (НЕ через split(",") — иначе
        появляются непарные кавычки);
      – если repeat<=1 — ВСЕГДА одно значение (не split).
"""
import argparse
import os
import re
import sqlite3
from pathlib import Path
from collections import defaultdict

HERE = Path(__file__).resolve().parent
SLK_FOLDER   = str(_find_project_data("slk"))
TEXT_FOLDER  = str(_find_project_data("text"))
TEXT2_FOLDER = str(_find_project_data("text2"))
DB_PATH      = str(HERE.parent / "wc3_metadata.db")
ENC_SLK      = "utf-8"
ENC_TXT      = "utf-8"

WES_FILES = [
    str(_find_project_data("Work/smpq/UI/WorldEditStrings.txt")),
    str(_find_project_data("Work/smpq/UI/WorldEditGameStrings.txt")),
]

CLEAR_BEFORE_INSERT = True
VERBOSE_FAILS       = 20
ITEM_MERGE_UNIT_DATA = False

ID_CANDIDATES = [
    "alias", "unitid", "unitbalanceid", "unituiid", "unitweaponid",
    "unitabilid", "destructableid", "miscid", "upgradeid", "abilityid",
    "buffid", "itemid", "doodadid", "doodid", "code",
]
TABLE_ORDER = ["ability", "buff", "destructable", "doodad",
               "item", "misc", "unit", "upgrade"]

INTERNAL_OBJECT_ID = "object_id"
INTERNAL_LEVEL     = "_level"
INTERNAL_SLK_FILE  = "origin_file_slk"
INTERNAL_TXT_FILE  = "origin_file_txt"
INTERNAL_COLS      = {INTERNAL_OBJECT_ID.lower(), INTERNAL_LEVEL.lower(),
                      INTERNAL_SLK_FILE.lower(), INTERNAL_TXT_FILE.lower()}

column_canonical = defaultdict(dict)


def canon(origin: str, name: str) -> str:
    low = name.lower()
    if low not in column_canonical[origin]:
        column_canonical[origin][low] = name
    return column_canonical[origin][low]


def detect_origin(name: str):
    low = name.lower()
    if "abilitybuff" in low:                 return "buff"
    if "ability" in low:                     return "ability"
    if "unit" in low or "building" in low:   return "unit"
    if "upgrade" in low:                     return "upgrade"
    if "destructable" in low:                return "destructable"
    if "doodad" in low:                      return "doodad"
    if "misc" in low:                        return "misc"
    if "item" in low:                        return "item"
    return None


# ═══════════════════════════════════════════════════════════
#  UNQUOTE (главный фикс кавычек)
# ═══════════════════════════════════════════════════════════

_QUOTED_PARTS_RE = re.compile(r'"((?:[^"]|"")*)"')


def _unquote_value(v: str) -> str:
    """
    Снимает ВНЕШНИЕ парные кавычки и разэкранирует `""` → `"`.

    Обрабатывает:
      `"Пехотинец"`              → `Пехотинец`
      `"Hello, world"`           → `Hello, world`
      `"A", "B"`                 → `A, B`
      `"hfoo","hbar"`            → `hfoo,hbar`
      `""` (пустая строка)       → ``  (пустая)
      `A"B` (без внешних)        → `A"B` (не трогаем)
    """
    if not isinstance(v, str):
        return v
    s = v.strip()
    if len(s) < 2:
        return s

    # Парные кавычки: снимаем и обрабатываем содержимое
    if s[0] == '"' and s[-1] == '"':
        inner = s[1:-1]
        # `""` — пустое значение в кавычках
        if inner == "":
            return ""
        # `"" ""` или `"A"`, `"B"` — несколько кусков в кавычках
        if '","' in inner or '", "' in inner:
            parts = _QUOTED_PARTS_RE.findall(s)
            if parts:
                # Для '","' — без пробела; для '", "' — с пробелом
                sep = ", " if '", "' in inner else ","
                return sep.join(p.replace('""', '"') for p in parts)
            # Если re не находит — вернём как есть, чтобы не портить
            return s
        # Одна пара кавычек — снимаем
        return inner.replace('""', '"')

    # Не парные — не трогаем (это уже что-то нестандартное)
    return s


# ---------- SLK ----------
def _split(line):
    out, buf, in_q, i = [], [], False, 0
    while i < len(line):
        c = line[i]
        if c == '"':
            if in_q and i + 1 < len(line) and line[i + 1] == '"':
                buf.append('""'); i += 2; continue
            in_q = not in_q; buf.append(c)
        elif c == ';' and not in_q:
            out.append(''.join(buf)); buf = []
        else:
            buf.append(c)
        i += 1
    out.append(''.join(buf))
    return out


def _unq(v):
    if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
        return v[1:-1].replace('""', '"')
    return v


def parse_slk(path, encoding):
    cells, cdef, rdef, glob = {}, {}, {}, None
    max_r = max_c = 0
    last_x, last_y = 0, 1
    with open(path, encoding=encoding, errors="replace") as f:
        for line in f:
            line = line.rstrip("\r\n")
            if not line: continue
            fields = _split(line)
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
                        val = _unq(body)
                if row is None: row = last_y
                if col is None: col = last_x + 1; last_x = col
                if val is not None:
                    cells[(row, col)] = val
                    max_r = max(max_r, row); max_c = max(max_c, col)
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
                            val = _unq(body)
                if val is None: continue
                if col is not None and row is not None:
                    cells.setdefault((row, col), val)
                    max_r = max(max_r, row); max_c = max(max_c, col)
                elif col is not None: cdef[col] = val
                elif row is not None: rdef[row] = val
                else:                 glob = val

    def get(r, c):
        v = cells.get((r, c))
        if v is not None: return v
        if c in cdef: return cdef[c]
        if r in rdef: return rdef[r]
        if glob is not None: return glob
        return ""

    headers = {c: str(get(1, c)).strip() for c in range(1, max_c + 1) if get(1, c)}
    rows = []
    for r in range(2, max_r + 1):
        d = {headers[c]: get(r, c) for c in headers}
        if any(v for v in d.values()):
            rows.append(d)
    return rows, headers


def pick_id_col(headers):
    by_low = {h.lower(): h for h in headers.values() if h}
    for cand in ID_CANDIDATES:
        if cand in by_low:
            return by_low[cand]
    return headers[min(headers)] if headers else None


# ---------- TXT ----------
def parse_txt(path, encoding):
    result, cur = {}, None
    with open(path, encoding=encoding, errors="replace") as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("//") or s.startswith(";"): continue
            if s.startswith("[") and s.endswith("]"):
                cur = s[1:-1].strip()
                result.setdefault(cur, {})
            elif "=" in s and cur is not None:
                k, _, v = s.partition("=")
                # unquote в expand_field — там знаем repeat
                result[cur][k.strip()] = v.strip()
    return result


def parse_section(section: str):
    s = section.strip()
    if len(s) <= 4: return s, 1
    suffix = s[4:]
    if suffix.isdigit():
        return s[:4], max(1, int(suffix))
    return s, 1


_NUM_SUFFIX = re.compile(r"\d+[A-Za-z]?$")


def expand_field(field, value, repeat):
    """
    Разворачивает `A, B, C` в `{field1: A, field2: B, field3: C}` для
    multi-level полей.

    ПРАВИЛА (после фикса):
      • Если raw в кавычках целиком — это НЕ список через запятую.
        - repeat<=1: одна строка (с запятыми внутри — часть значения).
        - repeat>1: если внутри несколько кусков `"A", "B"` — разбиваем
          на уровни через re.findall(r'"([^"]*)"'). Если один кусок —
          одно значение.
      • Если raw не в кавычках:
        - repeat<=1: одно значение.
        - field заканчивается на цифру (DataA1): одно значение.
        - без запятой: одно значение.
        - с запятой и repeat>1: split по запятой.
    """
    raw = value.strip()
    if not raw:
        return {field: ""}

    is_quoted = (len(raw) >= 2 and raw[0] == '"' and raw[-1] == '"')

    if is_quoted:
        inner = raw[1:-1]
        has_multi_quotes = ('","' in inner or '", "' in inner)

        # multi-level с несколькими кусками в кавычках → разбиваем
        if (has_multi_quotes and repeat and repeat > 1
                and not _NUM_SUFFIX.search(field)):
            parts = _QUOTED_PARTS_RE.findall(raw)
            parts = [p.replace('""', '"') for p in parts]
            if len(parts) > 1:
                result = {}
                for i, p in enumerate(parts[:repeat]):
                    result[f"{field}{i+1}"] = p
                return result

        # иначе — одно значение
        return {field: _unquote_value(raw)}

    # Не в кавычках
    if not repeat or repeat <= 1:
        return {field: raw}
    if _NUM_SUFFIX.search(field):
        return {field: raw}
    if "," not in raw:
        return {field: raw}
    return {f"{field}{i+1}": p.strip()
            for i, p in enumerate(raw.split(","))}


# ---------- WES ----------
def read_text_fallback(path, encodings=("utf-8-sig", "utf-8", "cp1251", "cp1252")):
    for enc in encodings:
        try:
            with open(path, encoding=enc) as f:
                return f.read(), enc
        except UnicodeDecodeError:
            continue
    with open(path, encoding="latin-1") as f:
        return f.read(), "latin-1"


def parse_wes_file(path):
    if not os.path.isfile(path): return {}
    text, _enc = read_text_fallback(path)
    result = {}
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("//") or s.startswith(";"): continue
        if "=" not in s: continue
        k, _, v = s.partition("=")
        k = k.strip(); v = v.strip()
        if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
            v = v[1:-1].replace('""', '"')
        result[k] = v
    return result


def load_wes(files):
    wes = {}
    for path in files:
        d = parse_wes_file(path)
        if d:
            print(f"[WES] {path}: {len(d)} ключей")
        wes.update(d)
    return wes


def localize_value(v, wes):
    if not isinstance(v, str): return v
    s = v.strip()
    return wes.get(s, v)


# ---------- DDL / DML ----------
def ensure_table(db, table, columns):
    cleaned = []
    for c in columns:
        if c.lower() in INTERNAL_COLS:
            new_c = f"src_{c}"
            print(f"[WARN] {table}: '{c}' совпадает с внутренней, → '{new_c}'")
            c = new_c
        cleaned.append(c)
    seen = {}
    for c in cleaned:
        seen.setdefault(c.lower(), c)
    cols_unique = sorted(seen.values())

    existing = {r[1].lower() for r in db.execute(f'PRAGMA table_info("{table}")')}
    if existing and "level" in existing and INTERNAL_LEVEL.lower() not in existing:
        print(f"[MIGRATE] {table}: старая схема, удаляю и пересоздаю")
        db.execute(f'DROP TABLE "{table}"')
        existing = set()

    base = [f'"{INTERNAL_OBJECT_ID}" TEXT NOT NULL',
            f'"{INTERNAL_LEVEL}" INTEGER NOT NULL',
            f'"{INTERNAL_SLK_FILE}" TEXT',
            f'"{INTERNAL_TXT_FILE}" TEXT']
    if not existing:
        all_cols = base + [f'"{c}" TEXT' for c in cols_unique]
        all_cols.append(f'PRIMARY KEY ("{INTERNAL_OBJECT_ID}", "{INTERNAL_LEVEL}")')
        db.execute(f'CREATE TABLE "{table}" ({", ".join(all_cols)})')
        return "created", cols_unique
    added = []
    for c in cols_unique:
        if c.lower() not in existing:
            db.execute(f'ALTER TABLE "{table}" ADD COLUMN "{c}" TEXT')
            added.append(c)
    return "altered", added


def insert_row(db, table, oid, level, data, slk_file, txt_file):
    seen = {}
    for k, v in data.items():
        low = k.lower()
        if low in seen:
            seen[low] = (seen[low][0], v)
        else:
            seen[low] = (k, v)
    cols = [f'"{INTERNAL_OBJECT_ID}"', f'"{INTERNAL_LEVEL}"',
            f'"{INTERNAL_SLK_FILE}"',  f'"{INTERNAL_TXT_FILE}"']
    vals = [oid, level, slk_file, txt_file]
    for _, (k, v) in seen.items():
        cols.append(f'"{k}"'); vals.append(v)
    sql = (f'INSERT OR REPLACE INTO "{table}" '
           f'({", ".join(cols)}) VALUES ({", ".join("?" * len(vals))})')
    db.execute(sql, vals)


# ---------- диагностика кавычек ----------
def _diagnose_quotes(db: sqlite3.Connection) -> None:
    """Считает значения с кавычками по краям — должно быть 0 после фикса."""
    total = 0
    samples = []
    try:
        tables = [r[0] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' AND name NOT LIKE 'map_%' "
            "AND name NOT IN ('metadata','category','type') "
            "AND name NOT LIKE '%meta%'"
        ).fetchall()]
    except sqlite3.Error:
        return

    for t in tables:
        try:
            cols = [r[1] for r in db.execute(
                f'PRAGMA table_info("{t}")').fetchall()]
        except sqlite3.Error:
            continue
        data_cols = [c for c in cols
                     if c.lower() not in INTERNAL_COLS
                     and c.lower() not in ('name',)]  # проверяем и name
        if "name" in [c.lower() for c in cols]:
            data_cols.append("name")
        for col in data_cols:
            try:
                rows = db.execute(
                    f'SELECT "{INTERNAL_OBJECT_ID}", "{col}" FROM "{t}" '
                    f'WHERE "{col}" LIKE \'"%\' '
                    f'OR "{col}" LIKE \'%"\' LIMIT 5'
                ).fetchall()
            except sqlite3.Error:
                continue
            if rows:
                total += len(rows)
                if len(samples) < 10:
                    for oid, v in rows[:2]:
                        samples.append(f"    {t}.{col} [{oid}]: {v!r}")

    if total:
        print(f"\n[!] Найдено {total} значений с кавычками по краям!")
        for s in samples:
            print(s)
        print("    Проверьте парсинг TXT/SLK или пересоберите БД.")
    else:
        print("\n[OK] Кавычек по краям значений не найдено.")


# ---------- main ----------
def main(db_path: str | Path | None = None,
         slk_folder: str | Path | None = None,
         text_folder: str | Path | None = None,
         text2_folder: str | Path | None = None) -> None:
    global DB_PATH, SLK_FOLDER, TEXT_FOLDER, TEXT2_FOLDER
    if db_path:      DB_PATH = str(db_path)
    if slk_folder:   SLK_FOLDER = str(slk_folder)
    if text_folder:  TEXT_FOLDER = str(text_folder)
    if text2_folder: TEXT2_FOLDER = str(text2_folder)

    db_path_r = Path(DB_PATH).resolve()
    print(f"DB path: {db_path_r}")

    db = sqlite3.connect(str(db_path_r))
    db.execute("PRAGMA foreign_keys = ON")

    wes = load_wes(WES_FILES)
    print(f"[WES] всего ключей: {len(wes)}")

    meta_fields = defaultdict(dict)
    field_owners = defaultdict(set)
    remapped = defaultdict(int)
    for origin, field, rep, slk in db.execute(
            "SELECT origin, field, repeat_val, slk FROM metadata WHERE field IS NOT NULL"):
        if slk:
            slk_low = slk.strip().lower()
            if slk_low == "itemdata":
                origin = "item";   remapped["item"] += 1
            elif slk_low == "doodaddata":
                origin = "doodad"; remapped["doodad"] += 1
        field_owners[field.strip().lower()].add(origin)
        meta_fields[origin][field] = {"repeat": rep, "slk": slk}
    for k, v in remapped.items():
        print(f"[META] {k}-полей (по slk): {v}")

    slk_objects     = defaultdict(lambda: defaultdict(dict))
    slk_file_by_obj = defaultdict(dict)
    observed_cols   = defaultdict(set)
    col_sources     = defaultdict(lambda: defaultdict(set))

    for p in sorted(Path(SLK_FOLDER).iterdir()):
        if not (p.is_file() and p.suffix.lower() == ".slk"): continue
        if "metadata" in p.name.lower():                     continue
        origin = detect_origin(p.name)
        if not origin:
            print(f"[SKIP SLK] {p.name}: origin не определён"); continue
        try:
            rows, headers = parse_slk(p, ENC_SLK)
        except Exception as e:
            print(f"[ERR SLK] {p.name}: {e}"); continue
        id_col = pick_id_col(headers)
        if not id_col:
            print(f"[WARN SLK] {p.name}: ID-колонка не найдена"); continue
        for row in rows:
            oid = (row.get(id_col) or "").strip()
            if not oid: continue
            slk_file_by_obj[origin].setdefault(oid, p.name)
            for k, v in row.items():
                if k == id_col or not v: continue
                ck = canon(origin, k)
                slk_objects[origin][oid][ck] = v
                observed_cols[origin].add(ck)
                col_sources[origin][ck].add(p.name)
        print(f"[SLK] {p.name:35s} → {origin:12s} rows={len(rows):4d}")

    txt_objects     = defaultdict(lambda: defaultdict(dict))
    txt_file_by_obj = defaultdict(dict)

    for folder in [TEXT_FOLDER, TEXT2_FOLDER]:
        if not os.path.isdir(folder): continue
        for p in sorted(Path(folder).iterdir()):
            if not (p.is_file() and p.suffix.lower() == ".txt"): continue
            if p.name.lower().startswith("war3map"):             continue
            origin = detect_origin(p.name)
            if not origin:
                print(f"[SKIP TXT] {p.name}: origin не определён"); continue
            try:
                sections = parse_txt(p, ENC_TXT)
            except Exception as e:
                print(f"[ERR TXT] {p.name}: {e}"); continue
            for section, kv in sections.items():
                oid, level = parse_section(section)
                for field, value in kv.items():
                    owners = field_owners.get(field.strip().lower(), set())
                    # Ability Func/Strings files also contain buff sections.
                    # Metadata is the authoritative owner for fields such as
                    # Bufftip, Buffubertip and Buffart, so route those values
                    # into the buff table instead of the ability table.
                    field_origin = ("buff" if origin == "ability" and
                                    "buff" in owners else origin)
                    rep = meta_fields.get(field_origin, {}).get(field, {}).get("repeat")
                    for f, v in expand_field(field, value, rep).items():
                        cf = canon(field_origin, f)
                        txt_objects[field_origin][(oid, level)][cf] = v
                        txt_file_by_obj[field_origin][(oid, level)] = p.name
                        observed_cols[field_origin].add(cf)
                        col_sources[field_origin][cf].add(p.name)
            print(f"[TXT:{folder}] {p.name:30s} → {origin:12s} sections={len(sections)}")

    if ITEM_MERGE_UNIT_DATA:
        shared = 0
        for oid, fields in slk_objects.get("unit", {}).items():
            if oid in slk_objects["item"]:
                for k, v in fields.items():
                    slk_objects["item"][oid].setdefault(k, v)
                    observed_cols["item"].add(k)
                    col_sources["item"][k].add("(from unit slk)")
                    shared += 1
        print(f"[ITEM] наследовано полей из unit: {shared}")

    merged          = defaultdict(lambda: defaultdict(dict))
    merged_slk_file = defaultdict(dict)
    merged_txt_file = defaultdict(dict)

    for origin in set(slk_objects) | set(txt_objects):
        for oid, fields in slk_objects.get(origin, {}).items():
            merged[origin][(oid, 1)].update(fields)
            merged_slk_file[origin][(oid, 1)] = slk_file_by_obj[origin].get(oid)
        for key, fields in txt_objects.get(origin, {}).items():
            merged[origin][key].update(fields)
            merged_txt_file[origin][key] = txt_file_by_obj[origin].get(key)

    total_loc = 0
    loc_by_origin = defaultdict(int)
    for origin, objs in merged.items():
        for key, fields in objs.items():
            for k, v in list(fields.items()):
                nv = localize_value(v, wes)
                if nv != v:
                    fields[k] = nv
                    total_loc += 1
                    loc_by_origin[origin] += 1
    print(f"\n[LOCALIZE] заменено значений по WES: {total_loc}")
    for o, n in sorted(loc_by_origin.items()):
        print(f"    {o:15s}: {n}")

    print("\n" + "=" * 70)
    origins_sorted = sorted(merged,
        key=lambda x: TABLE_ORDER.index(x) if x in TABLE_ORDER else 99)

    for origin in origins_sorted:
        cols = sorted(observed_cols[origin])
        status, added = ensure_table(db, origin, cols)
        print(f"\n[{status.upper()}] {origin}: колонок {len(cols)}, +{len(added)} новых")
        if CLEAR_BEFORE_INSERT:
            db.execute(f'DELETE FROM "{origin}"')
        inserted, failed = 0, []
        for (oid, level), fields in merged[origin].items():
            try:
                insert_row(db, origin, oid, level, fields,
                           merged_slk_file[origin].get((oid, level)),
                           merged_txt_file[origin].get((oid, level)))
                inserted += 1
            except sqlite3.Error as e:
                failed.append((oid, level, str(e)))
        db.commit()
        actual = db.execute(f'SELECT COUNT(*) FROM "{origin}"').fetchone()[0]
        print(f"[DATA] {origin}: inserted={inserted}, failed={len(failed)}, db_count={actual}")
        for oid, level, err in failed[:VERBOSE_FAILS]:
            print(f"  [FAIL] {oid}/{level}: {err}")

    print("\n" + "=" * 70)
    print("ОТЧЁТ ПО КОЛОНКАМ")
    print("=" * 70)
    for origin in origins_sorted:
        meta_by_low = {f.lower(): f for f in meta_fields.get(origin, {})}
        obs_by_low  = {c.lower(): c for c in observed_cols[origin]}
        new_lows    = set(obs_by_low) - set(meta_by_low)
        unused_lows = set(meta_by_low) - set(obs_by_low)
        if new_lows:
            print(f"\n[NEW] {origin}: {len(new_lows)} колонок")
            for low in sorted(new_lows):
                c = obs_by_low[low]
                srcs = ", ".join(sorted(col_sources[origin][c]))
                print(f"    {c:25s} ← {srcs}")
        if unused_lows:
            names = sorted(meta_by_low[l] for l in unused_lows)
            tail = " …" if len(names) > 15 else ""
            print(f"\n[UNUSED] {origin}: {len(names)} полей без данных: {names[:15]}{tail}")

    print("\n" + "=" * 70)
    print(f"СВОДКА  {db_path_r}")
    print("=" * 70)
    for origin in origins_sorted:
        try:
            n = db.execute(f'SELECT COUNT(*) FROM "{origin}"').fetchone()[0]
            print(f"  {origin:15s}: {n} строк")
        except sqlite3.Error as e:
            print(f"  {origin:15s}: ERROR {e}")

    _diagnose_quotes(db)

    db.close()
    print("\nГотово.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=None)
    ap.add_argument("--slk", default=None)
    ap.add_argument("--text", default=None)
    ap.add_argument("--text2", default=None)
    a = ap.parse_args()
    main(a.db, a.slk, a.text, a.text2)
