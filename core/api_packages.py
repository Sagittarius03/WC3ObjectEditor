"""Per-map API packages imported through the classic trigger project model."""
from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
import logging
from pathlib import Path
import re
import shutil
import sys
import tempfile
from zipfile import ZipFile, is_zipfile

from core.api_inventory import declarations
from core.mpq import MPQ, open_mpyq_archive
from core.trigger_project import TriggerProject, decode
from utils.i18n import tr


def package_directory():
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
    return base / "APIs"


def install_bundled_packages(source: Path, target: Path) -> None:
    """Install new examples on startup, preserving local edits and legacy selections."""
    for item in source.rglob("*"):
        if not item.is_file() or item.is_symlink():
            continue
        destination = target / item.relative_to(source)
        # The ZIP still needs the legacy name for existing updaters.
        if destination == target / "TriggerAPI.w3x" and not destination.exists():
            destination = target / "MemHack v1.7.w3x"
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            if not destination.exists():
                shutil.copy2(item, destination)
        except OSError:
            # A user file blocking one folder should not prevent unrelated imports.
            logging.getLogger("app").exception("Could not install API example %s", destination)


def selection_key(work_dir):
    key = sha256(str(Path(work_dir).resolve()).encode()).hexdigest()
    return f"trigger/packages/{key}"


def packages(directory):
    if not directory.is_dir():
        return []
    return sorted((p for p in directory.rglob("*") if p.suffix.lower() in {".w3x", ".w3m", ".j"}
                   and not p.is_symlink() and p.is_file()), key=lambda p: (p.name.casefold(), p.name))


def package_folder(filename):
    return "API · " + " · ".join(Path(filename).with_suffix("").parts)


def package_key(path, directory):
    """Stable display/selection path for packages nested under APIs."""
    return Path(path).relative_to(directory).as_posix()


def donor_project(path, trigger_data):
    """Open a donor map with the same WTG/WCT/JASS model as manual map import."""
    with tempfile.TemporaryDirectory(prefix="wc3-api-donor-") as temp:
        root = Path(temp)
        if is_zipfile(path):
            with ZipFile(path) as archive:
                members = {name.replace("\\", "/").casefold(): name for name in archive.namelist()}
                for internal, output in (("war3map.wtg", "war3map.wtg"),
                                         ("war3map.wct", "war3map.wct"),
                                         ("war3map.j", "war3map.j"),
                                         ("scripts/war3map.j", "war3map.j")):
                    name = members.get(internal)
                    if name and not (root / output).exists():
                        (root / output).write_bytes(archive.read(name))
        else:
            try:
                _extract_sources(path, root)
            except (ValueError, OSError, RuntimeError, NotImplementedError):
                # Preserve MPQEditor support for archives mpyq cannot decode.
                archive = MPQ(path)
                for name in ("war3map.wtg", "war3map.wct", "war3map.j"):
                    archive.extract(name, root, verbose=False)
                if not (root / "war3map.j").exists():
                    script = archive.extract(r"scripts\war3map.j", root, verbose=False)
                    if script:
                        (root / "war3map.j").write_bytes(Path(script).read_bytes())
        if not (root / "war3map.j").is_file():
            (root / "war3map.j").write_bytes(b"")
        donor = TriggerProject(root, root / "war3map.j", trigger_data)
        if not donor.structured:
            raise ValueError(tr("В карте отсутствуют исходники WTG и WCT."))
        if donor.error:
            raise ValueError(donor.error)
        return donor


def _extract_sources(path, root):
    with open_mpyq_archive(path) as archive:
        for internal, output in (("war3map.wtg", "war3map.wtg"),
                                 ("war3map.wct", "war3map.wct"),
                                 ("war3map.j", "war3map.j"),
                                 (r"scripts\war3map.j", "war3map.j")):
            target = root / output
            if target.exists():
                continue
            try:
                data = archive.read_file(internal)
            except (ValueError, KeyError, OSError, RuntimeError, NotImplementedError):
                data = None
            if data:
                target.write_bytes(data)
    if not all((root / name).is_file() for name in ("war3map.wtg", "war3map.wct")):
        raise ValueError("Нет исходников триггеров")


@dataclass
class ImportReport:
    added: list[int] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def summary(self):
        return tr("Пакеты API · добавлено {added}, пропущено {skipped}",
                  added=len(self.added), skipped=len(self.notes))


def import_packages(project, directory, enabled, trigger_data, edits):
    """Automatically import API donors through the same project path as map import."""
    report = ImportReport()
    if not enabled:
        return report
    if not project.structured or project.error:
        raise ValueError(tr("Для импорта нужны исходники WTG и WCT."))
    paths = {package_key(p, directory): p for p in packages(directory)}
    used = {trigger.symbol.casefold() for i, trigger in enumerate(project.triggers)
            if i not in project.deleted_triggers and not trigger.comment}
    known = set()

    def signatures(code):
        # Private helpers in separate vJASS libraries may share names.
        result = {("library", key) for key in declarations(code)}
        result.update(("function", name) for name in re.findall(
            r"(?m)^[ \t]*(?:constant[ \t]+)?function[ \t]+(\w+)[ \t]+takes\b", code))
        result.add(("source", code.replace("\r", "").strip()))
        return result

    for i, code in {**project.source, **edits}.items():
        if i not in project.deleted_triggers and code.strip():
            known.update(signatures(code))

    for filename in sorted(set(enabled), key=lambda n: (n.casefold(), n)):
        path = paths.get(filename)
        if not path:
            report.notes.append(tr("Не найден пакет {name}", name=filename))
            continue
        try:
            title = package_folder(filename)
            donor = None
            if path.suffix.lower() == ".j":
                sources = [(None, path.stem, decode(path.read_bytes()))]
            else:
                donor = donor_project(path, trigger_data)
                donor.folders = {k: f"{title} · {v}" for k, v in donor.folders.items()}
                sources = [(i, t.name, donor.source.get(i)) for i, t in enumerate(donor.triggers)
                           if not t.comment]
                header = donor.source.get(donor.HEADER, "")
                if header.strip():
                    sources.append((None, path.stem + "_Header", header))
            for i, name, code in sources:
                label = f"{filename} · {name}"
                if code is not None and not code.strip():
                    report.notes.append(f"{label} — пустой исходник")
                    continue
                keys = signatures(code) if code else set()
                if keys & known or (i is not None and donor.triggers[i].symbol.casefold() in used) or (
                        i is None and any(t.name.casefold() == name.casefold() and not t.comment
                                          for t in project.triggers)):
                    report.notes.append(f"{label} — уже есть в проекте")
                    continue
                try:
                    if i is not None:
                        # Same GUI extraction, category mapping and WCT copy as manual import.
                        index, = project.import_triggers(donor, [i], [], require_code=True)
                    else:
                        folder = next((k for k, v in project.folders.items()
                                       if k not in project.deleted_folders and v.casefold() == title.casefold()), None)
                        if folder is None:
                            folder = project.add_folder(title)
                        index = project.add_source(name, folder, "jass")
                        project.source[index] = code
                except ValueError as exc:
                    report.notes.append(f"{label} — {exc}")
                    continue
                report.added.append(index)
                known.update(keys)
                used.add(project.triggers[index].symbol.casefold())
        except (OSError, ValueError, RuntimeError, KeyError, RecursionError) as exc:
            report.notes.append(f"{filename} — {exc}")
    return report
