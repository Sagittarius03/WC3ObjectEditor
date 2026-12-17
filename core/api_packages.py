"""Per-map API packages imported through the classic trigger project model."""
from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
import sys
import tempfile
from zipfile import ZipFile, is_zipfile

from core.mpq import open_mpyq_archive
from core.trigger_project import TriggerProject, decode
from utils.i18n import tr


def package_directory():
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
    return base / "APIs"


def selection_key(work_dir):
    key = sha256(str(Path(work_dir).resolve()).encode()).hexdigest()
    return f"trigger/packages/{key}"


def packages(directory):
    if not directory.is_dir():
        return []
    return sorted((p for p in directory.rglob("*") if p.suffix.lower() in {".w3x", ".j"}
                   and not p.is_symlink() and p.is_file()), key=lambda p: (p.name.casefold(), p.name))


def package_key(path, directory):
    """Stable display/selection path for packages nested under APIs."""
    return Path(path).relative_to(directory).as_posix()


def _donor_project(path, trigger_data):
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
                    except Exception:
                        data = None
                    if data:
                        target.write_bytes(data)
        if not (root / "war3map.j").is_file():
            (root / "war3map.j").write_bytes(b"")
        donor = TriggerProject(root, root / "war3map.j", trigger_data)
        if donor.error:
            raise ValueError(donor.error)
        # Return a detached model; TemporaryDirectory contents are not needed after parsing.
        return donor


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
    # Keep selections stored by older releases working for top-level packages.
    paths.update({p.name: p for p in packages(directory) if p.parent == Path(directory)})
    for filename in sorted(set(enabled), key=lambda n: (n.casefold(), n)):
        path = paths.get(filename)
        if not path:
            report.notes.append(tr("Не найден пакет {name}", name=filename))
            continue
        try:
            package_parts = Path(package_key(path, directory)).with_suffix("").parts
            title = "API · " + " · ".join(package_parts)
            if path.suffix.lower() == ".j":
                code = decode(path.read_bytes())
                if not code.strip():
                    raise ValueError(tr("Файл JASS пуст."))
                folder = next((key for key, name in project.folders.items()
                               if name.casefold() == title.casefold()
                               and key not in project.deleted_folders), None)
                if folder is None:
                    folder = project.add_folder(title)
                index = project.add_source(path.stem, folder, "jass")
                project.source[index] = code
                report.added.append(index)
                continue

            donor = _donor_project(path, trigger_data)
            # Keep donor categories and hierarchy intact while namespacing them by package.
            donor.folders = {key: f"{title} · {name}" for key, name in donor.folders.items()}
            indexes = range(len(donor.triggers))
            added = project.import_triggers(donor, indexes, donor.folders.keys())
            report.added.extend(added)

            header = donor.source.get(donor.HEADER, "")
            if header.strip():
                folder_name = title
                folder = next((key for key, name in project.folders.items()
                               if name.casefold() == folder_name.casefold()
                               and key not in project.deleted_folders), None)
                if folder is None:
                    folder = project.add_folder(folder_name)
                header_name = path.stem + "_Header"
                base_name, suffix = header_name, 2
                while any(trigger.name.casefold() == header_name.casefold()
                          for trigger in project.triggers if not trigger.comment):
                    header_name = f"{base_name}_{suffix}"
                    suffix += 1
                index = project.add_source(header_name, folder, "vjass")
                project.source[index] = header
                report.added.append(index)
            if not added and not header.strip():
                report.notes.append(tr("Нет триггеров или кода — {name}", name=filename))
        except (OSError, ValueError, RuntimeError, KeyError, RecursionError) as exc:
            report.notes.append(f"{filename} — {exc}")
    return report
