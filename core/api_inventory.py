"""Read-only comparison of vJASS library declarations. Never run map code."""
from collections import Counter
from dataclasses import dataclass, replace
import re
from zipfile import is_zipfile

from core.api_archive_merger import ApiArchiveMerger
from core.mpq import open_mpyq_archive
from core.trigger_project import read_wct, read_wtg, argument_counts, decode
from utils.i18n import tr

_DECL = re.compile(r"(?m)^[ \t]*library(?:_once)?[ \t]+([A-Za-z_]\w*)\b")
_IGNORE = re.compile(r'//[^\n]*|/\*[\s\S]*?(?:\*/|\Z)|"(?:[^"\\]|\\.)*(?:"|\Z)')


def declarations(code):
    text = _IGNORE.sub(lambda m: "\n" * m[0].count("\n") or " ", code.replace("\r", "\n"))
    return _DECL.findall(text)


def reference_groups(archive, trigger_data=b"", *, previews=None):
    """Keep source text only for an explicit read-only editor preview."""
    groups = []

    def record(label, text):
        names = tuple(dict.fromkeys(declarations(text)))
        if names:
            groups.append((label, names))
            if previews is not None:
                previews.append(text)

    if is_zipfile(archive.path):
        for label, text, _ in archive._read(trigger_data):
            record(label, text)
    else:
        with open_mpyq_archive(archive.path) as mpq:
            raw = mpq.read_file("war3map.wct")
            if not raw:
                raise ValueError(tr("В TriggerAPI.w3x нет исходников WCT."))
            _, _, header, bodies = read_wct(raw)
            record("MapHeader.j", decode(header.rstrip(b"\0")))
            try:
                metadata = mpq.read_file("war3map.wtg")
                _, triggers, *_ = read_wtg(metadata or b"", argument_counts(trigger_data))
            except (ValueError, RecursionError):
                triggers = []
            for i, source in enumerate(bodies):
                if source:
                    label = triggers[i].name if len(triggers) == len(bodies) else f"WCT #{i + 1}"
                    record(label, decode(source.rstrip(b"\0")))
    if not groups:
        raise ValueError(tr("В TriggerAPI.w3x не найдены объявления library или library_once."))
    return tuple(groups)


def reference_names(archive, trigger_data=b""):
    return {name for _, names in reference_groups(archive, trigger_data) for name in names}


@dataclass(frozen=True)
class LibraryReport:
    rows: tuple = ()
    error: str = ""
    groups: tuple = ()

    def missing_groups(self):
        missing = {name for name, state in self.rows if state == "missing"}
        return tuple((i, label, tuple(n for n in names if n in missing))
                     for i, (label, names) in enumerate(self.groups) if missing.intersection(names))

    @property
    def summary(self):
        if self.error:
            return tr("TriggerAPI · сверка недоступна")
        present = sum(state == "ok" for _, state in self.rows)
        return tr("TriggerAPI · подтверждено {present} из {total}", present=present, total=len(self.rows))

    def text(self):
        if self.error:
            return self.summary + "\n\n" + self.error
        labels = {"missing": tr("Отсутствуют"), "disabled": tr("Только в отключённых триггерах"),
                  "duplicate": tr("Повторные объявления"), "unknown": tr("Активность неизвестна"),
                  "ok": tr("Есть в активных исходниках")}
        lines = [self.summary, tr("Сверка по именам библиотек в исходниках. Версии и реализация не сравниваются.")]
        for key, label in labels.items():
            items = [name for name, state in self.rows if state == key]
            if items:
                lines.extend(["", f"{label} ({len(items)})", *items])
        return "\n".join(lines)


def compare_libraries(required, sources):
    active, disabled, unknown = Counter(), set(), set()
    for enabled, code in sources:
        group = unknown if enabled is None else active if enabled else disabled
        group.update(declarations(code))

    def status(name):
        if active[name] > 1:
            return "duplicate"
        if name in unknown:
            return "unknown"
        if active[name]:
            return "ok"
        return "disabled" if name in disabled else "missing"

    return LibraryReport(tuple((name, status(name)) for name in sorted(required)))


def _saved_sources(root, trigger_data):
    wct = root / "war3map.wct"
    if not wct.is_file():
        raise ValueError(tr("Нет WCT открытой карты. По скомпилированному JASS подтвердить наличие библиотек нельзя."))
    _, _, header, bodies = read_wct(wct.read_bytes())
    yield True, decode(header.rstrip(b"\0"))
    try:
        _, triggers, *_ = read_wtg((root / "war3map.wtg").read_bytes(), argument_counts(trigger_data))
    except (OSError, ValueError, RecursionError):
        triggers = []
    for i, raw in enumerate(bodies):
        enabled = None
        if len(triggers) == len(bodies):
            t = triggers[i]
            enabled = t.custom and t.enabled and not t.comment
        yield enabled, decode(raw.rstrip(b"\0"))


def audit(root, trigger_data=b"", *, archive=None, project=None, edits=None, groups=None, previews=None):
    try:
        if groups is None:
            groups = reference_groups(archive or ApiArchiveMerger(), trigger_data, previews=previews)
        required = {name for _, names in groups for name in names}
        if project is None:
            sources = _saved_sources(root, trigger_data)
        else:
            if project.error or not project.structured:
                raise ValueError(project.error or tr("Недоступны исходники WTG/WCT."))
            sources = ((i == project.HEADER or project.triggers[i].enabled, text)
                       for i, text in edits.items() if i not in project.deleted_triggers)
        return replace(compare_libraries(required, sources), groups=groups)
    except Exception as exc:
        # A missing, unsupported or corrupt reference must never prevent map opening.
        return LibraryReport(error=str(exc) or type(exc).__name__)
