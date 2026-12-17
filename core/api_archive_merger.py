"""Stage local ZIP trigger sources in an open editor, without writing map files."""
from dataclasses import replace
from pathlib import Path
import re
import sys
from zipfile import ZipFile, BadZipFile

from core.trigger_project import Trigger, argument_counts, decode, read_wct, read_wtg
from core.trigger_names import identifier
from utils.i18n import tr

_INIT = re.compile(r"(?m)^\s*function\s+InitTrig_(\w+)\s+takes\b")
_LIBRARY = re.compile(r"(?m)^\s*library(?:_once)?\s+(\w+)")
_ENTRY = re.compile(r"(?m)^\s*function\s+(?:main|config)\s+takes\b")


class ApiArchiveMerger:
    def __init__(self, path=None):
        root = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
        self.path = Path(path) if path else root / "TriggerAPI.w3x"

    def _read(self, trigger_data):
        files = {}
        total = 0
        try:
            with ZipFile(self.path) as archive:
                for entry in archive.infolist():
                    name = entry.filename.replace("\\", "/").rsplit("/", 1)[-1]
                    key = name.casefold()
                    if key not in ("war3map.wtg", "war3map.wct") and not key.endswith((".j", ".vj", ".jass")):
                        continue
                    total += entry.file_size
                    if total > 64 * 1024 * 1024 or key in files:
                        raise ValueError(tr("Слишком большой архив API или повтор имени файла: {name}", name=name))
                    files[key] = name, archive.read(entry)
        except BadZipFile as exc:
            raise ValueError(tr("TriggerAPI.w3x не является корректным ZIP-архивом.")) from exc

        if "war3map.wct" in files or "war3map.wtg" in files:
            if not {"war3map.wct", "war3map.wtg"} <= files.keys():
                raise ValueError(tr("Для импорта нужны оба файла WTG и WCT."))
            _, triggers, *_ = read_wtg(files["war3map.wtg"][1], argument_counts(trigger_data))
            _, _, header, bodies = read_wct(files["war3map.wct"][1])
            if len(triggers) != len(bodies):
                raise ValueError(tr("Количество записей WTG и WCT не совпадает."))
            if header.rstrip(b"\0").strip():
                yield "ApiHeader", decode(header.rstrip(b"\0")), None
            for trigger, body in zip(triggers, bodies):
                if trigger.custom and not trigger.comment and body.rstrip(b"\0").strip():
                    yield trigger.name, decode(body.rstrip(b"\0")), trigger
            # The compiled map contains the same functions as WCT.
            files.pop("war3map.j", None)
        for key, (name, data) in files.items():
            if key.endswith((".wtg", ".wct")):
                continue
            code = decode(data)
            if code.strip():
                yield Path(name).stem, code, None

    def merge(self, project, trigger_data=b"", *, update=False):
        if not project.structured or project.error:
            raise ValueError(tr("Для импорта API нужны доступные исходники WTG и WCT."))
        records = list(self._read(trigger_data))
        if not records:
            raise ValueError(tr("В архиве API нет текстовых триггеров."))
        folder = next((k for k, name in project.folders.items()
                       if name.casefold() == "triggerapi" and k not in project.deleted_folders), None)
        owners = {t.symbol.casefold(): i for i, t in enumerate(project.triggers)
                  if not t.comment and i not in project.deleted_triggers}
        known = set()
        known_inits = set(owners)
        for i, code in project.source.items():
            if i not in project.deleted_triggers:
                known.update(_LIBRARY.findall(code))
                known_inits.update(s.casefold() for s in _INIT.findall(code))
        pending = []
        seen = set()
        for name, code, meta in records:
            if "\0" in code or _ENTRY.search(code):
                raise ValueError(tr("Ожидается исходник API без main/config: {name}", name=name))
            inits = _INIT.findall(code)
            if len(inits) == 1 and identifier(name) != inits[0]:
                name = inits[0]
            key = identifier(name).casefold()
            libraries = set(_LIBRARY.findall(code))
            index = owners.get(key)
            if key in seen:
                continue
            seen.add(key)
            if index is not None:
                # Only replace records owned by this importer.
                if (not update or folder is None or project.triggers[index].category != folder
                        or index not in project.source or project.source[index] == code):
                    continue
                previous = set(_LIBRARY.findall(project.source[index]))
            else:
                previous = set()
            old_inits = {s.casefold() for s in _INIT.findall(project.source.get(index, ""))}
            init_names = {s.casefold() for s in inits}
            if init_names & (known_inits - old_inits) or libraries & (known - previous):
                continue
            known.update(libraries)
            known_inits.update(init_names)
            pending.append((index, name, code, meta))

        if pending and folder is None:
            folder = project.add_folder("TriggerAPI")
        for index, name, code, meta in pending:
            if index is None:
                trigger = (replace(meta, name=name, category=folder) if meta else
                           Trigger(name, "", folder, True, False, True, False))
                project._append_trigger(trigger, code)
            else:
                project.source[index] = code
                project.changed.add(index)
        return len(pending)
