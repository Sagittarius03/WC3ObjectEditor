# cleanup.py
"""
cleanup.py — очистка неиспользуемых моделей и привязанных к ним текстур.

Принципы (безопасное удаление):
  • МОДЕЛЬ удаляется, только если её нет ни в одной ссылке (полный путь /
    путь без расширения / имя без расширения) в БД или скриптах,
    и она не в whitelist.
  • BLP удаляется, ТОЛЬКО если выполнены ВСЕ условия:
      1. BLP привязан к хотя бы одной УДАЛЯЕМОЙ модели
         (basename_no_ext ∈ blp-stems удаляемых моделей);
      2. BLP НЕ привязан ни к одной ОСТАЮЩЕЙСЯ модели;
      3. BLP НЕ встречается в прямых ссылках (иконки, скрипты);
      4. BLP не в whitelist;
      5. BLP не защищён (war3mapMap.blp и т.п.).
  • Осиротевшие BLP (не привязаны ни к одной модели и не используются
    напрямую) — НЕ удаляются (показываются счётчиком).
  • Whitelist — не удаляем никогда.
  • Корзина: <work>/_trash/<YYYYmmdd_HHMMSS>/<путь>.
  • Лог: extracted_dir/war3map_cleanup.log (JSON Lines, append).

Кросс-расширение:
  .mdl ≡ .mdx, .blp ≡ .tga ≡ .dds — при сопоставлении путей расширение
  отбрасывается на уровнях 2 и 3 (path-without-ext, basename-without-ext).

Пути с пробелами:
  Токенизация по , ; \\n. Если токен ЦЕЛИКОМ оканчивается на известное
  расширение — берём его целиком ("Blue Crystals01.mdl" не обрезается).
  Fallback на regex — только для токенов с хвостовым текстом.

Очистка пишет в extracted_dir; в .w3x уйдёт при Save.
"""
from __future__ import annotations

from utils.i18n import tr
import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QTabWidget, QWidget, QTableWidget,
    QTableWidgetItem, QPushButton, QLabel, QDialogButtonBox,
    QHeaderView, QMessageBox, QCheckBox, QAbstractItemView, QApplication,
    QFileDialog,
)

from object_db import ObjectDB, EDITABLE_KINDS


ASSET_EXTS: tuple[str, ...] = (
    ".mdx", ".mdl",
    ".blp", ".tga", ".dds",
    ".wav", ".mp3", ".ogg",
    ".w3d", ".dls",
)

MODEL_EXTS: frozenset[str] = frozenset({".mdx", ".mdl"})
TEXTURE_EXTS: frozenset[str] = frozenset({".blp", ".tga", ".dds"})

#: Fallback-regex: пути без пробелов (для токенов с хвостовым текстом).
_ASSET_RE = re.compile(
    r"[^\s\"'<>;,|?*]{3,260}\.(?:"
    + "|".join(re.escape(e[1:]) for e in ASSET_EXTS)
    + r")(?![\w])",
    re.IGNORECASE | re.UNICODE,
)

#: BLP-ссылки в бинарном MDX (нулевой терминатор). \x20 включает пробел.
_BLP_REF_BIN_RE = re.compile(rb"[\x20-\x7e]{1,260}\.blp\x00", re.IGNORECASE)

#: BLP-ссылки в кавычках в MDL: Image "Textures\\Some Texture.blp"
_BLP_REF_MDL_QUOTED_RE = re.compile(r'"([^"]+\.blp)"', re.IGNORECASE)

#: BLP-ссылки без кавычек (fallback).
_BLP_REF_MDL_RE = re.compile(
    r"[^\s\"'<>;,|?*]{1,260}\.blp(?![\w])",
    re.IGNORECASE | re.UNICODE,
)

_TOKEN_SPLIT_RE = re.compile(r"[,;\r\n]+")

_PROTECTED_BLP_BASENAMES = {
    "war3mappreview.tga",
    "war3mappreview.blp",
    "war3mapmap.blp",
    "war3mapmapsh.blp",
    "war3mapmapdisable.blp",
}


# ═══════════════════════════════════════════════════════════
#  Утилиты
# ═══════════════════════════════════════════════════════════

def _norm_path(p: str | None) -> str:
    if not p:
        return ""
    return str(p).replace("/", "\\").strip().lower()


def _basename_lower(p: str) -> str:
    return Path(p.replace("\\", "/")).name.lower()


def _norm_no_ext(p: str | None) -> str:
    if not p:
        return ""
    s = p.replace("/", "\\").strip().lower()
    if not s:
        return ""
    sep = s.rfind("\\")
    if sep < 0:
        dot = s.rfind(".")
        return s[:dot] if dot > 0 else s
    dir_part = s[:sep]
    fname = s[sep + 1:]
    dot = fname.rfind(".")
    if dot > 0:
        fname = fname[:dot]
    return f"{dir_part}\\{fname}"


