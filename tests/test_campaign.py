import json
import struct
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from core.campaign import build_campaign, candidates, patch, preview_route, read_script
from core.director import Campaign, Chapter, dump_project, load_project
from core.mpq import open_mpyq_archive
from core.new_map import create_map

SCRIPT = """globals
unit gg_unit_Hpal_0001 = null
endglobals
function CreateUnitsForPlayer0 takes nothing returns nothing
local unit u = null
set gg_unit_Hpal_0001 = CreateUnit(Player(0), 'Hpal', 0., 1., 90.)
set u = CreateUnit(Player(0), 'Hamg', -120., 1., 90.)
set u = CreateUnit(Player(0), 'hfoo', -220., 1., 90.)
set u = null
endfunction
function Finish takes nothing returns nothing
// call CustomVictoryBJ(Player(1),true,false)
call CustomVictoryBJ(Player(0),true,false)
endfunction
function main takes nothing returns nothing
call CreateUnitsForPlayer0()
call InitGlobals()
endfunction
"""


class CampaignTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.chapters = [
            Chapter("Карта"),
            Chapter("Первая", self.root / "a.w3x"),
            Chapter("Вторая", self.root / "b.w3x"),
        ]
        self.campaign = Campaign("Две главы", "Автор", "Описание", locked=True)
        self.output = self.root / "out.w3n"

    def test_settings_and_bindings_roundtrip_and_legacy(self):
        p = self.root / "test.json"
        self.chapters[1].heroes = {"Маг": "some_unit"}
        p.write_text(
            dump_project(self.chapters, self.root, self.campaign), encoding="utf8"
        )
        self.assertEqual(
            load_project(p, with_campaign=True), (self.chapters, self.campaign)
        )
        data = json.loads(p.read_text(encoding="utf8"))
        del data["campaign"]
        del data["missions"][1]["heroes"]
        p.write_text(json.dumps(data), encoding="utf8")
        self.assertFalse(load_project(p)[1].heroes)

    def test_archive_metadata_order_and_original_maps(self):
        self.campaign.automatic = False
        self.campaign.locked = False
        for chapter in self.chapters[1:]:
            create_map(chapter.path, chapter.title, "L", 32, 32)
        originals = [c.path.read_bytes() for c in self.chapters[1:]]
        self.assertEqual(build_campaign(self.chapters, self.campaign, self.output), [])
        raw = self.output.read_bytes()
        self.assertTrue(
            raw.startswith(b"HM3W" + bytes(4) + "Две главы".encode() + b"\0")
        )
        self.assertEqual(raw[512:516], b"MPQ\x1a")
        with open_mpyq_archive(self.output) as a:
            for i, name in enumerate(("a.w3x", "b.w3x")):
                self.assertEqual(a.read_file(name), originals[i])
            data = a.read_file("war3campaign.w3f")
        self.assertEqual(struct.unpack_from("<iii", data), (1, 1, 6059))
        title, difficulty, author, description, rest = data[12:].split(b"\0", 4)
        self.assertEqual(
            [s.decode() for s in (title, difficulty, author, description)],
            ["Две главы", "Обычная", "Автор", "Описание"],
        )
        self.assertEqual(struct.unpack_from("<ii", rest), (2, 0))
        self.assertEqual(struct.unpack_from("<i", rest, 39)[0], 2)
        rest = rest[43:]
        for i, c in enumerate(self.chapters[1:], 1):
            self.assertEqual(struct.unpack_from("<i", rest)[0], 1)
            label, title, name, rest = rest[4:].split(b"\0", 3)
            self.assertEqual(
                (label.decode(), title.decode(), name.decode()),
                (f"Глава {i}", c.title, c.path.name),
            )
        self.assertEqual(rest, struct.pack("<i", 2) + b"\0a.w3x\0\0b.w3x\0")
        self.assertEqual([c.path.read_bytes() for c in self.chapters[1:]], originals)

    def test_paired_cache_and_capture_of_local_handles(self):
        choices = candidates(SCRIPT)
        self.assertEqual([h.code for h in choices.values()], ["Hpal", "Hamg"])
        for chapter in self.chapters[1:]:
            chapter.heroes = {hero.code: token for token, hero in choices.items()}
        args = self.campaign, self.chapters[1:], ["a.w3x", "b.w3x"]
        first, _ = patch(SCRIPT, *args, 0)
        second, _ = patch(SCRIPT, *args, 1)
        self.assertEqual(first.count("StoreUnit("), 2)
        self.assertEqual(second.count("RestoreUnit("), 2)
        self.assertIn('call SetNextLevelBJ("b.w3x")', first)
        self.assertIn("SetCustomCampaignButtonVisible(1, true)", first)
        self.assertIn("// call CustomVictoryBJ(Player(1)", first)
        victory = first.split("function EvialCampaignVictory takes", 1)[1].split("endfunction", 1)[0]
        self.assertNotIn("\nreturn\n", victory)
        self.assertIn("local boolean ok = gc != null", victory)
        self.assertLess(victory.index("SetNextLevelBJ"), victory.index("CustomVictoryBJ"))
        self.assertLess(first.index("SaveGameCache("), first.index("SetNextLevelBJ"))
        self.assertLess(
            second.index("call CreateUnitsForPlayer0()"),
            second.index("call EvialCampaignRestore()"),
        )
        self.assertLess(
            second.index("call EvialCampaignRestore()"),
            second.index("call InitGlobals()"),
        )
        self.assertIn("set gg_unit_Hpal_0001 = restored", second)
        self.assertIn("if restored != null then", second)
        self.assertIn("set EvialHero", second)
        self.assertNotIn("SetNextLevelBJ", second)
        for code in (first, second):
            self.assertIn(self.campaign.cache_id, code)
        import re

        stored = re.findall(r'StoreUnit\(gc, ("\w+", "\w+")', first)
        self.assertEqual(stored, re.findall(r'RestoreUnit\(gc, ("\w+", "\w+")', second))
        self.assertEqual(len(set(stored)), 2)

    def test_invalid_build_preserves_existing_archive(self):
        self.output.write_bytes(b"original")
        for c in self.chapters[1:]:
            create_map(c.path, c.title, "L", 32, 32)
        with self.assertRaisesRegex(ValueError, "CustomVictoryBJ"):
            build_campaign(self.chapters, self.campaign, self.output)
        self.assertEqual(self.output.read_bytes(), b"original")
        self.assertIn("function main", read_script(self.chapters[1].path)[1])
        self.chapters[1].heroes = {"missing": "unknown"}
        with self.assertRaisesRegex(ValueError, "Не найден герой"):
            build_campaign(self.chapters, self.campaign, self.output)
        self.assertEqual(self.output.read_bytes(), b"original")

    def test_flag_branch_and_shared_score(self):
        script = SCRIPT.replace(
            "globals\nunit",
            "globals\nboolean udg_Choice = false\ninteger udg_Score = 0\nunit",
        )
        maps = self.chapters[1:] + [Chapter("III", self.root / "c.w3x")]
        names = [c.path.name for c in maps]
        self.campaign.variables = {"udg_Score": "integer", "udg_Choice": "boolean"}
        maps[0].condition = "udg_Choice"
        maps[0].destination = "c.w3x"
        self.assertEqual(preview_route(maps, set()), [0, 1, 2])
        self.assertEqual(preview_route(maps, {0}), [0, 2])
        first, _ = patch(script, self.campaign, maps, names, 0)
        self.assertIn("if udg_Choice then", first)
        self.assertIn('SetNextLevelBJ("c.w3x")', first)
        self.assertIn('SetNextLevelBJ("b.w3x")', first)
        self.assertIn("StoreBoolean(gc", first)
        last, _ = patch(script, self.campaign, maps, names, 2)
        self.assertIn("set udg_Score = GetStoredInteger", last)
        self.assertLess(
            last.index("call InitGlobals()"), last.index("call EvialCampaignValues()")
        )
        maps[0].destination = "@end"
        self.assertEqual(preview_route(maps, {0}), [0])
        self.assertIn(
            'SetNextLevelBJ("")', patch(script, self.campaign, maps, names, 0)[0]
        )
        maps[0].destination = "a.w3x"
        with self.assertRaises(ValueError):
            preview_route(maps, set())
        with self.assertRaises(ValueError):
            patch(script, self.campaign, maps, names, 0)
        with self.assertRaises(ValueError):
            patch(SCRIPT, self.campaign, maps, names, 1)
