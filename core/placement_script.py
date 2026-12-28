"""Keep World Editor's literal creation calls in sync with classic DOO records."""
from __future__ import annotations

from collections import defaultdict
import math
import re
import struct

from .terrain import Placements, Terrain
from .trigger_project import FUNCTION, TERRAIN_FUNCTIONS, decode, read_wct

# Only look in World Editor placement functions. A trigger may intentionally
# create a second unit at precisely the same position, even during map init.
_EXTRA = "WC3EditorCreatePlacements"
_GENERATOR = re.compile(
    r"Create(?:(?:Units|Buildings)ForPlayer\d+|Neutral(?:Hostile|Passive)(?:Buildings)?"
    r"|Player(?:Units|Buildings)|All(?:Units|Items|Destructables))|" + _EXTRA)
_PLAYER_LOCAL = re.compile(r"\blocal\s+player\s+(\w+)\s*=\s*Player\s*\(\s*(\w+)\s*\)")
_WE_UNIT_LOCALS = re.compile(r"\blocal\s+unit\s+\w+\s+local\s+integer\s+unitID\s+"
                             r"local\s+trigger\s+\w+\s+local\s+real\s+life\b")
_NUMBER = r"[+-]?[ \t]*(?:\d+(?:\.\d*)?|\.\d+)"
_RAW = r"'[^'\r\n]{4}'|0[xX][\da-fA-F]{8}|\d{1,10}"
_CREATE = re.compile(
    rf"(?P<prefix>[ \t]*(?:set\s+(?P<handle>\w+)\s*=\s*|call\s+))"
    rf"(?P<fn>(?P<unit>CreateUnit)|CreateItem|Create(?:Dead)?DestructableZ?)\s*\(\s*"
    rf"(?(unit)(?P<owner>Player\s*\(\s*\w+\s*\)|\w+)\s*,\s*)"
    rf"(?P<raw>{_RAW})\s*,\s*(?P<x>{_NUMBER})\s*,\s*(?P<y>{_NUMBER})"
    rf"(?P<args>(?:\s*,\s*{_NUMBER})*)\s*\)(?P<tail>\s*(?://.*)?)")
_MARKER = re.compile(r"(?m)^[ \t]*// EvialPlacement (\d+) (unit|item)\s*$")
_ORIGIN = re.compile(r"(?m)^[ \t]*// EvialRuntimeOrigin (\d+) (\w{4}) ([-.\d]+) ([-.\d]+) ")
_SECTION = rb"(?ms)^[ \t]*// BEGIN EvialTerrainPlacements\r?\n.*?^[ \t]*// END EvialTerrainPlacements[ \t]*\r?\n?"
_SCHEDULE = re.compile(
    r'(?m)^[ \t]*call\s+(?:Evial(?:Run|Schedule)?TerrainPlacements\s*\(\s*\)'
    r'|ExecuteFunc\s*\(\s*"EvialScheduleTerrainPlacements"\s*\)'
    r'|TimerStart\s*\(\s*CreateTimer\s*\(\s*\)\s*,\s*0\.50?\s*,\s*false\s*,\s*'
    r'function\s+EvialRunTerrainPlacements\s*\))[ \t]*\n')
# These are the setup statements emitted immediately after a creation. Never
# remove arbitrary lines extending to the next creation or to endfunction.
_SETUP = re.compile(
    r"\s*(?:call\s+(?:SetUnit\w+|SetHero\w+|SetResourceAmount|SetDestructable\w+"
    r"|UnitAdd\w+|UnitRemoveAbility|SelectHeroSkill|IssueImmediateOrder\w*|Waygate\w+"
    r"|SetItem\w+|TriggerRegister(?:Unit|Death)Event)\s*\(|set\s+\w+\s*=\s*GetUnitState\s*\()")


