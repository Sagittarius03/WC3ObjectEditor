#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
assemble_slk.py — сборщик wc3_metadata.db из распакованных MPQ.

v3: тот же фикс кавычек, что в parse_object_data.py.
"""
from __future__ import annotations
import argparse
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_DB = HERE.parent / "wc3_metadata.db"
if __package__ in (None, ""):
    sys.path.insert(0, str(HERE.parent))

from utils.metadata_labels import field_allows_empty, field_label, is_model_field, object_name

# Extraction output has used both the historical short names and the real
# MPQ archive names. Keep the order from lowest to highest precedence so a
# patch/localized archive overrides the base game data deterministically.
MPQ_DIRS = [
    "smpq", "war3.mpq",
    "xmpq", "war3x.mpq",
    "pmpq", "war3patch.mpq",
    "lmpq", "war3xlocal.mpq",
]
OBJECT_KINDS = ["unit", "item", "destructable", "doodad",
                "ability", "buff", "upgrade", "misc"]
HEADER_ROW = 1

OBJECT_SLK_SIGNATURES = [
    ({"unitbalanceid"}, "unit", "UnitBalance"),
    ({"unitweapid"},    "unit", "UnitWeapons"),
    ({"unitweaponid"},  "unit", "UnitWeapons"),
    ({"unituiid"},      "unit", "UnitUI"),
    ({"unitabilid"},    "unit", "UnitAbilities"),
    ({"unitid"},        "unit", "UnitData"),
    ({"destructableid"}, "destructable", "DestructableData"),
    ({"doodadid"},      "doodad", "Doodads"),
    ({"doodid"},        "doodad", "Doodads"),
    ({"itemid"},        "item", "ItemData"),
    ({"upgradeid"},     "upgrade", "UpgradeData"),
    ({"buffid"},        "buff", "AbilityBuffData"),
    ({"miscid"},        "misc", "MiscData"),
]

ID_COLUMNS = [
    "alias", "unitid", "unitbalanceid", "unituiid", "unitweapid",
    "unitweaponid", "unitabilid", "destructableid", "miscid",
    "upgradeid", "buffid", "itemid", "doodadid", "doodid", "code",
]

SLK_TO_ORIGIN = {
    "unitdata": "unit", "unitbalance": "unit", "unitui": "unit",
    "unitweapons": "unit", "unitabilities": "unit",
    "itemdata": "item",
    "destructabledata": "destructable",
    "doodads": "doodad", "doodaddata": "doodad",
    "abilitydata": "ability", "abilitybuffdata": "buff",
    "upgradedata": "upgrade",
    "miscdata": "misc", "misc": "misc",
    "tiledata": None, "skindata": None,
}

WES_STEMS = {
    "worldeditstrings", "worldeditgamestrings",
    "worldeditlayout", "worldeditlicense", "worldeditstartupstrings",
    "commandstrings", "commandfunc",
    "campaignstrings", "campaignstrings_exp",
    "helpstrings", "miscdata", "miscgame", "miscui",
    "startupstrings", "tipstrings", "triggerstrings",
    "war3skins", "unitglobalstrings",
}

TXT_OBJECT_HINTS = [
    ("abilitybuff", "buff"), ("ability", "ability"),
    ("upgrade", "upgrade"), ("destructable", "destructable"),
    ("doodad", "doodad"), ("item", "item"), ("unit", "unit"),
    ("building", "unit"),
]

_QUOTED_PARTS_RE = re.compile(r'"((?:[^"]|"")*)"')

EFFECT_NAME_RU_FALLBACK = {
    "WESTRING_EEVAL_UART": "Тип брони",
    "WESTRING_EEVAL_UTMA": "Максимальное количество улучшения",
    "WESTRING_EEVAL_TTMA": "Максимальное количество улучшения",
}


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


def _unquote_value(v: str) -> str:
    """См. parse_object_data.py::_unquote_value — тот же фикс."""
    if not isinstance(v, str):
        return v
    s = v.strip()
    if len(s) < 2:
        return s
    if s[0] == '"' and s[-1] == '"':
        inner = s[1:-1]
        if inner == "":
            return ""
        if '","' in inner or '", "' in inner:
            parts = _QUOTED_PARTS_RE.findall(s)
            if parts:
                sep = ", " if '", "' in inner else ","
                return sep.join(p.replace('""', '"') for p in parts)
            return s
        return inner.replace('""', '"')
    return s


def parse_slk(path: Path, encoding: str = "utf-8"):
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
                else: glob = val

    def get(r, c):
        v = cells.get((r, c))
        if v is not None: return v
        if c in cdef: return cdef[c]
        if r in rdef: return rdef[r]
        if glob is not None: return glob
        return ""

    headers = {c: str(get(HEADER_ROW, c)).strip()
               for c in range(1, max_c + 1) if get(HEADER_ROW, c)}
    rows = []
    for r in range(HEADER_ROW + 1, max_r + 1):
        d = {headers[c]: get(r, c) for c in headers}
        if any(v for v in d.values()):
            rows.append(d)
    return rows, headers


def _lows(headers) -> set[str]:
    return {str(x).lower().strip() for x in headers.values() if x}


def is_metadata_slk(headers) -> bool:
    h = _lows(headers)
    if "id" not in h or "field" not in h:
        return False
    return bool(h & {"slk", "section", "displayname", "type",
                     "importtype", "useunit", "useitem"})


def is_effect_field_metadata(headers) -> bool:
    return {"id", "effectid", "datatype", "comment", "displayname", "type"} <= _lows(headers)


def detect_object_slk(headers) -> tuple[str | None, str | None]:
    h = _lows(headers)
    for req, kind, subtype in OBJECT_SLK_SIGNATURES:
        if req.issubset(h):
            return kind, subtype
    if "alias" in h:
        if "iseffect" in h:
            return "buff", "AbilityBuffData"
        return "ability", "AbilityData"
    return None, None


def pick_id_column(headers) -> str | None:
    by_low = {str(h).lower(): h for h in headers.values() if h}
    for cand in ID_COLUMNS:
        if cand in by_low:
            return by_low[cand]
    return None


def detect_metadata_origin(rows, filename: str) -> str | None:
    fname = filename.lower()
    if "abilitybuff" in fname: return "buff"
    if "ability" in fname:     return "ability"
    if "destructable" in fname: return "destructable"
    if "doodad" in fname:      return "doodad"
    if "misc" in fname:        return "misc"
    if "upgrade" in fname:     return "upgrade"
    if "unit" in fname:        return "unit"
    if "skin" in fname:        return None
    counts = Counter()
    for row in rows:
        slk = (_get(row, "slk") or "").lower().strip()
        origin = SLK_TO_ORIGIN.get(slk)
        if origin:
            counts[origin] += 1
    return counts.most_common(1)[0][0] if counts else None


def detect_txt_origin(filename: str) -> str | None:
    stem = filename.lower().rsplit(".", 1)[0]
    # MiscGame.txt is profile data consumed by the object editor; it must not
    # be treated as a string bundle just because its stem is in WES_STEMS.
    if stem == "miscgame": return "misc"
    if stem in WES_STEMS: return None
    if "globalstrings" in stem: return None
    if stem.startswith("worldedit"): return None
    for hint, origin in TXT_OBJECT_HINTS:
        if hint in stem:
            return origin
    return None


def is_wes_file(filename: str) -> bool:
    return filename.lower().rsplit(".", 1)[0] in WES_STEMS


def parse_txt(path: Path, encoding: str = "utf-8") -> dict[str, dict[str, str]]:
    result: dict[str, dict[str, str]] = {}
    cur = None
    if encoding == "utf-8":
        text = None
        for candidate in _text_encodings(path):
            try:
                text = path.read_text(encoding=candidate)
                break
            except (UnicodeError, OSError):
                continue
        if text is None:
            return result
        lines = text.splitlines()
    else:
        with open(path, encoding=encoding, errors="replace") as f:
            lines = list(f)
    for line in lines:
            s = line.strip()
            if not s or s.startswith("//") or s.startswith(";"):
                continue
            if s.startswith("[") and s.endswith("]"):
                cur = s[1:-1].strip()
                result.setdefault(cur, {})
            elif "=" in s and cur is not None:
                k, _, v = s.partition("=")
                # Preserve quotes until metadata.repeat_val is applied. A
                # quoted comma can be one text value or several levels, and
                # those cases cannot be distinguished after unquoting.
                result[cur][k.strip()] = v.strip()
    return result


def parse_section(section: str) -> tuple[str, int]:
    s = section.strip()
    if len(s) <= 4: return s, 1
    suffix = s[4:]
    if suffix.isdigit():
        return s[:4], max(1, int(suffix))
    return s, 1


def parse_wes(path: Path) -> dict[str, str]:
    if not path.is_file(): return {}
    for enc in _text_encodings(path):
        try:
            text = path.read_text(encoding=enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        return {}
    result: dict[str, str] = {}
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


def _text_encodings(path: Path) -> tuple[str, ...]:
    """Prefer BOM/UTF encodings, then the Russian game locale (CP1251)."""
    try:
        prefix = path.read_bytes()[:4]
    except OSError:
        return ("utf-8-sig", "cp1251", "cp1252")
    if prefix.startswith((b"\xff\xfe", b"\xfe\xff")):
        return ("utf-16", "utf-8-sig", "cp1251", "cp1252")
    if prefix.startswith(b"\xef\xbb\xbf"):
        return ("utf-8-sig", "utf-8", "cp1251", "cp1252")
    return ("utf-8", "cp1251", "cp1252", "latin-1")


def _to_int(v):
    if v is None or v == "": return None
    try: return int(v)
    except (TypeError, ValueError): return None


def _to_float(v):
    if v is None or v == "": return None
    try: return float(v)
    except (TypeError, ValueError): return None


def _get(row, key):
    if key in row: return row[key]
    low = key.lower()
    for k, v in row.items():
        if k.lower() == low: return v
    return None


def _get_or_create(db, table: str, code: str | None) -> int | None:
    if not code: return None
    row = db.execute(f"SELECT id FROM {table} WHERE code=?", (code,)).fetchone()
    if row: return row[0]
    cur = db.execute(f"INSERT INTO {table}(code,name) VALUES (?,?)",
                     (code, code))
    return cur.lastrowid


def write_metadata_table(db, metadata_rows: dict, wes: dict) -> int:
    db.execute("DELETE FROM metadata")
    inserted = 0
    for entry in metadata_rows.values():
        row = entry["row"]
        origin = entry["origin"]
        origin_file = entry["origin_file"]

        id_code = _get(row, "ID")
        field = _get(row, "field")
        if not id_code or not field:
            continue

        dn_raw = _get(row, "displayName") or ""
        data_index = _to_int(_get(row, "data"))
        dn_loc = field_label(origin, id_code, wes.get(dn_raw, dn_raw), field, data_index)
        import_type = _get(row, "importType")
        if not import_type and is_model_field(_get(row, "type"), import_type):
            import_type = "Model"

        cat_id = _get_or_create(db, "category", _get(row, "category"))
        type_id = _get_or_create(db, "type", _get(row, "type"))

        db.execute("""
            INSERT INTO metadata (
                origin, origin_file, id_code, field, slk, section, sort,
                display_name, display_name_raw,
                category_id, type_id,
                index_val, string_ext, min_val, max_val_raw, max_val,
                data, repeat_val, append_index, effect_index,
                can_be_empty, case_sens, force_non_neg, in_beta,
                use_building, use_creep, use_hero, use_item, use_unit,
                version, change_flags, effect_type, import_type,
                not_specific, use_specific
            ) VALUES (
                :origin, :origin_file, :id_code, :field, :slk, :section, :sort,
                :display_name, :display_name_raw,
                :category_id, :type_id,
                :index_val, :string_ext, :min_val, :max_val_raw, :max_val,
                :data, :repeat_val, :append_index, :effect_index,
                :can_be_empty, :case_sens, :force_non_neg, :in_beta,
                :use_building, :use_creep, :use_hero, :use_item, :use_unit,
                :version, :change_flags, :effect_type, :import_type,
                :not_specific, :use_specific
            )
        """, {
            "origin": origin, "origin_file": origin_file,
            "id_code": id_code, "field": field,
            "slk": _get(row, "slk"),
            "section": _get(row, "section"),
            "sort": _get(row, "sort"),
            "display_name": dn_loc,
            "display_name_raw": dn_raw or None,
            "category_id": cat_id, "type_id": type_id,
            "index_val": _to_int(_get(row, "index")),
            "string_ext": _to_int(_get(row, "stringExt")),
            "min_val": _to_float(_get(row, "minVal")),
            "max_val_raw": _get(row, "maxVal"),
            "max_val": _to_float(_get(row, "maxVal")),
            "data": data_index,
            "repeat_val": _to_int(_get(row, "repeat")),
            "append_index": _to_int(_get(row, "appendIndex")),
            "effect_index": _to_int(_get(row, "effectIndex")),
            "can_be_empty": int(field_allows_empty(origin, id_code, _to_int(_get(row, "canBeEmpty")))),
            "case_sens": _to_int(_get(row, "caseSens")),
            "force_non_neg": _to_int(_get(row, "forceNonNeg")),
            "in_beta": _to_int(_get(row, "InBeta")),
            "use_building": _to_int(_get(row, "useBuilding")),
            "use_creep": _to_int(_get(row, "useCreep")),
            "use_hero": _to_int(_get(row, "useHero")),
            "use_item": _to_int(_get(row, "useItem")),
            "use_unit": _to_int(_get(row, "useUnit")),
            "version": _to_int(_get(row, "version")),
            "change_flags": _get(row, "changeFlags"),
            "effect_type": _get(row, "effectType"),
            "import_type": import_type,
            "not_specific": _get(row, "notSpecific"),
            "use_specific": _get(row, "useSpecific"),
        })
        inserted += 1
    return inserted


def write_effect_metadata_table(db, entries: dict, wes: dict) -> int:
    db.execute("""CREATE TABLE IF NOT EXISTS effect_field_metadata (
        effect_code TEXT NOT NULL, effect_id TEXT NOT NULL,
        data_type TEXT NOT NULL, comment TEXT, display_name TEXT,
        type_code TEXT, min_val REAL, max_val REAL, force_non_neg INTEGER,
        version INTEGER, string_ext INTEGER, case_sens INTEGER,
        can_be_empty INTEGER, import_type TEXT, origin_file TEXT,
        origin_mpq TEXT, raw_json TEXT,
        PRIMARY KEY (effect_code,data_type))""")
    db.execute("DELETE FROM effect_field_metadata")
    for (effect_code, data_type), entry in entries.items():
        row = entry["row"]
        raw_name = _get(row, "displayName") or ""
        display_name = wes.get(raw_name, raw_name)
        if display_name.startswith("WESTRING_"):
            display_name = EFFECT_NAME_RU_FALLBACK.get(
                display_name, _get(row, "comment") or effect_code)
        db.execute("""INSERT INTO effect_field_metadata (
            effect_code,effect_id,data_type,comment,display_name,type_code,
            min_val,max_val,force_non_neg,version,string_ext,case_sens,
            can_be_empty,import_type,origin_file,origin_mpq,raw_json)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
                effect_code, _get(row, "effectID") or "", data_type,
                _get(row, "comment"), display_name, _get(row, "type"),
                _to_float(_get(row, "minVal")), _to_float(_get(row, "maxVal")),
                _to_int(_get(row, "forceNonNeg")), _to_int(_get(row, "version")),
                _to_int(_get(row, "stringExt")), _to_int(_get(row, "caseSens")),
                _to_int(_get(row, "canBeEmpty")), _get(row, "importType"),
                entry["origin_file"], entry["origin_mpq"],
                json.dumps(row, ensure_ascii=False, sort_keys=True)))
    return len(entries)


