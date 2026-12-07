# mdx_tools.py
from __future__ import annotations

import os
import shutil
import tempfile
import zipfile
from pathlib import Path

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
TEXTURE_FIELD_SIZE = 260


def is_icon_filename(filename: str) -> bool:
    name_upper = os.path.splitext(filename)[0].upper()
    for prefix, _ in ICON_PREFIXES:
        if name_upper.startswith(prefix):
            return True
    return False


def blp_target_dir(dest_dir: str, filename: str) -> str:
    name_upper = os.path.splitext(filename)[0].upper()
    for prefix, sub in ICON_PREFIXES:
        if name_upper.startswith(prefix):
            return os.path.join(dest_dir, sub)
    return os.path.join(dest_dir, "Textures")


def patch_texture_paths_in_bytes(data: bytes, available_textures: set[str]) -> tuple[bytes, int]:
    buf = bytearray(data)
    matches = []
    pos = 0
    marker = b".blp\x00"
    while True:
        idx = buf.find(marker, pos)
        if idx == -1: break
        end = idx + len(marker)
        start = idx
        while start > 0 and 32 <= buf[start - 1] < 127:
            start -= 1
        path_bytes = bytes(buf[start:idx + 4])
        try:
            path = path_bytes.decode("ascii")
        except UnicodeDecodeError:
            pos = end
            continue
        matches.append((start, end, path))
        pos = end

    changes = 0
    for start, end, path in matches:
        filename = path.replace("/", "\\").split("\\")[-1]
        key = filename.lower()
        if key not in available_textures:
            continue
        new_path = "Textures\\" + filename
        new_bytes = new_path.encode("ascii") + b"\x00"
        old_total = end - start
        if len(new_bytes) <= old_total:
            write_len = old_total
        else:
            write_len = len(new_bytes)
            if write_len > TEXTURE_FIELD_SIZE:
                continue
            ok = True
            for i in range(end, start + write_len):
                if i >= len(buf) or buf[i] != 0:
                    ok = False; break
            if not ok: continue
        buf[start:start + len(new_bytes)] = new_bytes
        for i in range(start + len(new_bytes), start + write_len):
            buf[i] = 0
        changes += 1
    return bytes(buf), changes


def patch_all_mdx(dest_dir: str, available_textures: set[str], log_cb=print):
    mdx_files = []
    for root, _, files in os.walk(dest_dir):
        for f in files:
            if f.lower().endswith(".mdx"):
                mdx_files.append(os.path.join(root, f))
    total_paths = 0
    for full in mdx_files:
        try:
            with open(full, "rb") as fp: data = fp.read()
            new_data, cnt = patch_texture_paths_in_bytes(data, available_textures)
            if cnt > 0:
                with open(full, "wb") as fp: fp.write(new_data)
                total_paths += cnt
                log_cb(f"  [MDX] {os.path.basename(full)}: правок {cnt}")
        except Exception as e:
            log_cb(f"  [MDX] Ошибка {full}: {e}")
    log_cb(f"Всего исправлено путей: {total_paths}")


def extract_archive(p: str, tmp: str):
    ext = os.path.splitext(p)[1].lower()
    if ext in MPQ_EXTS and HAS_MPYQ:
        try:
            archive = mpyq.MPQArchive(p)
            for name in archive.files:
                if name.startswith("(") and name.endswith(")"): continue
                data = archive.read_file(name)
                if data is None: continue
                safe = name.replace("\\", "/").lstrip("/")
                out = os.path.join(tmp, safe)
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


def collect_texture_names(source_dir: str) -> tuple[set[str], set[str]]:
    all_names, mdx_target = set(), set()
    for root, _, files in os.walk(source_dir):
        for file in files:
            ext = os.path.splitext(file)[1].lower()
            if ext == ".blp":
                low = file.lower()
                all_names.add(low)
                if not is_icon_filename(file):
                    mdx_target.add(low)
            elif ext in ARCHIVE_EXTS:
                with tempfile.TemporaryDirectory() as tmp:
                    extract_archive(os.path.join(root, file), tmp)
                    sa, sm = collect_texture_names(tmp)
                    all_names |= sa
                    mdx_target |= sm
    return all_names, mdx_target


def resolve_conflict(dst_path: str) -> str:
    base, ext = os.path.splitext(dst_path)
    i = 1
    new_path = f"{base}_{i}{ext}"
    while os.path.exists(new_path):
        i += 1
        new_path = f"{base}_{i}{ext}"
    return new_path


def place_file(src: str, filename: str, dest_dir: str, log_cb=print):
    low = filename.lower()
    if low.endswith(".mdx"):
        dst_dir = dest_dir
    elif low.endswith(".blp"):
        dst_dir = blp_target_dir(dest_dir, filename)
    else:
        return

    os.makedirs(dst_dir, exist_ok=True)
    dst = os.path.join(dst_dir, filename)

    if os.path.exists(dst):
        # Если файлы идентичны по размеру, просто пропускаем
        if os.path.getsize(dst) == os.path.getsize(src):
            return
        dst = resolve_conflict(dst)

    shutil.copy2(src, dst)


def process_tree(source_dir: str, dest_dir: str, log_cb=print):
    for root, _, files in os.walk(source_dir):
        for file in files:
            src = os.path.join(root, file)
            ext = os.path.splitext(file)[1].lower()
            if ext in ARCHIVE_EXTS:
                log_cb(f"Распаковка: {file}")
                with tempfile.TemporaryDirectory() as tmp:
                    extract_archive(src, tmp)
                    process_tree(tmp, dest_dir, log_cb)
            else:
                place_file(src, file, dest_dir, log_cb)


def process_mdx_extraction(source_dir: str, dest_dir: str, log_cb=print):
    log_cb(f"Сканирую {source_dir} на наличие текстур (BLP)...")
    avail, mdx_target = collect_texture_names(source_dir)
    log_cb(f"  .blp всего: {len(avail)}, для MDX: {len(mdx_target)}")
    
    log_cb("Распаковка архивов и копирование...")
    process_tree(source_dir, dest_dir, log_cb)
    
    log_cb("Правка путей к текстурам в .mdx...")
    patch_all_mdx(dest_dir, mdx_target, log_cb)
    log_cb("\n--- УСПЕШНО ЗАВЕРШЕНО ---")