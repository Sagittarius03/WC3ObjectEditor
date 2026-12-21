"""PortalSystem — one editable WCT trigger and its Classic runtime counterpart."""
import hashlib
import json
import math
import re
import struct

from core.trigger_project import argument_counts, read_wct, read_wtg

FILE = "PortalSystem.json"
NAME = "PortalSystem"
GLOBALS = """hashtable PortalSystem_Data = null
integer PortalSystem_Tick = 0"""
# Portal bindings are delayed until the terrain placement timer has run.
# No group or location handles are retained between scans.
COMMON = """function PortalSystem_Find takes integer kind, real x, real y returns unit
    local group g = CreateGroup()
    local unit u
    local unit best = null
    local real d = 4097.
    local real dx
    local real dy
    call GroupEnumUnitsInRange(g, x, y, 64., null)
    loop
        set u = FirstOfGroup(g)
        exitwhen u == null
        call GroupRemoveUnit(g, u)
        if GetUnitTypeId(u) == kind then
            set dx = GetUnitX(u) - x
            set dy = GetUnitY(u) - y
            if dx*dx + dy*dy < d then
                set d = dx*dx + dy*dy
                set best = u
            endif
        endif
    endloop
    call DestroyGroup(g)
    set g = null
    return best
endfunction

function PortalSystem_Order takes nothing returns nothing
    local unit u = GetTriggerUnit()
    local integer id = GetHandleId(u)
    if GetIssuedOrderId() == 851971 and GetOrderTargetUnit() != null and GetUnitAbilityLevel(GetOrderTargetUnit(), 'Awrp') > 0 then
        call SaveInteger(PortalSystem_Data, id, 1, GetHandleId(GetOrderTargetUnit()))
    else
        call RemoveSavedInteger(PortalSystem_Data, id, 1)
    endif
    set u = null
endfunction

function PortalSystem_Scan takes integer route, real radius, integer delay, integer cooldown, boolean ordered, boolean ally, boolean hero, boolean facing, string incoming, string outgoing, real x, real y, boolean moving returns nothing
    local hashtable h = PortalSystem_Data
    local unit gate = LoadUnitHandle(h, 0, route)
    local unit goal = LoadUnitHandle(h, -1, route)
    local unit u
    local integer id
    local group g
    local integer tick = PortalSystem_Tick
    if GetWidgetLife(gate) > 0.405 and (not moving or GetWidgetLife(goal) > 0.405) then
        if moving then
            set x = GetUnitX(goal)
            set y = GetUnitY(goal)
        endif
        set g = CreateGroup()
        call GroupEnumUnitsInRange(g, GetUnitX(gate), GetUnitY(gate), radius, null)
        loop
            set u = FirstOfGroup(g)
            exitwhen u == null
            call GroupRemoveUnit(g, u)
            set id = GetHandleId(u)
            if u != gate and u != goal and GetWidgetLife(u) > 0.405 and not IsUnitType(u, UNIT_TYPE_STRUCTURE) and GetUnitAbilityLevel(u, 'Awrp') == 0 and (not hero or IsUnitType(u, UNIT_TYPE_HERO)) and (not ally or IsUnitAlly(u, GetOwningPlayer(gate))) then
                if LoadInteger(h, id, 3) > 0 and LoadInteger(h, id, 3) >= tick - 1 then
                    call SaveInteger(h, id, 3, tick)
                elseif tick >= LoadInteger(h, id, 4) and (not ordered or LoadInteger(h, id, 1) == GetHandleId(gate)) then
                    if LoadInteger(h, id, 5) != route or LoadInteger(h, id, 6) < tick - 1 then
                        call SaveInteger(h, id, 5, route)
                        call SaveInteger(h, id, 7, tick + delay)
                    endif
                    call SaveInteger(h, id, 6, tick)
                    if tick >= LoadInteger(h, id, 7) then
                        call SaveInteger(h, id, 4, tick + cooldown)
                        call SaveInteger(h, id, 3, tick)
                        call RemoveSavedInteger(h, id, 1)
                        if incoming != "" then
                            call DestroyEffect(AddSpecialEffect(incoming, GetUnitX(u), GetUnitY(u)))
                        endif
                        call SetUnitPosition(u, x, y)
                        if not facing and moving then
                            call SetUnitFacing(u, GetUnitFacing(goal))
                        endif
                        if outgoing != "" then
                            call DestroyEffect(AddSpecialEffect(outgoing, GetUnitX(u), GetUnitY(u)))
                        endif
                    endif
                endif
            endif
        endloop
        call DestroyGroup(g)
    endif
    set h = null
    set g = null
    set gate = null
    set goal = null
endfunction
"""