def _legacy_header(wct):
    if not wct or b"// BEGIN EvialTerrainPlacements" not in wct:
        return wct, ""
    version, comment, header, _ = read_wct(wct)
    sections = re.findall(_SECTION, header)
    if not version or not sections:
        return wct, ""
    # Keep legacy encodings, the map comment and individual custom scripts intact.
    clean = re.sub(_SECTION, b"", header)
    if clean == b"\0":
        clean = b""
    pos = 5 + len(comment)
    return (wct[:pos] + struct.pack("<I", len(clean)) + clean + wct[pos+4+len(header):],
            decode(b"\n".join(sections)))


def _rawcode(token):
    if token.startswith("'"):
        return token[1:-1]
    value = int(token, 16 if token.lower().startswith("0x") else 10)
    return value.to_bytes(4, "big").decode("latin1") if value <= 0xffffffff else ""


def _real(token):
    return float("".join(token.split()))


def _unit_adjustments(entry, handle, surface, before=None):
    if not handle:
        return []
    result = []
    if before is None or before.z != entry.z or before.xy != entry.xy:
        offset = entry.z - surface(entry, *entry.xy) if surface and entry.z else 0.
        if abs(offset) > .001:
            result.append(f"call SetUnitFlyHeight({handle}, {offset:.4f}, 0.)")
    if entry.scale != (before.scale if before else 1.):
        result.append(f"call SetUnitScale({handle}, {entry.scale:.4f}, {entry.scale:.4f}, {entry.scale:.4f})")
    return result


def _new_calls(entries, kinds, surface, handle):
    lines = []
    for e in entries:
        x, y = e.xy
        if kinds[e.id] == "item":
            lines.append(f"call CreateItem('{e.rawcode}', {x:.4f}, {y:.4f})")
        else:
            lines.append(f"set {handle} = CreateUnit(Player({e.owner}), '{e.rawcode}', "
                         f"{x:.4f}, {y:.4f}, {e.angle % 360:.4f})")
            lines.extend(_unit_adjustments(e, handle, surface))
            for slot, code in e.unit_list()[0]:
                lines.append(f"call UnitAddItemToSlotById({handle}, '{code.decode('ascii')}', {slot})")
    return "\n".join([*lines, f"set {handle} = null", ""])