def _basename_no_ext(p: str | None) -> str:
    if not p:
        return ""
    s = p.replace("/", "\\").strip().lower()
    if not s:
        return ""
    sep = s.rfind("\\")
    fname = s[sep + 1:] if sep >= 0 else s
    dot = fname.rfind(".")
    return fname[:dot] if dot > 0 else fname


def _extract_assets_from_text(text: str) -> set[str]:
    """
    Извлекает пути активов из текста.

    Основной путь: токенизация по , ; \\n. Если токен ЦЕЛИКОМ оканчивается
    на известное расширение — берём его как один путь (это корректно
    обрабатывает имена с пробелами: "Blue Crystals01.mdl").

    Fallback: для токенов с хвостовым текстом — regex, который ловит
    word-bounded пути без пробелов.

    Ограничение размера токена — 260 (максимум пути в WC3).
    """
    if not text or len(text) < 5 or "." not in text:
        return set()
    out: set[str] = set()
    s = str(text)

    for chunk in _TOKEN_SPLIT_RE.split(s):
        chunk = chunk.strip().strip('"\'')
        if not chunk:
            continue
        low = chunk.lower()
        # 1) Токен целиком — путь (в т.ч. с пробелами).
        if len(chunk) <= 260 and any(low.endswith(ext) for ext in ASSET_EXTS):
            n = chunk.replace("/", "\\").lower()
            if n:
                out.add(n)
            continue
        # 2) Fallback: найти пути без пробелов внутри токена.
        for m in _ASSET_RE.finditer(chunk):
            raw = m.group(0).strip()
            if raw:
                n = raw.replace("/", "\\").lower()
                if n:
                    out.add(n)
    return out


def _blp_basenames_from_model(path: Path) -> set[str]:
    """Извлекает basenames .blp-ссылок из MDX (binary) или MDL (text)."""
    try:
        data = path.read_bytes()
    except OSError:
        return set()
    names: set[str] = set()
    if path.suffix.lower() == ".mdl":
        try:
            text = data.decode("utf-8", errors="ignore")
        except Exception:
            return names
        # MDL: ссылки на текстуры обычно в кавычках.
        for m in _BLP_REF_MDL_QUOTED_RE.finditer(text):
            b = _basename_lower(m.group(1))
            if b:
                names.add(b)
        # Fallback: без кавычек.
        for m in _BLP_REF_MDL_RE.finditer(text):
            b = _basename_lower(m.group(0))
            if b:
                names.add(b)
    else:
        for m in _BLP_REF_BIN_RE.finditer(data):
            try:
                s = m.group(0)[:-1].decode("ascii", errors="ignore")
            except Exception:
                continue
            b = _basename_lower(s)
            if b:
                names.add(b)
    return names


def _iter_whitelist(db: ObjectDB) -> tuple[set[str], set[str]]:
    full: set[str] = set()
    base: set[str] = set()
    try:
        rows = db._db.execute("SELECT path FROM cleanup_whitelist").fetchall()
    except Exception:
        return full, base
    for (p,) in rows:
        if not p:
            continue
        full.add(_norm_path(p))
        b = _basename_lower(p)
        if b:
            base.add(b)
    return full, base


def _add_refs(
    refs_full: set[str], refs_base: set[str],
    refs_no_ext: set[str], refs_basename_no_ext: set[str],
    p: str,
) -> None:
    n = _norm_path(p)
    if not n:
        return
    refs_full.add(n)
    b = _basename_lower(n)
    if b:
        refs_base.add(b)
    ne = _norm_no_ext(n)
    if ne:
        refs_no_ext.add(ne)
    bne = _basename_no_ext(n)
    if bne:
        refs_basename_no_ext.add(bne)


# ═══════════════════════════════════════════════════════════
#  Модель отчёта
# ═══════════════════════════════════════════════════════════

@dataclass
class CleanupReport:
    refs_full: set[str] = field(default_factory=set)
    refs_base: set[str] = field(default_factory=set)
    refs_no_ext: set[str] = field(default_factory=set)
    refs_basename_no_ext: set[str] = field(default_factory=set)
    used_models: set[str] = field(default_factory=set)
    used_blp_names: set[str] = field(default_factory=set)
    used_blp_stems: set[str] = field(default_factory=set)
    unused_models: list[Path] = field(default_factory=list)
    unused_blps: list[Path] = field(default_factory=list)
    whitelisted_full: set[str] = field(default_factory=set)
    whitelisted_base: set[str] = field(default_factory=set)
    missing_models: list[str] = field(default_factory=list)
    fs_models_count: int = 0
    fs_blps_count: int = 0
    matched_exact: int = 0
    matched_no_ext: int = 0
    matched_basename: int = 0
    blp_stems_from_deleted_models: set[str] = field(default_factory=set)
    blp_stems_from_kept_models: set[str] = field(default_factory=set)
    direct_blp_stems: set[str] = field(default_factory=set)
    blps_excluded_used_elsewhere: int = 0
    blps_excluded_direct: int = 0
    orphan_blps_count: int = 0
    space_paths_in_refs: int = 0   # диагностика: сколько путей с пробелами

    @property
    def total_unused_size(self) -> int:
        total = 0
        for p in self.unused_models + self.unused_blps:
            try:
                total += p.stat().st_size
            except OSError:
                pass
        return total

    def is_whitelisted(self, rel_path: str, basename: str) -> bool:
        if rel_path and rel_path.lower() in self.whitelisted_full:
            return True
        if basename and basename.lower() in self.whitelisted_base:
            return True
        return False


