"""Player slots and the standard World Editor JASS setup."""
import re
import struct

from core.map_to_db import WtsResolver, parse_w3i
from core.trigger_project import FUNCTION


def slot_limit(info):
    version = info.get("format_version") or 25
    return 24 if version >= 28 or (version >= 27 and (info.get("game_minor") or 0) >= 29) else 12


_RACES = ("RANDOM", "HUMAN", "ORC", "UNDEAD", "NIGHTELF")
_CONTROLS = ("NONE", "USER", "COMPUTER", "NEUTRAL", "RESCUABLE")
_FIXED_SETTINGS = 1 << 5
_SETUP = {
    "InitCustomPlayerSlots": {
        "SetPlayerStartLocation", "ForcePlayerStartLocation", "SetPlayerColor",
        "SetPlayerRacePreference", "SetPlayerRaceSelectable", "SetPlayerController",
    },
    "InitCustomTeams": {
        "SetPlayerTeam", "SetPlayerState", "SetPlayerAllianceStateAllyBJ",
        "SetPlayerAllianceStateVisionBJ", "SetPlayerAllianceStateControlBJ",
        "SetPlayerAllianceStateFullControlBJ",
    },
    "InitAllyPriorities": {"SetStartLocPrioCount", "SetStartLocPrio"},
}
_CONFIG = {"SetPlayers", "SetTeams", "SetGamePlacement", "DefineStartLocation",
           "SetPlayerSlotAvailable", "InitGenericPlayerSlots", *_SETUP}


def _player_calls(scenario):
    players = [p for p in scenario["players"] if p["type"]]
    flags = scenario["info"]["flags"]
    if not players or any(p["race"] not in range(len(_RACES))
                          or p["type"] not in range(len(_CONTROLS)) for p in players):
        return None
    teams = scenario["forces"] if flags & 64 else []
    indices = {p["internal"]: i for i, p in enumerate(players)}
    groups = []
    assigned = set()
    for team in teams:
        members = [s for s in indices if s not in assigned and team["player_mask"] & (1 << s)]
        if members:
            groups.append((members, team["flags"]))
            assigned.update(members)
    if teams:
        groups.extend(([slot], 0) for slot in indices if slot not in assigned)
    calls = {name: [] for name in _SETUP}
    slots = calls["InitCustomPlayerSlots"]
    allies = calls["InitAllyPriorities"]
    placement = "USE_MAP_SETTINGS" if flags & 2 else "TEAMS_TOGETHER"
    config = [f"SetPlayers({len(players)})", f"SetTeams({len(groups) or len(players)})",
              f"SetGamePlacement(MAP_PLACEMENT_{placement})"]
    available = []
    for i, p in enumerate(players):
        slot = p["internal"]
        player = f"Player({slot})"
        control = "MAP_CONTROL_" + _CONTROLS[p["type"]]
        config.append(f"DefineStartLocation({i}, {p['start_x']:.4f}, {p['start_y']:.4f})")
        slots.append(f"SetPlayerStartLocation({player}, {i})")
        if p["fixed_start"] & 1:
            slots.append(f"ForcePlayerStartLocation({player}, {i})")
        selectable = "false" if flags & 32 and p["race"] else "true"
        slots.extend([f"SetPlayerColor({player}, ConvertPlayerColor({slot}))",
                      f"SetPlayerRacePreference({player}, RACE_PREF_{_RACES[p['race']]})",
                      f"SetPlayerRaceSelectable({player}, {selectable})",
                      f"SetPlayerController({player}, {control})"])
        available.append(f"SetPlayerSlotAvailable({player}, {control})")
        targets = [(index, "HIGH" if p["ally_high"] & (1 << other) else "LOW")
                   for other, index in indices.items()
                   if other != slot and (p["ally_high"] | p["ally_low"]) & (1 << other)]
        if targets:
            allies.append(f"SetStartLocPrioCount({i}, {len(targets)})")
            for j, (target, priority) in enumerate(targets):
                allies.append(f"SetStartLocPrio({i}, {j}, {target}, MAP_LOC_PRIO_{priority})")
    config.append("InitCustomPlayerSlots()")
    if groups:
        config.append("InitCustomTeams()")
        team_calls = calls["InitCustomTeams"]
        for index, (members, rules) in enumerate(groups):
            for slot in members:
                team_calls.append(f"SetPlayerTeam(Player({slot}), {index})")
                if rules & 2:
                    team_calls.append(f"SetPlayerState(Player({slot}), PLAYER_STATE_ALLIED_VICTORY, 1)")
                for other in members:
                    if other == slot:
                        continue
                    for bit, kind in ((1, "Ally"), (8, "Vision"), (16, "Control"), (32, "FullControl")):
                        if rules & bit:
                            team_calls.append(
                                f"SetPlayerAllianceState{kind}BJ(Player({slot}), Player({other}), true)")
    else:
        config.extend([*available, "InitGenericPlayerSlots()"])
    if allies:
        config.append("InitAllyPriorities()")
    calls["config"] = config
    return calls


