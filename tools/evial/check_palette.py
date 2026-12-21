"""Validate Evial's command-card graph against the actual binary map records."""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
import re
import sqlite3
import tempfile

from core.map_to_db import parse_object_file, WtsResolver
from core.mpq import open_mpyq_archive
from core.trigger_project import read_wct, decode
from tools.evial.palette import KEYS, TILES


def validate(path):
    with open_mpyq_archive(path) as mpq:
        files = {key: mpq.read_file("war3map."+key) for key in ("w3u","w3a","wct","j","db","w3e")}
    with tempfile.TemporaryDirectory() as folder:
        db = Path(folder) / "war3map.db"
        db.write_bytes(files["db"])
        conn = sqlite3.connect(db)
        try:
            assert conn.execute("pragma integrity_check").fetchone() == ("ok",)
            for key in ("w3a", "w3u"):
                saved = conn.execute("SELECT value FROM map_config WHERE key=?",("_hash_war3map."+key,)).fetchone()
                assert saved == (sha256(files[key]).hexdigest(),), key
        finally:
            conn.close()
    assert b"".join(t.encode() for t in TILES)==files["w3e"][17:17+4*len(TILES)]
    def records(ext):
        data = parse_object_file(files[ext],ext,WtsResolver())
        assert not any(data["duplicates"].values())
        return {r["object_id"]:{f["field_id"]: f[("value_int","value_real","value_real","value_text")[f["value_type"]]]
                                for f in r["fields"]} for r in data["custom"]}
    units, spells = records("w3u"), records("w3a")
    sources = [decode(b.rstrip(b"\0")) for b in read_wct(files["wct"])[3]]
    palette, = (s for s in sources if "library EvialPalette initializer" in s)
    script = decode(files["j"])
    assert len(re.findall(r'call ExecuteFunc\("EvialPalette_+Setup"\)',script)) == 1
    assert "call EvialShowPalette(" in script
    pages = defaultdict(set)
    edges = defaultdict(set)
    ids = set()
    for index, code, action, arg in re.findall(r"call Entry\((\d+), '(\w+)', (\d+), ([^,]+),",palette):
        page, slot = divmod(int(index),12)
        op = int(action)
        assert code not in ids and slot not in pages[page]
        ids.add(code)
        pages[page].add(slot)
        item = spells[code]
        assert item["abpx"] + 4*item["abpy"] == slot and item["ahky"] == KEYS[slot]
        if op in (1,10,12):
            edges[page].add(int(arg))
            assert item["Ncl2"]==0
        elif op in (7,8,9):
            raw = arg.strip("'")
            if op != 7 or raw.startswith("zp"):
                assert raw in units
            if op == 8:
                assert "A00M" in units[raw]["uabi"]
        elif op == 15:
            assert code in units["h00F"]["uabi"].split(",")
        if item["Ncl2"]==2:
            assert item["Ncl3"] & 2 and item["aare"]>0 and item["aran"]>=90000
    assert pages[0]==set(range(12)) and len(ids)==345 and "zPal" in units
    def reach(start):
        found = {start}
        pending = [start]
        while pending:
            for page in edges[pending.pop()]-found:
                found.add(page)
                pending.append(page)
        return found
    assert reach(0)==set(pages)-{110}
    for page in reach(0):
        assert 0 in reach(page)
    return len(pages)-1, len(ids)


if __name__ == "__main__":
    import sys
    print(validate(Path(sys.argv[1])))