# ═══════════════════════════════════════════════════════════
#  Сбор ссылок
# ═══════════════════════════════════════════════════════════

def _collect_refs_from_db(
    db: ObjectDB,
    progress_cb: Callable[[str], None] | None = None,
) -> tuple[set[str], set[str], set[str], set[str]]:
    refs_full: set[str] = set()
    refs_base: set[str] = set()
    refs_no_ext: set[str] = set()
    refs_basename_no_ext: set[str] = set()

    def add(p):
        _add_refs(refs_full, refs_base, refs_no_ext,
                  refs_basename_no_ext, p)

    if progress_cb:
        progress_cb("Сканирую map_object_field…")
    try:
        cur = db._db.execute(
            "SELECT value_text FROM map_object_field "
            "WHERE value_text IS NOT NULL AND value_text <> ''")
        for (v,) in cur:
            for p in _extract_assets_from_text(v):
                add(p)
    except Exception as e:
        print(f"[cleanup] map_object_field: {e}")

    if progress_cb:
        progress_cb(f"map_object_field: накоплено {len(refs_full)}")

    skip_cols = {"object_id", "_level",
                 "origin_file_slk", "origin_file_txt"}
    for kind in EDITABLE_KINDS:
        if not db._slk_table_exists.get(kind):
            continue
        cols = db._slk_cols.get(kind, {})
        if not cols:
            continue
        actual = [c for c in cols.values() if c.lower() not in skip_cols]
        if not actual:
            continue
        if progress_cb:
            progress_cb(f"Сканирую таблицу {kind}…")
        quoted = ", ".join(f'"{c}"' for c in actual)
        try:
            cursor = db._db.execute(f'SELECT {quoted} FROM "{kind}"')
            for row in cursor:
                for v in row:
                    if v is None:
                        continue
                    if not isinstance(v, str):
                        v = str(v)
                    if len(v) < 5 or "." not in v:
                        continue
                    for p in _extract_assets_from_text(v):
                        add(p)
        except Exception as e:
            print(f"[cleanup] SLK {kind}: {e}")

    if progress_cb:
        progress_cb(f"SLK: накоплено {len(refs_full)}")
    return refs_full, refs_base, refs_no_ext, refs_basename_no_ext


def _collect_refs_from_scripts(
    extracted_dir: Path,
    progress_cb: Callable[[str], None] | None = None,
) -> tuple[set[str], set[str], set[str], set[str]]:
    refs_full: set[str] = set()
    refs_base: set[str] = set()
    refs_no_ext: set[str] = set()
    refs_basename_no_ext: set[str] = set()

    def add(p):
        _add_refs(refs_full, refs_base, refs_no_ext,
                  refs_basename_no_ext, p)

    if progress_cb:
        progress_cb("Сканирую скрипты и конфиги…")

    candidates: list[Path] = []
    for name in (
        "war3map.j", "war3map.lua", "war3map.wtg", "war3map.wct",
        "war3map.w3i", "war3map.wts",
        "war3mapMisc.txt", "war3mapSkin.txt", "war3mapExtra.txt",
    ):
        p = extracted_dir / name
        if p.is_file():
            candidates.append(p)
    try:
        for ext in (".j", ".lua"):
            for p in extracted_dir.rglob(f"*{ext}"):
                if p.is_file():
                    candidates.append(p)
    except OSError:
        pass

    seen: set[Path] = set()
    for p in candidates:
        if p in seen or not p.is_file():
            continue
        seen.add(p)
        try:
            data = p.read_bytes()
        except OSError:
            continue
        text = data.decode("utf-8", errors="ignore")
        for asset in _extract_assets_from_text(text):
            add(asset)

    if progress_cb:
        progress_cb(f"Скрипты: накоплено {len(refs_full)}")
    return refs_full, refs_base, refs_no_ext, refs_basename_no_ext


# ═══════════════════════════════════════════════════════════
#  Анализ
# ═══════════════════════════════════════════════════════════

