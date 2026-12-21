"""Conservative lifetime analysis. Never destroy borrowed or escaping handles."""
from dataclasses import dataclass, field
import re
from utils.i18n import tr

# Constructors and consumers are deliberately enumerated. Being a handle is
# insufficient evidence of ownership (GetPlayersAll, GetPlayableMapRect, ...).
RESOURCES = {
    "location": ("RemoveLocation", "Location GetUnitLoc GetRectCenter GetSpellTargetLoc GetOrderPointLoc GetRandomLocInRect PolarProjectionBJ OffsetLocation"),
    "group": ("DestroyGroup", "CreateGroup GetUnitsInRectAll GetUnitsOfPlayerAll GetUnitsInRangeOfLocAll"),
    "force": ("DestroyForce", "CreateForce"),
    "rect": ("RemoveRect", "Rect RectFromLoc"),
    "region": ("RemoveRegion", "CreateRegion"),
    "timer": ("DestroyTimer", "CreateTimer"),
    "effect": ("DestroyEffect", "AddSpecialEffect AddSpecialEffectTarget"),
    "boolexpr": ("DestroyBoolExpr", "And Or Not"),
}
OWNED = {name: kind for kind, (_, names) in RESOURCES.items() for name in names.split()}
BORROW = {
    "location": "SetUnitPositionLoc SetUnitPositionLocFacingBJ SetUnitPositionLocFacingLocBJ MoveLocation GetLocationX GetLocationY GetLocationZ IssuePointOrderLoc AddSpecialEffectLocBJ CreateNUnitsAtLoc CreateNUnitsAtLocFacingLocBJ PanCameraToTimedLocForPlayer CameraSetupSetDestPositionLoc SetCameraPositionLoc CreateUnitAtLoc CreateUnitAtLocByName GetUnitsInRangeOfLocAll",
    "group": "GroupAddUnit GroupRemoveUnit GroupClear FirstOfGroup IsUnitInGroup CountUnitsInGroup",
    "force": "ForceAddPlayer ForceRemovePlayer ForceClear IsPlayerInForce DisplayTextToForce DisplayTimedTextToForce",
    "rect": "GetRectCenterX GetRectCenterY GetRectMinX GetRectMinY GetRectMaxX GetRectMaxY GetRectCenter GetUnitsInRectAll RegionAddRect RegionClearRect MoveRectTo",
    "region": "RegionAddRect RegionClearRect RegionAddCell IsPointInRegion IsUnitInRegion",
    "timer": "TimerGetElapsed TimerGetRemaining TimerGetTimeout",
}
# A timer started for a callback, an effect with a visible lifetime, or a
# boolexpr passed into another object requires an explicit lifetime decision.
MANUAL = {"effect", "boolexpr"}
# Dropping an ordinary local reference is independent of object ownership.
# Only do this at a plain function exit, never before evaluating a return value.
REFERENCES = {"unit", "player", "item", "widget", "destructable", "trigger", "timerdialog",
              "dialog", "button", "sound", "texttag", "lightning", "trackable", "multiboarditem"}
GETTER = re.compile(r"\b(?:GetTriggerUnit|GetEnumUnit|GetTriggerPlayer|GetSpellTargetUnit|GetExpiredTimer|GetManipulatingUnit)\s*\(\s*\)")
FUNCTION = re.compile(r"^\s*(?:(?:private|public|static|constant|stub)\s+)*(function|method)\s+\w+\s+takes\b")
LOCAL = re.compile(r"^\s*local\s+(\w+)\s+(\w+)\s*(?:=\s*(.*))?$")
ASSIGN = re.compile(r"^\s*set\s+(\w+)\s*=\s*(.+)$")
CALL = re.compile(r"^\s*call\s+(\w+)\s*\((.*)\)\s*$")
LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"|\'[^\']*\'|//.*')
CONSTRUCTOR = re.compile(r"(\w+)\s*\(.*\)$")
INLINE = re.compile(r"\b(" + "|".join(OWNED) + r")\s*\((?:[^()]|\([^()]*\))*\)")
FLOW = re.compile(r"^\s*(?:if|elseif|else|endif|loop|exitwhen|endloop|return|debug|static|local)\b")


@dataclass
class Analysis:
    code: str = ""
    warnings: list = field(default_factory=list)
    fixes: list = field(default_factory=list)
    origins: list = field(default_factory=list)