def synchronize_placements(script, wct, before, after, *, added=None, surface=None,
                           decorations=None, repair=False):
    """Match each original DOO record at most once, including co-located units.

    'added' identifies new objects even when deletion freed their numeric IDs.
    'repair' is for legacy editor archives whose saved DOO already lost the
    deleted rows. Ordinary edits only remove calls matched to a deleted row.
    """
    text = decode(script or b"").replace("\r\n", "\n")
    original = text
    clean_wct, header = _legacy_header(wct)
    legacy = bool(header or "// BEGIN EvialTerrainPlacements" in text
                  or "// EvialPlacement " in text or "// EvialRuntimeOrigin " in text)
    kinds = {}
    origins = {}
    if legacy:
        for source in (text, header):
            kinds.update((int(i), kind) for i, kind in _MARKER.findall(source))
            origins.update((int(i), (raw, float(x), float(y)))
                           for i, raw, x, y in _ORIGIN.findall(source))
        # JassHelper can leave an empty BEGIN/END pair as well as compiled
        # functions. Retire both and the initializer, including old duplicates.
        text = re.sub(_SECTION.decode(), "", text)
        text = FUNCTION.sub(lambda m: "" if m[1] in TERRAIN_FUNCTIONS else m[0], text)
        text = _SCHEDULE.sub("", text)
        text = re.sub(r"(?m)^[ \t]*call SetUnit(?:X|Y|Facing)\([^\n]*\) // EvialUnitTransform \d+\n",
                      "", text)
    kinds.update(added or {})
    current = {e.id: e for e in after if e.rawcode != "sloc"}
    previous = [e for e in before if e.rawcode != "sloc"]
    if not text and not kinds:
        return script, wct
    # Key by type and world coordinate, not just type or creation number.
    # JNGP rounds literals to a tenth of a world unit and writes "- 12.3".
    positions = defaultdict(list)
    for e in previous:
        positions[False, e.rawcode].append((e, e.xy))
        if e.id in origins:
            raw, x, y = origins[e.id]
            positions[False, raw].append((e, (x, y)))
    if decorations:
        old, new = decorations
        decoration_by_id = {e.id: e for e in new}
        for e in old:
            positions[True, e.rawcode].append((e, e.xy))

    used = set()
    matched = set()
    stale = []
    edits = []
    for fn in FUNCTION.finditer(text):
        if not _GENERATOR.fullmatch(fn[1]):
            continue
        lines = fn[0].split("\n")
        player = _PLAYER_LOCAL.search(fn[0])
        template = (fn[1] == _EXTRA or
                    (fn[1] == "CreateAllItems" and re.search(r"\blocal\s+integer\s+itemID\b", fn[0]))
                    or (player and _WE_UNIT_LOCALS.search(fn[0])))
        for index, line in enumerate(lines):
            if line is None:
                continue
            m = _CREATE.fullmatch(line)
            if not m:
                continue
            unit = m["fn"] == "CreateUnit"
            decor = "Destructable" in m["fn"]
            if decor and not decorations:
                continue
            raw = _rawcode(m["raw"])
            xy = (_real(m["x"]), _real(m["y"]))
            candidates = positions[decor, raw]
            tag = re.search(r"// EvialUnitCreation (\d+)", m["tail"])
            ident = re.fullmatch(r"gg_(?:unit|item|dest)_\w{4}_(\d+)", m["handle"] or "")
            tag = tag or ident
            owner = None
            if unit:
                slot = player[2] if player and player[1] == m["owner"] else m["owner"]
                literal = re.fullmatch(r"Player\s*\(\s*(\w+)\s*\)", slot)
                if literal:
                    slot = literal[1]
                owner = int(slot) if slot.isdecimal() else {
                    "PLAYER_NEUTRAL_AGGRESSIVE": 12, "PLAYER_NEUTRAL_PASSIVE": 15}.get(slot)
            # Multiple owners may have a unit of the same type at one point.
            # Prefer the owner when possible, but allow an old owner override.
            old = None
            for candidate, pos in candidates:
                if id(candidate) in used:
                    continue
                if tag:
                    if int(tag[1]) == candidate.id:
                        old = candidate
                        break
                elif math.dist(xy, pos) <= .12:
                    if owner is None or candidate.owner == owner:
                        old = candidate
                        break
                    if old is None:
                        old = candidate
            if old is None:
                if repair and template and not decor and (not unit or
                        (player and player[1] == m["owner"]) or fn[1] == _EXTRA):
                    stale.append((lines, index, m["handle"]))
                continue
            used.add(id(old))
            e = (decoration_by_id if decor else current).get(old.id)
            if not e or (not decor and (e.rawcode != raw or old.id in (added or {}))):
                _remove_creation(lines, index, m["handle"])
                continue
            if not decor:
                matched.add(e.id)
            if e.raw == old.raw and e.id not in origins and "EvialUnitCreation" not in m["tail"]:
                continue
            x, y = e.xy
            args = f"'{e.rawcode}', {x:.6f}, {y:.6f}"
            if unit:
                args = f"Player({e.owner}), {args}, {e.angle % 360:.6f}"
            if decor:
                if m["fn"].endswith("Z"):
                    args += f", {e.z:.6f}"
                args += f", {e.angle % 360:.6f}, {e.scale:.6f}, {e.variation}"
            tail = re.sub(r" *// EvialUnitCreation \d+$", "", m["tail"])
            lines[index] = f'{m["prefix"]}{m["fn"]}({args}){tail}'
            if unit:
                _update_transform(lines, index, e, m["handle"], surface,
                                  None if e.id in origins else old)
        edits.append((fn, lines))

    # A complete surviving set provides evidence this is WE placement data.
    # Do not infer deletion from absent/empty DOO or incomplete custom scripts.
    if repair and matched and current.keys() <= matched | kinds.keys():
        for lines, index, handle in stale:
            _remove_creation(lines, index, handle)
    for fn, lines in reversed(edits):
        text = text[:fn.start()] + "\n".join(line for line in lines if line is not None) + text[fn.end():]
    extra = [e for e in current.values() if e.id in kinds and e.id not in matched]
    if extra:
        main = next((f for f in FUNCTION.finditer(text) if f[1] == "main"), None)
        if not main:
            raise ValueError("В игровом JASS отсутствует main. Размещение нельзя опубликовать.")
        helper = next((f for f in FUNCTION.finditer(text) if f[1] == _EXTRA), None)
        if helper:
            local = re.search(r"(?m)^[ \t]*local\s+unit\s+(\w+)", helper[0])
            if not local:
                raise ValueError("Не удалось определить переменную размещения юнитов.")
            end = helper.start() + helper[0].rfind("endfunction")
            cleanup = re.search(rf"(?m)^[ \t]*set\s+{re.escape(local[1])}\s*=\s*null\s*\Z",
                                text[helper.start():end])
            p = helper.start() + cleanup.start() if cleanup else end
            text = text[:p] + _new_calls(extra, kinds, surface, local[1]) + text[end:]
        else:
            block = (f"function {_EXTRA} takes nothing returns nothing\nlocal unit placed = null\n"
                     + _new_calls(extra, kinds, surface, "placed") + "endfunction\n")
            init = re.search(r"(?m)^[ \t]*(?:call\s+InitBlizzard\s*\(|endfunction\b)", main[0])
            body = main[0][:init.start()] + f"call {_EXTRA}()\n" + main[0][init.start():]
            text = text[:main.start()] + "\n" + block + body + text[main.end():]
    if text == original:
        return script, clean_wct
    return text.encode("utf-8"), clean_wct


