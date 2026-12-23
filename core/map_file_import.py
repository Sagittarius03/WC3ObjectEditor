"""Plan and apply transfers in the extracted map, with rollback on failure."""

from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from .mpq import SERVICE_FILES, _STANDARD_MAP_NAMES_LOWER, _write_imp
from .release_optimizer import read_import_table, write_import_table


class ImportCancelled(Exception):
    pass


@dataclass(frozen=True)
class AssetChanges:
    added: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()
    folders_changed: bool = False

    @property
    def changed(self):
        return bool(self.added or self.removed or self.folders_changed)


def is_protected_asset(path, root):
    name = path.name.casefold()
    return path == root or (path.parent == root and (
        name.startswith("war3map.") or name in _STANDARD_MAP_NAMES_LOWER or name in SERVICE_FILES
    ))


def asset_name(path, root):
    return "\\".join(path.relative_to(root).parts)


def _import_key(flags, name):
    name = name.replace("/", "\\").casefold()
    if flags in (5, 8) and not name.startswith("war3mapimported\\"):
        return "war3mapimported\\" + name
    return name


def update_asset_manifest(root, changes, stage):
    current = root / "war3map.imp"
    if current.is_file():
        version, entries = read_import_table(current)
        removed = {name.casefold() for name in changes.removed}
        entries = [(flag, name) for flag, name in entries if _import_key(flag, name) not in removed]
        existing = {_import_key(flag, name) for flag, name in entries}
        entries.extend((13, name) for name in changes.added if name.casefold() not in existing)
        write_import_table(stage, version, entries)
    else:
        _write_imp(root, destination=stage)
    stage.replace(current)