def _match_asset(
    key: str, base: str, key_ne: str, base_ne: str,
    refs_full: set[str], refs_base: set[str],
    refs_no_ext: set[str], refs_basename_no_ext: set[str],
) -> str | None:
    if key in refs_full:
        return "exact"
    if base and base in refs_base:
        return "exact"
    if key_ne and key_ne in refs_no_ext:
        return "no_ext"
    if base_ne and base_ne in refs_basename_no_ext:
        return "basename"
    return None


def analyze_cleanup(
    db: ObjectDB, extracted_dir: Path | str,
    progress_cb: Callable[[str], None] | None = None,
) -> CleanupReport:
    extracted_dir = Path(extracted_dir)
    report = CleanupReport()

    report.whitelisted_full, report.whitelisted_base = _iter_whitelist(db)

    db_full, db_base, db_ne, db_bne = _collect_refs_from_db(db, progress_cb)
    sc_full, sc_base, sc_ne, sc_bne = _collect_refs_from_scripts(
        extracted_dir, progress_cb)

    report.refs_full = db_full | sc_full
    report.refs_base = db_base | sc_base
    report.refs_no_ext = db_ne | sc_ne
    report.refs_basename_no_ext = db_bne | sc_bne

    # диагностика: сколько путей с пробелами (важно для отладки кросс-расширений)
    report.space_paths_in_refs = sum(
        1 for p in report.refs_full if " " in p)

    if progress_cb:
        progress_cb(f"Всего ссылок: {len(report.refs_full)}")

    if progress_cb:
        progress_cb("Индексирую файлы карты…")
    fs_models: dict[str, Path] = {}
    fs_blps: dict[str, Path] = {}
    for p in extracted_dir.rglob("*"):
        if not p.is_file():
            continue
        ext = p.suffix.lower()
        if ext not in ASSET_EXTS:
            continue
        try:
            rel = p.relative_to(extracted_dir).as_posix().replace("/", "\\")
        except ValueError:
            continue
        key = rel.lower()
        if ext in MODEL_EXTS:
            fs_models[key] = p
        elif ext in TEXTURE_EXTS:
            fs_blps[key] = p

    report.fs_models_count = len(fs_models)
    report.fs_blps_count = len(fs_blps)

    # ── модели: 3-tier matching ──
    if progress_cb:
        progress_cb("Сопоставляю модели со ссылками…")
    used_model_keys: set[str] = set()
    unused_model_keys: set[str] = set()
    for key, path in fs_models.items():
        base = _basename_lower(key)
        key_ne = _norm_no_ext(key)
        base_ne = _basename_no_ext(key)
        how = _match_asset(key, base, key_ne, base_ne,
                           report.refs_full, report.refs_base,
                           report.refs_no_ext, report.refs_basename_no_ext)
        if how:
            used_model_keys.add(key)
            report.used_models.add(base)
            if how == "exact":
                report.matched_exact += 1
            elif how == "no_ext":
                report.matched_no_ext += 1
            else:
                report.matched_basename += 1
        else:
            if report.is_whitelisted(key, base):
                used_model_keys.add(key)
                continue
            unused_model_keys.add(key)

    report.unused_models = sorted(
        [fs_models[k] for k in unused_model_keys],
        key=lambda p: str(p).lower())

    # ── BLP-stems из моделей ──
    if progress_cb:
        progress_cb("Читаю BLP-ссылки из используемых моделей…")
    blp_stems_from_kept: set[str] = set()
    for key in used_model_keys:
        for bn in _blp_basenames_from_model(fs_models[key]):
            stem = bn.rsplit(".", 1)[0] if "." in bn else bn
            if stem:
                blp_stems_from_kept.add(stem)
    report.blp_stems_from_kept_models = blp_stems_from_kept

    if progress_cb:
        progress_cb("Читаю BLP-ссылки из удаляемых моделей…")
    blp_stems_from_deleted: set[str] = set()
    for key in unused_model_keys:
        for bn in _blp_basenames_from_model(fs_models[key]):
            stem = bn.rsplit(".", 1)[0] if "." in bn else bn
            if stem:
                blp_stems_from_deleted.add(stem)
    report.blp_stems_from_deleted_models = blp_stems_from_deleted

    # ── прямые ссылки на BLP ──
    direct_blp_stems: set[str] = set()
    for ref in report.refs_full:
        low = ref.lower()
        if not low.endswith((".blp", ".tga", ".dds")):
            continue
        stem = _basename_no_ext(ref)
        if stem:
            direct_blp_stems.add(stem)
    report.direct_blp_stems = direct_blp_stems

    # ── BLP-кандидаты ──
    if progress_cb:
        progress_cb("Формирую список BLP-кандидатов…")
    unused_blps: list[Path] = []
    orphan_count = 0
    excluded_used_elsewhere = 0
    excluded_direct = 0

    for key, path in fs_blps.items():
        base = _basename_lower(key)
        base_ne = _basename_no_ext(key)

        if base in _PROTECTED_BLP_BASENAMES:
            continue
        if report.is_whitelisted(key, base):
            continue

        if base_ne not in blp_stems_from_deleted \
           and base_ne not in blp_stems_from_kept:
            orphan_count += 1
            continue

        if base_ne not in blp_stems_from_deleted:
            continue

        if base_ne in blp_stems_from_kept:
            excluded_used_elsewhere += 1
            continue

        if base_ne in direct_blp_stems:
            excluded_direct += 1
            continue

        unused_blps.append(path)

    report.unused_blps = sorted(unused_blps, key=lambda p: str(p).lower())
    report.orphan_blps_count = orphan_count
    report.blps_excluded_used_elsewhere = excluded_used_elsewhere
    report.blps_excluded_direct = excluded_direct

    report.used_blp_names = {
        b for b in report.refs_base
        if b.endswith((".blp", ".tga", ".dds"))
    }
    report.used_blp_stems = blp_stems_from_kept | direct_blp_stems

    if progress_cb:
        progress_cb(
            f"Готово: моделей-кандидатов {len(report.unused_models)}, "
            f"BLP-кандидатов {len(report.unused_blps)} "
            f"(исключено: используется в других моделях "
            f"{excluded_used_elsewhere}, напрямую {excluded_direct}; "
            f"осиротевших {orphan_count})")
    return report


