# mdx_tools.py
from __future__ import annotations

from collections import ChainMap, defaultdict
from collections.abc import Mapping
from fnmatch import fnmatchcase
import filecmp
import hashlib
import os
import shutil
import tempfile
import zipfile
from pathlib import Path, PureWindowsPath

from utils.model_textures import ModelTextureData

try:
    import mpyq
    HAS_MPYQ = True
except ImportError:
    HAS_MPYQ = False

try:
    import py7zr
    HAS_PY7ZR = True
except ImportError:
    HAS_PY7ZR = False

try:
    import rarfile
    HAS_RARFILE = True
except ImportError:
    HAS_RARFILE = False

MPQ_EXTS = {".mpq", ".w3x", ".w3m", ".w3n", ".w3p"}
ZIP_EXTS = {".zip"}
SEVEN_EXTS = {".7z"}
RAR_EXTS = {".rar"}
TAR_EXTS = {".tar", ".gz", ".bz2", ".xz", ".tgz", ".tbz2"}
ARCHIVE_EXTS = MPQ_EXTS | ZIP_EXTS | SEVEN_EXTS | RAR_EXTS | TAR_EXTS

ICON_PREFIXES = [
    ("DISBTN", os.path.join("ReplaceableTextures", "CommandButtonsDisabled")),
    ("DISPAS", os.path.join("ReplaceableTextures", "PassiveButtonDisabled")),
    ("DISATC", os.path.join("ReplaceableTextures", "CommandButtonsDisabled")),
    ("DISATT", os.path.join("ReplaceableTextures", "CommandButtonsDisabled")),
    ("BTN",    os.path.join("ReplaceableTextures", "CommandButtons")),
    ("ATC",    os.path.join("ReplaceableTextures", "CommandButtons")),
    ("ATT",    os.path.join("ReplaceableTextures", "CommandButtons")),
    ("PAS",    os.path.join("ReplaceableTextures", "PassiveButtons")),
    ("UPG",    os.path.join("ReplaceableTextures", "CommandButtons")),
    ("SSH",    os.path.join("ReplaceableTextures", "CommandButtons")),
    ("SSC",    os.path.join("ReplaceableTextures", "CommandButtons")),
]


def texture_directory(value: str) -> str:
    """Normalize a map-relative folder. A single dot means the archive root."""
    path = PureWindowsPath(value.strip())
    if (not value.strip() or path.anchor
            or any(part == ".." or part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
                   or any(ord(c) < 32 or c in ':*?"<>|' for c in part) for part in path.parts)):
        raise ValueError(f"Недопустимая папка текстур «{value}». Укажите путь внутри карты.")
    return str(path)


def texture_rules(text: str):
    rules = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        mask, sep, folder = line.partition("=")
        if not sep or not mask.strip() or any(c in mask for c in "/\\:"):
            raise ValueError(f"Строка {number}. Укажите маску имени и папку, например Orc*.blp = Units\\Orcs")
        rules.append((mask.strip().casefold(), texture_directory(folder)))
    return rules


def blp_target_dir(dest_dir, filename, texture_dir="Textures", rules=()):
    name = Path(filename).stem.upper()
    for prefix, sub in ICON_PREFIXES:
        if name.startswith(prefix):
            return os.path.join(dest_dir, sub)
    folder = next((folder for mask, folder in rules if fnmatchcase(filename.casefold(), mask)), texture_dir)
    return os.path.join(dest_dir, *PureWindowsPath(texture_directory(folder)).parts)


def patch_texture_paths_in_bytes(data, available_textures, texture_dir="Textures"):
    """Patch only real TEXS entries, preserving flags, replaceables and unrelated chunks."""
    model = ModelTextureData(data)
    if not model.binary:
        raise ValueError("Отсутствует заголовок MDLX.")
    folder = PureWindowsPath(texture_directory(texture_dir))
    paths = []
    for slot in model.slots:
        original = PureWindowsPath(slot.path)
        key = original.name.casefold()
        path = slot.path
        if not slot.replaceable_id and key.endswith(".blp"):
            if isinstance(available_textures, Mapping):
                path = available_textures.get(str(original).casefold(), available_textures.get(key, path))
            elif key in available_textures:
                path = str(folder / original.name)
        paths.append(path)
    return model.render(paths), sum(path != slot.path for path, slot in zip(paths, model.slots))


def extract_archive(p: str, tmp: str):
    ext = os.path.splitext(p)[1].lower()
    if ext in MPQ_EXTS and HAS_MPYQ:
        try:
            archive = mpyq.MPQArchive(p)
            for name in archive.files:
                if isinstance(name, bytes):
                    name = name.decode("utf-8", errors="replace")
                if name.startswith("(") and name.endswith(")"): continue
                data = archive.read_file(name)
                if data is None: continue
                safe = name.replace("\\", "/").lstrip("/")
                out = os.path.join(tmp, safe)
                if not Path(out).resolve().is_relative_to(Path(tmp).resolve()):
                    continue
                os.makedirs(os.path.dirname(out), exist_ok=True)
                with open(out, "wb") as f: f.write(data)
        except Exception as e:
            print(f"[MPQ] ошибка {p}: {e}")
    elif ext in ZIP_EXTS:
        try:
            with zipfile.ZipFile(p) as z: z.extractall(tmp)
        except Exception as e: print(f"[ZIP] ошибка {p}: {e}")
    elif ext in SEVEN_EXTS and HAS_PY7ZR:
        try:
            with py7zr.SevenZipFile(p, mode="r") as z: z.extractall(tmp)
        except Exception as e: print(f"[7Z] ошибка {p}: {e}")
    elif ext in RAR_EXTS and HAS_RARFILE:
        try:
            with rarfile.RarFile(p) as r: r.extractall(tmp)
        except Exception as e: print(f"[RAR] ошибка {p}: {e}")
    elif ext in TAR_EXTS:
        import tarfile
        try:
            with tarfile.open(p) as t: t.extractall(tmp)
        except Exception as e: print(f"[TAR] ошибка {p}: {e}")