def write_object_table(db, kind: str, data_by_level: dict) -> int:
    if not data_by_level:
        db.execute(f'DROP TABLE IF EXISTS "{kind}"')
        return 0

    col_canon: dict[str, str] = {}
    all_cols: set[str] = set()
    for levels in data_by_level.values():
        for fields in levels.values():
            for col in fields.keys():
                low = col.lower()
                if low not in col_canon:
                    col_canon[low] = col
                all_cols.add(col_canon[low])
    all_cols_sorted = sorted(all_cols, key=lambda c: c.lower())

    db.execute(f'DROP TABLE IF EXISTS "{kind}"')
    col_defs = ", ".join(f'"{c}" TEXT' for c in all_cols_sorted)
    sep = ", " if col_defs else ""
    db.execute(f'''CREATE TABLE "{kind}" (
        "object_id" TEXT NOT NULL,
        "_level" INTEGER NOT NULL DEFAULT 1,
        "origin_file_slk" TEXT,
        "origin_file_txt" TEXT{sep}{col_defs},
        PRIMARY KEY ("object_id", "_level")
    )''')

    n = 0
    for oid, levels in data_by_level.items():
        for level, fields in levels.items():
            cols = ["object_id", "_level"] + list(fields.keys())
            vals = [oid, level] + list(fields.values())
            ph = ", ".join("?" * len(vals))
            cn = ", ".join(f'"{c}"' for c in cols)
            db.execute(f'INSERT INTO "{kind}" ({cn}) VALUES ({ph})', vals)
            n += 1
    return n