def mask(line):
    return LITERAL.sub(lambda m: " " * len(m[0]), line).rstrip()


def _timer_releases(lines):
    """Recognize explicit disposal by an unambiguous one-shot callback."""
    callbacks = {}
    current = None
    for line in lines:
        if FUNCTION.match(line):
            current = re.search(r"\b(?:function|method)\s+(\w+)", line)[1]
            aliases = set()
            released = False
            depth = 0
        elif current:
            if re.match(r"\s*end(?:method|function)\b", line):
                callbacks[current] = released and current not in callbacks
                current = None
            elif re.match(r"\s*(if|loop)\b", line):
                depth += 1
            elif re.match(r"\s*(endif|endloop)\b", line):
                depth -= 1
            elif re.match(r"\s*return\b", line) and not released:
                current = None
            elif assign := re.fullmatch(r"\s*local\s+timer\s+(\w+)\s*=\s*GetExpiredTimer\s*\(\s*\)", line):
                if not depth:
                    aliases.add(assign[1])
            elif assign := ASSIGN.match(line):
                aliases.discard(assign[1])
            elif not depth and (destroy := re.fullmatch(
                    r"\s*call\s+DestroyTimer\s*\(\s*(GetExpiredTimer\s*\(\s*\)|\w+)\s*\)", line)):
                released = released or "(" in destroy[1] or destroy[1] in aliases
    return {name for name, freed in callbacks.items() if freed}


def _released_timer(text, callbacks):
    call = re.fullmatch(r"\s*call\s+TimerStart\s*\(\s*(CreateTimer\s*\(\s*\)|\w+)\s*,"
                        r"[^,]+,\s*false\s*,\s*function\s+(\w+)\s*\)", text)
    return call[1] if call and call[2] in callbacks else None


def analyse(source, mode="safe"):
    result = Analysis(code=source)
    if mode == "off":
        return result
    lines = source.split("\n")
    masked = [mask(s) for s in lines]
    callbacks = _timer_releases(masked) if "TimerStart" in source else set()
    before, after = {}, {}
    used_names = set(re.findall(r"\bwc3Temp\d+\b", source))
    start = None
    in_comment = False
    skip = False
    for i, text in enumerate(masked):
        if "/*" in text or in_comment or lines[i].lstrip().startswith("//!"):
            skip = True
            if "/*" in text:
                in_comment = True
            if "*/" in text:
                in_comment = False
            continue
        if start is None and FUNCTION.match(text):
            start, skip = i, False
        elif start is not None and re.match(r"^\s*end(?:function|method)\b", text):
            if not skip and not any("/*" in s or "*/" in s for s in lines[start:i]):
                _body(start, i, lines, masked, before, after, result, mode, used_names, callbacks)
            start = None
    output = []
    for i, line in enumerate(lines):
        rows = [*before.get(i, ()), line, *after.get(i, ())]
        output.extend(rows)
        result.origins.extend([i + 1] * len(rows))
    result.code = "\n".join(output)
    return result


