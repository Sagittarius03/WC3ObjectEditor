"""Classic World Editor trigger sources and the generated JASS map script."""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from core.trigger_blocks import Block, Catalogue, Variable, decode, integer, string
from core.trigger_codegen import Generator, BlockError
import re
import struct
import subprocess
from tempfile import TemporaryDirectory
from dataclasses import dataclass, replace
from pathlib import Path
from utils.i18n import tr
from utils.file_access import replace_file
from core.trigger_names import identifier, rewrite
from core.compiler_runtime import compiler_temp, command_for, executable


class Reader:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def take(self, size):
        end = self.pos + size
        if size < 0 or end > len(self.data):
            raise ValueError(tr("Неожиданный конец данных триггера."))
        value = self.data[self.pos:end]
        self.pos = end
        return value

    def integer(self):
        return struct.unpack("<i", self.take(4))[0]

    def count(self):
        value = self.integer()
        if not 0 <= value <= len(self.data) - self.pos:
            raise ValueError(tr("Некорректное число триггеров: {value}", value=value))
        return value

    def string(self):
        end = self.data.index(0, self.pos)
        return self.take(end - self.pos + 1)[:-1]

    def finish(self):
        if self.pos != len(self.data):
            raise ValueError(tr("Лишние данные в конце списка триггеров."))


def argument_counts(data):
    """Read the World Editor function signatures needed to skip binary GUI nodes."""
    sections = {"TriggerEvents": (0, 1), "TriggerConditions": (1, 1),
                "TriggerActions": (2, 1), "TriggerCalls": (3, 3)}
    counts = {}
    section = None
    for line in decode(data).splitlines():
        line = line.strip()
        if line.startswith("["):
            section = sections.get(line.strip("[]"))
        elif section and "=" in line and not line.startswith(("_", "//")):
            name, args = line.split("=", 1)
            kind, skip = section
            counts[kind, name.strip()] = sum(
                arg.strip() not in ("", "nothing") for arg in args.split(",")[skip:])
    return counts


@dataclass(frozen=True)
class Trigger:
    name: str
    description: str
    category: int
    custom: bool
    comment: bool
    enabled: bool
    run_on_init: bool
    initially_off: bool = False

    @property
    def symbol(self):
        return identifier(self.name)


def read_wtg(data, signatures):
    reader = Reader(data)
    if reader.take(4) != b"WTG!" or reader.integer() != 7:
        raise ValueError(tr("Неподдерживаемая версия WTG."))

    blocks = {}
    folders = {}
    folder_records = {}
    for _ in range(reader.count()):
        start = reader.pos
        key = reader.integer()
        folders[key] = decode(reader.string())
        reader.integer()
        folder_records[key] = data[start:reader.pos]
    end_folders = reader.pos
    reader.integer()
    variables = [Variable.read(reader) for _ in range(reader.count())]

    triggers = []
    trigger_records = []
    trigger_count_offset = reader.pos
    for _ in range(reader.count()):
        start = reader.pos
        name, description = decode(reader.string()), decode(reader.string())
        comment, enabled, custom, off, run, category = struct.unpack("<6i", reader.take(24))
        triggers.append(Trigger(name, description, category, bool(custom),
                                bool(comment), bool(enabled), bool(run), bool(off)))
        nodes = [Block.read(reader, signatures) for _ in range(reader.count())]
        if not custom and not comment:
            blocks[len(triggers) - 1] = nodes
            # Classic WE writes the run flag for custom text, but GUI startup
            # events can be present with a zero flag in an untouched WTG.
            if any(b.enabled and b.kind == 0 and b.name == "MapInitializationEvent" for b in nodes):
                triggers[-1] = replace(triggers[-1], run_on_init=True)
        trigger_records.append(data[start:reader.pos])
    reader.finish()
    return folders, triggers, folder_records, trigger_records, data[end_folders:trigger_count_offset], blocks, variables


def read_wct(data):
    reader = Reader(data)
    version = reader.integer()
    if version not in (0, 1):
        raise ValueError(tr("Неподдерживаемая версия WCT: {version}", version=version))

    def script():
        raw = reader.take(reader.integer())
        if raw and (raw[-1] != 0 or 0 in raw[:-1]):
            raise ValueError(tr("Повреждён текст скрипта WCT."))
        return raw

    comment, header = (reader.string(), script()) if version else (b"", b"")
    bodies = [script() for _ in range(reader.count())]
    reader.finish()
    return version, comment, header, bodies


FUNCTION = re.compile(r"(?m)^\s*function[ \t]+(\w+)\s+takes[^\n]*\n"
                      r".*?^[ \t]*endfunction\b[^\n]*", re.DOTALL)
INIT_HELPER = re.compile(
    r'(?m)^[ \t]*call\s+(?:ExecuteFunc\(\s*"jasshelper__\w+"\s*\)|'
    r'jasshelper__\w+\(\s*\))[ \t]*(?://[^\n]*)?\n?')
