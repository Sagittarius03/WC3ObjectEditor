"""Build a two-chapter acceptance fixture with the real map, scene and W3N writers.

Run on Windows with PYTHONPATH=. and pass a fresh output directory.
"""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from core.campaign import build_campaign, read_script
from core.director import Campaign, Chapter, dump_project, load_project
from core.mpq import MPQ, open_mpyq_archive
from core.new_map import create_map
from core.scene_timeline import Key
from core.trigger_project import verify_game_script
from core.voice_dialogue import Line, RATE
from core.voice_map import scene_action

HERO = "gg_unit_Hpal_0001"
GUARD = "gg_unit_hfoo_0002"
CHECKER = Path(__file__).resolve().parents[1] / "assets/toolchain/jasshelper"
SCRIPTS = {"common": CHECKER / "common.j", "blizzard": CHECKER / "Blizzard.j"}
GLOBALS = """globals
unit gg_unit_Hpal_0001 = null
unit gg_unit_hfoo_0002 = null
boolean udg_Help = false
trigger gg_trg_March = null
integer udg_Starts = 0
endglobals

function CreateUnitsForPlayer0 takes nothing returns nothing
    set gg_unit_Hpal_0001 = CreateUnit(Player(0), 'Hpal', -500., -120., 0.)
    set gg_unit_hfoo_0002 = CreateUnit(Player(0), 'hfoo', -40., -120., 180.)
endfunction
"""

START = """function ChooseHelp takes nothing returns nothing
    set udg_Help = true
    call DisplayTimedTextToPlayer(Player(0), 0., 0., 3., "Поддержка запрошена.")
endfunction

function CountMarch takes nothing returns nothing
    set udg_Starts = udg_Starts + 1
    call ResetToGameCamera(0.25)
    call DisplayTimedTextToPlayer(Player(0), 0., 0., 10., "Запуск атаки №" + I2S(udg_Starts) + ". Введите -help в чат, чтобы передать флаг во вторую главу.")
endfunction

function StartScene takes nothing returns nothing
"""
END = """
    call TriggerSleepAction(5.0)
    call SetHeroLevel(gg_unit_Hpal_0001, 3, false)
    call TriggerSleepAction(2.0)
    call CustomVictoryBJ(Player(0), true, true)
endfunction

function InitDemo takes nothing returns nothing
    local trigger start = CreateTrigger()
    local trigger chat = CreateTrigger()
    set gg_trg_March = CreateTrigger()
    call TriggerAddAction(gg_trg_March, function CountMarch)
    call TriggerRegisterPlayerChatEvent(chat, Player(0), "-help", true)
    call TriggerAddAction(chat, function ChooseHelp)
    call TriggerRegisterTimerEvent(start, 1.0, false)
    call TriggerAddAction(start, function StartScene)
endfunction
"""

CHECK = """function ShowResult takes nothing returns nothing
    call DisplayTimedTextToPlayer(Player(0), 0., 0., 12., "Уровень героя: " + I2S(GetHeroLevel(gg_unit_Hpal_0001)))
    if udg_Help then
        call DisplayTimedTextToPlayer(Player(0), 0., 0., 12., "Поддержка прибыла.")
        call CreateUnit(Player(0), 'hrif', -200., 100., 0.)
    else
        call DisplayTimedTextToPlayer(Player(0), 0., 0., 12., "Поддержку не вызывали.")
    endif
    call TriggerSleepAction(12.0)
    call CustomVictoryBJ(Player(0), true, true)
endfunction

function InitDemo takes nothing returns nothing
    local trigger start = CreateTrigger()
    call TriggerRegisterTimerEvent(start, 1.0, false)
    call TriggerAddAction(start, function ShowResult)
endfunction
"""


def gates(chapter):
    chapter.steps = [
        dict(action="signal", trigger="gg_trg_March"),
        dict(action="recruit", squad="Дозор", unit="hfoo", player=1, count=4, x=-580, y=200),
        dict(action="guard", squad="Дозор"),
        dict(action="wait", ms=2000),
        dict(action="attack", squad="Дозор", x=580, y=200),
        dict(action="wait", ms=6000),
        dict(action="retreat", squad="Дозор"),
    ]
    chapter.waves = [
        [str(t), "1", "hrif", "2", "-620", str(y), "attack", "600", str(y)]
        for t, y in [(3000, 380), (5000, -360)]
    ]
    lines = [
        Line({"silent": True, "role": role}, Path("silent.wav"), 4 * RATE, 0, text)
        for role, text in [
            ("Командир", "Дозор готов? Нажмите Esc для пропуска сцены."),
            ("Страж", "Готов. Две волны подкрепления идут за нами."),
        ]
    ]
    code, files = scene_action(
        lines,
        {"Командир": (HERO, ""), "Страж": (GUARD, "stand")},
        "Scene_Gates",
        keys=[
            Key(0, "move", "Командир", x=-180, y=-120),
            Key(100, "frame", x=-200, y=-120, distance=1050, smooth=True, duration=1000),
        ],
        looks=[(GUARD, "head"), (HERO, "body")],
        triggers=["gg_trg_March"],
        steps=chapter.steps,
        waves=chapter.waves,
        skip=True,
    )
    assert not files
    return START + code + END