def _body(start, stop, lines, code, before, after, report, mode, used_names, callbacks):
    allocated = []
    locals_ = {}
    serial = 0
    def warn(i, msg):
        report.warnings.append((i + 1, msg))

    def fix(i, kind, name, end):
        destroy = RESOURCES[kind][0]
        if mode != "safe":
            warn(i, tr("Временный ресурс {name} · требуется {destroy}.", name=name, destroy=destroy))
            return False
        spaces = re.match(r"\s*", lines[end])[0] or "    "
        after.setdefault(end, []).extend([f"{spaces}call {destroy}({name})", f"{spaces}set {name} = null"])
        report.fixes.append((i + 1, f"{destroy}({name})"))
        return True

    for i in range(start + 1, stop):
        text = code[i]
        local, assign = LOCAL.match(text), ASSIGN.match(text)
        if local:
            typ, name, rhs = local.groups()
            locals_[name] = typ
        elif assign:
            name, rhs = assign.groups()
        else:
            name = rhs = None
        if rhs and (call := CONSTRUCTOR.fullmatch(rhs)) and call[1] in OWNED:
            kind = OWNED[call[1]]
            if locals_.get(name) == kind and INLINE.fullmatch(rhs):
                allocated.append((i, name, kind))
            elif name in locals_:
                warn(i, tr("Проверьте срок жизни {name}.", name=name))
        outer = CALL.match(text)
        if not outer:
            continue
        for match in INLINE.finditer(text):
            kind = OWNED[match[1]]
            if kind == "timer" and _released_timer(text, callbacks) == match[0]:
                continue
            if outer[1] == RESOURCES[kind][0]:
                continue
            rest = text[outer.start(2):match.start()] + text[match.end():outer.end(2)]
            if (kind in MANUAL or outer[1] not in BORROW.get(kind, "").split()
                    or re.search(r"\b\w+\s*\(", GETTER.sub("value", rest)) or len(INLINE.findall(text)) != 1
                    or not re.search(r"[(,]\s*$", text[:match.start()])
                    or not re.match(r"\s*[,)]", text[match.end():])):
                warn(i, tr("Проверьте временный ресурс {name} · {destroy}.", name=match[1], destroy=RESOURCES[kind][0]))
                continue
            serial += 1
            name = f"wc3Temp{serial}"
            while name in used_names:
                serial += 1
                name = f"wc3Temp{serial}"
            used_names.add(name)
            if fix(i, kind, name, i):
                after.setdefault(start, []).append(f"    local {kind} {name}")
                indent = re.match(r"\s*", lines[i])[0]
                before.setdefault(i, []).append(indent + "set " + name + " = " + lines[i][match.start():match.end()])
                lines[i] = lines[i][:match.start()] + name + lines[i][match.end():]
    # A reference is safe to free only if all uses up to its last read are
    # unconditional, non-escaping operations in this same basic block.
    for i, name, kind in allocated:
        token = re.compile(rf"\b{re.escape(name)}\b")
        destroy = RESOURCES[kind][0]
        reads = []
        unsafe = kind in MANUAL
        freed = False
        for j in range(i + 1, stop):
            text = code[j]
            if not token.search(text):
                continue
            if kind == "timer" and _released_timer(text, callbacks) == name:
                freed = True
                break
            if re.match(rf"\s*call\s+{destroy}\s*\(\s*{name}\s*\)\s*$", text):
                freed = True
                break
            if re.match(rf"\s*set\s+{name}\s*=", text) and len(token.findall(text)) == 1:
                if any(FLOW.match(s) for s in code[i + 1:j]):
                    unsafe = True
                break
            call = CALL.match(text)
            if (not call or call[1] not in BORROW.get(kind, "").split()
                    or "(" in GETTER.sub("value", call[2]) or not re.search(rf"(?:^|,)\s*{name}\s*(?:,|$)", call[2])):
                unsafe = True
            reads.append(j)
        if freed:
            continue
        end = reads[-1] if reads else i
        if (unsafe or any(FLOW.match(s) for s in code[i + 1:end + 1])
                or any(re.match(r"\s*local\b", s) for s in code[end + 1:stop])
                or any(re.match(r"\s*(loop|endloop)\b", s) for s in code[start:i])
                and any(re.match(r"\s*endloop\b", s) for s in code[i:stop])):
            warn(i, tr("Проверьте срок жизни {name} · возможен пропуск {destroy}.", name=name, destroy=destroy))
        else:
            fix(i, kind, name, end)

    if mode != "safe" or not re.search(r"\breturns\s+nothing\b", code[start]):
        return
    # Handle plain local object references. Returning a unit, sharing it via
    # another handle, or keeping it in an array must never remove the object.
    for name, typ in locals_.items():
        if typ not in REFERENCES or name == "array":
            continue
        declared = next((i for i in range(start + 1, stop) if (decl := LOCAL.match(code[i]))
                         and decl[2] == name), None)
        if declared is None:
            continue
        assignments = [i for i in range(declared, stop)
                       if re.match(rf"\s*(?:local\s+{typ}|set)\s+{name}\s*=", code[i])]
        if not assignments or any(re.search(r"=\s*null\s*$", code[i]) for i in assignments):
            continue
        exits = [i for i in range(declared + 1, stop) if code[i].strip() == "return"]
        if stop > declared and code[stop - 1].strip() != "return":
            exits.append(stop)
        for end in exits:
            if end <= assignments[0]:
                continue
            # Recognize an explicit or previously generated null assignment.
            indent = re.match(r"\s*", lines[end])[0] if end != stop else "    "
            before.setdefault(end, []).append(f"{indent}set {name} = null")
            report.fixes.append((end + 1, f"set {name} = null"))