def _find_root(hint: Path | None) -> Path:
    if hint is not None:
        hint = hint.resolve()
        if not hint.is_dir():
            raise FileNotFoundError(f"Каталог не найден: {hint}")
        return hint
    for c in (Path.cwd() / "Work", HERE / "Work", HERE.parent / "Work",
              Path.cwd(), HERE, HERE.parent):
        if c.is_dir() and any((c / d).is_dir() for d in MPQ_DIRS):
            return c.resolve()
    raise FileNotFoundError(
        "Не нашёл извлечённые каталоги игры (smpq/xmpq/pmpq/lmpq или "
        "war3.mpq/war3x.mpq/war3patch.mpq/war3xlocal.mpq). Укажите --root.")


def _collect_slk_tasks(root: Path) -> list[tuple[int, str, Path, bool]]:
    named, numbered = [], []
    for prio, mpq_dir in enumerate(MPQ_DIRS):
        d = root / mpq_dir
        if not d.is_dir(): continue
        for p in sorted(d.rglob("*.slk")):
            is_num = bool(re.match(r"^File\d+\.slk$", p.name, re.IGNORECASE))
            (numbered if is_num else named).append((prio, mpq_dir, p, is_num))
    return named + numbered


def _collect_txt_tasks(root: Path) -> list[tuple[int, str, Path, str]]:
    out = []
    for prio, mpq_dir in enumerate(MPQ_DIRS):
        d = root / mpq_dir
        if not d.is_dir(): continue
        for p in sorted(d.rglob("*.txt")):
            origin = detect_txt_origin(p.name)
            if origin:
                out.append((prio, mpq_dir, p, origin))
    return out


