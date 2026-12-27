"""Regression checks for blight, player starts, and grouped object properties."""
import os
import sqlite3
import struct
import unittest
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from core.db_to_map import build_w3i
from core.map_to_db import WtsResolver, parse_w3i
from core.object_db import FieldMeta, FieldValue
from core.terrain import (BLIGHT, PATH_FLOAT, PATH_FLY, PATH_WALK, Pathing, Terrain,
                          update_player_positions, update_start_locations)
from importers.init_db import SCHEMA
from map_editor import FieldSortProxy, FieldTreeModel
from utils.undo_redo import UndoEntry, UndoStack


class BlightTests(unittest.TestCase):
    def setUp(self):
        header = b"W3E!" + struct.pack("<Icii4siIIff", 11, b"L", 0, 1, b"Ldrt", 0, 5, 5, 0., 0.)
        self.t = Terrain(header + struct.pack("<HHBBB", 8192, 8192, 0x80, 0, 2)*25)
        mask = bytes([PATH_FLY | PATH_WALK | PATH_FLOAT])*256
        self.p = Pathing(struct.pack("<4sIII", b"MP3W", 0, 16, 16) + mask, self.t)

    def test_add_erase_and_reopen(self):
        before = self.t.encode(), self.p.encode()
        self.t.paint_blight(self.p, 1, 2, True)
        t = Terrain(self.t.encode())
        p = Pathing(self.p.encode(), t)
        self.assertEqual(t.points[t.offset(1, 2)+4], 0x80 | BLIGHT)
        self.assertEqual([i for i, cell in enumerate(p.cells) if cell & BLIGHT],
                         [y*16+x for y in range(6, 10) for x in range(2, 6)])
        t.paint_blight(p, 1, 2, False)
        self.assertEqual((t.encode(), p.encode()), before)

    def test_repair_vertex_only_brush_and_leave_custom_pathing_alone(self):
        self.t.set_flag(0, 0, BLIGHT, True)
        self.t.set_flag(4, 4, BLIGHT, True)
        self.t.recover_missing_blight(self.p)
        self.assertEqual(sum(bool(c & BLIGHT) for c in self.p.cells), 8)
        self.p.cells[0] &= ~BLIGHT
        self.t.recover_missing_blight(self.p)
        self.assertFalse(self.p.cells[0] & BLIGHT)

    def test_flatten_keeps_blight(self):
        mask = 202 | BLIGHT
        self.p.update_relief(1, 1, (True, False, False), (False, False, False), 0, bytes([mask])*16)
        self.assertEqual(self.p.tile_bytes(1, 1), bytes([PATH_FLOAT | BLIGHT])*16)


class StartTests(unittest.TestCase):
    def test_player_number_is_internal_id_and_all_other_data_survives(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript(SCHEMA)
        db.execute("INSERT INTO map_info (pk, format_version, name) VALUES (1,25,'Sample')")
        db.executemany("INSERT INTO map_player (player_index, internal, player_type, race, fixed_start, name) "
                       "VALUES (?, ?, 1, 0, 1, ?)", [(0, 3, 'One'), (1, 6, 'Two')])
        original = build_w3i(db)
        result = update_player_positions(original, {6: (-640, -768)})
        players = parse_w3i(result, WtsResolver())["players"]
        self.assertEqual([p['start_x'] for p in players], [0, -640])
        self.assertEqual(update_player_positions(result, {6: (0, 0)}), original)
        with self.assertRaises(ValueError):
            update_player_positions(original, {0: (1, 2)})

    def test_forced_start_and_comments(self):
        raw = (b"function config takes nothing returns nothing\n"
               b"// call SetPlayerStartLocation(Player(6), 1)\n"
               b"call ForcePlayerStartLocation(Player(6), 0)\n"
               b"call DefineStartLocation(0, 12., - 13.)\n"
               b"call DefineStartLocation(1, 42., 40.)\nendfunction\n")
        updated = update_start_locations(raw, {6: (20, 30)})
        self.assertEqual(updated, raw.replace(b"12., - 13.", b"20.0000, 30.0000"))

    def test_new_start_is_defined_only_once(self):
        raw = (b"function config takes nothing returns nothing\n"
               b"call SetPlayerStartLocation(Player(6), 2)\nendfunction\n")
        updated = update_start_locations(raw, {6: (128, -384)})
        self.assertIn(b"call DefineStartLocation(2, 128.0000, -384.0000)", updated)
        self.assertEqual(update_start_locations(updated, {6: (128, -384)}), updated)


class PropertyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_search_and_category_keep_matching_levels_only(self):
        fields = [FieldValue(code, value, "modified", 0, level,
                             meta=FieldMeta(code, category=cat))
                  for code, value, level, cat in [
                      ("abcd", 5, 1, "stats"), ("abce", 7, 1, "art"), ("abce", 8, 2, "art")]]
        db = SimpleNamespace(revision=lambda: 1, hidden_fields=lambda _: [],
                             list_object_fields_bulk=lambda *a, **k: fields)
        model = FieldTreeModel()
        model.set_object(db, "ability", "AHbz")
        proxy = FieldSortProxy()
        proxy.setSourceModel(model)
        proxy.setRecursiveFilteringEnabled(True)
        proxy.setFilterKeyColumn(-1)
        self.assertEqual(proxy.rowCount(), 2)
        proxy.set_category("stats")
        self.assertEqual(proxy.rowCount(), 1)
        self.assertEqual(proxy.index(0, 0, proxy.index(0, 0)).data(Qt.UserRole).field_id, "abcd")
        proxy.setFilterFixedString("abce")
        self.assertEqual(proxy.rowCount(), 0)
        proxy.set_category("art")
        self.assertEqual(proxy.rowCount(), 2)
        proxy.set_category("")
        proxy.setFilterFixedString("")
        self.assertEqual(proxy.rowCount(proxy.index(0, 0)), 2)

    def test_color_undo_is_a_single_step(self):
        undo = UndoStack()
        events = []
        with undo.group("RGB"):
            for channel in "rgb":
                undo.push(UndoEntry(channel, lambda c=channel: events.append(c),
                                    lambda c=channel: events.append(c.upper())))
        self.assertTrue(undo.undo())
        self.assertFalse(undo.can_undo())
        self.assertTrue(undo.redo())
        self.assertEqual("".join(events), "bgrRGB")
