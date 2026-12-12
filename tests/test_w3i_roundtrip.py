import sqlite3
import struct
import unittest

from core.db_to_map import build_w3i
from core.map_to_db import WtsResolver, parse_w3i, write_w3i
from importers.init_db import SCHEMA


class W3IRoundTripTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript(SCHEMA)
        self.db.execute("INSERT INTO map_info (pk, format_version, name) VALUES (1,25,'Sample')")
        self.db.execute(
            "INSERT INTO map_player (player_index, internal, player_type, race, fixed_start, name, ally_high) "
            "VALUES (0, 3, 1, 0, 1, 'Player', 16)")
        self.db.execute("INSERT INTO map_force (force_index, flags, player_mask, name) VALUES (0,9,8,'Team')")

    def test_upgrade_tech_and_random_drop_payload_survive(self):
        base = build_w3i(self.db)
        tail = (
            struct.pack("<II", 1, 4) + b"Units\0" + struct.pack("<IIII", 1, 0, 1, 100) + b"hfoo"
            + struct.pack("<II", 1, 9) + b"Items\0" + struct.pack("<III", 1, 1, 100) + b"ratf"
        )
        original = base[:-8] + tail
        self.db.execute("INSERT INTO map_upgrade (player_mask,id,level,available) VALUES (8,'Rhme',1,2)")
        self.db.execute("INSERT INTO map_tech (player_mask,id) VALUES (8,'AHbz')")
        self.db.execute("UPDATE map_player SET name='Commander', race=1")
        data = parse_w3i(build_w3i(self.db, original), WtsResolver())
        self.assertEqual(data["players"][0]["name"], "Commander")
        self.assertEqual(data["players"][0]["ally_high"], 16)
        self.assertEqual(data["forces"][0]["player_mask"], 8)
        self.assertEqual(data["upgrades"], [{"player_mask": 8, "id": "Rhme", "level": 1, "available": 2}])
        self.assertEqual(data["tech"], [{"player_mask": 8, "id": "AHbz"}])
        self.assertEqual(data["tail"], tail)
        imported = self.db
        for table in ("map_player", "map_force", "map_upgrade", "map_tech"):
            imported.execute(f"DELETE FROM {table}")
        write_w3i(imported, data)
        self.assertEqual(parse_w3i(build_w3i(imported), WtsResolver())["tail"], tail)

    def test_duplicate_player_id_is_rejected(self):
        self.db.execute("INSERT INTO map_player (player_index, internal) VALUES (1,3)")
        with self.assertRaisesRegex(ValueError, "уникальными"):
            build_w3i(self.db)

    def test_legacy_omitted_rules_marker(self):
        base = build_w3i(self.db)
        original = base[:-16] + b"\xff"
        result = build_w3i(self.db, original)
        self.assertEqual(parse_w3i(result, WtsResolver())["tail"], b"\xff")


if __name__ == "__main__":
    unittest.main()