def _collect_wes(root: Path) -> dict[str, str]:
    wes: dict[str, str] = {}
    for mpq_dir in MPQ_DIRS:
        d = root / mpq_dir
        if not d.is_dir(): continue
        for p in sorted(d.rglob("*.txt")):
            if not is_wes_file(p.name): continue
            try:
                wes.update(parse_wes(p))
            except Exception as e:
                print(f"[ERR-WES] {p}: {e}")
    return wes


def assemble(root: Path, db_path: Path, *, dry_run: bool = False,
             verbose: bool = True) -> dict:
    slk_tasks = _collect_slk_tasks(root)
    txt_tasks = _collect_txt_tasks(root)

    metadata_rows: dict[tuple, dict] = {}
    effect_metadata_rows: dict[tuple, dict] = {}
    object_data = defaultdict(lambda: defaultdict(lambda: defaultdict(dict)))
    canon_cols: dict[str, dict[str, str]] = defaultdict(dict)

    def add_field(kind: str, oid: str, level: int, col: str, val: str) -> None:
        low = col.lower()
        canonical = canon_cols[kind].setdefault(low, col)
        object_data[kind][oid][level][canonical] = val

    unknown_slks: list[Path] = []

    for prio, mpq_dir, slk_path, is_num in slk_tasks:
        try:
            rows, headers = parse_slk(slk_path)
        except Exception as e:
            print(f"[ERR-SLK] {slk_path}: {e}")
            continue

        if not rows:
            if verbose:
                print(f"[EMPTY]  {mpq_dir}/{slk_path.name}: 0 строк")
            continue
        if not headers:
            print(f"[SKIP]   {mpq_dir}/{slk_path.name}: нет заголовков")
            continue

        if is_effect_field_metadata(headers):
            for row in rows:
                effect_code = (_get(row, "ID") or "").strip()
                effect_id = (_get(row, "effectID") or "").strip()
                data_type = (_get(row, "dataType") or "").strip()
                if not effect_code or not effect_id or not data_type:
                    continue
                key = (effect_code, data_type)
                old = effect_metadata_rows.get(key)
                if old is None or prio >= old["priority"]:
                    effect_metadata_rows[key] = {
                        "priority": prio, "row": row,
                        "origin_file": slk_path.name, "origin_mpq": mpq_dir,
                    }
            if verbose:
                print(f"[EFFECT-META] {mpq_dir}/{slk_path.name}: {len(rows)}")
            continue

        if is_metadata_slk(headers):
            origin = detect_metadata_origin(rows, slk_path.name)
            if not origin:
                unknown_slks.append(slk_path)
                if verbose:
                    slk_vals = Counter()
                    for row in rows:
                        slk = (_get(row, "slk") or "").strip()
                        if slk: slk_vals[slk] += 1
                    print(f"[SKIP-META] {mpq_dir}/{slk_path.name}: "
                          f"origin не определён, slk={slk_vals.most_common(3)}")
                continue
            for row in rows:
                id_code = (_get(row, "ID") or "").strip()
                field = (_get(row, "field") or "").strip()
                if not id_code or not field:
                    continue
                slk_col = (_get(row, "slk") or "").strip()
                eff_origin = origin
                low = slk_col.lower()
                if low in SLK_TO_ORIGIN and SLK_TO_ORIGIN[low]:
                    eff_origin = SLK_TO_ORIGIN[low]
                repeat_val = _to_int(_get(row, "repeat"))
                if eff_origin in ("ability", "buff", "doodad", "destructable"):
                    key = (eff_origin, id_code)
                    previous = metadata_rows.get(key)
                    if previous and (prio, not is_num) < (
                            previous["priority"], previous["named"]):
                        continue
                else:
                    key = (eff_origin, id_code, field, slk_col, repeat_val)
                metadata_rows[key] = {
                    "priority": prio,
                    "named": not is_num,
                    "origin": eff_origin,
                    "origin_file": slk_path.name,
                    "origin_mpq": mpq_dir,
                    "row": row,
                }
            if verbose:
                print(f"[META]   {mpq_dir}/{slk_path.name} → {origin}: {len(rows)}")
            continue

        kind, subtype = detect_object_slk(headers)
        if not kind:
            unknown_slks.append(slk_path)
            print(f"[SKIP-OBJ] {mpq_dir}/{slk_path.name}: не распознан "
                  f"({len(rows)} строк)")
            continue

        id_col = pick_id_column(headers)
        if not id_col:
            unknown_slks.append(slk_path)
            print(f"[SKIP-OBJ] {mpq_dir}/{slk_path.name}: нет ID-колонки")
            continue

        added = 0
        id_low = id_col.lower()
        for row in rows:
            oid = (row.get(id_col) or "").strip()
            if not oid: continue
            for col, val in row.items():
                if col.lower() == id_low or not val: continue
                add_field(kind, oid, 1, col, val)
            added += 1
        if verbose:
            print(f"[OBJ]    {mpq_dir}/{slk_path.name} → {kind}/{subtype}: {added}")

    field_owners: dict[str, set[str]] = defaultdict(set)
    field_repeats: dict[tuple[str, str], int | None] = {}
    for entry in metadata_rows.values():
        row = entry["row"]
        field = (_get(row, "field") or "").strip()
        if not field:
            continue
        kind = entry["origin"]
        field_owners[field.lower()].add(kind)
        field_repeats[(kind, field.lower())] = _to_int(_get(row, "repeat"))

    # Use the same multi-level TXT splitting rules as the legacy importer.
    try:
        from .parse_object_data import expand_field
    except ImportError:  # direct execution: python importers/assemble_slk.py
        from parse_object_data import expand_field

    # Ability profiles mix abilities and buffs in the same TXT. Use the
    # object definitions from SLK to classify the whole section: Art and
    # TargetArt alone cannot identify a buff.
    buff_ids = set(object_data["buff"])
    ability_ids = set(object_data["ability"])
    profile_ids = defaultdict(set)
    for object_id in buff_ids | ability_ids:
        profile_ids[object_id.casefold()].add(object_id)
    for prio, mpq_dir, txt_path, origin in txt_tasks:
        try:
            sections = parse_txt(txt_path)
        except Exception as e:
            print(f"[ERR-TXT] {txt_path}: {e}")
            continue
        added = 0
        for section, kv in sections.items():
            oid, level = parse_section(section)
            if len(oid) != 4: continue
            if origin == "ability" and oid not in ability_ids and oid not in buff_ids:
                # Some official TXT sections disagree with their SLK on case.
                # Keep exact matches and leave case collisions untouched.
                candidates = profile_ids[oid.casefold()]
                if len(candidates) == 1:
                    oid = next(iter(candidates))
            field_origin = "buff" if origin == "ability" and oid in buff_ids else origin
            if field_origin in ("buff", "doodad", "destructable") and oid not in object_data[field_origin]:
                continue
            for k, v in kv.items():
                if not v: continue
                key = k.strip().casefold()
                if field_origin == "buff" and key == "art":
                    # Older profiles sometimes use the ability spelling.
                    k = "Buffart"
                    key = "buffart"
                owners = field_owners.get(key, set())
                if field_origin == "ability" and owners == {"buff"}:
                    continue
                repeat = field_repeats.get((field_origin, key))
                for expanded_field, expanded_value in expand_field(k, v, repeat).items():
                    add_field(field_origin, oid, level,
                              expanded_field, expanded_value)
                    added += 1
        if verbose:
            print(f"[TXT]    {mpq_dir}/{txt_path.name} → {origin}: {added}")

    wes = _collect_wes(root)
    if verbose:
        print(f"\n=== WES: {len(wes)} ключей ===")

    loc_count = 0
    for kind in list(object_data):
        for oid in list(object_data[kind]):
            for level in list(object_data[kind][oid]):
                fields = object_data[kind][oid][level]
                for col, val in list(fields.items()):
                    if isinstance(val, str) and val.startswith("WESTRING_"):
                        resolved = wes.get(val)
                        if resolved is not None:
                            fields[col] = resolved
                            loc_count += 1
                        elif kind in ("doodad", "destructable") and col.casefold() == "name":
                            name = object_name(val)
                            if name:
                                fields[col] = name
                                loc_count += 1
    if verbose and loc_count:
        print(f"[WES-obj] локализовано значений: {loc_count}")

    if dry_run:
        print("\n(dry-run: DB не тронута)")
        return {
            "metadata": len(metadata_rows),
            "effect_metadata": len(effect_metadata_rows),
            "objects": {k: sum(len(v) for v in object_data[k].values())
                        for k in OBJECT_KINDS},
            "unknown": unknown_slks,
        }

    if not db_path.is_file():
        print(f"[!] DB не найдена: {db_path}")
        print("    Сначала: python launcher.py init --db <db>")
        raise SystemExit(2)

    db = sqlite3.connect(str(db_path))
    db.execute("PRAGMA foreign_keys = ON")
    try:
        n_meta = write_metadata_table(db, metadata_rows, wes)
        n_effect_meta = write_effect_metadata_table(db, effect_metadata_rows, wes)
        n_obj = {}
        for kind in OBJECT_KINDS:
            n_obj[kind] = write_object_table(db, kind, dict(object_data[kind]))
        db.commit()
    finally:
        db.close()

    if verbose:
        print("\n=== Итог ===")
        print(f"  metadata: {n_meta}")
        print(f"  effect field metadata: {n_effect_meta}")
        for k in OBJECT_KINDS:
            print(f"  {k:14s}: {n_obj[k]}")
        if unknown_slks:
            print(f"\n  нераспознано SLK: {len(unknown_slks)}")
            for p in unknown_slks[:15]:
                print(f"    {p}")
        print(f"\n  DB: {db_path}")

    return {"metadata": n_meta, "effect_metadata": n_effect_meta,
            "objects": n_obj, "unknown": unknown_slks}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="assemble_slk.py",
        description="Сборка wc3_metadata.db из распакованных MPQ игры.")
    ap.add_argument("--root", type=Path, default=None)
    ap.add_argument("--db", type=Path, default=DEFAULT_DB)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("-q", "--quiet", action="store_true")
    a = ap.parse_args(argv)

    root = _find_root(a.root)
    print(f"Root: {root}")
    print(f"DB:   {a.db}")
    try:
        assemble(root, a.db.resolve(), dry_run=a.dry_run,
                 verbose=not a.quiet)
    except Exception as e:
        print(f"[FATAL] {e}", file=sys.stderr)
        import traceback; traceback.print_exc()
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