def _destination(source, folder, name):
    """Return an unused path or reuse an identical existing file."""
    candidate = folder / name
    base = Path(name)
    number = 0
    while candidate.exists():
        if candidate.is_file() and not candidate.is_symlink() and filecmp.cmp(source, candidate, shallow=False):
            break
        number += 1
        candidate = folder / f"{base.stem}_{number}{base.suffix}"
    return candidate


def process_mdx_extraction(source_dir: str, dest_dir: str, log_cb=print, *,
                           texture_dir="Textures", rules_text="", resources=None, analyze=False):
    from core.resource_optimizer import ResourceOptimizer, ResourceOptions
    optimizer = ResourceOptimizer(resources or ResourceOptions(), log_cb)
    source, dest = Path(source_dir).resolve(), Path(dest_dir).resolve()
    folder = texture_directory(texture_dir)
    rules = texture_rules(rules_text)
    if not source.is_dir() or source == dest:
        raise ValueError("Укажите разные папки для исходников и результата.")
    destination = dest
    log_cb(f"Папка текстур по умолчанию: {folder}")
    models = []
    textures = defaultdict(dict)
    identical = {}
    errors = []

    def scan(root, archive, stage):
        for current, dirs, files in os.walk(root):
            dirs[:] = sorted(d for d in dirs if (Path(current) / d).resolve() not in (destination, dest, stage))
            for name in sorted(files):
                path = Path(current) / name
                ext = path.suffix.casefold()
                relative = path.relative_to(root)
                scope = archive / relative.parent
                if ext in ARCHIVE_EXTS:
                    log_cb(f"Распаковка: {name}")
                    with tempfile.TemporaryDirectory() as tmp:
                        extract_archive(str(path), tmp)
                        scan(Path(tmp), scope / name, stage)
                elif ext == ".mdx":
                    # Archive folders disappear before sibling archives have been scanned.
                    if archive.parts:
                        staged = stage / f"{len(models)}.mdx"
                        shutil.copyfile(path, staged)
                        path = staged
                    models.append((path, name, scope))
                elif ext == ".blp":
                    target = Path(blp_target_dir(dest, name, folder, rules))
                    if not target.resolve().is_relative_to(dest):
                        raise ValueError(f"Папка текстур находится за пределами результата: {target}")
                    target.mkdir(parents=True, exist_ok=True)
                    out = None
                    if optimizer.options.enabled:
                        blob = path.read_bytes()
                        original = str(PureWindowsPath(scope / name))
                        if not optimizer.excluded(original):
                            result = optimizer.process(str(PureWindowsPath((target / name).relative_to(dest))), blob)
                            if result != blob:
                                path = stage / "texture.blp"
                                path.write_bytes(result)
                            if optimizer.options.duplicates and not optimizer.excluded(
                                    (target / name).relative_to(dest)):
                                digest = (target, hashlib.sha256(result).digest())
                                out = identical.get(digest)
                                if out is None:
                                    out = identical[digest] = _destination(path, target, name)
                    if out is None:
                        out = _destination(path, target, name)
                    internal = str(PureWindowsPath(out.relative_to(dest)))
                    if len(internal.encode("utf-8")) >= 260:
                        raise ValueError(f"Путь текстуры превышает 259 байт: {internal}")
                    if not out.exists():
                        shutil.copy2(path, out)
                    # Prefer textures from the same source folder/archive in case
                    # multiple packs contain a skin with the same basename.
                    for parent in (scope, *scope.parents):
                        textures[parent].setdefault(name.casefold(), internal)
                        key = str(PureWindowsPath((scope / name).relative_to(parent))).casefold()
                        textures[parent].setdefault(key, internal)

    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp).resolve()
        if analyze:
            optimizer.preview = tempfile.TemporaryDirectory(prefix="wc3-model-preview-")
            # The Windows TEMP variable may use a short 8.3 alias. Use the
            # same canonical path as the containment check in scan().
            dest = Path(optimizer.preview.name).resolve() / "preview"
        dest.mkdir(parents=True, exist_ok=True)
        scan(source, Path(), stage)
        log_cb(f"Моделей: {len(models)}. Обновление путей к текстурам…")
        total = 0
        for path, name, scope in models:
            available = ChainMap(*(textures[parent] for parent in (scope, *scope.parents)))
            try:
                content, count = patch_texture_paths_in_bytes(path.read_bytes(), available)
                content = optimizer.process(str(PureWindowsPath(scope / name)), content)
            except ValueError as exc:
                errors.append(name)
                log_cb(f"  [MDX] {name}: {exc}")
                content, count = path.read_bytes(), 0
            patched = stage / "result.mdx"
            patched.write_bytes(content)
            out = _destination(patched, dest, name)
            if not out.exists():
                shutil.copyfile(patched, out)
            if count:
                log_cb(f"  [MDX] {out.name}: правок {count}")
                total += count
        log_cb(f"Всего исправлено путей: {total}")
        if optimizer.options.enabled:
            log_cb(optimizer.summary())
            if optimizer.options.report and not analyze:
                log_cb(f"Отчёт: {optimizer.save_report(dest.with_name(dest.name + '.resources.json'))}")
    if errors:
        raise ValueError(f"Не удалось обновить модели: {len(errors)}. Они скопированы без правок. См. журнал.")
    log_cb("\n--- УСПЕШНО ЗАВЕРШЕНО ---")
    return optimizer
