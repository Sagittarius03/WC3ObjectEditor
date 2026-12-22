"""Warcraft III map profiles and the World Editor settings catalogue."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from io import StringIO
import math
import re

from core.map_to_db import WtsResolver, parse_wts
from core.trigger_blocks import decode
from importers.parse_all import parse_slk, get_cell

MISC = "war3mapMisc.txt"
SKIN = "war3mapSkin.txt"
_HEADER = re.compile(r"^\s*\[([^\]]+)\]")
_ENTRY = re.compile(r"^([ \t]*([^;\s=/][^=]*?)\s*=)(.*)$")


def key(section, field):
    return section.casefold(), field.casefold()


def _unquote(value):
    if re.fullmatch(r'"[^"]*"', value):
        return value[1:-1]
    return value


def _data(text):
    """Default profiles may include comments following numeric values."""
    section = ""
    for line in text.splitlines():
        if header := _HEADER.match(line):
            section = header[1].strip()
        elif section and (entry := _ENTRY.match(line)):
            value = re.split(r"\s+//", entry[3], 1)[0].strip()
            yield section, entry[2], _unquote(value)


def map_strings(root):
    path = root / "war3map.wts"
    return WtsResolver(parse_wts(path.read_bytes()) if path.is_file() else {})


class Profile:
    """Keep line order, duplicate keys, whitespace, comments and legacy encodings."""
    def __init__(self, raw: bytes):
        self.encoding = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
        try:
            text = raw.decode(self.encoding)
        except UnicodeDecodeError:
            self.encoding = "cp1251"
            text = raw.decode(self.encoding, "surrogateescape")
        self.lines = text.splitlines(keepends=True)
        self.newline = "\r\n" if "\r\n" in text or "\n" not in text else "\n"
        self.names = {}
        self.values = {}
        self.rows = {}
        self.ends = {}
        section = ""
        for index, line in enumerate(self.lines):
            if header := _HEADER.match(line):
                section = header[1].strip()
            elif section and (entry := _ENTRY.match(line.rstrip("\r\n"))):
                identity = key(section, entry[2])
                self.names[identity] = section, entry[2]
                value, *comment = re.split(r"(\s+//.*)$", entry[3], maxsplit=1)
                self.values[identity] = _unquote(value)
                self.rows[index] = (identity, entry[1], "".join(comment), value)
            if section:
                self.ends[section.casefold()] = index + 1

    def render(self, values, names):
        additions = defaultdict(list)
        for identity, value in values.items():
            if identity not in self.values:
                section, field = names[identity]
                additions[section].append(f"{field}={value}{self.newline}")
        insertions = defaultdict(list)
        extra_sections = []
        for section, lines in additions.items():
            pos = self.ends.get(section.casefold())
            if pos is None:
                extra_sections.extend([f"[{section}]{self.newline}", *lines])
            else:
                insertions[pos].extend(lines)
        if extra_sections:
            insertions[len(self.lines)].extend(extra_sections)
        out = []
        for index in range(len(self.lines) + 1):
            if index in insertions:
                if out and not out[-1].endswith(("\n", "\r")):
                    out.append(self.newline)
                out.extend(insertions[index])
            if index == len(self.lines):
                break
            line = self.lines[index]
            if index in self.rows:
                identity, prefix, comment, old = self.rows[index]
                if identity not in values:
                    continue
                if values[identity] != self.values[identity]:
                    value = values[identity]
                    if _unquote(old) != old and '"' not in value:
                        value = f'"{value}"'
                    line = prefix + value + comment + line[len(line.rstrip("\r\n")):]
            out.append(line)
        text = "".join(out)
        try:
            return text.encode(self.encoding, "surrogateescape")
        except UnicodeEncodeError:
            return text.encode("utf-8")


@dataclass(frozen=True)
class Setting:
    section: str
    field: str
    label: str
    default: str = ""
    kind: str = "string"
    minimum: float | None = None
    maximum: float | None = None
    hint: str = ""

    @property
    def id(self):
        return key(self.section, self.field)

    def validate(self, value):
        if any(c in value for c in "\r\n\0"):
            raise ValueError("Для переноса строки используйте |n.")
        if self.field.casefold() == "hotkey":
            if value and not re.fullmatch(r"[a-zA-Z0-9]|[0-9]{2,4}", value):
                raise ValueError("Укажите одну латинскую клавишу или числовой код.")
            return value.upper()
        if self.kind == "bool":
            if value not in ("0", "1"):
                raise ValueError("Допустимы только 0 и 1.")
        elif self.kind == "unitList":
            if value and not all(re.fullmatch(r"[ -~]{4}", v.strip()) for v in value.split(",")):
                raise ValueError("Укажите четырёхсимвольные ID через запятую.")
        elif self.kind in ("int", "real", "unreal", "intList", "unrealList", "attackTable", "defenseTable"):
            parts = value.split(",") if self.kind.endswith(("List", "Table")) else [value]
            if self.kind.endswith("Table") and self.default and len(parts) != len(self.default.split(",")):
                raise ValueError(f"Количество значений в таблице — {len(self.default.split(','))}.")
            numeric = r"[+-]?[0-9]+" if self.kind.startswith("int") else r"[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)"
            for part in parts:
                if not re.fullmatch(numeric, part.strip()) or not math.isfinite(float(part)):
                    raise ValueError("Проверьте числа. Разделитель дробной части — точка.")
                if self.minimum is not None and float(part) < self.minimum:
                    raise ValueError(f"Минимальное значение — {self.minimum:g}.")
                if self.maximum is not None and float(part) > self.maximum:
                    raise ValueError(f"Максимальное значение — {self.maximum:g}.")
            return ",".join(p.strip() for p in parts)
        return value


# Defaults not present in the template's single Misc row.
_ENABLED = set("""
MagicImmunesResistDamage DepCheckAlias MassTeleportCluster DarkSummoningCluster
TownPortalCluster AmuletOfRecallCluster MorphLandClosest ConstructionDamageRefundPenalty
IllusionsGetAttackBonus IllusionsGetAttackSpeedBonus IllusionsGetMoveSpeedBonus
IllusionsGetDefenseBonus IllusionsCanRestoreLife IllusionsCanRestoreMana DrainTransfersLife
DrainTransfersMana DrainGivesBonusLife DrainGivesBonusMana CanDeactivateBarkskin
CanDeactivateBearForm CanDeactivateBurrow CanDeactivateCallToArms CanDeactivateCorporealForm
CanDeactivateDefend CanDeactivateImmolation CanDeactivateManaShield CanDeactivateRavenForm
CanDeactivateRoboGoblin CanDeactivateStoneForm CanDeactivateSubmerge DefendDeflection
DisplayEnemyInventory HeroReviveManaStart
""".split())
_CLASSIC = dict(
    FoodCeiling="100", UpkeepUsage="50,80", UpkeepGoldTax="0,0.30,0.60", UpkeepLumberTax="0,0,0",
    ItemSaleAggroRange="0", UnitSaleAggroRange="600", AbilSaleAggroRange="0",
    HeroReviveManaFactor="0", HeroReviveLifeFactor="1", HeroAwakenManaFactor="0",
    HeroAwakenLifeFactor="0.5", AgiAttackSpeedBonus="0.02", BuildingUnblightRadius="350",
    BuildingPlacementNotifyRadius="600", NeutralUseNotifyRadius="900", BuildingAngle="270",
    RootAngle="250", FoggedAttackRevealRadius="200", DyingRevealRadius="500", BoneDecayTime="88",
    StructureDecayTime="30", DecayTime="2", DissipateTime="3", CancelTime="6", BulletDeathTime="5",
    EffectDeathTime="5", FogFlashTime="3", CreepCampPathingCellDistance="26", FollowRange="300",
    StructureFollowRange="100", FollowItemRange="1000", SpellCastRangeBuffer="300", MaxCollisionRadius="200",
    RallyZOffset="200", ScaledAnimTime="60", ReactionDelay="0.25", ChanceToMiss="0.25", DayLength="480",
    Dawn="6", Dusk="18", DayHours="24", GoldMineMaxGold="1000000", LowGoldAmount="1500",
    GoldMineOwnDuration="2", InvisSpeed="0.4", AttackNotifyDelay="30", AttackNotifyRange="1250",
    TradingIncSmall="100", TradingIncLarge="200",
)


def _constants(db, read, labels):
    cursor = db.execute("SELECT * FROM misc WHERE object_id='Misc' LIMIT 1")
    defaults = {key("Misc", name): value for name, value in _CLASSIC.items()}
    for col, value in zip(cursor.description, cursor.fetchone() or ()):
        if value is not None:
            defaults[key("Misc", col[0])] = str(value).split("//", 1)[0].strip()
    for path in ("Units/MiscData.txt", "Units/MiscGame.txt", "Units/ItemFunc.txt",
                 "Units/ItemStrings.txt", "Units/NeutralUnitFunc.txt", "Units/NeutralUnitStrings.txt"):
        defaults.update((key(s, f), v) for s, f, v in _data(read(path)))
    rows = db.execute("""
        SELECT m.section,m.field,m.display_name,m.display_name_raw,t.code,m.min_val,m.max_val
        FROM metadata m LEFT JOIN type t ON m.type_id=t.id WHERE m.origin='misc'""")
    for section, field, title, token, kind, low, high in rows:
        label = labels.get(token, title or field)
        if label == field and section != "Misc":
            label = f"{section} · {field}"
        default = defaults.get(key(section, field), str(int(field in _ENABLED)) if kind == "bool" else "")
        yield Setting(section, field, label, default, kind or "string", low, high, labels.get(f"{token}_HINT", ""))


_CHAT = {"ALL": "[Всем]", "ALLIES": "[Союзникам]", "OBSERVERS": "[Зрителям]",
         "PRIVATE": "[Адресату]", "REFEREES": "[Судьи]"}
_FONTS = {"ChatFont": "Chat Messages", "EscMenuTextFont": "Escape Menu", "TextTagFont": "Floating Text",
          "InfoPanelTextFont": "Info Panel", "MessageFont": "Ingame Messages", "MasterFont": "Master Font"}
_COMMANDS = {
    "Attack": ("Attack", "A"), "AttackGround": ("Attack Ground", "G"), "Build": ("Build", "B"),
    "BuildHuman": ("Build Human", "B"), "BuildNaga": ("Build Naga", "B"),
    "BuildNightElf": ("Build Nightelf", "B"), "BuildOrc": ("Build Orc", "B"),
    "BuildUndead": ("Build Undead", "B"), "Cancel": ("Cancel", "512"),
    "CancelBuild": ("Cancel Build", "512"), "CancelRevive": ("Cancel Revive", "512"),
    "CancelTrain": ("Cancel Train", "512"), "HoldPos": ("Hold Position", "H"),
    "Move": ("Move", "M"), "Patrol": ("Patrol", "P"), "Rally": ("Rallypoint", "Y"),
    "SelectSkill": ("Select Hero Skill", "O"), "Purchase": ("Sell Item", "S"), "Stop": ("Stop", "S"),
}



# Classic Warcraft renders these prefixes before the player name. Keep literal
# spaces, including the last one. This changes rendering only, never delivery.
_CHAT_FIELDS = tuple("CHAT_RECIPIENT_" + target for target in _CHAT)
_CHAT_PREFIX = "// WC3ObjectEditor chat original: "
_CHAT_PADDING = " " * 380


def _chat_block(newline):
    return "".join(f"{field}={_CHAT_PADDING}{newline}" for field in _CHAT_FIELDS)


def mask_chat(raw: bytes) -> bytes:
    """Preserve existing labels (including duplicates) as reversible comments."""
    profile = Profile(raw)
    if unmask_chat(raw) != raw:
        return raw
    lines = profile.lines.copy()
    nl = profile.newline
    labels = {key("FrameDef", field) for field in _CHAT_FIELDS}
    for index, (identity, *_) in profile.rows.items():
        if identity in labels:
            lines[index] = _CHAT_PREFIX + lines[index]
    block = _chat_block(nl)
    for i, line in enumerate(lines):
        if (header := _HEADER.match(line)) and header[1].strip().casefold() == "framedef":
            if not line.endswith(("\n", "\r")):
                lines[i] += nl
            lines.insert(i + 1, block)
            break
    else:
        lines.insert(0, "// WC3ObjectEditor chat section" + nl + "[FrameDef]" + nl + block)
    return "".join(lines).encode(profile.encoding, "surrogateescape")


def unmask_chat(raw: bytes) -> bytes:
    """Remove only the complete mask, leaving unrelated settings untouched."""
    profile = Profile(raw)
    nl = profile.newline
    block = _chat_block(nl)
    text = "".join(profile.lines)
    if block not in text:
        return raw
    generated = "// WC3ObjectEditor chat section" + nl + "[FrameDef]" + nl + block
    text = text.replace(generated if generated in text else block, "", 1)
    text = "".join(line.removeprefix(_CHAT_PREFIX) for line in text.splitlines(keepends=True))
    return text.encode(profile.encoding, "surrogateescape")


def _interface(read, labels):
    defaults = {}
    for path in ("UI/War3Skins.txt", "Units/CommandStrings.txt", "Units/UnitGlobalStrings.txt"):
        for section, field, value in _data(read(path)):
            if section == "Default":
                section = "CustomSkin"
            defaults[key(section, field)] = value
    fdf = "\n".join(read(f"UI/FrameDef/{name}Strings.fdf") for name in ("Global", "InfoPanel"))
    for match in re.finditer(r'(?m)^\s*(\w+)[ \t]+"((?:\\.|[^"\\])*)"', fdf):
        defaults[key("FrameDef", match[1])] = match[2].replace(r'\"', '"')
    for target, default in _CHAT.items():
        field = "CHAT_RECIPIENT_" + target
        yield Setting("FrameDef", field, "Chat - Recipient " + target.title(),
                      defaults.get(key("FrameDef", field), default))
    for field, label in _FONTS.items():
        yield Setting("CustomSkin", field, "Font - " + label,
                      defaults.get(key("CustomSkin", field), r"Fonts\FRIZQT__.TTF"))
    for command, (title, hotkey) in _COMMANDS.items():
        section = "Cmd" + command
        for field, category in (("Hotkey", "Hotkey"), ("Tip", "Tooltip"), ("Ubertip", "Ubertip")):
            if field == "Ubertip" and key(section, field) not in defaults:
                continue
            yield Setting(section, field, f"Text - {category} - {title}",
                          defaults.get(key(section, field), hotkey if field == "Hotkey" else ""))
    metadata = read("UI/SkinMetaData.slk")
    if metadata:
        sheet = parse_slk(StringIO(metadata), "utf-8")
        for row in range(2, sheet["max_row"] + 1):
            field, section, token, kind = (get_cell(sheet, row, c) for c in (2, 4, 6, 8))
            if section and field:
                default = defaults.get(key(section, field), "")
                label = labels.get(token, field)
                if token in ("FrameDefDefault", "ErrorStringDefault"):
                    group = "ERROR" if token == "ErrorStringDefault" else "FRAMEDEF"
                    pattern = labels.get(f"WESTRING_SKINVAL_{group}_DEFAULT", f"Текст · {section} · %s")
                    label = pattern.replace("%s", default or field)
                yield Setting(section, field, label, default, kind or "string",
                              hint=labels.get(f"{token}_HINT", ""))
    else:
        for field in ("IdlePeon", "DefaultButton", "GoldIcon", "LumberIcon", "FoodIcon", "CommandAttack",
                      "CommandMove", "CommandStop", "CommandPatrol", "CommandHoldPosition", "CommandCancel"):
            yield Setting("CustomSkin", field, f"Пиктограмма · {field}",
                          defaults.get(key("CustomSkin", field), ""), "icon")


def catalogue(db, filename, read_bytes, profile):
    def read(path):
        return decode(read_bytes(path) or b"")

    labels = {field: value.replace("''", '"') for _, field, value in _data(read("UI/WorldEditStrings.txt"))
              if field.startswith(("WESTRING_MISCVAL_", "WESTRING_SKINVAL_"))}
    entries = _constants(db, read, labels) if filename == MISC else _interface(read, labels)
    result = {entry.id: entry for entry in entries}
    for identity, (section, field) in profile.names.items():
        result.setdefault(identity, Setting(section, field, f"[{section}] {field}"))
    return sorted(result.values(), key=lambda entry: entry.label.casefold())
