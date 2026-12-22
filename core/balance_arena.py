"""Standalone classic arena template. Never write into the source map or its work tree."""

from math import ceil, sqrt
from pathlib import Path
from shutil import copyfileobj
from struct import pack
from tempfile import TemporaryDirectory

from core.db_to_map import OBJECT_KINDS, build_files
from core.mpq_writer import write_mpq
from core.terrain import Placements
from core.trigger_project import verify_game_script

TITLE = b"Balance Arena\0"
FLAGS = 0x60  # fixed player settings and custom forces
SLOTS = ((b"Observer", 0, -2048), (b"Team A", -512, 0), (b"Team B", 512, 0))


def template():
    # W3I v25, 128 x 128 flat Lordaeron Summer, no melee victory triggers.
    info = bytearray(pack("<3I", 25, 1, 6059) + TITLE + b"Object Editor\0\0\0")
    info += pack(
        "<8f4i3I",
        -7168,
        -7168,
        7168,
        7168,
        -7168,
        7168,
        7168,
        -7168,
        8,
        8,
        8,
        8,
        112,
        112,
        FLAGS,
    )
    info += b"L" + pack("<i", -1) + bytes(12) + bytes(25) + b"L" + bytes([255] * 4)
    empty = pack("<4sIII", b"W3do", 8, 11, 0)
    units = Placements(empty, True)
    info += pack("<I", 3)
    for i, (name, x, y) in enumerate(SLOTS):
        info += (
            pack("<4I", i, 2 if i else 1, 1, 1)
            + name
            + b"\0"
            + pack("<ffII", x, y, 0, 0)
        )
        units.add("sloc", x, y, 0, 0, 1, i)
    info += pack("<I", 3)
    for i, (name, _, _) in enumerate(SLOTS):
        info += pack("<II", 0, 1 << i) + name + b"\0"
    info += bytes(16)
    terrain = (
        pack("<4sIcII", b"W3E!", 11, b"L", 0, 3)
        + b"LdrtLdroLgrs"
        + pack("<I", 2)
        + b"CLdiCLgr"
        + pack("<IIff", 129, 129, -8192, -8192)
        + pack("<HHBBB", 8192, 8192, 2, 0, 2) * 129**2
    )
    return {
        "war3map.w3i": info,
        "war3map.w3e": terrain,
        "war3map.doo": empty + bytes(8),
        "war3mapUnits.doo": units.encode(),
        "war3map.shd": bytes(512**2),
        "war3map.wpm": pack("<4sIII", b"MP3W", 0, 512, 512) + bytes(512**2),
    }


SCRIPT = r"""
globals
    group red = CreateGroup()
    group blue = CreateGroup()
    unit goal = null
    integer ticks = -2
endglobals

function Prepare takes unit u, group g returns nothing
    call PauseUnit(u,true)
    call GroupAddUnit(g,u)
endfunction

function AddSummon takes nothing returns nothing
    if GetOwningPlayer(GetSummonedUnit()) == Player(1) then
        call GroupAddUnit(red,GetSummonedUnit())
    elseif GetOwningPlayer(GetSummonedUnit()) == Player(2) then
        call GroupAddUnit(blue,GetSummonedUnit())
    endif
endfunction

function CheckUnit takes nothing returns nothing
    local unit u = GetEnumUnit()
    if GetWidgetLife(u) <= 0.405 or GetUnitTypeId(u) == 0 then
        call GroupRemoveUnit(red,u)
        call GroupRemoveUnit(blue,u)
    elseif ticks == 1 then
        call PauseUnit(u,false)
    endif
    set u = null
endfunction

function Fight takes nothing returns nothing
    local unit u = GetEnumUnit()
    if GetUnitCurrentOrder(u) == 0 and not IsUnitType(u,UNIT_TYPE_STRUCTURE) then
        call IssuePointOrder(u,"attack",GetUnitX(goal),GetUnitY(goal))
    endif
    set u = null
endfunction

function Tick takes nothing returns nothing
    local unit a
    local unit b
    set ticks = ticks + 1
    if ticks <= 0 then
        return
    endif
    call ForGroup(red,function CheckUnit)
    call ForGroup(blue,function CheckUnit)
    set a = FirstOfGroup(red)
    set b = FirstOfGroup(blue)
    if a == null or b == null or ticks > 301 then
        if (a == null and b == null) or (a != null and b != null) then
            call DisplayTimedTextToPlayer(Player(0),0,0,600,"Ничья")
        elseif b == null then
            call DisplayTimedTextToPlayer(Player(0),0,0,600,"Победа фракции A")
        else
            call DisplayTimedTextToPlayer(Player(0),0,0,600,"Победа фракции B")
        endif
        call DestroyTimer(GetExpiredTimer())
        call PauseAllUnitsBJ(true)
    else
        set goal = b
        call ForGroup(red,function Fight)
        set goal = a
        call ForGroup(blue,function Fight)
    endif
    set a = null
    set b = null
endfunction

function main takes nothing returns nothing
    local unit u
    local trigger summons = CreateTrigger()
    call SetCameraBounds(-7168,-7168,7168,7168,-7168,7168,7168,-7168)
    call SetDayNightModels("Environment\\DNC\\DNCLordaeron\\DNCLordaeronTerrain\\DNCLordaeronTerrain.mdl","Environment\\DNC\\DNCLordaeron\\DNCLordaeronUnit\\DNCLordaeronUnit.mdl")
    call InitBlizzard()
    call TriggerRegisterPlayerUnitEvent(summons,Player(1),EVENT_PLAYER_UNIT_SUMMON,null)
    call TriggerRegisterPlayerUnitEvent(summons,Player(2),EVENT_PLAYER_UNIT_SUMMON,null)
    call TriggerAddAction(summons,function AddSummon)
    call FogEnable(false)
    call FogMaskEnable(false)
    call SetPlayerColor(Player(0),ConvertPlayerColor(2))
    call SetPlayerColor(Player(1),ConvertPlayerColor(0))
    call SetPlayerColor(Player(2),ConvertPlayerColor(1))
    call SetPlayerAlliance(Player(1),Player(2),ALLIANCE_PASSIVE,false)
    call SetPlayerAlliance(Player(2),Player(1),ALLIANCE_PASSIVE,false)
    call SetCameraPosition(0,0)
    call SetCameraField(CAMERA_FIELD_TARGET_DISTANCE,2600,0)
    // SPAWN
    set u = null
    call DisplayTimedTextToPlayer(Player(0),0,0,3,"Бой начнётся через 3 секунды")
    call TimerStart(CreateTimer(),1,true,function Tick)
endfunction

function config takes nothing returns nothing
    call SetMapName("Balance Arena")
    call SetMapDescription("Observer")
    call SetPlayers(3)
    call SetTeams(3)
    call SetGamePlacement(MAP_PLACEMENT_USE_MAP_SETTINGS)
    // SLOTS
endfunction
"""


