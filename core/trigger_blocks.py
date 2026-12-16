"""Classic WTG v7 blocks, variable records and the World Editor function catalogue."""
from __future__ import annotations

import csv
import re
import struct
from dataclasses import asdict, dataclass, field
from utils import i18n
from utils.i18n import tr
from core.trigger_labels import CATEGORIES, TITLES_EN, TITLES_RU, TYPES


def integer(value):
    return struct.pack("<i", int(value))


def string(value):
    if "\0" in value:
        raise ValueError(tr("Нулевой символ в данных триггера."))
    return value.encode("utf-8") + b"\0"


def decode(data):
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1251", errors="replace")


@dataclass
class Argument:
    kind: int = 3  # preset, variable, nested function, literal
    value: str = ""
    call: Block | None = None
    index: Argument | None = None

    @classmethod
    def read(cls, reader, signatures):
        kind, value = reader.integer(), decode(reader.string())
        call = Block.read(reader, signatures) if reader.integer() else None
        index = cls.read(reader, signatures) if reader.integer() else None
        return cls(kind, value, call, index)

    @classmethod
    def load(cls, data):
        return cls(data["kind"], data["value"],
                   Block.load(data["call"]) if data.get("call") else None,
                   cls.load(data["index"]) if data.get("index") else None)

    def pack(self):
        return (integer(self.kind) + string(self.value) + integer(self.call is not None)
                + (self.call.pack() if self.call else b"") + integer(self.index is not None)
                + (self.index.pack() if self.index else b""))


@dataclass
class Block:
    kind: int
    name: str
    arguments: list[Argument] = field(default_factory=list)
    children: list[Block] = field(default_factory=list)
    branch: int = 0
    enabled: bool = True

    @classmethod
    def read(cls, reader, signatures, child=False):
        kind = reader.integer()
        branch = reader.integer() if child else 0
        name, enabled = decode(reader.string()), bool(reader.integer())
        if (kind, name) not in signatures:
            raise ValueError(f"TriggerData.txt: {name}")
        args = [Argument.read(reader, signatures) for _ in range(signatures[kind, name])]
        children = [cls.read(reader, signatures, True) for _ in range(reader.count())]
        return cls(kind, name, args, children, branch, enabled)

    @classmethod
    def load(cls, data):
        return cls(data["kind"], data["name"], [Argument.load(a) for a in data["arguments"]],
                   [cls.load(b) for b in data["children"]], data["branch"], data["enabled"])

    def pack(self, child=False):
        return (integer(self.kind) + (integer(self.branch) if child else b"")
                + string(self.name) + integer(self.enabled)
                + b"".join(a.pack() for a in self.arguments) + integer(len(self.children))
                + b"".join(c.pack(True) for c in self.children))

    def walk(self):
        yield self
        for arg in self.arguments:
            while arg:
                if arg.call:
                    yield from arg.call.walk()
                arg = arg.index
        for child in self.children:
            yield from child.walk()

    def branches(self):
        if self.name == "IfThenElseMultiple":
            return [(1, tr("Если · условия")), (2, tr("То · действия")), (2, tr("Иначе · действия"))]
        if self.name in ("AndMultiple", "OrMultiple"):
            return [(1, tr("Условия"))]
        if self.name.endswith("Multiple"):
            return [(2, tr("Действия"))]
        return []


@dataclass
class Variable:
    name: str
    type: str
    version: int = 1
    array: int = 0
    size: int = 1
    initialized: int = 0
    value: str = ""

    @classmethod
    def read(cls, r):
        return cls(decode(r.string()), decode(r.string()), *struct.unpack("<4i", r.take(16)),
                   decode(r.string()))

    def pack(self):
        return (string(self.name) + string(self.type)
                + struct.pack("<4i", self.version, self.array, self.size, self.initialized)
                + string(self.value))