def read_config(data):
    if not data:
        return {"auto": True, "rules": {}}
    config = json.loads(data)
    if (not isinstance(config, dict) or not isinstance(config.get("auto"), bool)
            or not isinstance(config.get("rules"), dict)):
        raise ValueError("Некорректный файл PortalSystem.json")
    for key, rule in config["rules"].items():
        if not key.isdecimal() or not isinstance(rule, dict) or rule.get("kind") not in (
                "unit", "mark", "region", "point") or "target" not in rule:
            raise ValueError("Повреждено назначение портала")
    return config


def abilities(db, raw):
    return [v.strip() for v in str(db.effective_value("unit", raw, "uabi") or "").split(",")
            if v.strip() not in ("", "-", "_")]


def destination(rule, units, regions, marks):
    kind, target = rule["kind"], rule["target"]
    if kind == "unit":
        return units[int(target)].xy
    if kind == "region":
        region = next((r for r in regions if r.region_id == target), None)
        if region is None:
            raise ValueError("Область портала удалена")
        return (region.left + region.right)/2, (region.bottom + region.top)/2
    if kind == "mark":
        mark = next((m for m in marks.values() if m.get("uid") == target), rule)
        return mark["x"], mark["y"]
    return rule["x"], rule["y"]


def generate(rules, entries, regions, marks):
    units = {e.id: e for e in entries}
    routes = {int(k): v for k, v in rules.items()}
    for key, rule in list(routes.items()):
        if rule.get("both") and rule["kind"] == "unit":
            routes.setdefault(int(rule["target"]), dict(rule, target=key))

    def find(key):
        e = units[key]
        if not re.fullmatch(r"[A-Za-z0-9_]{4}", e.rawcode):
            raise ValueError("Недопустимый код юнита")
        return f"PortalSystem_Find('{e.rawcode}', {real(e.xy[0])}, {real(e.xy[1])})"

    def real(value):
        if not math.isfinite(value):
            raise ValueError("Некорректные координаты портала")
        return f"{value:.4f}"

    def effect(value):
        if not re.fullmatch(r'[\w .\\/()-]*', value):
            raise ValueError("Проверьте путь к эффекту портала")
        return '"' + value.replace('\\', '\\\\') + '"'

    bind, scan = [], []
    for i, (key, rule) in enumerate(sorted(routes.items()), 1):
        moving = rule["kind"] == "unit"
        x, y = destination(rule, units, regions, marks)
        bind.extend([f"    call SaveUnitHandle(h, 0, {i}, {find(key)})",
                     f"    call WaygateActivate(LoadUnitHandle(h, 0, {i}), false)"])
        if moving:
            bind.append(f"    call SaveUnitHandle(h, -1, {i}, {find(int(rule['target']))})")
        args = [str(i), real(rule["radius"]), str(round(10*rule["delay"])),
                str(max(1, round(10*rule["cooldown"]))),
                *(str(bool(rule[k])).lower() for k in ("ordered", "ally", "hero", "facing")),
                effect(rule["incoming"]), effect(rule["outgoing"]), real(x), real(y), str(moving).lower()]
        scan.append("    call PortalSystem_Scan(" + ", ".join(args) + ")")
    return COMMON + f"""
function PortalSystem_Update takes nothing returns nothing
    set PortalSystem_Tick = PortalSystem_Tick + 1
{chr(10).join(scan)}
endfunction

function PortalSystem_Bind takes nothing returns nothing
    local hashtable h = PortalSystem_Data
    local trigger t = CreateTrigger()
    call DestroyTimer(GetExpiredTimer())
{chr(10).join(bind)}
    call TriggerRegisterAnyUnitEventBJ(t, EVENT_PLAYER_UNIT_ISSUED_TARGET_ORDER)
    call TriggerRegisterAnyUnitEventBJ(t, EVENT_PLAYER_UNIT_ISSUED_POINT_ORDER)
    call TriggerRegisterAnyUnitEventBJ(t, EVENT_PLAYER_UNIT_ISSUED_ORDER)
    call TriggerAddAction(t, function PortalSystem_Order)
    call TimerStart(CreateTimer(), 0.10, true, function PortalSystem_Update)
    set t = null
    set h = null
endfunction

function InitTrig_PortalSystem takes nothing returns nothing
    set PortalSystem_Data = InitHashtable()
    call TimerStart(CreateTimer(), 0.75, false, function PortalSystem_Bind)
endfunction
"""