def import_assets(root, destination, sources, cancelled, progress, resolve_conflict, *, move=False):
    root, destination = Path(root).resolve(), Path(destination).absolute()
    if (not destination.is_dir() or not destination.is_relative_to(root)
            or not destination.resolve().is_relative_to(root)):
        raise ValueError("Целевая папка находится вне карты или не существует.")

    def check_cancelled():
        if cancelled.is_set():
            raise ImportCancelled()

    def check_path(path):
        check_cancelled()
        if path.is_symlink() or path.is_junction():
            raise ValueError(f"Файловые ссылки не поддерживаются: {path}")

    for relative in (destination.relative_to(root), *destination.relative_to(root).parents):
        check_path(root / relative)

    progress("Подсчёт файлов…", 0, 0)
    folders, source_folders, files, contents = [], [], {}, {}
    current = root / "war3map.imp"
    registered = {}
    if current.is_file():
        for flags, name in read_import_table(current)[1]:
            parts = _import_key(flags, name).split("\\")
            registered.setdefault(tuple(parts[:-1]), set()).add(parts[-1])

    def plan(source, parent):
        check_path(source)
        if not source.exists():
            raise FileNotFoundError(f"Источник не найден: {source}")
        is_dir = source.is_dir()
        if not is_dir and not source.is_file():
            raise ValueError(f"Файл недоступен: {source}")

        name = source.name
        target = parent / name
        if is_protected_asset(target, root):
            raise ValueError(f"Системный файл карты защищён: {target.name}")
        if target == source and (move or is_dir):
            return

        if parent not in contents:
            contents[parent] = {p.name.casefold(): p for p in parent.iterdir()} if parent.is_dir() else {}
        siblings = contents[parent]
        reserved = registered.get(tuple(part.casefold() for part in parent.relative_to(root).parts), ())
        existing = siblings.get(name.casefold())
        create_folder = is_dir
        if existing is not None or name.casefold() in reserved:
            if existing is not None:
                check_path(existing)
            if is_dir and existing is not None and (existing.is_dir() or existing in contents):
                target = existing
                create_folder = False
            else:
                can_replace = not is_dir and target != source and (
                    existing is None or existing.is_file() or existing in files
                )
                decision = resolve_conflict(source, existing or target, can_replace)
                check_cancelled()
                if decision == "skip":
                    return
                if decision == "replace" and can_replace:
                    target = existing or target
                elif decision == "keep":
                    number = 1
                    stem, suffix = (name, "") if is_dir else (source.stem, source.suffix)
                    while True:
                        name = f"{stem}_{number}{suffix}"
                        if name.casefold() not in siblings and name.casefold() not in reserved:
                            break
                        number += 1
                    target = parent / name
                else:
                    raise ImportCancelled()

        siblings[target.name.casefold()] = target
        if is_dir:
            if create_folder:
                folders.append(target)
                contents[target] = {}
            source_folders.append(source)
            for child in source.iterdir():
                plan(child, target)
        else:
            replace = existing == target and target.is_file()
            files[target] = (source, source.stat().st_size, replace)

    candidates = dict.fromkeys(Path(source).absolute() for source in sources)
    for source in candidates:
        if any(parent in candidates for parent in source.parents):
            continue
        check_path(source)
        resolved = source.resolve()
        internal = resolved.is_relative_to(root)
        if destination.resolve().is_relative_to(resolved) or is_protected_asset(source, root):
            raise ValueError(f"Нельзя перенести этот объект в выбранную папку: {source}")
        if internal:
            if source != resolved:
                raise ValueError(f"Файловые ссылки не поддерживаются: {source}")
            for parent in source.parents:
                if parent == root:
                    break
                check_path(parent)
        if move and not internal:
            raise ValueError("Перемещение поддерживается только внутри карты.")
        plan(source, destination)

    if not files and not folders and not (move and source_folders):
        return AssetChanges()
    changes = AssetChanges(
        tuple(asset_name(target, root) for target in files),
        tuple(asset_name(source, root) for source, _, _ in files.values()) if move else (),
        bool(folders or (move and source_folders)),
    )
    total_bytes = sum(max(size, 1) for _, size, _ in files.values())
    with TemporaryDirectory(prefix=".asset-transfer-", dir=root.parent) as temp:
        stage = Path(temp)
        completed_bytes = 0
        last_update = 0.0
        for count, (target, (source, size, _)) in enumerate(files.items(), 1):
            check_cancelled()
            staged = stage / f"copy-{count}"
            with source.open("rb") as input_file, staged.open("xb") as output_file:
                for chunk in iter(lambda: input_file.read(1024 * 1024), b""):
                    check_cancelled()
                    output_file.write(chunk)
                    completed_bytes += len(chunk)
                    now = monotonic()
                    if now - last_update >= .08:
                        progress(f"Копирование {count} из {len(files)} · {target.name}",
                                 completed_bytes, total_bytes)
                        last_update = now
            if size == 0:
                completed_bytes += 1

        check_cancelled()
        progress("Обновление списка импортов…", 0, 0)
        created, installed, backups = [], [], []
        try:
            for folder in folders:
                folder.mkdir()
                created.append(folder)
            for count, (target, (source, _, replace)) in enumerate(files.items(), 1):
                if replace:
                    backup = stage / f"replaced-{count}"
                    target.rename(backup)
                    backups.append((backup, target))
                elif target.exists() or target.is_symlink() or target.is_junction():
                    raise FileExistsError(f"Имя уже занято: {target}")
                (stage / f"copy-{count}").rename(target)
                installed.append(target)
                if move:
                    backup = stage / f"moved-{count}"
                    source.rename(backup)
                    backups.append((backup, source))
            if files:
                update_asset_manifest(root, changes, stage / "imports.tmp")
        except Exception:
            for target in reversed(installed):
                target.unlink()
            for backup, original in reversed(backups):
                backup.rename(original)
            for folder in reversed(created):
                folder.rmdir()
            raise

    if move:
        for folder in reversed(source_folders):
            try:
                folder.rmdir()
            except OSError:
                pass  # A skipped file or a locked directory may remain.
    return changes


def remove_assets(root, paths, removed):
    """Stage removals until the import table has been updated successfully."""
    changes = AssetChanges(removed=removed, folders_changed=any(path.is_dir() for path in paths))
    with TemporaryDirectory(prefix=".asset-delete-", dir=root.parent) as temp:
        stage = Path(temp)
        moved = []
        try:
            for index, path in enumerate(paths):
                backup = stage / str(index)
                path.rename(backup)
                moved.append((backup, path))
            if removed:
                update_asset_manifest(root, changes, stage / "imports.tmp")
        except Exception:
            for backup, original in reversed(moved):
                backup.rename(original)
            raise
    return changes
