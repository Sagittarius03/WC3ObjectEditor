"""Regression tests for classic DOO/JASS synchronization and game minimaps."""
from pathlib import Path
import struct
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from core.map_release import _compile_release_script
from core.mpq import _write_imp, imported_minimaps
from core.placement_script import synchronize_placements
from core.release_optimizer import transform_release_files
from core.terrain import Placements, update_start_locations
from core.terrain_minimap import decoration_overlay, minimap_blp, minimap_icons
from core.trigger_project import read_wct, verify_game_script
from utils.blp import decode_blp


def entry(raw, ident, x=10, y=-20, *, owner=0, unit=True):
    return Placements.create(raw, x, y, 0, 270, 1, owner, unit, ident)


def script(body="", init=""):
    return ("globals\nendglobals\nfunction InitGlobals takes nothing returns nothing\nendfunction\n"
            + body + "function main takes nothing returns nothing\n" + init
            + "call InitBlizzard()\nendfunction\n"
            "function config takes nothing returns nothing\nendfunction\n").encode()


def function(name, lines):
    return f"function {name} takes nothing returns nothing\n{lines}\nendfunction\n"


class PlacementTests(unittest.TestCase):
    def test_test_map_launch_handles_both_qprocess_return_types(self):
        import map_editor
        game = Path.cwd() / "Warcraft III"
        relative = Path("Maps") / "Test" / "ObjectEditor" / "OEtest.w3x"
        archive = game / relative
        for exe, result, success in (("war3.exe", True, True), ("war3.exe", False, False),
                                     ("Warcraft III.exe", (True, 42), True),
                                     ("Warcraft III.exe", (False, 0), False)):
            with self.subTest(exe=exe, result=result), \
                    patch.object(map_editor.sys, "platform", "win32"), \
                    patch.object(map_editor, "QProcess") as process, \
                    patch.object(map_editor, "QMessageBox") as messages:
                window = Mock()
                launch = process.return_value if exe == "war3.exe" else process
                launch.startDetached.return_value = result
                map_editor.MainWindow._on_test_map_saved(window, (archive, str(game / exe)), None)
                launch.startDetached.assert_called_once()
                if exe == "war3.exe":
                    launch.setNativeArguments.assert_called_once_with(f'-loadfile "{relative}" -window')
                    launch.deleteLater.assert_called_once()
                self.assertEqual(messages.critical.called, not success)
                if success:
                    self.assertIn(str(archive), window.status.showMessage.call_args.args[0])

    def test_manual_save_applies_live_terrain_after_confirmation(self):
        import map_editor
        terrain = Mock()
        window = Mock(_save_task=None, _tool_windows={"terrain": terrain})
        window._file_import_busy.return_value = False
        with patch.object(map_editor, "SaveOptionsDialog") as options, \
                patch.object(map_editor, "_MapSaveTask") as task:
            options.return_value.selected.return_value = {"w3u"}
            options.return_value.exec.return_value = map_editor.QDialog.Rejected
            self.assertFalse(map_editor.MainWindow.save_map(window))
            terrain.save.assert_not_called()
            options.return_value.exec.return_value = map_editor.QDialog.Accepted
            terrain.save.return_value = False
            self.assertFalse(map_editor.MainWindow.save_map(window))
            task.assert_not_called()
            terrain.save.return_value = True
            self.assertTrue(map_editor.MainWindow.save_map(window))
            self.assertEqual(terrain.save.call_count, 2)
            window._data_pool.start.assert_called_once_with(task.return_value)

    def test_delete_only_generated_unit_and_its_setup(self):
        unit = entry("H001", 7)
        other = entry("hfoo", 8, 1, 2)
        spawn = "set u=CreateUnit(p,0x48303031,10.0,- 20.0,270.0)"
        custom = function("Trig_Actions", "local unit u\n" + spawn)
        generated = function("CreateUnitsForPlayer0",
            "local player p=Player(0)\nlocal unit u\n" + spawn +
            "\ncall SetHeroLevel(u,10,false)\ncall SetUnitState(u,UNIT_STATE_MANA,300)"
            "\nset u=CreateUnit(p,'hfoo',1.,2.,90.)\ncall SetResourceAmount(u,500)")
        result, _ = synchronize_placements(script(generated+custom), None, [unit, other], [other])
        self.assertIn(custom.encode(), result)
        self.assertEqual(result.count(spawn.encode()), 1)
        self.assertNotIn(b"SetHeroLevel", result)
        self.assertNotIn(b"SetUnitState", result)
        self.assertIn(b"SetResourceAmount", result)

    def test_legacy_archive_orphans_and_colocated_duplicates(self):
        mine = entry("ngol", 3)
        generated = function("CreateNeutralPassiveBuildings",
            "local player p=Player(PLAYER_NEUTRAL_PASSIVE)\nlocal unit u\n"
            "local integer unitID\nlocal trigger t\nlocal real life\n"
            "set u=CreateUnit(p,'ngol',10.,-20.,270.)\ncall SetResourceAmount(u,500)\n"
            "set u=CreateUnit(p,'ngol',10.,-20.,270.)\nset u=CreateUnit(p,'hfoo',10.,-20.,270.)")
        original = script(generated, "call CreateAllUnits()\n")
        result, _ = synchronize_placements(original, None, [mine], [mine], repair=True)
        self.assertEqual(result.count(b"CreateUnit("), 1)
        self.assertIn(b"SetResourceAmount", result)
        self.assertEqual(synchronize_placements(result, None, [mine], [mine], repair=True)[0], result)
        self.assertEqual(synchronize_placements(original, None, [], [], repair=True)[0], original)
        two = [mine, entry("ngol", 4)]
        self.assertEqual(synchronize_placements(original, None, two, two, repair=True)[0].count(
            b"CreateUnit("), 2)

    def test_repair_preserves_custom_initialization(self):
        mine = entry("ngol", 3)
        body = function("CreateUnitsForPlayer0", "local player p=Player(0)\nlocal unit u\n"
                        "set u=CreateUnit(p,'ngol',10.,-20.,270.)\n"
                        "set u=CreateUnit(p,'hfoo',20.,20.,0.)")
        body += function("CreateAllItems", "call CreateItem('ratf',20.,20.)")
        original = script(body)
        self.assertEqual(synchronize_placements(original, None, [mine], [mine], repair=True)[0],
                         original)

    def test_colocated_owners_in_reverse_order(self):
        first, second = entry("hfoo", 1), entry("hfoo", 2, owner=1)
        body = function("CreateAllUnits", "call CreateUnit(Player(0),'hfoo',10.,-20.,0.)\n"
                        "call CreateUnit(Player(1),'hfoo',10.,-20.,0.)")
        out, _ = synchronize_placements(script(body), None, [second, first], [second])
        self.assertNotIn(b"Player(0)", out)
        self.assertIn(b"Player(1)", out)

    def test_repeated_scale_and_height_changes(self):
        old = entry("hfoo", 1)
        old.move(10, -20, 100, 270, 1.25, 0)
        surface = lambda *_: 50
        initial, _ = synchronize_placements(script(), None, [], [old], added={1:"unit"}, surface=surface)
        new = entry("hfoo", 1)
        new.move(10, -20, 50, 270, 1.5, 0)
        out, _ = synchronize_placements(initial, None, [old], [new], surface=surface)
        self.assertNotIn(b"SetUnitFlyHeight", out)
        self.assertNotIn(b"1.2500", out)
        self.assertEqual(out.count(b"SetUnitScale("), 1)
        self.assertIn(b"1.5000", out)

    def test_move_remove_and_reuse_id_without_new_wct_trigger(self):
        one, item = entry("hfoo", 0), entry("ratf", 1)
        source = script()
        out, wct = synchronize_placements(source, None, [], [one, item], added={0:"unit", 1:"item"})
        self.assertIsNone(wct)
        self.assertEqual(out.count(b"CreateUnit("), 1)
        self.assertEqual(out.count(b"CreateItem("), 1)
        self.assertNotIn(b"TimerStart", out)
        moved, replacement = entry("hfoo", 0, -100, 100, owner=2), entry("hkni", 1)
        result, _ = synchronize_placements(out, None, [one, item], [moved, replacement], added={1:"unit"})
        self.assertNotIn(b"CreateItem", result)
        self.assertEqual(result.count(b"call WC3EditorCreatePlacements()"), 1)
        self.assertIn(b"Player(2), 'hfoo', -100.000000, 100.000000", result)
        self.assertEqual(result.count(b"CreateUnit("), 2)
        again, _ = synchronize_placements(result, None, [moved, replacement], [])
        self.assertNotIn(b"CreateUnit(", again)

    def test_migrate_compiled_and_inline_placements_and_keep_custom_wct(self):
        a, b = entry("hfoo", 1), entry("hkni", 2)
        markers = "// EvialPlacement 1 unit\n// EvialPlacement 2 unit\n"
        section = ("// BEGIN EvialTerrainPlacements\n" + function("EvialTerrainPlacements", markers)
                   + "// END EvialTerrainPlacements\n")
        header = b"// custom \xff\n" + section.encode() + b"\0"
        wct = (struct.pack("<I", 1)+b"x\0"+struct.pack("<I",len(header))+header
               +struct.pack("<II",1,5)+b"body\0")
        source = script(function("EvialTerrainPlacements", markers)
                        + function("EvialScheduleTerrainPlacements", "")
                        + function("CreateAllUnits", "call CreateUnit(Player(0),'hfoo',10.,-20.,90.)")
                        + section, 'call ExecuteFunc("EvialScheduleTerrainPlacements")\n'
                        'call EvialTerrainPlacements()\n')
        result, new_wct = synchronize_placements(source, wct, [a, b], [a, b], repair=True)
        self.assertEqual(result.count(b"'hfoo'"), 1)
        self.assertEqual(result.count(b"'hkni'"), 1)
        self.assertNotIn(b"EvialTerrainPlacements", result)
        self.assertNotIn(b"EvialScheduleTerrainPlacements", result)
        self.assertEqual(read_wct(new_wct), (1,b"x",b"// custom \xff\n\0",[b"body\0"]))
        self.assertEqual(synchronize_placements(result, new_wct, [a,b], [a,b]), (result,new_wct))

    def test_item_and_scripted_destructable_move_or_delete(self):
        item = entry("ratf", 1)
        gate = entry("LTg1", 1, unit=False)
        body = function("CreateAllItems", "call CreateItem(1918989414,10,-20)")
        body += function("CreateAllDestructables",
                         "set gg_dest_LTg1_0001=CreateDestructable('LTg1',10.,-20.,270.,1.,0)")
        new = entry("ratf", 1, -40, -50)
        result, _ = synchronize_placements(script(body), None, [item], [new], decorations=([gate],[]))
        self.assertIn(b"CreateItem('ratf', -40.000000, -50.000000)", result)
        self.assertNotIn(b"=CreateDestructable(", result)

    def test_start_slot_with_jasshelper_spacing(self):
        raw = b"function config takes nothing returns nothing\ncall SetPlayerStartLocation(Player(3),0)\ncall DefineStartLocation(0, - 12., - 4.)\nendfunction\n"
        self.assertIn(b"DefineStartLocation(0, 100.0000, -5.0000)", update_start_locations(raw, {3:(100,-5)}))


