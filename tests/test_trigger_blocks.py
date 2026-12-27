import json
import tempfile
import unittest
from pathlib import Path

from core.trigger_blocks import Argument, Block, Catalogue, Variable, integer, string
from core.trigger_codegen import BlockError
from core.trigger_project import TriggerProject
from core.jass_cleanup import analyse
from core.jass_diagnostics import check_source, check_types, symbols


DATA = b"""
[TriggerTypes]
integer=0,1,1,Integer
string=0,1,1,String
scriptcode=0,0,0,Script,string
boolean=0,1,1,Boolean
[TriggerTypeDefaults]
integer=0
[TriggerParams]
OperatorEqual=0,ComparisonOperator,"==",Equal
[TriggerEvents]
MapInitializationEvent=0,nothing
TriggerRegisterTimerEventPeriodic=0,real
_TriggerRegisterTimerEventPeriodic_Defaults=2
[TriggerConditions]
OperatorCompareInteger=0,integer,ComparisonOperator,integer
[TriggerActions]
DoNothing=0,nothing
IfThenElseMultiple=1,nothing
ForLoopAMultiple=1,integer,integer
_ForLoopAMultiple_Defaults=1,10
SetVariable=0,AnyGlobal,Null
SetUnitPositionLoc=0,unit,location
CustomScriptCode=0,scriptcode
[TriggerCalls]
GetTriggerUnit=0,1,unit
GetUnitLoc=0,1,location,unit
GetForLoopIndexA=0,1,integer
"""
BASE = """globals
endglobals
function InitGlobals takes nothing returns nothing
endfunction
function InitCustomTriggers takes nothing returns nothing
endfunction
function RunInitializationTriggers takes nothing returns nothing
endfunction
function main takes nothing returns nothing
    call InitGlobals()
    call InitCustomTriggers()
    call RunInitializationTriggers()
endfunction
function config takes nothing returns nothing
endfunction
"""


class ProjectTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "extracted"
        self.root.mkdir()
        self.script = self.root / "war3map.j"
        self.script.write_text(BASE, encoding="utf8")
        (self.root / "war3map.wtg").write_bytes(
            b"WTG!" + integer(7) + integer(1) + integer(1) + string("Тест")
            + integer(0) + integer(2) + integer(0) + integer(0))
        (self.root / "war3map.wct").write_bytes(integer(1) + b"\0" + integer(0) + integer(0))
        self.p = self.open()

    def open(self):
        p = TriggerProject(self.root, self.script, DATA)
        self.assertFalse(p.error)
        return p

    def add(self):
        p = self.p
        cond = Block(1, "OperatorCompareInteger", [
            Argument(2, "GetForLoopIndexA", Block(3, "GetForLoopIndexA")),
            Argument(0, "OperatorEqual"), Argument(3, "1")])
        branch = Block(2, "IfThenElseMultiple", children=[
            cond, Block(2, "DoNothing", branch=1), Block(2, "DoNothing", branch=2, enabled=False)])
        loop = p.catalogue.new(2, "ForLoopAMultiple")
        loop.children.append(branch)
        return p.add_gui("Example", 1, [Block(0, "MapInitializationEvent"), loop])

    def save(self, p):
        code, _ = p.assemble(p.source)
        p.write(p.source, code.encode())
        return self.open()

    def test_order_draft_and_reopen(self):
        p = self.p
        a, b = [p.add_gui(name, 1, [Block(0, "MapInitializationEvent")])
                for name in ("Старт", "Финиш")]
        p = self.save(p)
        p.move(b, 1, 0)
        draft = p.draft(p.source)
        restored = self.open()
        restored.restore_draft(draft)
        self.assertEqual(restored.order, [1, 0])
        p = self.save(restored)
        self.assertEqual([t.name for t in p.triggers], ["Финиш", "Старт"])
        for prefix in ("\nfunction Trig_", "function InitTrig_", "call InitTrig_",
                       "call ConditionalTriggerExecute(gg_trg_"):
            self.assertLess(p.script.index(prefix + "Finish"), p.script.index(prefix + "Start"))
            self.assertEqual(p.script.count(prefix + "Finish"), 1)

    def test_names_and_references(self):
        p = self.p
        a = p.add_gui("Старт", 1)
        b = p.add_source("Start", 1, "jass")
        self.assertEqual(p.triggers[b].symbol, "Start_2")
        p.source[b] = 'call ExecuteFunc("InitTrig_Start") // gg_trg_Start\ncall Foo("gg_trg_Start")'
        c = p.add_gui("3 __ ёж!", 1, [Block(2, "CustomScriptCode", [Argument(3, "call TriggerExecute(gg_trg_Start)")])])
        p.rename(a, "Тест")
        self.assertEqual(p.triggers[c].symbol, "N_3_yozh")
        self.assertIn('ExecuteFunc("InitTrig_Test")', p.source[b])
        self.assertIn('// gg_trg_Start', p.source[b])
        self.assertIn('Foo("gg_trg_Start")', p.source[b])
        self.assertIn("gg_trg_Test", p.generate(c))

    def test_legacy_variable(self):
        p = self.p
        p.variables.append(Variable("Счёт", "integer"))
        i = p.add_gui("Тест", 1, [Block(2, "SetVariable", [Argument(1, "Счёт"), Argument(3, "1")])])
        p.source[p.HEADER] = "// udg_Счёт\nset udg_Счёт = 2"
        p.write(p.source, BASE.encode())
        p = self.open()
        self.assertEqual(p.variables[0].name, "Schyot")
        self.assertIn("udg_Schyot", p.generate(i))
        self.assertIn("set udg_Schyot", p.source[p.HEADER])

    def test_zip_repeat_update_and_wct_alignment(self):
        from zipfile import ZipFile
        from core.api_archive_merger import ApiArchiveMerger
        archive = ApiArchiveMerger(self.root.parent / "TriggerAPI.w3x")
        def write(version):
            with ZipFile(archive.path, "w") as z:
                z.writestr("api/Start.j", "function InitTrig_Start takes nothing returns nothing\nendfunction\n")
                z.writestr("api/Library.j", f"library Example\n// {version}\nendlibrary")
        write(1)
        p = self.p
        self.assertEqual(archive.merge(p), 2)
        self.assertEqual(archive.merge(p), 0)
        write(2)
        self.assertEqual(archive.merge(p), 0)
        self.assertEqual(archive.merge(p, update=True), 1)
        p.move(1, p.triggers[0].category, 0)
        p = self.save(p)
        self.assertIn("// 2", p.source[0])
        self.assertIn("function InitTrig_Start", p.source[1])
        self.assertEqual(p.script.count("call InitTrig_Start()"), 1)
        self.assertEqual(archive.merge(p), 0)

    def test_archive_wct_and_multiple_initializers(self):
        from zipfile import ZipFile
        from core.api_archive_merger import ApiArchiveMerger
        archive = ApiArchiveMerger(self.root.parent / "TriggerAPI.w3x")
        donor = self.open()
        i = donor.add_source("Group", 1, "jass")
        donor.source[i] = "".join(
            f"function InitTrig_{name} takes nothing returns nothing\n"
            f"    set gg_trg_{name} = CreateTrigger()\nendfunction\n"
            for name in ("One", "Two"))
        with ZipFile(archive.path, "w") as z:
            z.writestr("war3map.wtg", donor.serialize_wtg())
            z.writestr("war3map.wct", donor.serialize(donor.source))
            z.writestr("war3map.j", BASE)
        self.assertEqual(archive.merge(self.p), 1)
        p = self.save(self.save(self.p))
        self.assertEqual(archive.merge(p), 0)
        for name in ("One", "Two"):
            self.assertEqual(p.script.count(f"call InitTrig_{name}()"), 1)
            self.assertEqual(p.script.count(f"trigger gg_trg_{name} = null"), 1)

    def test_variable_rename_updates_nested_references_and_draft(self):
        p = self.p
        p.variables = [Variable("Count", "integer"), Variable("List", "integer", array=1)]
        i = p.add_gui("Test", 1, [Block(2, "SetVariable", [
            Argument(1, "List", index=Argument(1, "Count")), Argument(3, "2")])])
        p = self.save(p)
        p.set_variables([Variable("Chislo", "integer"), p.variables[1]], ["Count", "List"])
        restored = self.open()
        restored.restore_draft(p.draft(p.source))
        code, _ = restored.assemble(restored.source)
        self.assertIn("udg_List[udg_Chislo]", code)
        self.assertNotIn("udg_Count", code)

    def test_gui_round_trip_and_second_save(self):
        i = self.add()
        self.p.touch(i, description="Пример", initially_off=True)
        p = self.save(self.p)
        self.assertEqual(p.blocks, self.p.blocks)
        self.assertEqual(p.triggers, self.p.triggers)
        self.assertEqual(p.serialize_wtg(), p.wtg_bytes)
        self.assertEqual(p.serialize(p.source), p.wct_bytes)
        code = self.save(p).script
        self.assertEqual(code.count("function InitTrig_Example "), 1)
        self.assertEqual(code.count("call InitTrig_Example()"), 1)
        self.assertEqual(code.count("call ConditionalTriggerExecute(gg_trg_Example)"), 1)
        self.assertIn("call DisableTrigger(gg_trg_Example)", code)
        self.assertIn("if ((GetForLoopIndexA() == 1)) then", code)
        self.assertEqual(code.count("call DoNothing()"), 1)

    def test_edit_existing_and_disable(self):
        i = self.add()
        p = self.save(self.p)
        p.blocks[i][0] = p.catalogue.new(0, "TriggerRegisterTimerEventPeriodic")
        p.touch(i)
        q = self.save(p)
        self.assertIn("call TriggerRegisterTimerEventPeriodic(gg_trg_Example, 2)", q.script)
        self.assertNotIn("ConditionalTriggerExecute", q.script)
        q.touch(i, enabled=False)
        disabled = self.save(q)
        self.assertNotIn("InitTrig_Example", disabled.script)
        disabled.touch(i, enabled=True)
        self.assertIn("InitTrig_Example", self.save(disabled).script)

    def test_jngp_melee_initialization_survives_f9_and_a_missing_initializer(self):
        name = "Иниц. сражения"
        index = self.p.add_gui(name, 1, [Block(0, "MapInitializationEvent"), Block(2, "DoNothing")])
        symbol = self.p.triggers[index].symbol
        legacy = "_" * len(name.encode()) + "u"
        code = self.p.assemble(self.p.source)[0].replace(symbol, legacy)
        # Classic maps can encode the GUI event with a zero custom-text run flag.
        from dataclasses import replace
        self.p.triggers[index] = replace(self.p.triggers[index], run_on_init=False)
        self.p.write(self.p.source, code.encode())
        for script in (code, BASE):
            self.script.write_bytes(script.encode())
            project = self.open()
            rebuilt = project.assemble(project.source)[0]
            self.assertIn(f"trigger gg_trg_{symbol}", rebuilt)
            self.assertEqual(rebuilt.count(f"call InitTrig_{symbol}()"), 1)
            self.assertEqual(rebuilt.count(f"call ConditionalTriggerExecute(gg_trg_{symbol})"), 1)
            self.assertEqual(rebuilt.count("call DoNothing()"), 1)
            self.assertNotIn(legacy, rebuilt)

    def test_conversion_and_restore(self):
        i = self.add()
        for vjass in (False, True):
            p = self.save(self.p)
            source = p.convert(i, vjass)
            self.assertEqual("scope GuiExample" in source, vjass)
            converted = self.save(p)
            self.assertNotIn(i, converted.blocks)
            self.assertEqual(converted.source[i], source)
            self.assertTrue(converted.backup_path.is_file())
            converted.restore_blocks(i)
            self.p = self.save(converted)
            self.assertNotIn(i, self.p.source)
            self.assertEqual(self.p.bodies[i], b"")
            self.assertTrue(self.p.blocks[i])

    def test_draft_preserves_nested_nodes_and_variable_indexes(self):
        i = self.add()
        self.p.variables.append(Variable("Count", "integer", array=1, size=10))
        self.p.blocks[i].append(Block(2, "SetVariable", [
            Argument(1, "Count", index=Argument(3, "2")), Argument(3, "42")]))
        self.p.touch(i)
        draft = json.loads(json.dumps(self.p.draft(self.p.source)))
        p = self.open()
        p.restore_draft(draft)
        self.assertEqual(p.blocks, self.p.blocks)
        q = self.save(p)
        self.assertEqual(q.variables, p.variables)
        self.assertIn("integer array udg_Count", q.script)
        self.assertIn("set udg_Count[2] = 42", q.script)

    def test_missing_param_identifies_block_and_does_not_write(self):
        bad = Block(0, "TriggerRegisterTimerEventPeriodic", [Argument()])
        i = self.p.add_gui("Invalid", 1, [bad])
        with self.assertRaises(BlockError) as caught:
            self.p.assemble(self.p.source)
        self.assertIs(caught.exception.block, bad)
        self.assertEqual(caught.exception.index, i)
        self.assertEqual(self.open().triggers, [])

    def test_newgen_resolves_wts_for_display_only(self):
        from ui.trigger_blocks import argument_text
        arg = Argument(3, "TRIGSTR_015")
        strings = {15: "Текст сообщения"}
        self.assertEqual(argument_text(self.p.catalogue, arg, strings), "Текст сообщения")
        self.assertEqual(arg.value, "TRIGSTR_015")
        self.assertEqual(argument_text(self.p.catalogue, arg, {}), "TRIGSTR_015")
        self.assertEqual(argument_text(self.p.catalogue, Argument(1, arg.value), strings), "TRIGSTR_015")

    def test_custom_script_remains_code_even_when_based_on_string(self):
        call = "call SetPlayerState(Player(0), PLAYER_STATE_RESOURCE_GOLD, 100)"
        i = self.p.add_gui("Custom", 1, [Block(2, "CustomScriptCode", [Argument(3, call)])])
        self.assertIn("\n    " + call + "\n", self.p.generate(i))
        self.assertEqual(Catalogue(DATA).literal(call, "string"), '"' + call + '"')

    def test_cleanup_of_inline_gui_location(self):
        unit = Argument(2, "GetTriggerUnit", Block(3, "GetTriggerUnit"))
        pos = Argument(2, "GetUnitLoc", Block(3, "GetUnitLoc", [unit]))
        i = self.p.add_gui("Move", 1, [Block(2, "SetUnitPositionLoc", [unit, pos])])
        source = self.p.generate(i)
        report = analyse(source)
        self.assertIn("call RemoveLocation(wc3Temp1)", report.code)
        self.assertNotIn("wc3Temp", self.p.generate(i))
        line = next(i for i, s in enumerate(report.code.splitlines()) if "RemoveLocation" in s)
        self.assertEqual(report.origins[line], 2)

    def test_conflict_does_not_write_any_files(self):
        self.add()
        self.script.write_text("outside change")
        with self.assertRaises(ValueError):
            self.p.write(self.p.source, b"discard")
        self.assertEqual(self.script.read_text(), "outside change")
        self.assertEqual(self.open().triggers, [])