LIBRARY_INIT = re.compile(r"(?m)^[ \t]*library(?:_once)?[ \t]+(\w+)[ \t]+initializer[ \t]+(\w+)")
INIT_CALL = re.compile(r'(?m)^[ \t]*call[ \t]+ExecuteFunc\(\s*"(\w+)"\s*\)[ \t]*\n?')
TERRAIN_FUNCTIONS = {"EvialTerrainPlacements", "EvialRunTerrainPlacements", "EvialScheduleTerrainPlacements"}
TERRAIN_CALL = re.compile(r"(?m)^[ \t]*call[ \t]+EvialTerrainPlacements\(\)[ \t]*\n")
GLOBALS = re.compile(r"(?ms)^[ \t]*globals[^\n]*\n(.*?)^[ \t]*endglobals\b")


class TriggerProject:
    HEADER = -1
    GENERATED = -2

    def __init__(self, root: Path, script: Path, trigger_data=b"", *, catalogue=None, work_dir=None):
        self.catalogue = catalogue or Catalogue(trigger_data)
        self.backup_path = (work_dir or root.parent) / "trigger-block-backups.json"
        self.blocks, self.backups, self.line_maps = {}, {}, {}
        self.variables, self.old_variables = [], []
        self.changed, self.retired = set(), set()
        self.old_triggers = []
        self.backup_dirty = False
        self.backup_bytes = b""
        self.backup_error = ""
        try:
            if self.backup_path.is_file():
                self.backup_bytes = self.backup_path.read_bytes()
                self.backups = json.loads(self.backup_bytes.decode("utf-8"))
                if not isinstance(self.backups, dict):
                    raise ValueError(tr("Повреждена резервная копия блоков."))
        except (OSError, ValueError) as exc:
            self.backup_error = str(exc)
            self.backups = {}
        self.wct_path = root / "war3map.wct"
        self.wtg_path = root / "war3map.wtg"
        self.script_path = script
        self.script_bytes = script.read_bytes() if script.is_file() else b""
        self.script = decode(self.script_bytes)
        self.source = {}
        self.folders = {}
        self.triggers = []
        self.order = []
        self.references_changed = False
        self.error = ""
        self.pending_folders = {}
        self.renamed_folders = {}
        self.deleted_folders = set()
        self.deleted_triggers = set()
        self.original_trigger_count = 0
        self.structured = self.wtg_path.is_file() or self.wct_path.is_file()
        if not self.structured:
            return
        try:
            self.wct_bytes = self.wct_path.read_bytes()
            self.version, self.comment, self.header, self.bodies = read_wct(self.wct_bytes)
            self.wtg_bytes = self.wtg_path.read_bytes()
            (self.folders, self.triggers, self.folder_records, self.trigger_records,
             self.variable_records, self.blocks, self.variables) = read_wtg(
                self.wtg_bytes, argument_counts(trigger_data))
            self.original_trigger_count = len(self.triggers)
            self.order = list(range(len(self.triggers)))
            self.old_triggers = list(self.triggers)
            self.old_variables = [replace(v) for v in self.variables]
            if len(self.triggers) != len(self.bodies):
                raise ValueError(f"WTG: {len(self.triggers)}, WCT: {len(self.bodies)}")
            for index, trigger in enumerate(self.triggers):
                if trigger.category not in self.folders:
                    raise ValueError(tr("{name}: неизвестная категория {category}", name=trigger.name, category=trigger.category))
                if trigger.custom and not trigger.comment:
                    self.source[index] = decode(self.bodies[index].removesuffix(b"\0"))
            if self.version:
                self.source[self.HEADER] = decode(self.header.removesuffix(b"\0"))
                imports = re.compile(r"(?mi)^[ \t]*//!\s*import[ \t]+[^\r\n]+")
                known = {line.strip() for text in self.source.values()
                         for line in imports.findall(text)}
                legacy = [line for line in imports.findall(self.script) if line.strip() not in known]
                if legacy:
                    self.source[self.HEADER] = "\n".join([*legacy, self.source[self.HEADER]])
            self._normalize_names()
        except (ValueError, OSError, RecursionError) as exc:
            self.error = str(exc)

    def _normalize_names(self):
        triggers, variables = {}, {}
        used = set()
        # Reserve existing Latin names before allocating transliterations.
        for i, t in sorted(enumerate(self.triggers), key=lambda pair: pair[1].name != pair[1].symbol):
            if t.comment:
                continue
            symbol = identifier(t.name, used)
            used.add(symbol)
            if symbol != t.symbol:
                self.triggers[i] = replace(t, name=symbol)
                self.changed.add(i)
            legacy = re.sub("[^a-zA-Z0-9_]", "_", t.name)
            # JNGP sanitizes each UTF-8 byte and appends 'u'. Match the whole
            # symbol before rewriting Trig_* callbacks with a shorter prefix.
            aliases = [legacy, t.name]
            if not t.name.isascii():
                aliases.append(re.sub(rb"[^a-zA-Z0-9_]", b"_", t.name.encode()).decode() + "u")
            for old in aliases:
                if old != symbol and old not in used:
                    triggers.setdefault(old, symbol)
        used.clear()
        for v in sorted(self.variables, key=lambda var: var.name != identifier(var.name)):
            name = identifier(v.name, used)
            used.add(name)
            if name != v.name:
                variables[v.name] = name
                variables.setdefault(re.sub("[^a-zA-Z0-9_]", "_", v.name), name)
                v.name = name
        self._references(triggers, variables)

    def _references(self, triggers, variables):
        if not triggers and not variables:
            return
        # Protect longer names (e.g. Trig_A_B_Actions when A is renamed).
        if triggers:
            prefixes = tuple(k + "_" for k in triggers)
            for t in self.triggers:
                if not t.comment and t.symbol.startswith(prefixes):
                    triggers.setdefault(t.symbol, t.symbol)
        script = rewrite(self.script, triggers, variables)
        if script != self.script:
            self.script = script
            self.references_changed = True
        for i, code in self.source.items():
            self.source[i] = rewrite(code, triggers, variables)
            if self.source[i] != code:
                self.references_changed = True
        for i, nodes in self.blocks.items():
            for root in nodes:
                for block in root.walk():
                    for arg in block.arguments:
                        while arg:
                            old = arg.value
                            if arg.kind == 1:
                                arg.value = variables.get(old, rewrite(old, triggers, variables))
                            elif block.name == "CustomScriptCode":
                                arg.value = rewrite(old, triggers, variables)
                            if old != arg.value:
                                self.changed.add(i)
                            arg = arg.index

    def move(self, index, category, row):
        """Insert at a visible row without changing the IDs used by open tabs."""
        if index not in self.order or index in self.deleted_triggers:
            raise ValueError(tr("Триггер не найден."))
        if category not in self.folders or category in self.deleted_folders:
            raise ValueError(tr("Папка не найдена."))
        siblings = [i for i in self.order if i != index and i not in self.deleted_triggers
                    and self.triggers[i].category == category]
        if not 0 <= row <= len(siblings):
            raise ValueError(tr("Недопустимая позиция триггера."))
        self.order.remove(index)
        if row < len(siblings):
            position = self.order.index(siblings[row])
        elif siblings:
            position = self.order.index(siblings[-1]) + 1
        else:
            later = list(self.folders)[list(self.folders).index(category) + 1:]
            position = next((pos for pos, i in enumerate(self.order)
                             if self.triggers[i].category in later), len(self.order))
        self.order.insert(position, index)
        if category != self.triggers[index].category:
            self.touch(index, category=category)

    def set_variables(self, variables, original_names):
        renames = {old: var.name for old, var in zip(original_names, variables)
                   if old and old != var.name}
        self.variables = variables
        self._references({}, renames)

    def filename(self, index):
        if index == self.GENERATED:
            return "war3map.j"
        if index == self.HEADER:
            return "MapHeader.j"
        trigger = self.triggers[index]
        return f"{self.folders[trigger.category]}/{trigger.name}.j"

    def draft_base(self):
        parts = (self.script_bytes, self.wtg_bytes, self.wct_bytes) if self.structured else (self.script_bytes,)
        return [hashlib.sha256(part).hexdigest() for part in parts]

    def draft(self, edits):
        return {
            "base": self.draft_base(),
            "order": self.order.copy(),
            "script": self.script if self.references_changed else None,
            "modified": {str(i): [asdict(self.triggers[i]), [asdict(b) for b in self.blocks.get(i, [])]]
                         for i in self.changed},
            "variables": [asdict(v) for v in self.variables],
            "backups": self.backups if self.backup_dirty else None,
            "retired": sorted(self.retired),
            "folders": list(self.pending_folders.values()),
            "renamed_folders": self.renamed_folders.copy(),
            "files": [[trigger.name, trigger.category, trigger.description,
                       trigger.comment, trigger.enabled, trigger.run_on_init]
                      for trigger in self.triggers[self.original_trigger_count:]],
            "sources": {str(index): text for index, text in edits.items()},
            "deleted_folders": sorted(self.deleted_folders),
            "deleted_triggers": sorted(self.deleted_triggers),
        }

    def restore_draft(self, draft):
        if draft["base"] != self.draft_base():
            raise ValueError(tr("Карта изменилась после сохранения черновика."))
        for key, name in draft.get("renamed_folders", {}).items():
            self.rename_folder(int(key), name)
        for name in draft["folders"]:
            if not isinstance(name, str) or not name.strip() or "\0" in name:
                raise ValueError(tr("Имя папки в черновике повреждено."))
            key = max(self.folders, default=-1) + 1
            self.pending_folders[key] = self.folders[key] = name
        for name, category, *metadata in draft["files"]:
            if not metadata:
                self.add_source(name, category, "jass")
                continue
            description, comment, enabled, run = metadata
            self._append_trigger(Trigger(name, description, category, not comment,
                                         comment, enabled, run), "")
        for key, (meta, nodes) in draft.get("modified", {}).items():
            index = int(key)
            if not 0 <= index < len(self.triggers):
                raise ValueError(tr("Неизвестный триггер в черновике."))
            self.triggers[index] = trigger = Trigger(**meta)
            self.changed.add(index)
            if trigger.custom:
                self.blocks.pop(index, None)
                self.source[index] = ""
            elif not trigger.comment:
                self.blocks[index] = [Block.load(n) for n in nodes]
                self.source.pop(index, None)
        order = draft.get("order", self.order)
        if sorted(order) != list(range(len(self.triggers))):
            raise ValueError(tr("Повреждён порядок триггеров."))
        self.order = list(order)
        if draft.get("script") is not None:
            if not isinstance(draft["script"], str):
                raise ValueError(tr("Повреждён текст скрипта в черновике."))
            self.script = draft["script"]
            self.references_changed = True
        if "variables" in draft:
            self.variables = [Variable(**v) for v in draft["variables"]]
        self.retired = set(draft.get("retired", []))
        if draft.get("backups") is not None:
            self.backups = draft["backups"]
            self.backup_dirty = True
        for index in draft.get("deleted_triggers", []):
            self.remove_source(index)
        for key in draft.get("deleted_folders", []):
            self.remove_folder(key)
        editable = ({index: code for index, code in self.source.items()
                     if index not in self.deleted_triggers}
                    if self.structured else {self.GENERATED: self.script})
        sources = draft["sources"]
        if set(sources) != {str(index) for index in editable}:
            raise ValueError(tr("Список исходников в черновике повреждён."))
        for index in editable:
            code = sources[str(index)]
            if not isinstance(code, str):
                raise ValueError(tr("Текст исходника в черновике повреждён."))
            editable[index] = code
        if self.structured:
            self.source.update(editable)
        return editable

    @property
    def structure_changed(self):
        return bool(self.references_changed or self.order != list(range(len(self.triggers)))
                    or self.changed or self.variables != self.old_variables
                    or self.pending_folders or self.renamed_folders or self.deleted_folders or self.deleted_triggers
                    or len(self.triggers) != self.original_trigger_count)

    def rename_folder(self, key, name):
        name = name.strip()
        if key not in self.folders or not name or any(c in name for c in "\0/\\"):
            raise ValueError(tr("Недопустимое имя папки"))
        if any(k != key and k not in self.deleted_folders and v.casefold() == name.casefold()
               for k, v in self.folders.items()):
            raise ValueError(tr("Папка с таким именем уже существует."))
        changes = self.pending_folders if key in self.pending_folders else self.renamed_folders
        changes[key] = self.folders[key] = name

    def add_folder(self, name):
        name = name.strip()
        if not name or any(char in name for char in "\0/\\"):
            raise ValueError(tr("Введите имя папки без косых черт."))
        if any(name.casefold() == folder.casefold() for folder in self.folders.values()):
            raise ValueError(tr("Папка с таким именем уже существует."))
        key = max(self.folders, default=-1) + 1
        self.pending_folders[key] = self.folders[key] = name
        return key

    def add_source(self, name, category, language):
        name = name.strip().removesuffix(".j")
        name = self._unique_name(name)
        if category not in self.folders or category in self.deleted_folders:
            raise ValueError(tr("Выберите папку для триггера."))
        code = f"library {identifier(name)}\n\nendlibrary\n" if language != "jass" else f"// {name}\n"
        return self._append_trigger(Trigger(name, "", category, True, False, True, False), code)

    def add_gui(self, name, category, nodes=None):
        index = self.add_source(name, category, "jass")
        self.triggers[index] = replace(self.triggers[index], custom=False)
        self.source.pop(index)
        self.blocks[index] = nodes or []
        self.touch(index)
        return index

    def touch(self, index, **changes):
        if index in self.blocks:
            changes["run_on_init"] = any(b.enabled and b.kind == 0 and b.name == "MapInitializationEvent"
                                         for b in self.blocks[index])
        self.triggers[index] = replace(self.triggers[index], **changes)
        self.changed.add(index)

    def _unique_name(self, name, exclude=None):
        name = name.strip()
        if not name or any(c in name for c in "\x00/\\\n\r") or name in (".", ".."):
            raise ValueError(tr("Введите корректное имя триггера."))
        others = [t for i, t in enumerate(self.triggers) if i != exclude and not t.comment]
        if any(t.name.casefold() == name.casefold() for t in others):
            raise ValueError(tr("Триггер с таким именем уже существует."))
        symbol = identifier(name, (t.symbol for t in others))
        return name if symbol == identifier(name) else symbol

    def rename(self, index, name):
        name = self._unique_name(name, index)
        old = self.triggers[index].symbol
        self.touch(index, name=name)
        if old != self.triggers[index].symbol:
            self.retired.add(old)
            self._references({old: self.triggers[index].symbol}, {})

    def generate(self, index, vjass=False):
        gen = Generator(self.catalogue, self.variables, self.triggers[index], vjass)
        try:
            code = gen.generate(self.blocks[index])
        except BlockError as exc:
            exc.index = index
            raise
        self.line_maps[index] = gen.mapping
        return code

    def convert(self, index, vjass=False):
        if self.backup_error:
            raise ValueError(self.backup_error)
        code = self.generate(index, vjass)
        trigger = self.triggers[index]
        self.backups[trigger.name] = [asdict(trigger), [asdict(n) for n in self.blocks.pop(index)]]
        self.backup_dirty = True
        self.source[index] = code
        self.touch(index, custom=True)
        return code

    def restore_blocks(self, index):
        trigger = self.triggers[index]
        meta, nodes = self.backups[trigger.name]
        blocks = [Block.load(n) for n in nodes]
        for root in blocks:
            for n in root.walk():
                spec = self.catalogue.defs.get((n.kind, n.name))
                if not spec or len(spec.types) != len(n.arguments):
                    raise ValueError(tr("Недоступно описание блока {name}.", name=n.name))
        self.blocks[index] = blocks
        self.source.pop(index, None)
        self.bodies[index] = b""
        self.touch(index, custom=False, initially_off=meta["initially_off"], description=meta["description"])

    def _append_trigger(self, trigger, code):
        index = len(self.triggers)
        self.order.append(index)
        self.triggers.append(trigger)
        self.bodies.append(b"")
        if not trigger.comment:
            self.source[index] = code
        return index

    def import_triggers(self, donor, indexes, folder_keys, *, require_code=False):
        """Copy classic trigger metadata and WCT source into new records."""
        indexes = sorted(set(indexes))
        selected = [(index, donor.triggers[index]) for index in indexes]
        used = {trigger.symbol.casefold() for i, trigger in enumerate(self.triggers)
                if i not in self.deleted_triggers and not trigger.comment}
        gui_symbols = {trigger.symbol for index, trigger in selected
                       if not trigger.comment and index not in donor.source}
        gui_code = {symbol: [] for symbol in gui_symbols}
        if gui_symbols:
            names = sorted({trigger.symbol for trigger in donor.triggers if not trigger.comment},
                           key=len, reverse=True)
            action_name = re.compile(r"^Trig_(" + "|".join(map(re.escape, names)) + r")_")
            for match in FUNCTION.finditer(donor.script):
                name = match[1]
                if name.startswith("InitTrig_"):
                    owner = name.removeprefix("InitTrig_")
                else:
                    action = action_name.match(name)
                    owner = action[1] if action else None
                if owner in gui_code:
                    gui_code[owner].append(match[0].strip())
        payload = []
        for index, trigger in selected:
            if not trigger.comment:
                symbol = trigger.symbol.casefold()
                if symbol in used:
                    raise ValueError(tr("Триггер с таким именем уже существует: {name}", name=trigger.name))
                used.add(symbol)
            code = donor.source.get(index)
            if not trigger.comment and code is None:
                code = "\n\n".join(gui_code[trigger.symbol])
                if not code and (trigger.enabled or require_code):
                    raise ValueError(tr("В игровом скрипте карты отсутствует код GUI-триггера {name}.", name=trigger.name))
                if code:
                    variable = f"gg_trg_{trigger.symbol}"
                    if re.search(rf"\b{variable}\b", code):
                        code = f"globals\n    trigger {variable} = null\nendglobals\n\n" + code
            payload.append((trigger, code or ""))

        existing = {name.casefold(): key for key, name in self.folders.items()
                    if key not in self.deleted_folders}
        remap = {}
        all_folders = set(folder_keys) | {trigger.category for trigger, _ in payload}
        for key, name in donor.folders.items():
            if key not in all_folders:
                continue
            new_key = existing.get(name.casefold())
            if new_key is None:
                new_key = max(self.folders, default=-1) + 1
                self.pending_folders[new_key] = self.folders[new_key] = name
                existing[name.casefold()] = new_key
            remap[key] = new_key
        added = [self._append_trigger(replace(trigger, category=remap[trigger.category],
                                              custom=not trigger.comment), code)
                 for trigger, code in payload]
        return added

    def remove_source(self, index):
        if not isinstance(index, int) or not 0 <= index < len(self.triggers):
            raise ValueError(tr("Триггер не найден."))
        self.deleted_triggers.add(index)

    def remove_folder(self, key):
        if key not in self.folders:
            raise ValueError(tr("Папка не найдена."))
        self.deleted_folders.add(key)
        self.deleted_triggers.update(index for index, trigger in enumerate(self.triggers)
                                     if trigger.category == key)

    def serialize_wtg(self):
        if not self.structure_changed:
            return self.wtg_bytes
        folders = dict(self.folder_records)
        for key, name in self.renamed_folders.items():
            folders[key] = folders[key][:4] + name.encode("utf-8") + b"\0" + folders[key][-4:]
        folders.update((key, struct.pack("<i", key) + name.encode("utf-8") + b"\0" + bytes(4))
                       for key, name in self.pending_folders.items())
        triggers = list(self.trigger_records) + [b""] * (len(self.triggers) - self.original_trigger_count)
        for index in self.changed | set(range(self.original_trigger_count, len(self.triggers))):
            trigger = self.triggers[index]
            nodes = self.blocks.get(index, [])
            triggers[index] = (string(trigger.name) + string(trigger.description)
                               + struct.pack("<7i", trigger.comment, trigger.enabled, trigger.custom,
                                             trigger.initially_off, trigger.run_on_init, trigger.category, len(nodes))
                               + b"".join(n.pack() for n in nodes))
        variables = self.variable_records
        if self.variables != self.old_variables:
            variables = variables[:4] + integer(len(self.variables)) + b"".join(v.pack() for v in self.variables)
        return b"".join((self.wtg_bytes[:8], struct.pack("<i", len(folders) - len(self.deleted_folders)),
                         *(record for key, record in folders.items() if key not in self.deleted_folders),
                         variables,
                         struct.pack("<i", len(triggers) - len(self.deleted_triggers)),
                         *(triggers[index] for index in self.order
                           if index not in self.deleted_triggers)))

    def serialize(self, edits):
        def blob(index, raw):
            code = edits.get(index)
            original = decode(raw.removesuffix(b"\0"))
            if code is not None and code != original.replace("\r\n", "\n").replace("\r", "\n"):
                if "\0" in code:
                    raise ValueError(tr("Текст триггера содержит нулевой символ."))
                newline = "\r\n" if "\r\n" in original else "\n"
                raw = code.replace("\n", newline).encode("utf-8") + b"\0" if code else b""
            return struct.pack("<i", len(raw)) + raw

        result = [struct.pack("<i", self.version)]
        if self.version:
            result.extend((self.comment + b"\0", blob(self.HEADER, self.header)))
        result.append(struct.pack("<i", len(self.bodies) - len(self.deleted_triggers)))
        result.extend(blob(index, self.bodies[index]) for index in self.order
                      if index not in self.deleted_triggers)
        return b"".join(result)

    def variable_code(self, changed, declarations):
        init = []
        for v in self.variables:
            if v.name not in changed:
                continue
            name = "udg_" + v.name
            base = self.catalogue.base(v.type)
            declarations.append(f"    {base} {'array ' if v.array else ''}{name}")
            default = self.catalogue.defaults.get(v.type, self.catalogue.defaults.get(base))
            if v.initialized:
                value = (self.catalogue.params[v.value][1] if v.value in self.catalogue.params
                         else self.catalogue.literal(v.value, v.type))
            else:
                value = default
            if not value:
                continue
            if v.array:
                init += ["    set wc3Index = 0", "    loop", f"        exitwhen wc3Index > {v.size}",
                         f"        set {name}[wc3Index] = {value}", "        set wc3Index = wc3Index + 1", "    endloop"]
            else:
                init.append(f"    set {name} = {value}")
        return init

    @staticmethod
    def update_initializers(code, changed, init):
        lines = code.splitlines()
        result = []
        for line in lines[:-1]:
            match = re.match(r"\s*set\s+udg_(\w+)\s*(?:\[.*?\])?\s*=", line)
            if not match or match[1] not in changed:
                result.append(line)
        if any("wc3Index" in line for line in init) and not re.search(r"local\s+integer\s+wc3Index\b", code):
            result.insert(1, "    local integer wc3Index")
        return "\n".join(result + init + ["endfunction"])

    def assemble(self, edits):
        """Rebuild the compiler input from WCT and the World Editor portions of JASS."""
        if not self.structured:
            return edits[self.GENERATED], []
        if self.error:
            raise ValueError(self.error)
        baseline = self.script.replace("\r\n", "\n")
        functions = list(FUNCTION.finditer(baseline))
        names = [match[1] for match in functions]
        global_block = GLOBALS.search(baseline)
        if not global_block or not {"InitGlobals", "main", "config"}.issubset(names):
            raise ValueError(tr("Не удалось распознать скрипт World Editor."))
        start, stop = names.index("InitGlobals"), names.index("config")
        if not start < names.index("main") < stop:
            raise ValueError(tr("Неверный порядок функций World Editor."))
        edits = dict(edits)
        # A previous incomplete build may already have lost the initializer.
        # Recover it from the enabled GUI blocks without inventing melee rules.
        existing_functions = set(names)
        missing = {i for i in self.blocks if self.triggers[i].run_on_init
                   and "InitTrig_" + self.triggers[i].symbol not in existing_functions}
        regenerate = (self.changed | missing) - self.deleted_triggers
        for i in regenerate:
            if i in self.blocks and self.triggers[i].enabled:
                edits[i] = self.generate(i)
        managed = {self.triggers[i].symbol for i in regenerate if not self.triggers[i].comment}
        deleted = {self.triggers[index].symbol for index in self.deleted_triggers
                   if not self.triggers[index].comment}
        custom = {trigger.symbol for trigger in self.triggers if trigger.custom and not trigger.comment}
        # A source-only save leaves the last playable JASS in the archive.
        # After reopening, retired/deleted_triggers no longer record those deletions.
        live = "\n".join(text for i, text in edits.items() if i not in self.deleted_triggers
                         and (i == self.HEADER or i >= 0 and self.triggers[i].enabled))
        active = {t.symbol for i, t in enumerate(self.triggers)
                  if i not in self.deleted_triggers and t.enabled and not t.comment and not t.custom}
        active.update(re.findall(r"(?m)^\s*function\s+InitTrig_(\w+)\s+takes\b", live))
        orphaned = {name[9:] for name in names if name.startswith("InitTrig_")} - active
        deleted |= self.retired | managed | orphaned
        deleted_globals = {f"gg_trg_{symbol}" for symbol in deleted}
        deleted_inits = {f"InitTrig_{symbol}" for symbol in deleted}
        skipped = deleted | custom
        symbols = sorted(deleted | {trigger.symbol for trigger in self.triggers if not trigger.comment},
                         key=len, reverse=True)
        trigger_function = (re.compile(r"^Trig_(" + "|".join(map(re.escape, symbols)) + r")_")
                            if symbols else None)
        declarations = re.compile(r"^[ \t]*\w+\s+(?:array\s+)?((?:udg_|gg_)\w+)\b")
        generated_globals = [line for line in global_block[1].splitlines()
                             if (decl := declarations.match(line)) and decl[1] not in deleted_globals]
        init_vars = None
        if self.variables != self.old_variables:
            names_changed = {v.name for v in self.variables + self.old_variables
                             if v not in self.variables or v not in self.old_variables}
            generated_globals = [s for s in generated_globals if declarations.match(s)[1] not in
                                 {"udg_" + n for n in names_changed}]
            init_vars = self.variable_code(names_changed, generated_globals)
        # Preserve untouched World Editor functions verbatim in their model slots.
        owners = {t.symbol: i for i, t in enumerate(self.triggers)
                  if not t.comment and t.enabled and i not in self.deleted_triggers}
        for match in functions:
            name = match[1]
            action = trigger_function.match(name) if trigger_function else None
            symbol = action[1] if action else name.removeprefix("InitTrig_") if name.startswith("InitTrig_") else None
            i = owners.get(symbol)
            if i is not None and symbol not in skipped:
                edits[i] = edits.get(i, "") + match[0].strip() + "\n"
        # Custom WCT sources can carry their own globals. Avoid copying a
        # second declaration from the last compiled map on the next save.
        declared = {handle for i, text in edits.items() if i not in self.deleted_triggers
                    and (i < 0 or self.triggers[i].enabled)
                    for handle in re.findall(r"(?m)^[ \t]*trigger\s+(gg_trg_\w+)\b", text)}
        generated_globals = [line for line in generated_globals if declarations.match(line)[1] not in declared]
        existing = declared | {declarations.match(s)[1] for s in generated_globals}
        for i in self.order:
            trigger = self.triggers[i]
            if i in self.deleted_triggers or not trigger.enabled or i not in edits:
                continue
            handles = {"gg_trg_" + trigger.symbol}
            if self.folders[trigger.category].casefold() == "triggerapi":
                handles.update("gg_trg_" + name for name in re.findall(
                    r"(?m)^\s*function\s+InitTrig_(\w+)\s+takes\b", edits[i]))
            for handle in sorted(handles - existing):
                if re.search(rf"\b{handle}\b", edits[i]):
                    generated_globals.append(f"    trigger {handle} = null")
                    existing.add(handle)
        parts = ["globals\n" + "\n".join(generated_globals) + "\nendglobals\n"]
        spans = []
        source_functions = set()
        init_order = {}
        initializers = set()
        line = parts[0].count("\n") + 1
        for index in (self.HEADER, *self.order):
            if index in self.deleted_triggers or index not in edits or (index >= 0 and not self.triggers[index].enabled):
                continue
            code = edits[index].replace("\r\n", "\n")
            # A custom trigger may own several free functions besides InitTrig_*.
            # JassHelper sometimes emits those after InitGlobals in war3map.j.
            for match in FUNCTION.finditer(code):
                function = match[1]
                source_functions.add(function)
                if index >= 0 and function.startswith("InitTrig_"):
                    trigger = self.triggers[index]
                    if (function == "InitTrig_" + trigger.symbol or
                            self.folders[trigger.category].casefold() == "triggerapi"):
                        init_order.setdefault(function, index)
            for library, function in LIBRARY_INIT.findall(code):
                initializers.update((function, f"{library}__{function}", f"{library}___{function}"))
            part = code.rstrip("\n") + "\n"
            count = part.count("\n")
            spans.append((line, line + count, index))
            line += count
            parts.append(part)

        terrain_source = "library EvialTerrainPlacementsSource " in self.source.get(self.HEADER, "")
        deleted_inits.update(init_order)
        new_init = "".join(f"    call {fn}()\n" for fn in init_order)
        run_handles = ["gg_trg_" + fn.removeprefix("InitTrig_") for fn, i in init_order.items()
                       if self.triggers[i].run_on_init and
                       re.search(rf"\bgg_trg_{fn.removeprefix('InitTrig_')}\b", edits[i])]
        deleted_globals.update(run_handles)
        new_run = "".join(f"    call ConditionalTriggerExecute({handle})\n" for handle in run_handles)

        # Our compiler can place GUI functions before InitGlobals. Preserve
        # those helpers on subsequent saves, just like World Editor functions.
        earlier = []
        for match in functions[:start]:
            owner = trigger_function.match(match[1]) if trigger_function else None
            if owner or (match[1].startswith("InitTrig_") and match[1][9:] in symbols):
                earlier.append(match)
        # Timer callbacks can be standalone functions in the generated tail.
        # Drop only callbacks owned exclusively by removed triggers.
        tail = [*earlier, *functions[start:stop + 1]]
        callbacks = set()
        retained = [live]
        for match in tail:
            owner = trigger_function.match(match[1]) if trigger_function else None
            if (match[1].startswith("InitTrig_") and match[1][9:] in orphaned
                    or owner and owner[1] in orphaned):
                callbacks.update(re.findall(r"\bfunction\s+(\w+)\s*[,)]", match[0]))
            else:
                retained.append(match[0].strip().split("\n", 1)[-1])
        referenced = set(re.findall(r"\b\w+\b", "\n".join(retained)))
        stale_callbacks = callbacks - referenced
        # Initializers emitted for deleted libraries point to compiled functions
        # before InitGlobals that are no longer part of the new source.
        obsolete_initializers = {name for name in names[:start]
                                 if "__" in name and name not in source_functions
                                 and name.split("__", 1)[0] not in referenced}
        main = functions[names.index("main")][0]
        init_slot = ("InitCustomTriggers" if re.search(r"\bcall\s+InitCustomTriggers\s*\(", main)
                     else "main")
        run_slot = ("RunInitializationTriggers" if re.search(r"\bcall\s+RunInitializationTriggers\s*\(", main)
                    else "main")
        for match in tail:
            if match[1] in stale_callbacks:
                continue
            name = match[1]
            if name in source_functions and name not in {"main", "config", "InitGlobals"}:
                continue
            if terrain_source and name in TERRAIN_FUNCTIONS:
                continue
            owner = trigger_function.match(name) if trigger_function else None
            if (name.startswith("InitTrig_") and name.removeprefix("InitTrig_") in skipped
                    or owner and owner[1] in skipped):
                continue
            code = INIT_HELPER.sub("", match[0]).strip()
            if name == "main":
                # JassHelper inserts these calls again for library initializers.
                replaced = initializers | obsolete_initializers
                code = INIT_CALL.sub(lambda m: "" if m[1] in replaced else m[0], code)
            if terrain_source and name == "main":
                code = TERRAIN_CALL.sub("", code)
            if name == "InitGlobals" and init_vars is not None:
                code = self.update_initializers(code, names_changed, init_vars)
            if name in {"InitCustomTriggers", "RunInitializationTriggers", "main"}:
                init = new_init if name == init_slot else ""
                run = new_run if name == run_slot else ""
                # Keep unrelated lines in place. Replace each chain once, at
                # its original position, even for maps with calls in main.
                lines = []
                for line in code.splitlines():
                    call = re.match(r"\s*call\s+(\w+)\s*\(\s*(\w*)\s*\)", line)
                    if call and call[1] in deleted_inits:
                        lines.extend(init.splitlines())
                        init = ""
                        continue
                    if call and call[1] in {"ConditionalTriggerExecute", "TriggerExecute"} and call[2] in deleted_globals:
                        lines.extend((init + run).splitlines())
                        init = run = ""
                        continue
                    if call and call[1] == "RunInitializationTriggers":
                        lines.extend(init.splitlines())
                        init = ""
                    if line.strip().startswith("endfunction"):
                        lines.extend((init + run).splitlines())
                    lines.append(line)
                code = "\n".join(lines)
            parts.append(code + "\n")
        return "".join(parts), spans

    def write(self, edits, compiled, *, commit=None):
        """Stage trigger metadata, sources and the game script before replacing them."""
        if self.error:
            raise ValueError(self.error)
        if not isinstance(compiled, bytes) or not compiled.strip():
            raise ValueError(tr("Отсутствует результат компиляции карты."))
        updates = [(self.script_path, self.script_bytes, compiled)]
        if self.structured:
            updates.extend(((self.wct_path, self.wct_bytes, self.serialize(edits)),
                            (self.wtg_path, self.wtg_bytes, self.serialize_wtg())))
        archive_files = {target.name: data for target, _, data in updates}
        if self.backup_dirty:
            previous = self.backup_bytes
            updates.append((self.backup_path, previous, json.dumps(self.backups, ensure_ascii=False,
                                                                  indent=2).encode("utf-8")))
        for target, before, _ in updates:
            if (target.read_bytes() if target.is_file() else b"") != before:
                raise ValueError(tr("{name} изменился после открытия редактора.", name=target.name))
        updates = [(target, before, after) for target, before, after in updates if before != after]
        if not updates:
            return bool(commit(archive_files)) if commit is not None else False
        with TemporaryDirectory(prefix="wc3_save_", dir=self.script_path.parent,
                                ignore_cleanup_errors=True) as temp:
            staging = Path(temp)
            applied = []
            for target, before, after in updates:
                (staging / target.name).write_bytes(after)
                if target.exists():
                    (staging / (target.name + ".previous")).write_bytes(before)
            try:
                for target, _, _ in updates:
                    replace_file(staging / target.name, target)
                    applied.append(target)
                # Keep the previous working files until the archive has been verified.
                if commit is not None:
                    commit(archive_files)
            except Exception:
                for target in reversed(applied):
                    backup = staging / (target.name + ".previous")
                    if backup.is_file():
                        replace_file(backup, target)
                    else:
                        target.unlink()
                raise
        return True