@dataclass
class Definition:
    types: tuple
    result: str = "nothing"
    category: str = ""
    defaults: tuple = ()
    script: str = ""


SECTIONS = {"TriggerEvents": 0, "TriggerConditions": 1, "TriggerActions": 2, "TriggerCalls": 3}
RAW_TYPES = {"unitcode", "itemcode", "abilcode", "buffcode", "techcode", "heroskillcode",
             "destructablecode", "doodadcode", "upgradecode"}
GROUPS = ("События", "Условия", "Действия", "Функции")


_CYRILLIC = re.compile("[А-Яа-яЁё]")
_PRESETS = {
    "OperatorEqual": ("равно", "equal to"), "OperatorNotEqual": ("не равно", "not equal to"),
    "OperatorGreater": ("больше", "greater than"), "OperatorLess": ("меньше", "less than"),
    "OperatorGreaterEq": ("больше или равно", "greater than or equal to"),
    "OperatorLessEq": ("меньше или равно", "less than or equal to"),
    "PlayerNA": ("Нейтрально-враждебный", "Neutral hostile"),
    "PlayerNP": ("Нейтрально-пассивный", "Neutral passive"),
    "PlayerNV": ("Нейтральная жертва", "Neutral victim"),
    "PlayerNE": ("Дополнительный нейтральный", "Neutral extra"),
    "BooleanIsSinglePlayer": ("Одиночная игра", "Single player"),
    "PeriodicOptionOneTime": ("Однократно", "One-shot"),
    "PeriodicOptionPeriodic": ("Периодически", "Periodic"),
    "PlayerUnitEventDeath": ("Юнит погибает", "A unit dies"),
    "UnitEventDeath": ("Юнит погибает", "A unit dies"),
    "PlayerUnitEventAttacked": ("Юнит атакован", "A unit is attacked"),
    "UnitEventAttacked": ("Юнит атакован", "A unit is attacked"),
}


def _readable(key):
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", key.removesuffix("BJ").replace("_", " "))
    return text if not text.isupper() else text.capitalize()