def rawcode(oid):
    return str(int.from_bytes(oid.encode("ascii"), "big", signed=True))


def script(teams, distance):
    slots, spawn = [], []
    for i, (_, x, y) in enumerate(SLOTS):
        controller = "COMPUTER" if i else "USER"
        slots.extend(
            [
                f"call DefineStartLocation({i},{x},{y})",
                f"call SetPlayerStartLocation(Player({i}),{i})",
                f"call ForcePlayerStartLocation(Player({i}),{i})",
                f"call SetPlayerTeam(Player({i}),{i})",
                f"call SetPlayerController(Player({i}),MAP_CONTROL_{controller})",
            ]
        )
    for i, team in enumerate(teams):
        count = sum(u.entry.count for u in team)
        if not 1 <= count <= 512:
            raise ValueError("Для арены выберите от 1 до 512 объектов на сторону.")
        rows = min(32, ceil(sqrt(count * 2)))
        x = distance // 2
        group = "blue" if i else "red"
        for building, step in ((False, 128), (True, 384)):
            objects = [
                u for u in team if u.building == building for _ in range(u.entry.count)
            ]
            for k, u in enumerate(objects):
                col, row = divmod(k, rows)
                width = min(rows, len(objects) - col * rows)
                px = (x + col * step) * (1 if i else -1)
                py = (2 * row - width + 1) * step // 2
                if abs(px) > 6900 or abs(py) > 6900:
                    raise ValueError(
                        "Для такой расстановки уменьшите расстояние или число зданий."
                    )
                spawn.append(
                    f"set u = CreateUnit(Player({i + 1}),{rawcode(u.entry.oid)},{px},{py},{180 * i})"
                )
                if u.entry.hero:
                    spawn.append(f"call SetHeroLevel(u,{u.entry.level},false)")
                    spawn.append("call SuspendHeroXP(u,true)")
                    spawn.extend(
                        f"call SelectHeroSkill(u,{rawcode(skill)})"
                        for skill in u.skills
                    )
                spawn.extend(
                    [
                        "call SetUnitState(u,UNIT_STATE_MANA,GetUnitState(u,UNIT_STATE_MAX_MANA))",
                        f"call Prepare(u,{group})",
                    ]
                )
            if objects:
                x += ceil(len(objects) / rows) * step + 192
    return SCRIPT.replace("// SLOTS", "\n    ".join(slots)).replace(
        "// SPAWN", "\n    ".join(spawn)
    )


def build_arena(session, teams, distance, output, helper="", scripts=None):
    payload = script(teams, distance)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="arena_", dir=output.parent) as temp:
        stage = Path(temp)
        root = stage / "arena"
        root.mkdir()
        for name, data in template().items():
            (root / name).write_bytes(data)
        (root / "war3map.j").write_text(payload, encoding="utf-8")
        verify_game_script(root, helper, scripts or {})
        build_files(session.db_path, root, only=set(OBJECT_KINDS))
        files = [(p.name, p) for p in root.iterdir()]
        # Preserve imported art and object profiles, never the source scenario or its triggers.
        for path in session.extracted_dir.rglob("*"):
            if not path.is_file():
                continue
            name = path.relative_to(session.extracted_dir).as_posix()
            if name.lower().startswith(
                ("terrainart/", "war3mapmap.", "war3mappreview.")
            ):
                continue
            if (
                name.lower() in ("war3mapmisc.txt", "war3mapskin.txt", "war3map.wts")
                or path.suffix.lower()
                in {
                    ".mdx",
                    ".mdl",
                    ".tga",
                    ".blp",
                    ".dds",
                    ".wav",
                    ".mp3",
                    ".slk",
                    ".fdf",
                    ".toc",
                }
                or (name.lower().startswith("units/") and path.suffix.lower() == ".txt")
            ):
                files.append((name, path))
        archive = write_mpq(files, stage / "arena.mpq")
        result = stage / "arena.w3x"
        with result.open("wb") as dest, archive.open("rb") as src:
            dest.write(
                (b"HM3W" + bytes(4) + TITLE + pack("<II", FLAGS, 3)).ljust(512, b"\0")
            )
            copyfileobj(src, dest)
        result.replace(output)
    return output
