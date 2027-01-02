"""
blpbrowser.py — обозреватель иконок Warcraft III из MPQ/W3X архивов.

Ключевое:
  • извлечение делается ПРЯМЫМ вызовом MPQEditor.exe (через wine на Linux),
    без обёртки mpq.py — так избегаем сюрпризов с конвертацией путей;
  • команда ровно такая, какая подтверждена рабочим примером:
        MPQEditor.exe extract <archive> <mask> <out_dir> /fp
  • при 0 файлов после extract по маске — fallback на поштучный extract
    по именам из (listfile);
  • всё кешируется в ~/.cache/blpbrowser/<hash>/ (mtime+size архива);
  • группировка по базовому имени: btn/disbtn/pasbtn/dispasbtn × none/on/off
    с одинаковой базой попадают в одну группу;
  • ряд миниатюр всех вариантов выбранной иконки;
  • drag&drop .w3x/.mpq, экспорт PNG, запоминание последнего пути.

Важно про папки:
  В Warcraft III disabled-версии ВСЕХ иконок (и обычных, и пассивных)
  лежат в ReplaceableTextures\\CommandButtonsDisabled. Отдельной папки
  PassiveButtonsDisabled не существует. Тип иконки (btn/disbtn/pasbtn/
  dispasbtn) определяется по префиксу имени файла, а не по папке.

Важно про On/Off:
  Хвост 'On'/'Off' в имени — это состояние варианта, а не часть базы.
  BTNSpellStealOn и BTNSpellStealOff относятся к той же иконке, что и
  BTNSpellSteal, и группируются вместе с ней.
"""

from __future__ import annotations

from utils.i18n import tr
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QSettings, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QFileDialog, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
    QPushButton, QSizePolicy, QSplitter, QVBoxLayout, QWidget,
)

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from utils.blp import decode_blp_file


# ─────────────────────────────────────────────────────────────
#  Константы
# ─────────────────────────────────────────────────────────────

CACHE_ROOT = Path.home() / ".cache" / "blpbrowser"

#: Версия формата кеша. При изменении логики — поднять.
CACHE_VERSION = 9

#: Маски извлечения — «человеческий» регистр + '\\', как в рабочих примерах.
#: Отдельной папки PassiveButtonsDisabled в WC3 нет — пассивные disabled
#: лежат в CommandButtonsDisabled.
EXTRACT_MASKS: tuple[str, ...] = (
    r"ReplaceableTextures\CommandButtons\*.blp",
    r"ReplaceableTextures\CommandButtonsDisabled\*.blp",
    r"ReplaceableTextures\PassiveButtons\*.blp",
)

#: Папки (в нижнем регистре), которые считаем иконочными.
ICON_FOLDERS = {
    "commandbuttons",
    "commandbuttonsdisabled",
    "passivebuttons",
}

#: Префиксы имён файлов, по которым определяется тип иконки.
#: Порядок важен: более длинные префиксы проверяются первыми.
_KIND_PREFIXES: tuple[tuple[str, str], ...] = (
    ("dispasbtn", "dispasbtn"),
    ("pasbtn",    "pasbtn"),
    ("disbtn",    "disbtn"),
    ("btn",       "btn"),
)

#: Порядок отображения вариантов: kind-major, state-minor.
VARIANT_ORDER: tuple[tuple[str, str], ...] = (
    ("btn", "none"), ("disbtn", "none"),
    ("pasbtn", "none"), ("dispasbtn", "none"),
    ("btn", "on"), ("disbtn", "on"),
    ("pasbtn", "on"), ("dispasbtn", "on"),
    ("btn", "off"), ("disbtn", "off"),
    ("pasbtn", "off"), ("dispasbtn", "off"),
)

VARIANT_KIND_LABELS = {
    "btn": "normal",
    "disbtn": "disabled",
    "pasbtn": "passive",
    "dispasbtn": "passive/dis",
}
VARIANT_STATE_LABELS = {
    "none": "",
    "on": " (on)",
    "off": " (off)",
}


def _variant_label(kind: str, state: str) -> str:
    """Человеческая подпись варианта: 'normal (on)' и т.п."""
    return VARIANT_KIND_LABELS.get(kind, kind) + VARIANT_STATE_LABELS.get(state, "")


