#!/usr/bin/env python3
"""build.py — сборка WC3 Map Editor в standalone (dist/WC3ObjectEditor/).

Что делает:
  1. Проверяет Python/PyInstaller и зависимости (в т.ч. словари).
  2. Проверяет наличие pyspellchecker-данных (RU-орфография в exe).
  3. Запускает pyinstaller WC3ObjectEditor.spec.
  4. Копирует MPQEditor.exe рядом с итоговым .exe.
  5. Пост-проверка: RU-словари внутри bundle.

Использование:
    python build.py
    python build.py --clean
    python build.py --no-mpq
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC = HERE / "WC3ObjectEditor.spec"
OUT_DIR = HERE / "dist" / "WC3ObjectEditor"
OPTIMIZER_DIR = HERE / "tools" / "Wc3MapOptimizer"
OPTIMIZER_FILES = ("VXJWTSOPT.exe", "SFmpq.dll", "Optimizer-README.html", "README.txt")


def find_mpq_editor() -> Path | None:
    candidates = [
        HERE / "MPQEditor.exe",
        Path.cwd() / "MPQEditor.exe",
        Path(r"C:\Program Files\MPQEditor\MPQEditor.exe"),
        Path(r"C:\Program Files (x86)\MPQEditor\MPQEditor.exe"),
        Path.home() / ".wine/drive_c/Program Files/MPQEditor/MPQEditor.exe",
    ]
    for c in candidates:
        if c.is_file():
            return c
    return None


def _spellchecker_resources() -> Path | None:
    """Возвращает путь к папке resources пакета spellchecker или None."""
    try:
        import spellchecker
    except ImportError:
        return None
    base = Path(spellchecker.__file__).parent / "resources"
    return base if base.is_dir() else None


def _check_ru_in_enchant_data() -> bool:
    """Есть ли ru_RU.aff/.dic в bundled enchant data (в исходниках)."""
    base = HERE / "enchant_data"   # опциональная папка (см. README)
    if not base.is_dir():
        return False
    for p in base.rglob("ru_RU.aff"):
        return True
    return False


def check_deps() -> list[str]:
    """Возвращает список рекомендаций (не ошибок)."""
    tips: list[str] = []
    if not SPEC.is_file():
        tips.append(f"Нет spec-файла: {SPEC}")
        return tips

    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        tips.append("PyInstaller не установлен:  pip install pyinstaller")

    # ── орфография ──
    has_pys = False
    try:
        import spellchecker  # noqa: F401
        has_pys = True
    except ImportError:
        tips.append(
            "pyspellchecker НЕ установлен — русская орфография в exe "
            "работать не будет.  pip install pyspellchecker"
        )

    if has_pys:
        res = _spellchecker_resources()
        if res is None:
            tips.append(
                "  [!] пакет spellchecker найден, но resources/ отсутствует — "
                "переустановите: pip install --force-reinstall pyspellchecker"
            )
        else:
            ru = res / "ru.json.gz"
            en = res / "en.json.gz"
            if not ru.is_file():
                tips.append(
                    "  [!] в spellchecker нет ru.json.gz — "
                    "установите полную версию: pip install --upgrade pyspellchecker"
                )
            if not en.is_file():
                tips.append("  [!] в spellchecker нет en.json.gz")

    try:
        import enchant  # noqa: F401
        has_ench = True
    except ImportError:
        has_ench = False

    if not has_ench:
        tips.append(
            "  [опц.] pyenchant не установлен — качество проверки ниже, "
            "но pyspellchecker достаточно.  pip install pyenchant"
        )

    if not find_mpq_editor():
        tips.append(
            "MPQEditor.exe не найден. Положите его в папку проекта "
            "(рядом с map_editor.py). Без него Save/Open карты не работает."
        )

    missing_optimizer = [name for name in OPTIMIZER_FILES
                         if not (OPTIMIZER_DIR / name).is_file()]
    if missing_optimizer:
        tips.append("Не найден набор оптимизатора: " + ", ".join(missing_optimizer))

    optional = [
        ("mpyq", "чтение MPQ (быстрее, чем через MPQEditor.exe)"),
        ("py7zr", "поддержка .7z в MDX-экстракторе"),
        ("rarfile", "поддержка .rar в MDX-экстракторе"),
        ("texture2ddecoder", "быстрое декодирование DXT1/3/5 в BLP"),
    ]
    for mod, why in optional:
        try:
            __import__(mod)
        except ImportError:
            tips.append(f"  [опц.] {mod}: {why}")

    return tips


def _post_check_bundle() -> None:
    """Проверяет, что pyspellchecker-ресурсы и/или enchant-словари
    действительно попали в bundle."""
    internal = OUT_DIR / "_internal"
    if not internal.is_dir():
        print(f"\n  [!] {internal} не найдена — post-check пропущен")
        return

    print("\nПост-проверка орфографии в bundle:")

    # pyspellchecker
    pys_dir = internal / "spellchecker" / "resources"
    if pys_dir.is_dir():
        files = sorted(p.name for p in pys_dir.glob("*.json.gz"))
        print(f"  pyspellchecker: {len(files)} файлов -> {files}")
        if not any(f.startswith("ru") for f in files):
            print("    [!] ru.json.gz отсутствует — кириллица в exe "
                  "проверяться не будет")
    else:
        print(f"  pyspellchecker: {pys_dir} — НЕТ")
        print("    [!] Добавьте в spec: collect_data_files('spellchecker')")
        print("        и пересоберите.")

    # enchant
    ench_dirs = list(internal.glob("enchant/**/hunspell"))
    if not ench_dirs:
        ench_dirs = list(internal.glob("enchant/**/myspell"))
    if ench_dirs:
        d = ench_dirs[0]
        has_ru = any(d.glob("ru_*.*")) or any(d.glob("ru.*"))
        has_en = any(d.glob("en_*.*")) or any(d.glob("en.*"))
        print(f"  enchant:        {d}")
        print(f"                  ru={'да' if has_ru else 'НЕТ'}, "
              f"en={'да' if has_en else 'НЕТ'}")
        if not has_ru:
            print("    [i] Для кириллицы используется pyspellchecker, "
                  "enchant-ru не обязателен.")
    else:
        if not pys_dir.is_dir():
            print("  enchant:        не найден")
            print("    [!] Ни enchant, ни pyspellchecker не попали в bundle.")
            print("        Орфография в exe работать НЕ будет.")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--clean", action="store_true",
                    help="Удалить build/ и dist/ перед сборкой")
    ap.add_argument("--no-mpq", action="store_true",
                    help="Не копировать MPQEditor.exe рядом с exe")
    ap.add_argument("--onedir", action="store_true",
                    help="Принудительно onedir (по умолчанию и так onedir)")
    a = ap.parse_args()

    print("=" * 70)
    print("WC3 Map Editor — сборка")
    print("=" * 70)

    tips = check_deps()
    if tips:
        print("\n[!] Пожелания перед сборкой:")
        for t in tips:
            print("   ", t)
        if any("PyInstaller не установлен" in t for t in tips):
            print("\nУстановите PyInstaller и запустите снова.")
            return 2
        if any("pyspellchecker НЕ установлен" in t for t in tips):
            print("\nОрфография в exe без pyspellchecker работать не будет.")
            r = input("Продолжить сборку без русской орфографии? [y/N]: ")
            if r.strip().lower() not in ("y", "yes", "д", "да"):
                return 2

    if not a.no_mpq and find_mpq_editor() is None:
        print("\n[!] MPQEditor.exe обязателен для рабочего пакета. "
              "Положите его рядом с map_editor.py или используйте --no-mpq "
              "только для сборки без поддержки MPQ.")
        return 2

    if a.clean:
        for p in (HERE / "build", OUT_DIR.parent):
            if p.exists():
                print(f"  clean: {p}")
                shutil.rmtree(p, ignore_errors=True)

    print("\nЗапускаю pyinstaller…\n")
    cmd = [sys.executable, "-m", "PyInstaller", str(SPEC), "--noconfirm"]
    if a.clean:
        cmd.append("--clean")
    rc = subprocess.call(cmd, cwd=str(HERE))
    if rc != 0:
        print(f"\n[!] pyinstaller завершился с кодом {rc}")
        return rc

    if not a.no_mpq:
        mpq = find_mpq_editor()
        if mpq is not None:
            dst = OUT_DIR / "MPQEditor.exe"
            try:
                shutil.copy2(mpq, dst)
                print(f"\n  → скопирован {mpq.name} → {dst}")
            except OSError as e:
                print(f"\n  [!] не удалось скопировать MPQEditor: {e}")
                return 2
        else:
            print("\n  [!] MPQEditor.exe не найден — Save/Open не будет работать.")

    missing_optimizer = [name for name in OPTIMIZER_FILES
                         if not (OPTIMIZER_DIR / name).is_file()]
    if missing_optimizer:
        print("\n[!] Набор VXJWTSOPT не найден: " + ", ".join(missing_optimizer))
        return 2
    optimizer_dst = OUT_DIR / "tools" / "Wc3MapOptimizer"
    optimizer_dst.mkdir(parents=True, exist_ok=True)
    for name in OPTIMIZER_FILES:
        shutil.copy2(OPTIMIZER_DIR / name, optimizer_dst / name)
    print(f"\n  → включён оптимизатор VXJWTSOPT в {optimizer_dst}")

    _post_check_bundle()

    print(f"\nГотово: {OUT_DIR}")
    print("Запуск: dist/WC3ObjectEditor/WC3ObjectEditor.exe")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