# ═══════════════════════════════════════════════════════════
#  Применение
# ═══════════════════════════════════════════════════════════

def apply_cleanup(
    db: ObjectDB, extracted_dir: Path | str, work_dir: Path | str,
    models_to_delete: list[Path], blps_to_delete: list[Path],
    progress_cb: Callable[[str], None] | None = None,
) -> dict:
    extracted_dir = Path(extracted_dir)
    work_dir = Path(work_dir)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    trash = work_dir / "_trash" / ts
    trash.mkdir(parents=True, exist_ok=True)

    log_path = extracted_dir / "war3map_cleanup.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)

    result = {"models": [], "blps": [], "errors": [], "trash_dir": str(trash)}

    def _log(entry: dict) -> None:
        try:
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError as e:
            print(f"[cleanup] log: {e}")

    def _move(src: Path, action: str, reason: str) -> bool:
        try:
            rel = src.relative_to(extracted_dir)
        except ValueError:
            result["errors"].append((str(src), "вне extracted_dir"))
            return False
        dst = trash / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.move(str(src), str(dst))
        except OSError as e:
            result["errors"].append((str(src), str(e)))
            return False
        _log({
            "ts": datetime.now().isoformat(timespec="seconds"),
            "action": action,
            "path": str(rel).replace("/", "\\"),
            "reason": reason,
            "trash": str(dst.relative_to(work_dir)),
        })
        return True

    total = len(models_to_delete) + len(blps_to_delete)
    done = 0
    for p in models_to_delete:
        done += 1
        if progress_cb:
            progress_cb(f"Удаление {done}/{total}: {p.name}")
        if _move(p, "delete_model", "unused"):
            result["models"].append(p)

    for p in blps_to_delete:
        done += 1
        if progress_cb:
            progress_cb(f"Удаление {done}/{total}: {p.name}")
        if _move(p, "delete_texture", "unused_by_deleted_models"):
            result["blps"].append(p)

    if progress_cb:
        progress_cb(
            f"Готово: моделей {len(result['models'])}, "
            f"BLP {len(result['blps'])}, ошибок {len(result['errors'])}")
    return result


def add_to_whitelist(db: ObjectDB, extracted_dir: Path,
                     paths: list[Path], note: str | None = None) -> int:
    n = 0
    for p in paths:
        try:
            rel = p.relative_to(extracted_dir).as_posix().replace("/", "\\")
        except ValueError:
            continue
        try:
            db._db.execute(
                "INSERT OR IGNORE INTO cleanup_whitelist (path, note) "
                "VALUES (?, ?)", (rel, note))
            n += 1
        except Exception as e:
            print(f"[cleanup] whitelist: {e}")
    db.commit()
    return n


# ═══════════════════════════════════════════════════════════
#  Диагностика
# ═══════════════════════════════════════════════════════════