def verify_game_script(root, helper, scripts):
    """Validate the exact JASS payload used by Warcraft before the test launch."""
    path = root / "war3map.j"
    if not path.is_file():
        return
    text = decode(path.read_bytes())
    names = set()
    for match in FUNCTION.finditer(text):
        if match[1] in names:
            raise ValueError(tr("В war3map.j функция {name} определена дважды.", name=match[1]))
        names.add(match[1])
    if not {"main", "config"}.issubset(names):
        raise ValueError(tr("В war3map.j отсутствует main или config."))
    if re.search(r"(?mi)^\s*//!\s*import\b", text):
        raise ValueError(tr("В war3map.j есть необработанный импорт. Скомпилируйте скрипт карты."))
    if not helper:
        return
    checker = Path(helper).with_name("pjass.exe")
    if not checker.is_file() or not Path(scripts.get("blizzard", "")).is_file():
        return
    if not Path(scripts.get("common", "")).is_file():
        return
    with compiler_temp("wc3_map_check_") as temp:
        # Older pJass builds accept only system-encoded command line paths.
        folder = Path(temp)
        script_files = dict(scripts)
        script_files["war3map"] = path
        paths = []
        for name, source in ((name, script_files[name]) for name in ("common", "blizzard", "war3map")):
            copy = folder / f"{name}.j"
            if Path(source) != copy:
                copy.write_bytes(Path(source).read_bytes())
            paths.append(str(copy))
        local = folder / checker.name
        local.write_bytes(checker.read_bytes())
        proc = subprocess.run(command_for(executable(local), paths), capture_output=True, cwd=folder,
                              timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if proc.returncode:
            raise ValueError(decode(proc.stdout + b"\n" + proc.stderr).strip()
                             or f"pJass: {proc.returncode}")