def update(config, entries, regions, marks, script, wtg, wct, trigger_data):
    """Preserve unrelated records byte for byte, including non-UTF8 WCT bodies."""
    if not config["auto"]:
        return {FILE: json.dumps(config).encode()}
    if not all((script, wtg, wct)):
        raise ValueError("Для PortalSystem нужны исходники WTG, WCT и игровой JASS")
    folders, triggers, records, raw, variables, *_ = read_wtg(wtg, argument_counts(trigger_data))
    version, comment, header, bodies = read_wct(wct)
    if len(bodies) != len(raw):
        raise ValueError("Число записей WTG и WCT различается")
    index = next((i for i, t in enumerate(triggers) if t.name.casefold() == NAME.casefold()), None)
    previous = bodies[index].rstrip(b"\0").replace(b"\r\n", b"\n") if index is not None else b""
    if index is not None and hashlib.sha256(previous).hexdigest() != config.get("hash"):
        raise ValueError("PortalSystem изменён вручную. Отключите автогенерацию в настройках портала.")
    if index is None and (b"InitTrig_PortalSystem" in script or b"PortalSystem_" in script):
        raise ValueError("В игровом скрипте уже есть PortalSystem")
    if not config["rules"] and index is None:
        return {FILE: json.dumps(config).encode()}
    functions = generate(config["rules"], entries, regions, marks)
    code = ("globals\n" + GLOBALS + "\nendglobals\n" + functions).encode()
    if index is None:
        category = next((k for k, name in folders.items() if name == "Portals"), None)
        if category is None:
            category = max(folders, default=-1)+1
            records[category] = struct.pack("<i", category) + b"Portals\0" + bytes(4)
        raw.append(b"PortalSystem\0\0" + struct.pack("<7i", 0, 1, 1, 0, 0, category, 0))
        index = len(bodies)
        bodies.append(b"")
    if config["rules"]:
        bodies[index] = code + b"\0"
    else:
        del raw[index], bodies[index]

    def sized(data):
        return struct.pack("<i", len(data)) + data

    wct = (struct.pack("<i", version) + (comment+b"\0"+sized(header) if version else b"")
           + struct.pack("<i", len(bodies)) + b"".join(map(sized, bodies)))
    wtg = (wtg[:8] + struct.pack("<i", len(records)) + b"".join(records.values())
           + variables + struct.pack("<i", len(raw)) + b"".join(raw))
    # Remove our exact previous section first to avoid accumulating blank lines.
    if previous.startswith(b"globals\n") and b"endglobals\n" in previous:
        old_code = previous.split(b"endglobals\n", 1)[1]
        if old_code:
            script = script.replace(old_code + b"\n", b"", 1)
    # JassHelper may have stripped comments after compilation.
    script = re.sub(rb"(?ms)^function[ \t]+(?:PortalSystem_(?:Find|Order|Scan|Update|Bind)|InitTrig_PortalSystem)\b.*?^endfunction[^\n]*\n?", b"", script)
    script = re.sub(rb"(?m)^[ \t]*(?:(?:hashtable|integer)\s+PortalSystem_(?:Data|Tick)\b|call\s+InitTrig_PortalSystem\s*\()[^\n]*\n?", b"", script)
    if not config["rules"]:
        return {FILE: json.dumps({"auto": True, "rules": {}}).encode(),
                "war3map.j": script, "war3map.wtg": wtg, "war3map.wct": wct}
    for pattern, text in [(rb"(?m)^endglobals\b", GLOBALS),
                          (rb"(?m)^function\s+(?:InitCustomTriggers|main)\b", functions)]:
        m = re.search(pattern, script)
        if not m:
            raise ValueError("Не удалось найти раздел JASS для PortalSystem")
        script = script[:m.start()] + text.encode() + b"\n" + script[m.start():]
    main = re.search(rb"(?ms)^function\s+main\b.*?^endfunction", script)
    if not main:
        raise ValueError("Нет main в игровом JASS")
    pos = main.end()-len("endfunction")
    script = script[:pos] + b"    call InitTrig_PortalSystem()\n" + script[pos:]
    return {FILE: json.dumps(dict(config, hash=hashlib.sha256(code).hexdigest())).encode(),
            "war3map.j": script, "war3map.wtg": wtg, "war3map.wct": wct}