class Catalogue:
    def __init__(self, data=b"", labels=b"", strings=b""):
        self.defs, self.params, self.types, self.defaults = {}, {}, {}, {}
        self.categories, self.titles, self.words = {}, {}, {}
        self.english = i18n.language() == "en"
        self.ujapi = {}
        for line in decode(strings).splitlines():
            key, sep, value = line.partition("=")
            if sep:
                self.words[key.strip()] = value.strip().strip('"')
        for line in decode(labels).splitlines():
            key, sep, value = line.partition("=")
            if sep and not key.startswith(("//", "_")):
                self.titles.setdefault(key.strip(), value.strip().strip('"'))
        section = ""
        for line in decode(data).splitlines():
            line = line.strip()
            if line.startswith("["):
                section = line.strip("[]")
                continue
            if "=" not in line or line.startswith("//"):
                continue
            key, raw = line.split("=", 1)
            key = key.strip()
            parts = tuple(s.strip() for s in next(csv.reader([raw]), []))
            if section == "TriggerParams" and len(parts) >= 3:
                self.params[key] = (parts[1], parts[2],
                                    self.preset(key, parts[2], parts[3] if len(parts) > 3 else key))
            elif section == "TriggerTypes" and len(parts) >= 4:
                self.types[key] = (parts[4] if len(parts) > 4 and parts[4] else key,
                                   self.label(key, parts[3], TYPES), parts[1] == "1")
            elif section == "TriggerTypeDefaults" and parts:
                self.defaults[key] = parts[0]
            elif section == "TriggerCategories" and parts:
                self.categories[key] = self.label(key, parts[0], CATEGORIES)
            elif section in SECTIONS:
                kind = SECTIONS[section]
                if key.startswith("_"):
                    name, _, prop = key[1:].rpartition("_")
                    spec = self.defs.get((kind, name))
                    if spec and parts:
                        if prop == "ScriptName":
                            spec.script = parts[0]
                        elif prop == "Category":
                            spec.category = parts[0]
                        elif prop == "Defaults":
                            spec.defaults = parts
                elif parts and (kind != 3 or len(parts) >= 3):
                    args = tuple(p for p in parts[3 if kind == 3 else 1:] if p and p != "nothing")
                    result = parts[2] if kind == 3 else "boolean" if kind == 1 else "nothing"
                    self.defs[kind, key] = Definition(args, result, script=key)

    def word(self, key):
        # Some WorldEditStrings entries point to a second WESTRING key.
        for _ in range(4):
            if key not in self.words:
                break
            key = self.words[key]
        if key.startswith(("WESTRING_", "TRIGTYPE_", "TRIGCAT_")):
            return ""
        return key if bool(_CYRILLIC.search(key)) != self.english else ""

    def label(self, key, token, labels):
        if key in labels:
            return labels[key][self.english]
        return self.word(token) or _readable(key.removeprefix("TC_"))

    def preset(self, key, value, token):
        if key.removesuffix("ENE") in _PRESETS:
            return _PRESETS[key.removesuffix("ENE")][self.english]
        label = self.word(token)
        if label:
            return label
        if re.fullmatch(r"Player\d\d", key):
            return ("Player " if self.english else "Игрок ") + str(1 + int(key[6:]))
        if value.startswith("`") and value.endswith("`"):
            return value[1:-1]
        if value in ("==", "!=", "<", ">", ">=", "<=", "+", "-", "/", "*"):
            return value
        return _readable(re.sub(r"^(PlayerUnitEvent|UnitEvent|UnitOrder|OrderCode|EventId)", "", key))

    def base(self, name):
        return self.types.get(name, (name,))[0]

    def title(self, name):
        if name.startswith("OperatorCompare"):
            spec = self.defs.get((1, name))
            t = spec.types[0] if spec and spec.types else name[len("OperatorCompare"):].lower()
            return ("Comparison · " if self.english else "Сравнение · ") + self.types.get(t, (t, t))[1]
        label = self.titles.get(name, "")
        if self.english:
            return TITLES_EN.get(name) or (label if not _CYRILLIC.search(label) else "") or _readable(name)
        return TITLES_RU.get(name) or label or name

    def new(self, kind, name, depth=0):
        spec = self.defs[kind, name]
        args = []
        for i, t in enumerate(spec.types):
            value = spec.defaults[i] if i < len(spec.defaults) else "_"
            if value in self.params:
                arg = Argument(0, value)
            elif depth < 5 and any((k, value) in self.defs for k in (3, 1, 2, 0)):
                k = next(k for k in (3, 1, 2, 0) if (k, value) in self.defs)
                arg = Argument(2, value, self.new(k, value, depth + 1))
            else:
                arg = Argument(3, "" if value == "_" else value)
            args.append(arg)
        return Block(kind, name, args)

    def literal(self, value, t):
        if t == "scriptcode":
            return value
        if t in RAW_TYPES:
            if not re.fullmatch(r"[ -~]{4}", value) or "'" in value or "\\" in value:
                raise ValueError(tr("Нужен код объекта из четырёх символов ({type}).", type=t))
            return f"'{value}'"
        if self.base(t) == "string" or t in ("string", "StringExt", "stringnoformat"):
            return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "") + '"'
        if not value:
            raise ValueError(tr("Не заполнен параметр {type}.", type=t))
        if self.base(t) == "integer" and not re.fullmatch(r"-?(?:\d+|0x[\da-fA-F]+)", value):
            raise ValueError(tr("Ожидается целое число."))
        if self.base(t) == "real" and not re.fullmatch(r"-?(?:\d+\.?\d*|\.\d+)", value):
            raise ValueError(tr("Ожидается число."))
        if self.base(t) == "boolean" and value not in ("true", "false"):
            raise ValueError(tr("Ожидается true или false."))
        return value
