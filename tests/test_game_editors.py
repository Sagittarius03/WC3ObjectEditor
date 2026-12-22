"""Regression tests for native map profiles, W3I item sets and editor actions."""
from copy import deepcopy
import os
from pathlib import Path
import shutil
import sqlite3
import struct
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QMessageBox

from core.db_to_map import build_w3i
from core.game_settings import MISC, SKIN, Profile, Setting, catalogue, key
from core.item_tables import (
    ItemTable, item_tables, read_tables, replace_tables, save_tables, update_drop_script,
)
from core.map_db import MapSession
from core.map_to_db import WtsResolver, parse_w3i, write_w3i
from core.object_db import ObjectDB
from core.terrain import Placements
from importers.init_db import SCHEMA
from ui.game_settings import GameSettingsEditor
from ui.item_tables import ItemTablesEditor, _ItemEditor


class ProfileTests(unittest.TestCase):
    def test_preserve_encoding_comments_and_independent_sections(self):
        original = ("// заметка\r\n[CmdAttack]\r\nHotkey=A\r\nTip=TRIGSTR_015\r\n"
                    "[CmdMove]\r\n  Hotkey =M  // move\r\nOther=\"а=б\"").encode("cp1251")
        profile = Profile(original)
        self.assertEqual(profile.render(profile.values, profile.names), original)
        changes = profile.values.copy()
        changes[key("cmdmove", "HOTKEY")] = "F"
        changes[key("FrameDef", "CHAT_RECIPIENT_ALL")] = "[Все]"
        changes[key("CmdMove", "Tip")] = "Идти"
        names = {key(s, f): (s, f) for s, f in (("FrameDef", "CHAT_RECIPIENT_ALL"), ("CmdMove", "Tip"))}
        written = profile.render(changes, names)
        self.assertTrue(written.startswith(original.replace(b"=M  //", b"=F  //")))
        self.assertEqual(Profile(written).values, changes)

    def test_reset_removes_all_duplicate_overrides_but_keeps_bom(self):
        raw = b"\xef\xbb\xbf[Misc]\nMaxHeroLevel=30\nmaxherolevel=15\n// keep\nExtra=  \n"
        p = Profile(raw)
        del p.values[key("misc", "maxherolevel")]
        self.assertEqual(p.render(p.values, p.names), b"\xef\xbb\xbf[Misc]\n// keep\nExtra=  \n")

    def test_game_labels_and_distinct_hotkey_defaults(self):
        data = {
            "UI/WorldEditStrings.txt": "[WorldEditStrings]\nWESTRING_SKINVAL_TEST=Мой значок",
            "UI/SkinMetaData.slk": 'C;X2;Y2;K"AnIcon"\nC;X4;K"CustomSkin"\n'
                                   'C;X6;K"WESTRING_SKINVAL_TEST"\nC;X8;K"icon"\n',
            "UI/War3Skins.txt": "[Default]\nAnIcon=Game.blp\n",
            "UI/FrameDef/GlobalStrings.fdf": 'StringList {\n CHAT_RECIPIENT_ALL "[All]",\n}',
            "Units/CommandStrings.txt": "[CmdAttack]\nHotkey=X\n[CmdMove]\nHotkey=G",
        }
        fields = {s.id: s for s in catalogue(None, SKIN, lambda p: data.get(p, "").encode(), Profile(b""))}
        self.assertEqual(fields[key("CustomSkin", "AnIcon")].label, "Мой значок")
        self.assertEqual(fields[key("CustomSkin", "AnIcon")].default, "Game.blp")
        self.assertEqual(fields[key("FrameDef", "CHAT_RECIPIENT_ALL")].default, "[All]")
        self.assertEqual(fields[key("CmdMove", "Hotkey")].default, "G")
        self.assertEqual(fields[key("CmdAttack", "Hotkey")].default, "X")

    def test_numeric_validation(self):
        setting = Setting("Misc", "NeedHeroXP", "XP", "200", "intList", 1, 1000)
        self.assertEqual(setting.validate("200, 400"), "200,400")
        for invalid in ("0", "2.5", "1,,3", "1,1001", "1\nTest=2", "1\0", "nan"):
            with self.assertRaises(ValueError):
                setting.validate(invalid)


class TableTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript(SCHEMA)
        self.db.execute("INSERT INTO map_info (pk, format_version, name) VALUES (1,25,'Test')")
        self.base = build_w3i(self.db)
        self.unit_section = struct.pack("<II", 1, 8) + b"Units\0" + struct.pack("<IIII4s", 1, 0, 1, 100, b"hfoo")
        self.raw = (self.base[:-8] + self.unit_section + struct.pack("<II", 1, 7)
                    + b"TRIGSTR_015\0" + struct.pack("<III4s", 1, 1, 100, b"ratf") + b"\xf0unknown")
        self.resolver = WtsResolver({15: "Добыча"})
        self.parsed = parse_w3i(self.raw, self.resolver)
        self.before = item_tables(self.parsed)
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / "test.w3x"
        path.touch()
        self.session = MapSession(path)
        self.session.extracted_dir.mkdir(parents=True)
        self.w3i = self.session.extracted_dir / "war3map.w3i"
        self.w3i.write_bytes(self.raw)
        self.w3i.with_suffix(".wts").write_text("STRING 15\n{\nДобыча\n}", encoding="utf8")
        write_w3i(self.db, self.parsed)
        self.db.commit()

    def test_edit_save_and_reopen_preserves_unit_groups_wts_and_suffix(self):
        self.assertEqual(self.before, [ItemTable(7, "Добыча", [[("ratf", 100)]])])
        after = [ItemTable(7, "Добыча", [[("ratf", 50), ("I000", 50)], [("YYI/", 75)]]),
                 ItemTable(8, "Сундук", [[("YkI1", 100)]])]
        save_tables(self.session, self.db, self.before, after)
        self.assertEqual(read_tables(self.session.extracted_dir), after)
        self.assertTrue(self.w3i.read_bytes().startswith(self.base[:-8] + self.unit_section))
        self.assertIn(b"TRIGSTR_015\0", self.w3i.read_bytes())
        self.assertTrue(self.w3i.read_bytes().endswith(b"\xf0unknown"))
        rows = self.db.execute("SELECT kind,table_number,name FROM map_random_table ORDER BY pk").fetchall()
        self.assertEqual(rows, [("unit", 8, "Units"), ("item", 7, "Добыча"), ("item", 8, "Сундук")])
        self.db.execute("UPDATE map_info SET name='Changed'")
        for source in (self.w3i.read_bytes(), None):
            saved = parse_w3i(build_w3i(self.db, source), self.resolver)
            self.assertEqual(item_tables(saved), after)
            self.assertEqual(saved["info"]["name"], "Changed")
        save_tables(self.session, self.db, after, [])
        self.assertEqual(read_tables(self.session.extracted_dir), [])
        self.assertEqual(self.db.execute("SELECT count(*) FROM map_random_position").fetchone(), (1,))

    def test_first_item_table_with_omitted_sections(self):
        for raw in (self.base[:-16], self.base[:-16] + b"\xff", self.base[:-12],
                    self.base[:-8], self.base[:-4], self.base):
            result = replace_tables(raw, parse_w3i(raw, self.resolver), self.before)
            self.assertEqual(item_tables(parse_w3i(result, self.resolver)), self.before)

    def test_corrupt_item_count_is_rejected_before_replacement(self):
        damaged = self.raw.replace(struct.pack("<II", 1, 100) + b"ratf",
                                   struct.pack("<II", 0xffffffff, 100) + b"ratf")
        self.w3i.write_bytes(damaged)
        with self.assertRaisesRegex(ValueError, "размер файла"):
            save_tables(self.session, self.db, self.before, [])
        self.assertEqual(self.w3i.read_bytes(), damaged)

    def test_later_edit_does_not_overwrite_another_table_change(self):
        other = [ItemTable(7, "Изменённая таблица", [[("I000", 100)]])]
        save_tables(self.session, self.db, self.before, other)
        with self.assertRaisesRegex(ValueError, "изменились"):
            save_tables(self.session, self.db, self.before, [])
        self.assertEqual(read_tables(self.session.extracted_dir), other)

    def test_invalid_sum_or_removed_reference_leaves_map_untouched(self):
        with self.assertRaisesRegex(ValueError, "100%"):
            save_tables(self.session, self.db, self.before, [ItemTable(7, "A", [[("ratf", 70), ("I000", 31)]])])
        units = Placements(struct.pack("<4sIII", b"W3do", 8, 11, 0), True)
        units.add("hfoo", 0, 0, 0, 0, 1, 0).set_drops(7, [])
        (self.session.extracted_dir / "war3mapUnits.doo").write_bytes(units.encode())
        with self.assertRaisesRegex(ValueError, "hfoo"):
            save_tables(self.session, self.db, self.before, [])
        self.assertEqual(self.w3i.read_bytes(), self.raw)

    def test_db_failure_rolls_back_working_file(self):
        self.db.execute("DROP TABLE map_random_position")
        with self.assertRaises(sqlite3.Error):
            save_tables(self.session, self.db, self.before, [])
        self.assertEqual(self.w3i.read_bytes(), self.raw)
        self.assertFalse(self.session._terrain_changes)

    def test_generated_handler_only(self):
        template = b"""function ItemTable000007_DropItems takes nothing returns nothing
    if (canDrop) then
        // Item set 0
        call RandomDistReset(  )
        call RandomDistAddItem( 'ratf', 100 )
        set itemID = RandomDistChoose(  )
        if (trigUnit != null) then
            call UnitDropItem( trigUnit, itemID )
        else
            call WidgetDropItem( trigWidget, itemID )
        endif

    endif
endfunction
""".replace(b"\n", b"\r\n")
        after = [ItemTable(7, "A", [[("YkI1", 40), ("I000", 30)]])]
        result, updated = update_drop_script(template, self.before, after)
        self.assertEqual(updated, {7})
        self.assertIn(b"ChooseRandomItemEx(ITEM_TYPE_POWERUP, 1), 40", result)
        self.assertIn(b"RandomDistAddItem(-1, 30)\r\n", result)
        self.assertEqual(update_drop_script(result, after, self.before)[1], {7})
        custom = template.replace(b"call RandomDistReset", b"call CustomAction()\n        call RandomDistReset")
        self.assertEqual(update_drop_script(custom, self.before, after), (custom, set()))


class DialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "map.w3x"
        path.touch()
        self.session = MapSession(path)
        self.root = self.session.extracted_dir
        self.root.mkdir(parents=True)
        shutil.copyfile(Path(__file__).resolve().parents[1] / "wc3_metadata.db", self.session.db_path)
        self.db = self.enterContext(ObjectDB(self.session.db_path))
        self.db._db.execute("INSERT INTO map_info(pk,format_version,name) VALUES(1,25,'Test')")
        (self.root / "war3map.w3i").write_bytes(build_w3i(self.db._db))
        self.assets = SimpleNamespace(archives=[], loose=[], game_data=lambda _: b"")

    def test_cancel_reset_and_disable(self):
        original = b"[Misc]\r\nMaxHeroLevel=42\r\nOther=abc\r\n"
        path = self.root / MISC
        path.write_bytes(original)
        for cancel in (True, False):
            dialog = GameSettingsEditor(self.db, self.session, MISC, self.assets)
            dialog.search.setText("MaxHeroLevel")
            dialog.raw.setChecked(True)
            row = dialog.table.currentRow()
            self.assertEqual(dialog.table.item(row, 1).text(), "42")
            dialog.reset.click()
            self.assertEqual(dialog.table.item(row, 1).text(), "10")
            if cancel:
                dialog.reject()
                self.assertEqual(path.read_bytes(), original)
            else:
                dialog._apply()
                self.assertEqual(path.read_bytes(), b"[Misc]\r\nOther=abc\r\n")
        dialog = GameSettingsEditor(self.db, self.session, MISC, self.assets)
        dialog.custom.setChecked(False)
        self.assertFalse(dialog.edit.isEnabled())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            dialog._apply()
        self.assertFalse(path.exists())
        self.assertIn(MISC, self.session._deleted_imports)

    def test_create_table_select_item_and_cancel_second_edit(self):
        dialog = ItemTablesEditor(self.db, self.session)
        self.assertFalse(dialog.add_set.isEnabled())
        dialog.add_table.click()
        dialog.add_set.click()
        item = _ItemEditor(dialog, "", 50)
        item.search.setText("ratf")
        item._accept()
        self.assertEqual(item.code, "ratf")
        dialog.current.sets[0].append((item.code, item.chance.value()))
        dialog._rebuild(0, 0)
        self.assertTrue(dialog.edit_item.isEnabled())
        dialog._apply()
        expected = deepcopy(dialog.tables)
        self.assertEqual(read_tables(self.root), expected)
        dialog = ItemTablesEditor(self.db, self.session)
        dialog.remove_table.click()
        self.assertFalse(dialog.remove_table.isEnabled())
        dialog.reject()
        self.assertEqual(read_tables(self.root), expected)

    def test_chat_mask_roundtrip(self):
        path = self.root / SKIN
        for raw in (b"[CustomSkin]\r\nOther=1\r\n",
                    b"\xef\xbb\xbf[FrameDef]\nCHAT_RECIPIENT_ALL=[World]\nOther=1\n"):
            path.write_bytes(raw)
            dialog = GameSettingsEditor(self.db, self.session, SKIN, self.assets)
            self.assertFalse(dialog.hide_chat.isChecked())
            dialog.hide_chat.click()
            dialog._apply()
            values = Profile(path.read_bytes()).values
            for target in ("ALL", "ALLIES", "PRIVATE", "REFEREES", "OBSERVERS"):
                self.assertEqual(values[key("FrameDef", "CHAT_RECIPIENT_" + target)], " " * 380)
            dialog = GameSettingsEditor(self.db, self.session, SKIN, self.assets)
            self.assertTrue(dialog.hide_chat.isChecked())
            dialog.hide_chat.click()
            dialog._apply()
            self.assertEqual(path.read_bytes(), raw)

    def test_skin_override_does_not_replace_a_concurrent_edit(self):
        path = self.root / SKIN
        path.write_bytes(b"[CmdAttack]\nHotkey=A\n")
        dialog = GameSettingsEditor(self.db, self.session, SKIN, self.assets)
        dialog.values[key("CmdAttack", "Hotkey")] = "Z"
        newer = b"[CmdAttack]\nHotkey=F\n"
        path.write_bytes(newer)
        with patch.object(QMessageBox, "warning") as warning:
            dialog._apply()
            warning.assert_called_once()
        self.assertFalse(dialog.changed)
        self.assertEqual(path.read_bytes(), newer)