def update_scenario_script(script, scenario):
    """Return None for hand-written/dynamic setups. Never replace their logic."""
    calls = _player_calls(scenario)
    if not calls:
        return None
    # The generated calls are ASCII. Preserve other bytes, including legacy encodings.
    text = script.decode("latin1")
    functions = {m[1]: m for m in FUNCTION.finditer(text) if m[1] in calls}
    if not {"config", "InitCustomPlayerSlots"} <= functions.keys():
        return None
    newline = "\r\n" if "\r\n" in text else "\n"
    changes, missing = [], []
    for name, lines in calls.items():
        block = "".join(f"    call {line}{newline}" for line in lines)
        if name not in functions:
            if block:
                missing.append(f"function {name} takes nothing returns nothing{newline}"
                               f"{block}endfunction{newline}")
            continue
        match = functions[name]
        start = text.index("\n", text.index("function", match.start())) + 1
        end = text.rindex("\n", start - 1, match.end()) + 1
        keep = []
        found = set()
        for line in re.findall(r"[^\n]*\n", text[start:end]):
            if not line.strip() or line.lstrip().startswith("//"):
                keep.append(line)
                continue
            call = re.fullmatch(r"\s*call\s+(\w+)\s*\((.*)\)\s*(?://.*)?", line.strip())
            if not call:
                return None
            if name == "config" and call[1] in ("SetMapName", "SetMapDescription"):
                keep.append(line)
                continue
            if call[1] not in _SETUP.get(name, _CONFIG):
                return None
            if call[1] == "SetPlayerState" and "PLAYER_STATE_ALLIED_VICTORY" not in call[2]:
                return None
            # Only literals and standard constants belong to generated setup.
            literal = (r"(?:Player|ConvertPlayerColor)\s*\(\s*\d+\s*\)|"
                       r"[+-]?\s*(?:\d+(?:\.\d*)?|\.\d+)|true|false|"
                       r"(?:MAP_CONTROL|RACE_PREF|MAP_LOC_PRIO|MAP_PLACEMENT)_[A-Z_]+|"
                       r"PLAYER_STATE_ALLIED_VICTORY")
            if call[2].strip() and not all(re.fullmatch(literal, arg.strip()) for arg in call[2].split(",")):
                return None
            found.add(call[1])
        if name == "config" and not {"SetPlayers", "InitCustomPlayerSlots"} <= found:
            return None
        changes.append((start, end, "".join(keep) + block))
    if missing:
        pos = text.index("function", functions["config"].start())
        changes.append((pos, pos, "".join(missing)))
    for start, end, replacement in sorted(changes, reverse=True):
        text = text[:start] + replacement + text[end:]
    return text.encode("latin1")


def classic_test_setup(w3i, script):
    """Prepare a single-player -loadfile lobby without changing the saved scenario."""
    scenario = parse_w3i(w3i, WtsResolver())
    info = scenario["info"]
    slots = [p for p in scenario["players"] if p["type"] in (1, 2)]
    humans = sorted((p for p in slots if p["type"] == 1), key=lambda p: p["internal"])
    if (not humans or len(slots) < 3 or scenario["flags_offset"] is None
            or info["flags"] & _FIXED_SETTINGS):
        return w3i, script

    # Classic otherwise opens only one computer and leaves later slots empty,
    # even for MAP_CONTROL_COMPUTER. Standard melee can also have an all-human
    # lobby. Give its other starts to the AI for the local test only.
    melee = re.search(rb"(?m)^[ \t]*call\s+MeleeStartingUnits\s*\(\s*\)", script)
    if not melee and len(slots) == len(humans):
        return w3i, script
    info["flags"] |= _FIXED_SETTINGS
    if melee:
        for p in humans[1:]:
            p["type"] = 2
        for p in slots:
            p["fixed_start"] |= 1
    updated = update_scenario_script(script, scenario)
    if updated is None:
        # Respect custom scripts that manage their own lobby.
        return w3i, script

    # Patch numeric fields only. Keep TRIGSTR references, unknown data and
    # the original encoding of every other W3I field intact.
    data = bytearray(w3i)
    struct.pack_into("<I", data, scenario["flags_offset"], info["flags"])
    for offset, p in zip(scenario["player_offsets"], scenario["players"]):
        struct.pack_into("<III", data, offset + 4, p["type"], p["race"], p["fixed_start"])
    return bytes(data), updated
