import os
from pathlib import Path
import sqlite3
import struct
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from core.db_to_map import build_w3i
from core.map_db import MapSession, _sync_player_header
from core.map_to_db import parse_w3i, WtsResolver
from core.object_db import ObjectDB
from core.scenario import classic_test_setup, slot_limit, update_scenario_script
from core.terrain import update_player_positions, update_start_locations
from importers.init_db import SCHEMA
from ui.scenario_editor import ScenarioEditor


SCRIPT = b"""function InitCustomPlayerSlots takes nothing returns nothing
call SetPlayerStartLocation(Player(3), 0)
endfunction
function main takes nothing returns nothing
call InitBlizzard()
endfunction
function config takes nothing returns nothing
call SetMapName("Example")
call SetPlayers(1)
call SetTeams(1)
call DefineStartLocation(0, 44.0, 66.0)
call InitCustomPlayerSlots()
call InitGenericPlayerSlots()
endfunction
"""


class ScenarioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        archive = Path(temp.name) / "example.w3x"
        archive.touch()
        self.session = MapSession(archive)
        self.root = self.session.extracted_dir
        self.root.mkdir(parents=True)
        connection = sqlite3.connect(self.session.db_path)
        connection.executescript(SCHEMA)
        connection.execute("INSERT INTO map_info (pk, format_version, flags) VALUES (1, 25, 0)")
        connection.execute("INSERT INTO map_player "
                           "(player_index,internal,name,race,player_type,start_x,start_y,fixed_start) "
                           "VALUES (0,3,'Existing',1,1,44,66,0)")
        connection.execute("INSERT INTO map_force (force_index,flags,player_mask,name) VALUES (0,9,8,'Team')")
        connection.commit()
        self.db = ObjectDB(self.session.db_path)
        self.db._db = connection
        self.addCleanup(self.db.close)
        self.w3i, self.script = self.root / "war3map.w3i", self.root / "war3map.j"
        self.w3i.write_bytes(build_w3i(connection))
        self.script.write_bytes(SCRIPT)
        self.editor = ScenarioEditor(self.db, self.root, write_files=self.session.write_map_files)
        self.addCleanup(self.editor.close)

    def test_add_slot_and_configure_allies_and_start(self):
        editor = self.editor
        self.assertEqual(editor.tabs.count(), 4)
        self.assertEqual(editor.free_slots.currentData(), 0)
        editor.add_player.click()
        self.assertEqual(editor.free_slots.currentData(), 1)
        editor.player_table.item(1, 1).setText("Blue")
        self.assertIn("Blue", editor.ally_source.itemText(1))
        self.assertIn("Blue", editor.ally_table.item(0, 0).text())
        editor.player_table.cellWidget(1, 3).setCurrentIndex(2)
        editor.player_table.item(1, 4).setCheckState(Qt.Checked)
        editor.ally_table.cellWidget(0, 1).setCurrentIndex(2)
        editor.custom_teams.setChecked(True)
        editor.teams.cellWidget(0, 1).setProperty("playerMask", 9)
        with patch.object(QMessageBox, "warning") as warning, patch.object(QMessageBox, "information") as note:
            editor._apply()
            warning.assert_not_called()
            note.assert_not_called()
        self.assertEqual(editor.result(), QDialog.Accepted)
        positioned = update_player_positions(self.w3i.read_bytes(), {0: (-100, 24)})
        scenario = parse_w3i(positioned, WtsResolver())
        first, added = scenario["players"]
        self.assertEqual((first["ally_high"], first["start_x"], first["start_y"]), (1, 44, 66))
        self.assertEqual((added["internal"], added["type"], added["start_x"]), (0, 2, -100))
        script = update_start_locations(self.script.read_bytes(), {0: (-100, 24)})
        for line in (b"SetPlayers(2)", b"SetTeams(1)", b"ForcePlayerStartLocation(Player(0), 1)",
                     b"SetPlayerController(Player(0), MAP_CONTROL_COMPUTER)",
                     b"SetStartLocPrio(0, 0, 1, MAP_LOC_PRIO_HIGH)",
                     b"SetPlayerAllianceStateVisionBJ(Player(3), Player(0), true)",
                     b"DefineStartLocation(1, -100.0000, 24.0000)", b'call SetMapName("Example")'):
            self.assertIn(line, script)
        self.assertEqual(update_scenario_script(script, scenario), script)

    def test_failed_write_rolls_back_insert(self):
        editor = self.editor
        editor._add_player()
        with patch.object(editor, "_write_files", side_effect=OSError("busy")), \
                patch.object(QMessageBox, "warning") as warning:
            editor._apply()
            warning.assert_called_once()
        self.assertEqual(self.db._db.execute("SELECT count(*) FROM map_player").fetchone()[0], 1)
        self.assertEqual(self.script.read_bytes(), SCRIPT)

    def test_classic_limit_and_custom_code(self):
        self.assertEqual(slot_limit({"format_version": 31}), 24)
        for _ in range(15):
            self.editor._add_player()
        self.assertEqual(self.editor.slot_mask, (1 << 12) - 1)
        self.assertFalse(self.editor.add_player.isEnabled())
        scenario = parse_w3i(self.w3i.read_bytes(), WtsResolver())
        dynamic = SCRIPT.replace(b"SetPlayers(1)", b"SetPlayers(GetMyPlayerCount())")
        self.assertIsNone(update_scenario_script(dynamic, scenario))
        self.assertIsNone(update_scenario_script(SCRIPT.replace(b"call SetTeams", b"call CustomTeams"), scenario))

    def _three_players(self, controller=2, flags=0xdc52):
        db = self.db._db
        db.execute("UPDATE map_info SET flags=?", (flags,))
        db.execute("UPDATE map_player SET internal=0, start_x=-2368, start_y=-4864")
        db.executemany("INSERT INTO map_player (player_index, internal, player_type, race, name, "
                       "start_x, start_y, fixed_start) VALUES (?,?,?,?,?,?,?,0)",
                       [(1, 1, controller, 2, "Orc", 640, 5312),
                        (2, 2, controller, 3, "TRIGSTR_012", 5225.5, 33.5)])
        db.execute("UPDATE map_force SET player_mask=3")
        db.execute("INSERT INTO map_force (force_index,flags,player_mask,name) VALUES (1,1,4,'Enemy')")
        db.commit()
        raw = build_w3i(db)
        template = SCRIPT.replace(b"call InitBlizzard()", b"call InitBlizzard()\ncall MeleeStartingUnits()")
        script = update_scenario_script(template, parse_w3i(raw, WtsResolver()))
        return raw, script

    def test_f9_pins_third_melee_start_for_ai_and_open_slots(self):
        for role in (1, 2):
            with self.subTest(role=role):
                raw, source = self._three_players(role)
                data, code = classic_test_setup(raw, source)
                parsed = parse_w3i(data, WtsResolver())
                self.assertEqual(parsed["info"]["flags"], 0xdc72)
                self.assertEqual([p["type"] for p in parsed["players"]], [1, 2, 2])
                self.assertEqual([p["fixed_start"] for p in parsed["players"]], [1, 1, 1])
                self.assertIn(b"TRIGSTR_012\0", data)
                self.assertIn(b"DefineStartLocation(2, 5225.5000, 33.5000)", code)
                self.assertIn(b"ForcePlayerStartLocation(Player(2), 2)", code)
                self.assertIn(b"SetPlayerController(Player(2), MAP_CONTROL_COMPUTER)", code)
                self.assertIn(b"SetPlayerTeam(Player(2), 1)", code)
                self.assertEqual(code.count(b"call MeleeStartingUnits()"), 1)
                self.assertEqual(classic_test_setup(data, code), (data, code))
                self.db._db.execute("DELETE FROM map_player WHERE player_index>0")
                self.db._db.execute("DELETE FROM map_force WHERE force_index>0")

    def test_f9_respects_fixed_custom_and_non_melee_human_lobbies(self):
        raw, source = self._three_players(1, flags=0x60)
        self.assertEqual(classic_test_setup(raw, source), (raw, source))
        self.db._db.execute("UPDATE map_info SET flags=64")
        raw = build_w3i(self.db._db)
        dynamic = source.replace(b"SetPlayers(3)", b"SetPlayers(HowMany())")
        self.assertEqual(classic_test_setup(raw, dynamic), (raw, dynamic))
        no_melee = source.replace(b"call MeleeStartingUnits()", b"// call MeleeStartingUnits()")
        self.assertEqual(classic_test_setup(raw, no_melee), (raw, no_melee))

    def test_f9_settings_are_staged_and_verified_outside_the_source(self):
        from map_editor import _TestMapTask, _TestMapCompileError
        info, source = self._three_players()
        self.w3i.write_bytes(info)
        self.script.write_bytes(source)
        task = _TestMapTask(self.session, self.root.parent / "test.w3x", "war3.exe",
                            "vjass", {"jass": ""}, {}, {})
        stage = self.root.parent / "test"
        stage.mkdir()
        files = task._prepare_files(stage, source)
        self.assertEqual(files["war3map.w3i"].parent, stage)
        self.assertEqual(files["war3map.j"].parent, stage)
        self.assertIn(b"ForcePlayerStartLocation(Player(2), 2)", files["war3map.j"].read_bytes())
        self.assertNotEqual(files["war3map.w3i"].read_bytes(), info)
        with self.assertRaises(_TestMapCompileError):
            task._prepare_files(stage, b"invalid")
        task.executable = "Warcraft III.exe"
        files = task._prepare_files(stage, source)
        self.assertNotIn("war3map.w3i", files)
        self.assertEqual(files["war3map.j"].read_bytes(), source)
        self.assertEqual(self.w3i.read_bytes(), info)
        self.assertEqual(self.script.read_bytes(), source)
        with self.assertRaises(ValueError):
            self.session.save(in_place=True, prepare_test=lambda: files)

    def test_hm3w_refresh_only_updates_lobby_fields(self):
        self.w3i.write_bytes(self._three_players()[0])
        name = b"HM3W\x01\x02\x03\x04" + "Карта".encode() + b"\0"
        tail = bytes(512 - len(name) - 8) + b"MPQ\x1a" + bytes(range(256))
        archive = self.session.map_path
        archive.write_bytes(name + struct.pack("<II", 0xdc10, 2) + tail)
        _sync_player_header(archive, self.w3i)
        self.assertEqual(archive.read_bytes(), name + struct.pack("<II", 0xdc52, 3) + tail)
        raw = b"MPQ\x1a" + bytes(1024)
        archive.write_bytes(raw)
        _sync_player_header(archive, self.w3i)
        self.assertEqual(archive.read_bytes(), raw)
