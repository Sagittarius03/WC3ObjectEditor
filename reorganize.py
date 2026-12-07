#!/usr/bin/env python3
"""
reorganize.py — раскладывает исходники по пакетам.

Что делает:
  1) Создаёт подпакеты: core/, importers/, ui/, utils/
  2) Переносит в них .py-файлы из корня (карта FILE_TO_PKG)
  3) Создаёт пустые __init__.py в каждом подпакете
  4) Переписывает импорты внутри .py:
        from object_db import X       ->  from core.object_db import X
        import map_to_db              ->  from core import map_to_db
        import blp as blp_module      ->  from utils import blp as blp_module
  5) Правит data-пути в импортёрах на data/<sub> с fallback на <sub>.
  6) Правит пути в launcher.py (--meta-folder и т.п.).

Что НЕ трогает:
  map_editor.py, launcher.py, build.py, WC3ObjectEditor.spec,
  requirements.txt, wc3_metadata.db, MPQEditor.exe, папку data/.

Использование:
  python reorganize.py --dry-run
  python reorganize.py
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# ── карта: файл → пакет ─────────────────────────────────────
PACKAGE_FILES: dict[str, list[str]] = {
    "core": [
        "object_db.py", "map_db.py", "map_to_db.py",
        "db_to_map.py", "mpq.py",
    ],
    "importers": [
        "init_db.py", "parse_all.py", "parse_object_data.py",
        "parse_worldedit_strings.py", "fill_choices.py",
        "assemble_slk.py", "import_objects.py",
    ],
    "ui": [
        "field_filter.py", "field_search.py", "file_browser.py",
        "folder_manager.py", "map_info_editor.py", "color_picker.py",
        "blp_picker.py", "blpbrowser.py", "model_picker.py",
        "object_list_picker.py", "field_editors.py", "cleanup.py",
    ],
    "utils": [
        "blp.py", "mdx_tools.py", "spellcheck.py",
        "undo_redo.py", "settings.py",
    ],
}

# module name (без .py) -> package.module
MODULE_MAP: dict[str, str] = {}
FILE_TO_PKG: dict[str, str] = {}
for _pkg, _files in PACKAGE_FILES.items():
    for _f in _files:
        _mod = _f[:-3]  # strip .py
        MODULE_MAP[_mod] = f"{_pkg}.{_mod}"
        FILE_TO_PKG[_f] = _pkg


# ═══════════════════════════════════════════════════════════
#  Переписывание импортов
# ═══════════════════════════════════════════════════════════

def _rw_from_multiline(m: re.Match) -> str:
    mod, body = m.group(1), m.group(2)
    new = MODULE_MAP.get(mod)
    if not new:
        return m.group(0)
    return f"from {new} import ({body})"


def _rw_from_single(m: re.Match) -> str:
    mod, rest = m.group(1), m.group(2).strip()
    new = MODULE_MAP.get(mod)
    if not new:
        return m.group(0)
    return f"from {new} import {rest}"


def _rw_import(m: re.Match) -> str:
    mod = m.group(1)
    alias = m.group(2)
    new = MODULE_MAP.get(mod)
    if not new:
        return m.group(0)
    pkg, name = new.rsplit(".", 1)
    if alias:
        return f"from {pkg} import {name} as {alias}"
    return f"from {pkg} import {name}"


def rewrite_imports(src: str) -> str:
    # Multi-line:  from X import (\n ... \n)
    src = re.sub(
        r"^from\s+([A-Za-z_][\w.]*)\s+import\s+\(([^)]*)\)",
        _rw_from_multiline, src,
        flags=re.MULTILINE | re.DOTALL,
    )
    # Single-line from-imports:  from X import a, b as c
    src = re.sub(
        r"^from\s+([A-Za-z_][\w.]*)\s+import\s+([^\n(][^\n]*)$",
        _rw_from_single, src, flags=re.MULTILINE,
    )
    # import X  /  import X as Y
    src = re.sub(
        r"^import\s+([A-Za-z_][\w.]+)(?:\s+as\s+(\w+))?$",
        _rw_import, src, flags=re.MULTILINE,
    )
    return src


# ═══════════════════════════════════════════════════════════
#  Таргетные патчи data-путей
# ═══════════════════════════════════════════════════════════

_DATA_HELPER = '''

def _find_project_data(sub: str) -> Path:
    """Ищет data/<sub> или <sub> относительно корня проекта."""
    base = Path(__file__).resolve().parent.parent
    for cand in (base / "data" / sub, base / sub):
        if cand.exists():
            return cand
    return base / "data" / sub
'''

# file (в новом месте, относительный) -> [(старая строка, новая строка)]
DATA_PATH_PATCHES: dict[str, list[tuple[str, str]]] = {
    "importers/parse_object_data.py": [
        ('SLK_FOLDER   = str(HERE / "slk")',
         'SLK_FOLDER   = str(_find_project_data("slk"))'),
        ('TEXT_FOLDER  = str(HERE / "text")',
         'TEXT_FOLDER  = str(_find_project_data("text"))'),
        ('TEXT2_FOLDER = str(HERE / "text2")',
         'TEXT2_FOLDER = str(_find_project_data("text2"))'),
    ],
    "importers/parse_all.py": [
        ('FOLDER = HERE / "meta"',
         'FOLDER = _find_project_data("meta")'),
    ],
    "importers/parse_worldedit_strings.py": [
        ('WES_FILES = [\n    str(HERE / "WorldEditStrings.txt"),\n    str(HERE / "WorldEditGameStrings.txt"),\n]',
         'WES_FILES = [\n    str(_find_project_data("WorldEditStrings.txt")),\n    str(_find_project_data("WorldEditGameStrings.txt")),\n]'),
    ],
}

_LAUNCHER_HELPER = '''

def _find_data_dir(name: str) -> Path:
    for cand in (HERE / "data" / name, HERE / name):
        if cand.exists():
            return cand
    return HERE / "data" / name
'''

LAUNCHER_PATCHES: list[tuple[str, str]] = [
    ('p.add_argument("--meta-folder", default=str(HERE / "meta"))',
     'p.add_argument("--meta-folder", default=str(_find_data_dir("meta")))'),
    ('p.add_argument("--slk-folder", default=str(HERE / "slk"))',
     'p.add_argument("--slk-folder", default=str(_find_data_dir("slk")))'),
    ('p.add_argument("--text-folder", default=str(HERE / "text"))',
     'p.add_argument("--text-folder", default=str(_find_data_dir("text")))'),
    ('p.add_argument("--text2-folder", default=str(HERE / "text2"))',
     'p.add_argument("--text2-folder", default=str(_find_data_dir("text2")))'),
]


def _apply_data_patches(rel_path: str, src: str) -> str:
    """Применяет DATA_PATH_PATCHES и вставляет helper-функцию."""
    patches = DATA_PATH_PATCHES.get(rel_path)
    if not patches:
        return src

    if "_find_project_data" in src and "def _find_project_data" in src:
        # helper уже есть — только патчим строки
        for old, new in patches:
            src = src.replace(old, new)
        return src

    # 1) вставляем helper после последнего импорта
    lines = src.splitlines(keepends=True)
    insert_at = 0
    for i, ln in enumerate(lines):
        s = ln.strip()
        if (s.startswith(("import ", "from ")) or not s
                or s.startswith("#") or s.startswith('"')):
            insert_at = i + 1
        else:
            break
    # Убедимся, что Path импортирован
    head = "".join(lines[:insert_at])
    if "from pathlib import Path" not in head and "import pathlib" not in head:
        head = "from pathlib import Path\n" + head
    src = head + _DATA_HELPER + "".join(lines[insert_at:])
    # 2) патчи строк
    for old, new in patches:
        if old not in src:
            print(f"  [!] не найден патч-шаблон в {rel_path}: "
                  f"{old.splitlines()[0][:50]}…")
        src = src.replace(old, new)
    return src


def _apply_launcher_patch(src: str) -> str:
    if "def _find_data_dir" not in src:
        marker = "HERE = Path(__file__).resolve().parent\n"
        if marker in src:
            src = src.replace(marker, marker + _LAUNCHER_HELPER, 1)
        else:
            print("  [!] launcher.py: не нашёл HERE=... — патч не применён")
    for old, new in LAUNCHER_PATCHES:
        if old not in src:
            print(f"  [!] launcher.py: не найден шаблон: {old[:50]}…")
        src = src.replace(old, new)
    return src


# ═══════════════════════════════════════════════════════════
#  Основная логика
# ═══════════════════════════════════════════════════════════

def ensure_package(pkg_dir: Path, dry: bool) -> None:
    if not pkg_dir.is_dir():
        if dry:
            print(f"  [dry] mkdir {pkg_dir}")
            return
        pkg_dir.mkdir(parents=True)
    init = pkg_dir / "__init__.py"
    if not init.is_file():
        if dry:
            print(f"  [dry] создать {init}")
            return
        init.write_text(
            f'"""{pkg_dir.name} — подпакет."""\n',
            encoding="utf-8",
        )


def move_file(src: Path, dst: Path, dry: bool) -> bool:
    if not src.is_file():
        print(f"  [—] нет {src.name} (пропуск)")
        return False
    if dst.exists():
        print(f"  [—] {dst} уже существует (пропуск)")
        return False
    if dry:
        print(f"  [dry] {src.name} -> {dst.relative_to(ROOT)}")
        return True
    shutil.move(str(src), str(dst))
    print(f"  [✓] {src.name} -> {dst.relative_to(ROOT)}")
    return True


def process_moved_file(dst: Path, dry: bool) -> None:
    if dry:
        return
    text = dst.read_text(encoding="utf-8")
    new = rewrite_imports(text)
    rel = dst.relative_to(ROOT).as_posix()
    new = _apply_data_patches(rel, new)
    if new != text:
        dst.write_text(new, encoding="utf-8")
        print(f"      ↳ импорты/пути обновлены в {rel}")


def process_root_file(name: str, dry: bool) -> None:
    p = ROOT / name
    if not p.is_file():
        return
    if dry:
        return
    text = p.read_text(encoding="utf-8")
    new = rewrite_imports(text)
    if name == "launcher.py":
        new = _apply_launcher_patch(new)
    if new != text:
        p.write_text(new, encoding="utf-8")
        print(f"  ↳ {name}: импорты/пути обновлены")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true",
                    help="только показать, что будет сделано")
    a = ap.parse_args()
    dry = a.dry_run

    print("=" * 70)
    print(f"reorganize {'(dry-run)' if dry else ''}")
    print(f"ROOT: {ROOT}")
    print("=" * 70)

    # 1) пакеты и __init__.py
    for pkg in PACKAGE_FILES:
        ensure_package(ROOT / pkg, dry)

    # 2) перенос файлов
    moved_any = False
    for pkg, files in PACKAGE_FILES.items():
        pkg_dir = ROOT / pkg
        print(f"\n[{pkg}]")
        for fname in files:
            src = ROOT / fname
            dst = pkg_dir / fname
            if move_file(src, dst, dry):
                moved_any = True
                if not dry:
                    process_moved_file(dst, dry)

    # 3) корневые файлы — только переписать импорты
    print("\n[root] правка импортов в корневых скриптах")
    for name in ("map_editor.py", "launcher.py"):
        process_root_file(name, dry)

    print()
    if dry:
        print("Это был dry-run. Запустите без --dry-run, чтобы применить.")
    else:
        if not moved_any:
            print("Ничего не перемещено — возможно, реорганизация уже сделана.")
        print("Готово.")
        print()
        print("Следующий шаг: заменить ui/field_filter.py на новую версию")
        print("(см. ответ ассистента), т.к. там реализовано редактирование.")
    return 0


if __name__ == "__main__":
    sys.exit(main())