class AnalysisTests(unittest.TestCase):
    def run_body(self, body, mode="safe"):
        return analyse("function Check takes nothing returns nothing\n" + body + "\nendfunction\n", mode)

    def test_one_shot_timer_callback_disposes_resource(self):
        source = """function Done takes nothing returns nothing
local timer t = GetExpiredTimer()
call DestroyTimer(t)
endfunction
function Start takes nothing returns nothing
local timer x = CreateTimer()
call TimerStart(x, 0., false, function Done)
call TimerStart(CreateTimer(), 0., false, function Done)
endfunction"""
        self.assertFalse(analyse(source).warnings)
        self.assertEqual(analyse(source).code, source)
        self.assertEqual(len(analyse(source.replace("DestroyTimer", "PauseTimer")).warnings), 2)
        self.assertEqual(len(analyse(source.replace("false", "true")).warnings), 2)

    def test_safe_cleanup_and_report(self):
        code = "local location p = GetUnitLoc(GetTriggerUnit())\ncall SetUnitPositionLoc(GetTriggerUnit(), p)"
        result = self.run_body(code)
        self.assertIn("call RemoveLocation(p)", result.code)
        self.assertIn("set p = null", result.code)
        self.assertEqual(analyse(result.code).code, result.code)
        report = self.run_body(code, "report")
        self.assertTrue(report.warnings)
        self.assertEqual(report.code, self.run_body(code, "off").code)

    def test_escaping_manual_shared_and_already_destroyed_handles(self):
        for body in ("local group g = CreateGroup()\nset udg_Store = g",
                     "local timer t = CreateTimer()\ncall TimerStart(t, 1., false, function Done)",
                     "local rect r = GetPlayableMapRect()",
                     "local force f = GetPlayersAll()",
                     "local group g = CreateGroup()\ncall DestroyGroup(g)",
                     "local group g = CreateGroup()\ncall UserMethod(g)",
                     "local location p = Location(0,0)\nreturn p",
                     "local group g = CreateGroup()\nif cond then\ncall GroupClear(g)\nendif",
                     "local location p = Location(0,0)\nset udg_Copy = p\ncall RemoveLocation(p)",
                     'call BJDebugMsg("Location(0, 0)") // CreateGroup()'):
            with self.subTest(body=body):
                self.assertFalse(self.run_body(body).fixes)

    def test_local_reference_is_dropped_without_destroying_unit(self):
        body = "local unit u = GetTriggerUnit()\nif u == null then\n    return\nendif\ncall ShowUnit(u, true)"
        result = self.run_body(body)
        self.assertEqual(result.code.count("set u = null"), 2)
        self.assertNotIn("RemoveUnit", result.code)
        self.assertEqual(analyse(result.code).code, result.code)
        self.assertFalse(self.run_body("local unit u = GetTriggerUnit()\nset u = null").fixes)

    def test_diagnostics(self):
        funcs, names = symbols("native Test takes integer x returns nothing")
        code = 'function Run takes nothing returns nothing\nlocal integer i\nlocal integer i\ncall Test("bad")\ncall Test()\nset missing = 0\ncall Unknown()\nendfunction'
        self.assertEqual([n for n, _ in check_types(code, funcs, names)], [3, 4, 5, 6, 7])
        self.assertFalse(check_types("call Test(1)", funcs, names))
        self.assertTrue(check_source("if true\n", "jass"))
        self.assertFalse(check_types("method Foo takes nothing returns nothing\nlocal integer i\nendmethod\n"
                                     "method Bar takes nothing returns nothing\nlocal integer i\nendmethod", {}, {}))