class MinimapTests(unittest.TestCase):
    def test_custom_minimap_override_survives_repeated_saves(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "war3mapMap.blp").write_bytes(b"custom")
            (root / "war3map.mmp").write_bytes(b"generated")
            (root / "war3map.imp").write_bytes(struct.pack("<II", 1, 2)
                + b"\x0dwar3mapMap.blp\0\x0d\xff.blp\0")
            for _ in range(2):
                _write_imp(root)
                self.assertEqual(imported_minimaps(root), {"war3mapmap.blp"})

    def test_blp_is_cropped_north_up_and_contains_trees(self):
        t = SimpleNamespace(width=9, height=9, x=0, y=0)
        rgb = np.zeros((8,8,3),dtype=np.uint8)
        rgb[:4,:,0] = 200
        rgb[4:,:,2] = 200
        rgb[:,0] = 255
        tree = entry("BTtc", 12, 256, 768, unit=False)
        layer = decoration_overlay(t, [tree], lambda _: (1,170,20))
        blp = minimap_blp(t, [1,1,1,1], rgb.tobytes(), layer)
        img = decode_blp(blp)
        pixels = np.frombuffer(img.rgba,dtype=np.uint8).reshape(256,256,4)
        self.assertGreater(pixels[24,1,0],180)
        self.assertLess(pixels[24,1,2],30)
        self.assertGreater(pixels[230,220,2],180)
        self.assertGreater(pixels[43,43,1],140)

    def test_icons_in_playable_coordinates(self):
        t = SimpleNamespace(width=65, height=65, x=-4096, y=-4096)
        rows = [entry("sloc",0,1344,128), entry("sloc",61,-2752,2496,owner=1),
                entry("ngol",62,-3072,1856,owner=15)]
        data = minimap_icons(t,[6,6,4,8],rows,Mock())
        self.assertEqual(struct.unpack_from("<II",data), (0,3))
        self.assertEqual([row[:3] for row in struct.iter_unpack("<4I",data[8:])],
                         [(2,179,114),(2,22,23),(0,9,47)])


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "war3map.j"

    def test_duplicate_function_rejected_even_without_external_checker(self):
        self.path.write_bytes(script(function("EvialTerrainPlacements","")*2))
        with self.assertRaisesRegex(ValueError,"EvialTerrainPlacements"):
            verify_game_script(self.root, None, {})

    def test_release_uses_compiler_result_in_staging(self):
        self.path.write_bytes(script())
        for name in ("war3map.wtg", "war3map.wct"):
            (self.root / name).write_bytes(b"source")
        result = script(function("NewMapSetup", ""))
        with patch("ui.trigger_editor.compile_map_script",return_value=result) as compile_script, \
                patch("utils.settings.AppSettings.trigger_data",return_value=b"data"):
            rebuilt, _, _ = _compile_release_script(self.root, [])
        self.assertTrue(rebuilt)
        self.assertEqual(self.path.read_bytes(), result)
        compile_script.assert_called_once()

    def test_keep_generated_names_for_second_release(self):
        (self.root / "war3map.wct").write_bytes(b"source")
        self.path.write_bytes(script(function("CreateAllUnits", "set gg_rct_God=Rect(0.,0.,1.,1.)"))
                              .replace(b"globals\nendglobals",b"globals\nrect gg_rct_God\nendglobals"))
        transform_release_files(self.root, optimize_scripts=True, compress_names=True,
                                protect_editor_data=False, protect_scripts_and_names=False)
        self.assertIn(b"CreateAllUnits",self.path.read_bytes())
        self.assertEqual(self.path.read_bytes().count(b"gg_rct_God"),2)