# ─────────────────────────────────────────────────────────────
#  BLP → PIL / QPixmap
# ─────────────────────────────────────────────────────────────

def _blp_to_pil(path: Path) -> Image.Image:
    """Декодирует BLP-файл в PIL.Image (RGBA)."""
    d = decode_blp_file(path)
    return Image.frombytes("RGBA", (d.width, d.height), d.rgba)


def _blp_to_qpixmap(path: Path, size: int | None = None) -> QPixmap:
    """Декодирует BLP в QPixmap; при size — уменьшает с сохранением пропорций."""
    img = _blp_to_pil(path)
    if size is not None and max(img.size) > size:
        img.thumbnail((size, size), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    pm = QPixmap()
    pm.loadFromData(buf.getvalue(), "PNG")
    return pm


# ─────────────────────────────────────────────────────────────
#  Модель
# ─────────────────────────────────────────────────────────────

@dataclass
class IconFile:
    """Один BLP-файл иконки: внутренний путь, локальный путь, тип и состояние."""
    internal: str          # путь через '/', нижний регистр
    local: Path
    kind: str              # btn | disbtn | pasbtn | dispasbtn
    state: str = "none"    # none | on | off


@dataclass
class IconGroup:
    """Группа вариантов одной иконки: kind × state."""
    base: str
    variants: dict[tuple[str, str], IconFile] = field(default_factory=dict)

    @property
    def title(self) -> str:
        return self.base

    def sort_key(self) -> tuple[int, str]:
        """Сначала группы с disabled-версией, затем по имени."""
        has_dis = 0 if any(k in ("disbtn", "dispasbtn")
                           for k, _s in self.variants) else 1
        return (has_dis, self.base)


@dataclass
class ScanResult:
    """Результат сканирования источника: файлы, группы, источник, кеш."""
    files: list[IconFile]
    groups: list[IconGroup]
    source: str
    used_cache: bool


# ─────────────────────────────────────────────────────────────
#  Разбор внутренних путей
# ─────────────────────────────────────────────────────────────

def _norm_internal(name: str) -> str:
    """Нормализует внутренний путь: '/' вместо '\\', без ведущих/хвостовых '/'."""
    return name.replace("\\", "/").strip("/").lower()


def _icon_kind(internal_lower: str) -> str | None:
    """
    Определяет тип иконки по внутреннему пути (lower).

    Тип определяется по ПРЕФИКСУ имени файла, а не по папке:
      dispasbtn* → dispasbtn
      pasbtn*    → pasbtn
      disbtn*    → disbtn
      btn*       → btn
      (иначе)    → btn — файлы в иконочных папках без префикса
                         считаем обычными BTN.

    Папка используется только как признак «это иконочная папка».
    Возвращает None, если путь не похож на иконку.
    """
    if not internal_lower.endswith(".blp"):
        return None
    parts = internal_lower.split("/")
    if len(parts) < 3:
        return None
    folder = parts[-2]
    if folder not in ICON_FOLDERS:
        return None
    if "replaceabletextures" not in parts[:-2]:
        return None

    stem = Path(parts[-1]).stem
    for prefix, kind in _KIND_PREFIXES:
        if stem.startswith(prefix):
            return kind
    # Файл в иконочной папке без известного префикса — считаем обычной BTN.
    return "btn"


def _strip_kind_prefix(stem: str, kind: str) -> str:
    """
    Убирает префикс типа иконки из имени, чтобы получить «базу» для
    группировки. Для btn — снимает btn или disbtn; для pasbtn — pasbtn
    или dispasbtn; и т.п.
    """
    prefixes = {
        "btn":       ("disbtn", "btn"),
        "disbtn":    ("disbtn", "btn"),
        "pasbtn":    ("dispasbtn", "pasbtn"),
        "dispasbtn": ("dispasbtn", "pasbtn"),
    }
    for p in prefixes[kind]:
        if stem.startswith(p):
            return stem[len(p):]
    return stem


def _split_state(stem: str) -> tuple[str, str]:
    """
    Отделяет от имени хвост состояния: '...On' / '...Off' (без учёта
    регистра — на вход обычно приходит lower-case stem).

    Защита от ложных срабатываний: символ перед суффиксом НЕ должен быть
    гласной/заглавной частью слова вроде 'coin', 'button', 'son'.
    Практическое правило: перед 'on'/'off' допускаем только цифру,
    '_' или согласную, и требуем, чтобы суффикс был не в начале строки.

    Возвращает (stem_без_хвоста, state), state ∈ {'none','on','off'}.
    """
    s = stem.lower()
    for suffix, state in (("off", "off"), ("on", "on")):
        if not s.endswith(suffix):
            continue
        if len(s) <= len(suffix):
            continue
        prev = s[-len(suffix) - 1]
        # Разрешаем только не-буквенные разделители или согласную.
        # Этого достаточно, чтобы отсечь 'coin' (i — гласная),
        # 'button' (t — согласная, но 'butt'+'on' — ложное; спасает
        # проверка на длину: 'button' даёт base='butt', что бессмысленно,
        # но такие имена в WC3 не встречаются как база иконки).
        if prev.isdigit() or prev == "_" or (prev.isalpha() and prev not in "aeiouy"):
            return stem[:-len(suffix)], state
    return stem, "none"

def _build_groups(files: list[IconFile]) -> list[IconGroup]:
    """
    Собирает файлы в группы по базовому имени (без префикса типа и без
    хвоста On/Off). Все варианты одной иконки — btn/disbtn/pasbtn/
    dispasbtn × none/on/off — попадают в ОДНУ группу.

    Пример:
        BTNSpellSteal, DISBTNSpellSteal,
        BTNSpellStealOn, DISBTNSpellStealOn,
        BTNSpellStealOff, DISBTNSpellStealOff
    → одна группа с base='spellsteal' и шестью вариантами.
    """
    groups: dict[str, IconGroup] = {}
    for f in files:
        stem = Path(f.internal).stem
        stem_wo_state, state = _split_state(stem)
        f.state = state
        base = _strip_kind_prefix(stem_wo_state, f.kind)

        g = groups.setdefault(base, IconGroup(base=base))
        key = (f.kind, f.state)
        # Не перетираем уже найденный вариант того же (kind, state).
        if key in g.variants:
            continue
        g.variants[key] = f
    return sorted(groups.values(), key=lambda g: g.sort_key())


# ─────────────────────────────────────────────────────────────
#  Кеш
# ─────────────────────────────────────────────────────────────

def _archive_key(archive: Path) -> str:
    """Короткий хеш от (resolve, size, mtime) архива — имя папки кеша."""
    try:
        st = archive.stat()
        key = f"{archive.resolve()}|{st.st_size}|{int(st.st_mtime)}"
    except OSError:
        key = str(archive.resolve())
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


def _cache_dir_for(archive: Path) -> Path:
    """Возвращает папку кеша для архива."""
    return CACHE_ROOT / _archive_key(archive)


def _cache_meta_path(cache_dir: Path) -> Path:
    """Путь к файлу метаданных кеша."""
    return cache_dir / "_meta.json"


def _is_cache_valid(archive: Path, cache_dir: Path) -> bool:
    """Проверяет, что кеш есть, свежий и содержит .blp-файлы."""
    meta = _cache_meta_path(cache_dir)
    if not meta.is_file():
        return False
    try:
        data = json.loads(meta.read_text("utf-8"))
        st = archive.stat()
        if data.get("version") != CACHE_VERSION:
            return False
        if data.get("size") != st.st_size:
            return False
        if abs(data.get("mtime", 0) - st.st_mtime) >= 1:
            return False
        if data.get("count", 0) <= 0:
            return False
    except Exception:
        return False
    return any(cache_dir.rglob("*.blp"))


def _write_cache_meta(archive: Path, cache_dir: Path, count: int) -> None:
    """Записывает метаданные кеша (size, mtime, version, count)."""
    st = archive.stat()
    _cache_meta_path(cache_dir).write_text(
        json.dumps({
            "size": st.st_size,
            "mtime": st.st_mtime,
            "version": CACHE_VERSION,
            "count": count,
        }, ensure_ascii=False),
        encoding="utf-8",
    )


def clear_cache() -> None:
    """Полностью удаляет корневой каталог кеша."""
    if CACHE_ROOT.exists():
        shutil.rmtree(CACHE_ROOT, ignore_errors=True)


# ─────────────────────────────────────────────────────────────
#  Прямой вызов MPQEditor
# ─────────────────────────────────────────────────────────────

def _find_editor() -> Path | None:
    """Ищет MPQEditor.exe в типичных местах. Возвращает Path или None."""
    here = Path(__file__).resolve().parent
    for c in (
        here / "MPQEditor.exe",
        Path.cwd() / "MPQEditor.exe",
        Path(r"C:\Program Files\MPQEditor\MPQEditor.exe"),
        Path(r"C:\Program Files (x86)\MPQEditor\MPQEditor.exe"),
        Path.home() / ".wine/drive_c/Program Files/MPQEditor/MPQEditor.exe",
        Path.home() / ".wine/drive_c/Program Files (x86)/MPQEditor/MPQEditor.exe",
    ):
        if c.is_file():
            return c
    return None


def _to_wine(p: Path) -> str:
    """Unix-путь → Z:\\… (для wine). В Windows возвращает как есть."""
    if os.name == "nt":
        return str(Path(p).resolve())
    return "Z:" + str(Path(p).resolve()).replace("/", "\\")


def _mpq_editor_run(editor: Path, args: list[str],
                    log=print) -> tuple[int, str, str]:
    """Прямой вызов MPQEditor. args — уже в wine-нотации. Возвращает (rc, stdout, stderr)."""
    if os.name == "nt":
        cmd = [str(editor)] + args
    else:
        cmd = ["wine", str(editor)] + args
    log("      $ " + " ".join(cmd))
    try:
        r = subprocess.run(
            cmd, capture_output=True, text=True,
            encoding="utf-8", errors="replace",
            timeout=300,
        )
    except subprocess.TimeoutExpired:
        return -1, "", "timeout"
    except OSError as e:
        return -1, "", str(e)
    return r.returncode, r.stdout or "", r.stderr or ""


def _editor_extract(editor: Path, archive: Path, mask: str,
                    out_dir: Path, log=print) -> bool:
    """
    Извлекает из архива по маске.
    Команда: MPQEditor.exe extract <archive> <mask> <out_dir> /fp
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    args = [
        "extract",
        _to_wine(archive),
        mask,
        _to_wine(out_dir),
        "/fp",
    ]
    rc, _out, err = _mpq_editor_run(editor, args, log=log)
    if rc != 0:
        log(f"      ! rc={rc}  stderr={err.strip()[:200]!r}")
    return rc == 0


def _editor_listfile(editor: Path, archive: Path,
                     log=print) -> list[str]:
    """Извлекает (listfile) и возвращает список имён файлов в архиве."""
    tmp = Path(tempfile.mkdtemp(prefix="blpb_lf_"))
    try:
        _editor_extract(editor, archive, "(listfile)", tmp, log=log)
        lf = tmp / "(listfile)"
        if not lf.is_file():
            cands = list(tmp.rglob("(listfile)"))
            lf = cands[0] if cands else lf
        if not lf.is_file():
            return []
        return [
            ln.strip()
            for ln in lf.read_text("utf-8", errors="replace").splitlines()
            if ln.strip()
        ]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _collect_local_files(root: Path) -> list[IconFile]:
    """Рекурсивно собирает BLP-файлы на диске (учитывает /fp-подпапки)."""
    out: list[IconFile] = []
    for p in root.rglob("*.blp"):
        rel = p.relative_to(root).as_posix().lower()
        kind = _icon_kind(rel)
        if kind:
            out.append(IconFile(internal=rel, local=p, kind=kind))
    return out


# ─────────────────────────────────────────────────────────────
#  Сканирование
# ─────────────────────────────────────────────────────────────

def _scan_folder(folder: Path, log=print) -> ScanResult:
    """Сканирует локальную папку с ReplaceableTextures и собирает иконки."""
    log(f"Сканирую папку: {folder}")
    rt = folder / "ReplaceableTextures"
    if not rt.is_dir():
        if folder.name.lower() == "replaceabletextures":
            rt = folder
        else:
            raise FileNotFoundError(
                f"В папке нет ReplaceableTextures/: {folder}"
            )
    files: list[IconFile] = []
    for p in rt.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(folder).as_posix().lower()
        kind = _icon_kind(rel)
        if kind:
            files.append(IconFile(internal=rel, local=p, kind=kind))
    log(f"Найдено BLP: {len(files)}")
    return ScanResult(files, _build_groups(files),
                      str(folder), used_cache=False)


def _scan_archive(archive: Path, log=print, *, force: bool = False,
                  progress=None) -> ScanResult:
    """
    Извлекает иконки из MPQ/W3X-архива в кеш прямыми вызовами MPQEditor.

    Порядок:
      1) если кеш валиден и не force — используем его;
      2) иначе чистим кеш и делаем extract по маскам;
      3) если по маскам ничего не извлеклось — fallback на поштучный
         extract по именам из (listfile).
    """
    cache_dir = _cache_dir_for(archive)
    cache_dir.mkdir(parents=True, exist_ok=True)

    # ---- быстрый путь: валидный кеш ----
    if not force and _is_cache_valid(archive, cache_dir):
        files = _collect_local_files(cache_dir)
        if files:
            log(f"Кеш: {cache_dir}  ({len(files)} иконок)")
            return ScanResult(files, _build_groups(files),
                              str(archive), used_cache=True)

    # ---- чистим старый кеш ----
    for child in cache_dir.iterdir():
        try:
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
        except OSError:
            pass

    editor = _find_editor()
    if editor is None:
        raise FileNotFoundError(
            "MPQEditor.exe не найден рядом со скриптом. "
            "Положите его в папку с blpbrowser.py."
        )

    log(f"Editor: {editor}")
    log(f"Сканирую архив: {archive}")

    # ---- (listfile): даёт понимание, что вообще лежит в архиве ----
    names = _editor_listfile(editor, archive, log=log)
    log(f"Файлов в (listfile): {len(names)}")
    targets_total = sum(1 for n in names if _icon_kind(_norm_internal(n)))
    log(f"Иконок в архиве (по listfile): {targets_total}")

    # ---- extract по маскам (быстрый путь) ----
    for i, mask in enumerate(EXTRACT_MASKS, 1):
        if progress is not None:
            progress(i, len(EXTRACT_MASKS), mask)
        log(f"  extract: {mask}")
        _editor_extract(editor, archive, mask, cache_dir, log=log)

    files = _collect_local_files(cache_dir)
    log(f"Распознано BLP в кеше: {len(files)}")

    # ---- fallback: поштучно по именам из (listfile) ----
    if not files and names:
        targets = [n for n in names if _icon_kind(_norm_internal(n))]
        log(f"  fallback: поштучный extract {len(targets)} файлов...")
        for i, name in enumerate(targets, 1):
            if i == 1 or i % 50 == 0:
                log(f"    {i}/{len(targets)}")
            _editor_extract(editor, archive, name, cache_dir, log=print)
        files = _collect_local_files(cache_dir)
        log(f"После fallback: {len(files)} иконок")

    if files:
        _write_cache_meta(archive, cache_dir, len(files))
    else:
        log("ВНИМАНИЕ: ни один .blp не попал в кеш.")

    return ScanResult(files, _build_groups(files),
                      str(archive), used_cache=False)


def scan(path: Path, log=print, *, force: bool = False,
         progress=None) -> ScanResult:
    """Сканирует папку или архив и возвращает ScanResult."""
    if path.is_dir():
        return _scan_folder(path, log=log)
    if path.is_file():
        return _scan_archive(path, log=log, force=force, progress=progress)
    raise FileNotFoundError(f"Нет такого файла или папки: {path}")


# ─────────────────────────────────────────────────────────────
#  UI: ряд миниатюр-вариантов
# ─────────────────────────────────────────────────────────────

class VariantStrip(QWidget):
    """Ряд миниатюр всех доступных вариантов выбранной иконки."""

    variant_selected = Signal(IconFile)

    def __init__(self) -> None:
        super().__init__()
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(6)
        self._layout.addStretch(1)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def clear(self) -> None:
        """Удаляет все виджеты из ряда и оставляет растяжку в конце."""
        while self._layout.count():
            it = self._layout.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()
        self._layout.addStretch(1)

    def set_variants(self, variants: list[tuple[str, IconFile]],
                     current: IconFile | None) -> None:
        """
        Заполняет ряд миниатюрами. Для текущего варианта рисует подсветку.
        Каждая кнопка испускает variant_selected при клике.
        """
        self.clear()
        self._layout.takeAt(self._layout.count() - 1)
        for label, f in variants:
            try:
                pm = _blp_to_qpixmap(f.local, size=64)
            except Exception:
                pm = QPixmap(64, 64)

            btn = QPushButton()
            btn.setIcon(QIcon(pm))
            btn.setIconSize(QSize(56, 56))
            btn.setFixedSize(72, 72)
            btn.setToolTip(f"{label}\n{f.internal}")
            if current is not None and f.internal == current.internal:
                btn.setStyleSheet(
                    "QPushButton { border: 2px solid #4aa3ff;"
                    " border-radius: 4px; }"
                )
            else:
                btn.setStyleSheet(
                    "QPushButton { border: 1px solid #444;"
                    " border-radius: 4px; }"
                )
            btn.clicked.connect(
                lambda _=False, ff=f: self.variant_selected.emit(ff)
            )
            self._layout.addWidget(btn)

            cap = QLabel(label)
            cap.setAlignment(Qt.AlignHCenter)
            cap.setStyleSheet("color:#aaa; font-size:10px;")
            self._layout.addWidget(cap)

        self._layout.addStretch(1)


# ─────────────────────────────────────────────────────────────
#  Главное окно
# ─────────────────────────────────────────────────────────────

class BlpBrowser(QMainWindow):
    """Главное окно обозревателя иконок: список, превью, экспорт."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("BLP Icon Browser")
        self.resize(1100, 740)
        self.setAcceptDrops(True)

        self.settings = QSettings("blpbrowser", "blpbrowser")

        self._groups: list[IconGroup] = []
        self._group_by_item: dict[int, IconGroup] = {}
        self._current_variant: IconFile | None = None

        # ── верхняя панель ──
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText(
            "Путь к .w3x / .mpq / папке с ReplaceableTextures..."
        )
        self.path_edit.setText(self.settings.value("last_path", "", type=str))

        self.browse_btn = QPushButton(tr("Обзор..."))
        self.scan_btn = QPushButton("Сканировать")
        self.rebuild_btn = QPushButton("Пересобрать кеш")
        self.cache_btn = QPushButton("Очистить кеш")

        top = QHBoxLayout()
        top.addWidget(QLabel("Источник:"))
        top.addWidget(self.path_edit, 1)
        top.addWidget(self.browse_btn)
        top.addWidget(self.scan_btn)
        top.addWidget(self.rebuild_btn)
        top.addWidget(self.cache_btn)

        # ── фильтры ──
        self.only_with_disabled = QCheckBox("Только с disabled-версией")
        self.export_btn = QPushButton("Экспорт PNG...")
        self.export_btn.setEnabled(False)

        filt = QHBoxLayout()
        filt.addWidget(self.only_with_disabled)
        filt.addStretch(1)
        filt.addWidget(self.export_btn)

        # ── список групп ──
        self.group_list = QListWidget()
        self.group_list.setViewMode(QListWidget.IconMode)
        self.group_list.setIconSize(QSize(64, 64))
        self.group_list.setGridSize(QSize(100, 100))
        self.group_list.setResizeMode(QListWidget.Adjust)
        self.group_list.setMovement(QListWidget.Static)
        self.group_list.setSpacing(6)

        # ── предпросмотр ──
        self.preview_label = QLabel("Выберите иконку слева")
        self.preview_label.setAlignment(Qt.AlignCenter)
        self.preview_label.setMinimumHeight(260)
        self.preview_label.setStyleSheet(
            "QLabel { background-color: #2b2b2b; color:#ddd;"
            " border:1px solid #444; }"
        )

        self.variant_strip = VariantStrip()
        self.variant_strip.variant_selected.connect(self._on_variant_selected)

        self.info_label = QLabel("")
        self.info_label.setAlignment(Qt.AlignCenter)
        self.info_label.setStyleSheet("color:#aaa; font-size:11px;")
        self.info_label.setWordWrap(True)

        right = QVBoxLayout()
        right.addWidget(self.preview_label, 1)
        right.addWidget(self.variant_strip)
        right.addWidget(self.info_label)

        right_widget = QWidget()
        right_widget.setLayout(right)

        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self.group_list)
        splitter.addWidget(right_widget)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 4)

        central = QWidget()
        main = QVBoxLayout(central)
        main.addLayout(top)
        main.addLayout(filt)
        main.addWidget(splitter, 1)
        self.setCentralWidget(central)

        # ── сигналы ──
        self.browse_btn.clicked.connect(self.on_browse)
        self.scan_btn.clicked.connect(self.on_scan)
        self.rebuild_btn.clicked.connect(self.on_rebuild)
        self.cache_btn.clicked.connect(self.on_clear_cache)
        self.export_btn.clicked.connect(self.on_export)
        self.only_with_disabled.toggled.connect(self._refill_list)
        self.group_list.currentItemChanged.connect(self.on_item_changed)

    # ── drag&drop ──

    def dragEnterEvent(self, e) -> None:  # noqa: N802
        """Принимает drag, если среди URL есть архив или папка."""
        if e.mimeData().hasUrls():
            for u in e.mimeData().urls():
                if u.isLocalFile():
                    p = Path(u.toLocalFile())
                    if p.suffix.lower() in (".w3x", ".w3m", ".mpq") or p.is_dir():
                        e.acceptProposedAction()
                        return
        e.ignore()

    def dropEvent(self, e) -> None:  # noqa: N802
        """Принимает drop: подставляет путь и запускает сканирование."""
        for u in e.mimeData().urls():
            if u.isLocalFile():
                p = Path(u.toLocalFile())
                if p.suffix.lower() in (".w3x", ".w3m", ".mpq") or p.is_dir():
                    self.path_edit.setText(str(p))
                    self.on_scan()
                    return

    # ── слоты ──

    def on_browse(self) -> None:
        """Диалог выбора архива или папки; запускает сканирование."""
        start = self.path_edit.text().strip() or str(Path.home())
        path, _ = QFileDialog.getOpenFileName(
            self, "Выберите архив", start,
            "MPQ/W3X (*.w3x *.w3m *.mpq);;Все файлы (*)",
        )
        if not path:
            path = QFileDialog.getExistingDirectory(
                self, "…или папку с ReplaceableTextures", start,
            )
        if path:
            self.path_edit.setText(path)
            self.on_scan()

    def on_scan(self) -> None:
        """Сканирование с использованием кеша (если он валиден)."""
        self._start_scan(force=False)

    def on_rebuild(self) -> None:
        """Сканирование с принудительной пересборкой кеша."""
        self._start_scan(force=True)

    def _start_scan(self, *, force: bool) -> None:
        """Общая логика сканирования с обновлением UI и прогрессом."""
        raw = self.path_edit.text().strip()
        if not raw:
            self.info_label.setText("Укажите путь к архиву или папке")
            return
        p = Path(raw)
        if not p.exists():
            self.info_label.setText(f"Не найдено: {p}")
            return

        self.group_list.clear()
        self._group_by_item.clear()
        self._groups = []
        self._current_variant = None
        self.variant_strip.clear()
        self.preview_label.setPixmap(QPixmap())
        self.preview_label.setText("Сканирую...")
        self.export_btn.setEnabled(False)
        self.info_label.setText("")
        QApplication.processEvents()

        def progress(i: int, n: int, mask: str) -> None:
            self.info_label.setText(f"Извлечение {i}/{n}: {mask}")
            QApplication.processEvents()

        try:
            res = scan(p, log=print, force=force, progress=progress)
        except Exception as e:
            self.info_label.setText(f"Ошибка сканирования: {e}")
            self.preview_label.setText(tr("Ошибка"))
            return

        self._groups = res.groups
        self.settings.setValue("last_path", str(p))
        if not self._groups:
            self.preview_label.setText(
                "Иконки не найдены — см. вывод в консоли"
            )
        else:
            self.preview_label.setText("Выберите иконку слева")
        self._refill_list()

    def on_clear_cache(self) -> None:
        """Полностью очищает кеш на диске."""
        clear_cache()
        self.info_label.setText(f"Кеш очищен: {CACHE_ROOT}")

    def on_export(self) -> None:
        """Экспортирует текущий вариант иконки в PNG."""
        if self._current_variant is None:
            return
        default = self._current_variant.local.with_suffix(".png").name
        dst, _ = QFileDialog.getSaveFileName(
            self, "Экспорт PNG", default, "PNG (*.png)"
        )
        if not dst:
            return
        try:
            img = _blp_to_pil(self._current_variant.local)
            img.save(dst, format="PNG")
            self.info_label.setText(f"Сохранено: {dst}")
        except Exception as e:
            self.info_label.setText(f"Ошибка экспорта: {e}")

    def on_item_changed(self, current: QListWidgetItem, _prev) -> None:
        """Показывает предпочтительный вариант (btn/none, иначе pasbtn/none)."""
        if current is None:
            return
        g = self._group_by_item.get(id(current))
        if g is None:
            return
        preferred = (g.variants.get(("btn", "none"))
                     or g.variants.get(("pasbtn", "none"))
                     or next(iter(g.variants.values())))
        self._show_variant(g, preferred)

    def _on_variant_selected(self, f: IconFile) -> None:
        """Клик по миниатюре варианта: переключает превью на этот файл."""
        for g in self._groups:
            if any(v.internal == f.internal for v in g.variants.values()):
                self._show_variant(g, f)
                return

    # ── внутреннее ──

    def _refill_list(self) -> None:
        """Перезаполняет список групп с учётом фильтра 'только с disabled'."""
        self.group_list.clear()
        self._group_by_item.clear()
        only_dis = self.only_with_disabled.isChecked()

        shown = 0
        for g in self._groups:
            has_dis = any(k in ("disbtn", "dispasbtn")
                          for k, _s in g.variants)
            if only_dis and not has_dis:
                continue

            normal = (g.variants.get(("btn", "none"))
                      or g.variants.get(("pasbtn", "none"))
                      or next(iter(g.variants.values())))
            try:
                pm = _blp_to_qpixmap(normal.local, size=64)
            except Exception:
                pm = QPixmap(64, 64)

            item = QListWidgetItem(QIcon(pm), g.title)
            kinds = ", ".join(
                _variant_label(k, s) for (k, s) in sorted(g.variants)
            )
            item.setToolTip(f"{g.title}\nварианты: {kinds}")
            item.setData(Qt.UserRole, g.title)
            self.group_list.addItem(item)
            self._group_by_item[id(item)] = g
            shown += 1

        self.info_label.setText(
            f"Групп: {shown} из {len(self._groups)}  "
            f"|  источник: {self.path_edit.text()}"
        )

    def _show_variant(self, group: IconGroup, variant: IconFile) -> None:
        """Показывает крупное превью варианта и ряд миниатюр вариантов."""
        self._current_variant = variant
        try:
            pm = _blp_to_qpixmap(variant.local, size=512)
        except Exception as e:
            self.preview_label.setText(f"Ошибка: {e}")
            self.variant_strip.clear()
            self.export_btn.setEnabled(False)
            return

        self.preview_label.setText("")
        self.preview_label.setPixmap(
            pm.scaled(self.preview_label.size(),
                      Qt.KeepAspectRatio, Qt.SmoothTransformation)
        )

        variants = [
            (_variant_label(k, s), group.variants[(k, s)])
            for (k, s) in VARIANT_ORDER if (k, s) in group.variants
        ]
        self.variant_strip.set_variants(variants, variant)

        self.export_btn.setEnabled(True)
        self.info_label.setText(
            f"{group.title}  |  вариант: "
            f"{_variant_label(variant.kind, variant.state)}  "
            f"|  {variant.local.name}"
        )

    def resizeEvent(self, e) -> None:  # noqa: N802
        """При изменении размера окна пересчитывает масштаб превью."""
        super().resizeEvent(e)
        if self._current_variant is not None and self.preview_label.pixmap():
            try:
                pm = _blp_to_qpixmap(self._current_variant.local, size=512)
                self.preview_label.setPixmap(
                    pm.scaled(self.preview_label.size(),
                              Qt.KeepAspectRatio, Qt.SmoothTransformation)
                )
            except Exception:
                pass


# ─────────────────────────────────────────────────────────────
#  main
# ─────────────────────────────────────────────────────────────

def main() -> None:
    """Точка входа: запускает Qt-приложение и главное окно."""
    app = QApplication(sys.argv)
    from ui.screen_fit import install
    install(app)
    w = BlpBrowser()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()