def save_debug_report(report: CleanupReport, extracted_dir: Path,
                      out_path: Path) -> None:
    lines: list[str] = []
    lines.append("=== WC3 cleanup analysis ===")
    lines.append(f"Generated: {datetime.now().isoformat(timespec='seconds')}")
    lines.append(f"Extracted: {extracted_dir}")
    lines.append("")
    lines.append(f"Refs (full paths):       {len(report.refs_full)}")
    lines.append(f"Refs (no ext paths):     {len(report.refs_no_ext)}")
    lines.append(f"Refs (no ext basenames): {len(report.refs_basename_no_ext)}")
    lines.append(f"Paths with spaces:       {report.space_paths_in_refs}")
    lines.append("")
    lines.append(f"Matched models exact/no-ext/name: "
                 f"{report.matched_exact}/{report.matched_no_ext}/"
                 f"{report.matched_basename}")
    lines.append("")
    lines.append(f"FS models: {report.fs_models_count}")
    lines.append(f"FS BLPs:   {report.fs_blps_count}")
    lines.append(f"Candidate models: {len(report.unused_models)}")
    lines.append(f"Candidate BLPs:   {len(report.unused_blps)}")
    lines.append("")
    lines.append("--- BLP logic ---")
    lines.append(f"BLP stems from deleted models:    "
                 f"{len(report.blp_stems_from_deleted_models)}")
    lines.append(f"BLP stems from kept models:       "
                 f"{len(report.blp_stems_from_kept_models)}")
    lines.append(f"BLP stems in direct refs:         "
                 f"{len(report.direct_blp_stems)}")
    lines.append(f"Excluded (used by kept models):   "
                 f"{report.blps_excluded_used_elsewhere}")
    lines.append(f"Excluded (direct refs):           "
                 f"{report.blps_excluded_direct}")
    lines.append(f"Orphan BLPs (not in any model):   "
                 f"{report.orphan_blps_count}")
    lines.append("")
    lines.append("--- Sample refs (first 100) ---")
    for ref in sorted(report.refs_full)[:100]:
        lines.append(f"  {ref}")
    lines.append("")
    lines.append("--- Candidate models (full list) ---")
    for p in report.unused_models:
        try:
            rel = p.relative_to(extracted_dir).as_posix().replace("/", "\\")
        except ValueError:
            rel = str(p)
        lines.append(f"  {rel}")
    lines.append("")
    lines.append("--- Candidate BLPs (full list) ---")
    for p in report.unused_blps:
        try:
            rel = p.relative_to(extracted_dir).as_posix().replace("/", "\\")
        except ValueError:
            rel = str(p)
        lines.append(f"  {rel}")

    try:
        out_path.write_text("\n".join(lines), encoding="utf-8")
    except OSError as e:
        print(f"[cleanup] debug: {e}")


# ═══════════════════════════════════════════════════════════
#  UI
# ═══════════════════════════════════════════════════════════