def verify(root, data):
    local = root / "war3map.j"
    local.write_bytes(data)
    verify_game_script(root, CHECKER / "pjass.exe", SCRIPTS)
    return local


def build_example(root):
    if not (CHECKER / "pjass.exe").is_file() or not all(p.is_file() for p in SCRIPTS.values()):
        raise FileNotFoundError("Для проверки примера нужны pJass, common.j и Blizzard.j.")
    root.mkdir(parents=True, exist_ok=False)
    project = root / "GateWatch.json"
    output = root / "GateWatch.w3n"
    chapters = [Chapter("Отдельная карта")]
    campaign = Campaign("Дозор у ворот", variables={"udg_Help": "boolean"}, locked=True)
    originals = []
    with TemporaryDirectory(dir=root) as temp:
        work = Path(temp)
        for i, name in enumerate(["Gates", "Arrival"]):
            path = root / (name + ".w3x")
            chapter = Chapter(("Дозор", "Прибытие")[i], path, heroes={"Командир": HERO})
            if i:
                chapter.ai_start_ms = 2500
                chapter.steps = [
                    dict(action="recruit", squad="Патруль", player=1, unit="hfoo", count=2, x=100, y=200),
                    dict(action="patrol", squad="Патруль", x=400, y=600),
                    dict(action="wait", ms=8000),
                    dict(action="stop", squad="Патруль"),
                ]
            chapters.append(chapter)
            create_map(path, name, "L", 32, 32)
            member, script = read_script(path)
            script = script.replace("globals\nendglobals", GLOBALS, 1)
            script = script.replace(
                "function main ", (CHECK if i else gates(chapter)) + "\nfunction main ", 1
            )
            script = script.replace(
                "    call InitGlobals()", "    call CreateUnitsForPlayer0()\n    call InitGlobals()"
            )
            script = script.replace(
                "    call InitCustomTriggers()",
                "    call InitCustomTriggers()\n    call InitDemo()",
            )
            source = verify(work, script.encode("utf8"))
            if not MPQ(path).add(source, member, verbose=False):
                raise RuntimeError(f"Не удалось записать {path}")
            originals.append(path.read_bytes())
        project.write_text(dump_project(chapters, root, campaign), encoding="utf8")
        loaded, options = load_project(project, with_campaign=True)
        assert loaded == chapters and options == campaign
        warnings = build_campaign(loaded, options, output, print)
        assert [c.path.read_bytes() for c in chapters[1:]] == originals
        with open_mpyq_archive(output) as archive:
            for chapter in chapters[1:]:
                copy = work / chapter.path.name
                copy.write_bytes(archive.read_file(copy.name))
                payload = read_script(copy)[1].encode("latin1")
                verify(work, payload)
                if copy.stem == "Gates":
                    assert payload.count(b"call ConditionalTriggerExecute(gg_trg_March)") == 1
                    assert payload.index(b"DestroyTrigger(evEscape)") < payload.index(
                        b"CreateGroup()"
                    )
                    assert payload.count(b"CreateGroup()") == 1
                    assert b"StoreUnit(" in payload and b"StoreBoolean(" in payload
                    assert b'SetNextLevelBJ("Arrival.w3x")' in payload
                else:
                    assert payload.count(b"call EvialChapterAIInit()") == 1
                    assert b"TriggerRegisterTimerEvent(t, 2.500, false)" in payload
                    assert b'GroupPointOrder(evSquad1, "patrol", 400.0, 600.0)' in payload
                    assert b'GroupImmediateOrder(evSquad1, "stop")' in payload
                    assert b"RestoreUnit(" in payload and b"GetStoredBoolean(" in payload
    print(output, warnings, "pJass OK (2 source maps, 2 packed maps)")


if __name__ == "__main__":
    build_example(Path(sys.argv[1]).resolve())
