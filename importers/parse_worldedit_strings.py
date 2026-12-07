# parse_worldedit_strings.py
import argparse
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
DB_PATH = str(HERE.parent / "wc3_metadata.db")
WES_FILES = [
    str(_find_project_data("Work/smpq/UI/WorldEditStrings.txt")),
    str(_find_project_data("Work/smpq/UI/WorldEditGameStrings.txt")),
]


def read_text_fallback(path, encodings=("utf-8-sig", "utf-8", "cp1251", "cp1252")):
    for enc in encodings:
        try:
            with open(path, encoding=enc) as f:
                return f.read(), enc
        except UnicodeDecodeError:
            continue
    with open(path, encoding="latin-1") as f:
        return f.read(), "latin-1"


def parse_wes(path):
    if not Path(path).is_file(): return {}
    text, _ = read_text_fallback(path)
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


def main(db_path: str = DB_PATH) -> None:
    wes = {}
    for path in WES_FILES:
        d = parse_wes(path)
        print(f"{path}: {len(d)} ключей")
        wes.update(d)
    print(f"Всего ключей: {len(wes)}")

    db = sqlite3.connect(db_path)
    rows = db.execute("""
        SELECT pk, COALESCE(display_name_raw, display_name)
        FROM metadata
        WHERE display_name_raw IS NOT NULL OR display_name IS NOT NULL
    """).fetchall()

    updated = missing = 0
    for pk, raw in rows:
        if not raw: continue
        key = raw.strip()
        if key in wes:
            db.execute("UPDATE metadata SET display_name=? WHERE pk=?", (wes[key], pk))
            updated += 1
        else:
            missing += 1
    db.commit()

    print(f"Обновлено: {updated}, не найдено: {missing}")

    print("\nПример «нерусифицированных»:")
    for (name,) in db.execute("""
        SELECT DISTINCT display_name FROM metadata
        WHERE display_name LIKE 'WESTRING_%' LIMIT 10
    """):
        print("  ", name)
    db.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DB_PATH)
    a = ap.parse_args()
    main(a.db)