class CleanupDialog(QDialog):
    def __init__(self, db: ObjectDB, session, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Очистка мусора (модели и текстуры)")
        self.resize(1200, 820)
        self._db = db
        self._session = session
        self._report: CleanupReport | None = None

        self.info = QLabel("Анализ…")
        self.info.setStyleSheet("color:#aaa; font-size:12px; padding:6px;")
        self.info.setWordWrap(True)

        hint = QLabel(
            "Удаляются ТОЛЬКО модели, не встречающиеся ни в одной ссылке, "
            "и ТОЛЬКО текстуры, привязанные к этим моделям. "
            "Осиротевшие BLP (не привязанные ни к одной модели) и BLP, "
            "используемые оставшимися моделями или напрямую (иконки), "
            "НЕ удаляются.")
        hint.setStyleSheet("color:#888; font-size:11px; padding:0 6px;")
        hint.setWordWrap(True)

        self.tabs = QTabWidget()
        self.models_table = self._make_table()
        self.blps_table = self._make_table()
        self.tabs.addTab(self._wrap_table(self.models_table), "Модели (MDX/MDL)")
        self.tabs.addTab(self._wrap_table(self.blps_table), "Текстуры (BLP)")

        self.chk_include_whitelist = QCheckBox(
            "Показывать файлы из whitelist (удалить нельзя)")
        self.chk_include_whitelist.setChecked(False)

        self.analyze_btn = QPushButton("Переанализировать")
        self.analyze_btn.clicked.connect(self._run_analysis)

        self.debug_btn = QPushButton("Диагностика…")
        self.debug_btn.setToolTip(
            "Сохраняет полный отчёт (ссылки, кандидаты) в текстовый файл.")
        self.debug_btn.clicked.connect(self._save_debug)

        self.whitelist_btn = QPushButton("В whitelist выбранные")
        self.whitelist_btn.clicked.connect(self._add_selected_to_whitelist)

        self.sel_all_btn = QPushButton(tr("Все"))
        self.sel_none_btn = QPushButton("Ничего")
        self.sel_all_btn.clicked.connect(lambda: self._set_all(True))
        self.sel_none_btn.clicked.connect(lambda: self._set_all(False))

        self.apply_btn = QPushButton("Удалить выбранное (в корзину)")
        self.apply_btn.setStyleSheet(
            "QPushButton { background-color:#8a2020; color:white; "
            "padding:6px 12px; font-weight:bold; border-radius:4px; }"
            "QPushButton:hover { background-color:#a03030; }")
        self.apply_btn.clicked.connect(self._apply)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)

        top = QHBoxLayout()
        top.addWidget(self.info, 1)
        top.addWidget(self.analyze_btn)
        top.addWidget(self.debug_btn)

        mid = QHBoxLayout()
        mid.addWidget(self.chk_include_whitelist)
        mid.addStretch(1)
        mid.addWidget(self.sel_all_btn)
        mid.addWidget(self.sel_none_btn)
        mid.addWidget(self.whitelist_btn)

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(hint)
        lay.addWidget(self.tabs, 1)
        lay.addLayout(mid)
        lay.addWidget(self.apply_btn)
        lay.addWidget(buttons)

        self._run_analysis()

    @staticmethod
    def _make_table() -> QTableWidget:
        t = QTableWidget(0, 3)
        t.setHorizontalHeaderLabels(["", tr("Путь"), tr("Размер")])
        t.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        t.horizontalHeader().resizeSection(0, 30)
        t.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        t.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        t.setEditTriggers(QTableWidget.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.setSelectionMode(QAbstractItemView.ExtendedSelection)
        return t

    @staticmethod
    def _wrap_table(t: QTableWidget) -> QWidget:
        w = QWidget()
        l = QVBoxLayout(w)
        l.setContentsMargins(0, 0, 0, 0)
        l.addWidget(t)
        return w

    def _run_analysis(self):
        self.info.setText("Анализ…")
        QApplication.processEvents()
        try:
            self._report = analyze_cleanup(
                self._db, self._session.extracted_dir,
                progress_cb=lambda s: (
                    self.info.setText(s), QApplication.processEvents()))
        except Exception as e:
            QMessageBox.critical(self, "Ошибка анализа", str(e))
            return
        self._populate()

    def _populate(self):
        r = self._report
        if r is None:
            return
        size_mb = r.total_unused_size / (1024 * 1024)
        base_text = (
            f"Ссылок: {len(r.refs_full)} полных "
            f"({r.space_paths_in_refs} с пробелами), "
            f"{len(r.refs_no_ext)} без-ext путей, "
            f"{len(r.refs_basename_no_ext)} без-ext имён  |  "
            f"Файлов: {r.fs_models_count} моделей, "
            f"{r.fs_blps_count} BLP  |  "
            f"Совпало (exact/no-ext/name): "
            f"{r.matched_exact}/{r.matched_no_ext}/{r.matched_basename}\n"
            f"Кандидатов: {len(r.unused_models)} моделей, "
            f"{len(r.unused_blps)} BLP  |  "
            f"Освободит: ~{size_mb:.1f} МБ\n"
            f"BLP-логика: из удаляемых моделей {len(r.blp_stems_from_deleted_models)}, "
            f"используется оставшимися моделями "
            f"{r.blps_excluded_used_elsewhere}, "
            f"в прямых ссылках {r.blps_excluded_direct}, "
            f"осиротевших {r.orphan_blps_count} (не удаляются)"
        )
        total_models = r.fs_models_count
        ratio = (len(r.unused_models) / total_models) if total_models else 0.0
        if ratio > 0.5 and len(r.unused_models) > 20:
            base_text += (
                "\n⚠ Помечено больше половины моделей. Нажмите «Диагностика…» "
                "и проверьте отчёт, прежде чем удалять.")
            self.info.setStyleSheet(
                "color:#ffb380; font-size:12px; padding:6px;")
        else:
            self.info.setStyleSheet(
                "color:#aaa; font-size:12px; padding:6px;")
        self.info.setText(base_text)

        show_wl = self.chk_include_whitelist.isChecked()
        self._fill_table(self.models_table, r.unused_models, r, show_wl)
        self._fill_table(self.blps_table, r.unused_blps, r, show_wl)

    def _fill_table(self, table: QTableWidget, paths: list[Path],
                    r: CleanupReport, show_whitelist: bool):
        table.setRowCount(0)
        for p in paths:
            try:
                rel = p.relative_to(self._session.extracted_dir).as_posix()
            except ValueError:
                rel = str(p)
            rel_back = rel.replace("/", "\\")
            base = _basename_lower(rel_back)
            is_wl = r.is_whitelisted(rel_back, base)
            if is_wl and not show_whitelist:
                continue

            row = table.rowCount()
            table.insertRow(row)

            chk = QTableWidgetItem()
            if is_wl:
                chk.setCheckState(Qt.Unchecked)
                chk.setFlags(Qt.ItemIsEnabled)
            else:
                chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
                chk.setCheckState(Qt.Unchecked)
            table.setItem(row, 0, chk)

            path_item = QTableWidgetItem(rel_back)
            path_item.setData(Qt.UserRole, str(p))
            if is_wl:
                path_item.setForeground(Qt.gray)
                path_item.setToolTip("В whitelist — удалить нельзя")
            table.setItem(row, 1, path_item)

            try:
                size = p.stat().st_size
                size_str = (f"{size/1024:.0f} КБ" if size < 1024 * 1024
                            else f"{size/1024/1024:.1f} МБ")
            except OSError:
                size_str = "?"
            table.setItem(row, 2, QTableWidgetItem(size_str))

    def _set_all(self, checked: bool):
        table = (self.models_table if self.tabs.currentIndex() == 0
                 else self.blps_table)
        for r in range(table.rowCount()):
            item = table.item(r, 0)
            if item is None:
                continue
            if not (item.flags() & Qt.ItemIsUserCheckable):
                continue
            item.setCheckState(Qt.Checked if checked else Qt.Unchecked)

    def _collect_selected(self, table: QTableWidget) -> list[Path]:
        out: list[Path] = []
        for r in range(table.rowCount()):
            chk = table.item(r, 0)
            path_item = table.item(r, 1)
            if chk is None or path_item is None:
                continue
            if chk.checkState() != Qt.Checked:
                continue
            if not (chk.flags() & Qt.ItemIsUserCheckable):
                continue
            p = path_item.data(Qt.UserRole)
            if p:
                out.append(Path(p))
        return out

    def _save_debug(self):
        if self._report is None:
            return
        default = (self._session.work_dir /
                   f"cleanup_debug_{datetime.now():%Y%m%d_%H%M%S}.txt")
        path, _ = QFileDialog.getSaveFileName(
            self, "Сохранить отчёт", str(default), "Text (*.txt)")
        if not path:
            return
        try:
            save_debug_report(
                self._report, self._session.extracted_dir, Path(path))
            QMessageBox.information(self, "Диагностика", f"Сохранено: {path}")
        except Exception as e:
            QMessageBox.critical(self, tr("Ошибка"), str(e))

    def _add_selected_to_whitelist(self):
        table = (self.models_table if self.tabs.currentIndex() == 0
                 else self.blps_table)
        rows = sorted({i.row() for i in table.selectedIndexes()})
        paths: list[Path] = []
        for r in rows:
            item = table.item(r, 1)
            if item is None:
                continue
            p = item.data(Qt.UserRole)
            if p:
                paths.append(Path(p))
        if not paths:
            QMessageBox.information(
                self, "Whitelist",
                "Выделите строки, которые нужно добавить в whitelist.")
            return
        n = add_to_whitelist(
            self._db, self._session.extracted_dir, paths,
            note="добавлено вручную")
        QMessageBox.information(self, "Whitelist", f"Добавлено в whitelist: {n}")
        self._run_analysis()

    def _apply(self):
        if self._report is None:
            return
        models = self._collect_selected(self.models_table)
        blps = self._collect_selected(self.blps_table)
        if not models and not blps:
            QMessageBox.information(self, "Очистка", "Ничего не выбрано.")
            return
        total = len(models) + len(blps)
        total_models = self._report.fs_models_count
        ratio = (len(models) / total_models) if total_models else 0.0
        if ratio > 0.5 and len(models) > 20:
            if QMessageBox.question(
                self, "ВНИМАНИЕ",
                f"Выбрано {len(models)} моделей — это больше половины "
                f"моделей карты.\n\n"
                f"Возможные причины: загрузка из скриптов, ссылки в "
                f"нестандартных полях, реально много мусора.\n\n"
                f"Настоятельно рекомендуем нажать «Диагностика…» и "
                f"проверить отчёт.\n\n"
                f"Всё равно удалить?"
            ) != QMessageBox.Yes:
                return
        else:
            if QMessageBox.question(
                self, "Подтверждение",
                f"Будет перемещено в корзину {total} файл(ов):\n"
                f"  • моделей: {len(models)}\n"
                f"  • текстур (привязанных к этим моделям): {len(blps)}\n\n"
                f"Корзина: .work/_trash/<ts>/\n"
                f"Лог: war3map_cleanup.log\n"
                f"В .w3x изменения уйдут при следующем «Сохранить».\n\n"
                f"Продолжить?"
            ) != QMessageBox.Yes:
                return

        try:
            result = apply_cleanup(
                self._db, self._session.extracted_dir,
                self._session.work_dir,
                models, blps,
                progress_cb=lambda s: (
                    self.info.setText(s), QApplication.processEvents()))
        except Exception as e:
            QMessageBox.critical(self, tr("Ошибка"), str(e))
            return

        msg = (f"Готово.\n"
               f"Удалено моделей: {len(result['models'])}\n"
               f"Удалено BLP: {len(result['blps'])}\n"
               f"Ошибок: {len(result['errors'])}\n\n"
               f"Корзина: {result['trash_dir']}\n"
               f"Лог: {self._session.extracted_dir / 'war3map_cleanup.log'}")
        if result["errors"]:
            msg += "\n\n" + "\n".join(
                f"{p}: {e}" for p, e in result["errors"][:5])
        QMessageBox.information(self, "Очистка", msg)
        self._run_analysis()
        if result["models"] or result["blps"]:
            self.accept()