def _update_transform(lines, index, entry, handle, surface, before):
    if not handle:
        return
    updates = _unit_adjustments(entry, handle, surface, before)
    # On a second Apply, replace our previous numeric settings. Appending a
    # second scale/height before the first would leave the old value in effect.
    scale = before is None or entry.scale != before.scale
    height = before is None or entry.z != before.z or entry.xy != before.xy
    if not (scale or height):
        return
    for j in range(index+1, len(lines)):
        match = re.fullmatch(
            rf"\s*call\s+SetUnit(Scale|FlyHeight)\s*\(\s*{re.escape(handle)}"
            rf"(?:\s*,\s*{_NUMBER}){{2,3}}\s*\)\s*", lines[j] or "")
        if not match:
            break
        if (match[1] == "Scale" and scale) or (match[1] == "FlyHeight" and height):
            lines[j] = None
    if updates:
        lines[index] += "\n" + "\n".join(updates)


def _remove_creation(lines, index, handle):
    lines[index] = None
    if handle:
        for j in range(index+1, len(lines)):
            line = lines[j]
            if line is None:
                break
            if not line.strip() or line.lstrip().startswith("//"):
                continue
            if not _SETUP.match(line) or not re.search(rf"\b{re.escape(handle)}\b", line):
                break
            lines[j] = None


def repair_legacy_placements(root, *, prune=True):
    """Repair working copies saved by earlier versions of this editor."""
    path = root / "war3map.j"
    wct = root / "war3map.wct"
    units = root / "war3mapUnits.doo"
    if not all(p.is_file() for p in (path, wct, units, root / "war3map.wtg")):
        return {}
    try:
        rows = Placements(units.read_bytes(), True).entries
    except ValueError:
        return {}  # Newer game versions use a different DOO layout.
    original = {"war3map.j": path.read_bytes(), "war3map.wct": wct.read_bytes()}
    script, sources = original.values()
    if not ((prune and b"CreateAllUnits" in script) or b"EvialTerrainPlacements" in script
            or b"EvialTerrainPlacements" in sources):
        return {}
    terrain = root / "war3map.w3e"
    surface = None
    if b"EvialPlacement " in sources and terrain.is_file():
        try:
            ground = Terrain(terrain.read_bytes())
            surface = lambda e, x, y: ground.height_at(x, y)
        except ValueError:
            pass
    result = synchronize_placements(script, sources, rows, rows, surface=surface, repair=prune)
    return {k: data for k, data in zip(original, result) if original[k] != data}
