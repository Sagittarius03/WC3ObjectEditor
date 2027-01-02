# blp_picker.py
"""Диалог выбора BLP-иконки с группировкой вариантов (btn/disbtn/pasbtn/dispasbtn × none/on/off)."""
from __future__ import annotations

from utils.i18n import tr
from pathlib import Path
from dataclasses import dataclass, field
import hashlib
import json
import shutil

from PySide6.QtCore import Qt, QSize, Signal, QObject, QRunnable, QThreadPool
from PySide6.QtGui import QIcon, QPixmap, QImage
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton,
    QListWidget, QListWidgetItem, QLabel, QDialogButtonBox, QStyledItemDelegate,
    QTabWidget, QWidget, QSplitter, QApplication, QSizePolicy,
)

import utils.blp as blp_module
from utils.settings import AppSettings


_THUMBNAIL_SIZE = 64
_THUMBNAIL_CELL = QSize(96, 96)


# ──────────────────────── BLP → QPixmap ────────────────────────

def _blp_pixmap(path: Path, size: int = 64) -> QPixmap | None:
    image = _blp_image(path, size)
    return QPixmap.fromImage(image) if not image.isNull() else None


def _blp_image(path: Path, size: int) -> QImage:
    try:
        d = blp_module.decode_blp_file(path)
        img = QImage(d.rgba, d.width, d.height, QImage.Format_RGBA8888).copy()
        if max(d.width, d.height) > size:
            img = img.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        return img
    except Exception:
        return QImage()


class _ThumbnailJob(QRunnable):
    def __init__(self, generation, row, path, done):
        super().__init__()
        self.generation, self.row, self.path, self.done = generation, row, path, done

    def run(self):
        image = _blp_image(self.path, _THUMBNAIL_SIZE)
        try:
            self.done.emit(self.generation, self.row, image)
        except RuntimeError:
            pass


class _ThumbnailDelegate(QStyledItemDelegate):
    def __init__(self, pane):
        super().__init__(pane.list_widget)
        self.pane = pane

    def paint(self, painter, option, index):
        self.pane._request_thumbnail(index.row())
        super().paint(painter, option, index)


# ──────────────────────── модель ────────────────────────

@dataclass
class IconFile:
    internal: str
    local: Path
    kind: str
    state: str = "none"


@dataclass
class IconGroup:
    base: str
    variants: dict[tuple[str, str], IconFile] = field(default_factory=dict)

    @property
    def title(self) -> str:
        return self.base

    def preferred(self) -> IconFile:
        return (self.variants.get(("btn", "none"))
                or self.variants.get(("pasbtn", "none"))
                or next(iter(self.variants.values())))


_KIND_PREFIXES: tuple[tuple[str, str], ...] = (
    ("disatc", "disatc"), ("atc","atc"),
    ("dispasbtn", "dispasbtn"),
    ("pasbtn",    "pasbtn"),
    ("disbtn",    "disbtn"),
    ("btn",       "btn"),
)

VARIANT_ORDER: tuple[tuple[str, str], ...] = (
    ("btn", "none"), ("disbtn", "none"),
    ("atc","none"), ("disatc","none"),
    ("pasbtn", "none"), ("dispasbtn", "none"),
    ("btn", "on"), ("disbtn", "on"),
    ("pasbtn", "on"), ("dispasbtn", "on"),
    ("btn", "off"), ("disbtn", "off"),
    ("pasbtn", "off"), ("dispasbtn", "off"),
)

VARIANT_KIND_LABELS = {
    "atc":"autocast", "disatc":"autocast/dis",
    "btn": "normal", "disbtn": "disabled",
    "pasbtn": "passive", "dispasbtn": "passive/dis",
}
VARIANT_STATE_LABELS = {"none": "", "on": " (on)", "off": " (off)"}


def _variant_label(kind: str, state: str) -> str:
    return VARIANT_KIND_LABELS.get(kind, kind) + VARIANT_STATE_LABELS.get(state, "")


def _icon_kind(internal: str) -> str | None:
    s = internal.replace("\\", "/").lower().strip("/")
    if not s.endswith(".blp"): return None
    parts = s.split("/")
    in_imported = "war3mapimported" in parts[:-1]
    icon_folders = {"commandbuttons", "commandbuttonsdisabled", "passivebuttons",
                    "passivebuttonsdisabled"}
    try:
        textures_at = parts.index("replaceabletextures")
    except ValueError:
        textures_at = -1
    in_folder = (textures_at >= 0 and
                 any(p in icon_folders for p in parts[textures_at + 1:-1]))
    stem = Path(parts[-1]).stem
    for prefix, kind in _KIND_PREFIXES:
        if stem.startswith(prefix):
            return kind
    return "btn" if in_imported or in_folder else None


_GAME_ICON_MASKS = (
    r"ReplaceableTextures\CommandButtons\*.blp",
    r"ReplaceableTextures\CommandButtonsDisabled\*.blp",
    r"ReplaceableTextures\PassiveButtons\*.blp",
)


class _GameIconScanSignals(QObject):
    finished = Signal(object, object)


class _GameIconScanJob(QRunnable):
    def __init__(self, paths):
        super().__init__()
        self.paths = [Path(p) for p in paths]
        self.signals = _GameIconScanSignals()

    def run(self):
        priority = {"war3.mpq": 0, "war3x.mpq": 1, "war3patch.mpq": 2, "war3xlocal.mpq": 3}
        paths = sorted(self.paths, key=lambda p: (
            priority.get(p.name.lower(), 3), p.name.lower()))
        by_internal = {}
        errors = []
        for mpq_path in paths:
            try:
                for icon in _scan_game_mpq(mpq_path):
                    by_internal[icon.internal.lower()] = icon
            except Exception as exc:
                errors.append(f"{mpq_path.name}: {exc}")
        self.signals.finished.emit(list(by_internal.values()), errors)


def _game_icon_cache_dir(mpq_path: Path) -> Path:
    stat = mpq_path.stat()
    # Version the cache layout so assets extracted by older buggy scanners
    # are never reused, even when the source archive itself is unchanged.
    signature = (f"icon-cache-v2|{mpq_path.resolve()}|{stat.st_size}|"
                f"{stat.st_mtime_ns}")
    key = hashlib.sha1(signature.encode("utf-8")).hexdigest()[:20]
    return Path.home() / ".cache" / "wc3_object_editor" / "game_icons" / key


def _scan_game_mpq(mpq_path: Path) -> list[IconFile]:
    """Read and extract every button icon listed in one game MPQ."""
    from core.mpq import MPQ

    cache_dir = _game_icon_cache_dir(mpq_path)
    cache_dir.mkdir(parents=True, exist_ok=True)
    manifest = cache_dir / "_icon_index.json"
    try:
        cached_names = json.loads(manifest.read_text(encoding="utf-8"))
        cached_files = [
            IconFile(internal=name,
                     local=cache_dir.joinpath(*name.split("/")),
                     kind=_icon_kind(name))
            for name in cached_names
            if isinstance(name, str) and _icon_kind(name) is not None
        ]
        if cached_files and all(icon.local.is_file() for icon in cached_files):
            return cached_files
    except (OSError, ValueError, TypeError):
        pass

    with MPQ(mpq_path) as archive:
        names = archive.listfile(cache_dir, verbose=False)
        targets = []
        for internal in names:
            normalized = internal.replace("\\", "/").strip("/")
            parts = normalized.split("/")
            if not normalized.lower().endswith(".blp") or ".." in parts:
                continue
            if _icon_kind(normalized) is not None:
                targets.append((internal, normalized))

        if not targets:
            return []

        # Bulk extraction is fast; MPQ.extract_all also retries paths missed
        # by MPQEditor's wildcard extraction using the archive listfile.
        for mask in _GAME_ICON_MASKS:
            try:
                archive.extract_all(cache_dir, mask=mask,
                                    structure=True, verbose=False)
            except Exception as exc:
                print(f"[blp_picker] {mpq_path.name}: {mask}: {exc}")

        files: list[IconFile] = []
        for internal, normalized in targets:
            target = cache_dir.joinpath(*normalized.split("/"))
            if not target.is_file():
                # A few listfiles contain unusual paths that a bulk mask
                # cannot extract. Isolate each fallback to avoid basename
                # collisions between different icon folders.
                token = hashlib.sha1(normalized.lower().encode("utf-8")).hexdigest()
                fallback_dir = cache_dir / "_single" / token
                try:
                    extracted = archive.extract_many(
                        [internal], fallback_dir, verbose=False).get(internal)
                    if extracted and Path(extracted).is_file():
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(extracted, target)
                except Exception as exc:
                    print(f"[blp_picker] не удалось извлечь {internal}: {exc}")
            if target.is_file():
                kind = _icon_kind(normalized)
                if kind:
                    files.append(IconFile(internal=normalized,
                                          local=target, kind=kind))
        try:
            manifest.write_text(json.dumps(
                [icon.internal for icon in files], ensure_ascii=False),
                encoding="utf-8")
        except OSError:
            pass
        return files


def _strip_kind_prefix(stem: str, kind: str) -> str:
    prefixes = {
        "atc": ("atc",), "disatc": ("disatc",),
        "btn":       ("disbtn", "btn"),
        "disbtn":    ("disbtn", "btn"),
        "pasbtn":    ("dispasbtn", "pasbtn"),
        "dispasbtn": ("dispasbtn", "pasbtn"),
    }
    low = stem.lower()
    for p in prefixes[kind]:
        if low.startswith(p):
            return stem[len(p):]
    return stem


def _split_state(stem: str) -> tuple[str, str]:
    s = stem.lower()
    for suffix, state in (("off", "off"), ("on", "on")):
        if not s.endswith(suffix): continue
        if len(s) <= len(suffix): continue
        prev = s[-len(suffix) - 1]
        if prev.isdigit() or prev == "_" or (prev.isalpha() and prev not in "aeiouy"):
            return stem[:-len(suffix)], state
    return stem, "none"


def _build_groups(files: list[IconFile]) -> list[IconGroup]:
    groups: dict[tuple[str, str], list[IconGroup]] = {}
    for f in files:
        stem = Path(f.internal).stem
        stem_wo_state, state = _split_state(stem)
        f.state = state
        base = _strip_kind_prefix(stem_wo_state, f.kind)
        folder = f.internal.replace("\\", "/").rpartition("/")[0].lower()
        parent, _, name = folder.rpartition("/")
        if name in {"commandbuttons", "commandbuttonsdisabled",
                    "passivebuttons", "passivebuttonsdisabled"}:
            folder = parent
        siblings = groups.setdefault((folder, base.lower()), [])
        key = (f.kind, f.state)
        group = next((g for g in siblings if key not in g.variants), None)
        if group is None:
            group = IconGroup(base=base)
            siblings.append(group)
        group.variants[key] = f
    return sorted((g for siblings in groups.values() for g in siblings),
                  key=lambda g: (g.base.casefold(), g.preferred().internal.casefold()))


# ──────────────────────── VariantStrip ────────────────────────

class VariantStrip(QWidget):
    variant_selected = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(6)
        self._layout.addStretch(1)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def clear(self) -> None:
        while self._layout.count():
            it = self._layout.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()
        self._layout.addStretch(1)

    def set_variants(self, variants: list[tuple[str, IconFile]],
                     current: IconFile | None) -> None:
        self.clear()
        self._layout.takeAt(self._layout.count() - 1)
        for label, f in variants:
            try:
                pm = _blp_pixmap(f.local, 56)
                if pm is None: pm = QPixmap(56, 56)
            except Exception:
                pm = QPixmap(56, 56)

            btn = QPushButton()
            btn.setIcon(QIcon(pm))
            btn.setIconSize(QSize(48, 48))
            btn.setFixedSize(64, 64)
            btn.setToolTip(f"{label}\n{f.internal}")
            if current is not None and f.internal == current.internal:
                btn.setStyleSheet(
                    "QPushButton { border: 2px solid #4aa3ff; border-radius: 4px; }")
            else:
                btn.setStyleSheet(
                    "QPushButton { border: 1px solid #444; border-radius: 4px; }")
            btn.clicked.connect(lambda _=False, ff=f: self.variant_selected.emit(ff))
            self._layout.addWidget(btn)

            cap = QLabel(label)
            cap.setAlignment(Qt.AlignHCenter)
            cap.setStyleSheet("color:#aaa; font-size:10px;")
            self._layout.addWidget(cap)
        self._layout.addStretch(1)


# ──────────────────────── pane ────────────────────────

class BlpPane(QWidget):
    path_selected = Signal(str)
    apply_requested = Signal(str)
    thumbnail_ready = Signal(int, int, QImage)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.groups: list[IconGroup] = []
        self._thumbnail_generation = 0
        self._requested_thumbnails: set[int] = set()
        self.thumbnail_ready.connect(self._set_thumbnail)
        self._current_group: IconGroup | None = None
        self._current_variant: IconFile | None = None

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText(tr("Поиск по имени..."))
        self.search_edit.textChanged.connect(self._apply_filter)

        self.list_widget = QListWidget()
        self.list_widget.setViewMode(QListWidget.IconMode)
        self.list_widget.setIconSize(QSize(_THUMBNAIL_SIZE, _THUMBNAIL_SIZE))
        self.list_widget.setGridSize(_THUMBNAIL_CELL)
        self.list_widget.setResizeMode(QListWidget.Adjust)
        self.list_widget.setMovement(QListWidget.Static)
        self.list_widget.setUniformItemSizes(True)
        self.list_widget.setLayoutMode(QListWidget.Batched)
        self.list_widget.setItemDelegate(_ThumbnailDelegate(self))
        self.list_widget.itemClicked.connect(self._on_item_click)
        self.list_widget.itemDoubleClicked.connect(self._on_item_double_click)

        self.preview = QLabel(tr("Кликните иконку слева"))
        self.preview.setFixedSize(256, 256)
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setStyleSheet(
            "background-color: #2b2b2b; color: #888; "
            "border: 1px solid #555;")

        self.info_name = QLabel("")
        self.info_name.setStyleSheet(
            "color:#ddd; font-size:13px; font-weight:bold;")
        self.info_variant = QLabel("")
        self.info_variant.setStyleSheet("color:#9ee29e; font-size:11px;")
        self.info_path = QLabel("")
        self.info_path.setStyleSheet("color:#888; font-size:10px;")
        self.info_path.setWordWrap(True)
        self.info_path.setTextInteractionFlags(Qt.TextSelectableByMouse)

        self.variant_strip = VariantStrip()
        self.variant_strip.variant_selected.connect(self._on_variant_selected)

        left_w = QWidget()
        left_l = QVBoxLayout(left_w)
        left_l.setContentsMargins(0, 0, 0, 0)
        left_l.addWidget(self.search_edit)
        left_l.addWidget(self.list_widget)

        right_l = QVBoxLayout()
        right_l.addWidget(self.preview, 0, Qt.AlignHCenter)
        right_l.addWidget(self.info_name)
        right_l.addWidget(self.info_variant)
        right_l.addWidget(self.info_path)
        right_l.addWidget(QLabel(tr("Варианты:")))
        right_l.addWidget(self.variant_strip)
        right_l.addStretch(1)
        right_w = QWidget(); right_w.setLayout(right_l)

        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(left_w); splitter.addWidget(right_w)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(splitter)

    def load_files(self, files: list[IconFile]):
        self.groups = _build_groups(files)
        self._populate()

    def load_folder(self, folder_path: Path):
        if not folder_path or not folder_path.exists(): return
        folder_path = Path(folder_path).resolve()

        files: list[IconFile] = []
        seen: set[str] = set()
        for p in folder_path.rglob("*.[bB][lL][pP]"):
            if not p.is_file(): continue
            try:
                rel = p.relative_to(folder_path)
            except ValueError:
                continue
            wc3 = str(rel).replace("\\", "/")
            low = wc3.lower()
            if low in seen: continue
            seen.add(low)
            kind = _icon_kind(wc3)
            if kind:
                files.append(IconFile(internal=wc3, local=p, kind=kind))
        self.load_files(files)

    def _populate(self):
        self._thumbnail_generation += 1
        self._requested_thumbnails.clear()
        self.list_widget.clear()
        for g in self.groups:
            n = len(g.variants)
            label = g.title + (f"  ({n})" if n > 1 else "")
            item = QListWidgetItem(label)
            # Uniform item sizes must include the icon before the first paint.
            # Qt otherwise caches the height of an item with only a caption.
            item.setSizeHint(_THUMBNAIL_CELL)
            tooltip = tr("{title}, вариантов: {count}", title=g.title, count=n)
            item.setToolTip(f"{tooltip}\n{g.preferred().internal}")
            self.list_widget.addItem(item)
        self._apply_filter(self.search_edit.text())

    def _request_thumbnail(self, row):
        if row in self._requested_thumbnails or not 0 <= row < len(self.groups):
            return
        self._requested_thumbnails.add(row)
        path = self.groups[row].preferred().local
        QThreadPool.globalInstance().start(
            _ThumbnailJob(self._thumbnail_generation, row, path, self.thumbnail_ready))

    def _set_thumbnail(self, generation, row, image):
        if generation != self._thumbnail_generation:
            return
        item = self.list_widget.item(row)
        if not image.isNull():
            item.setIcon(QIcon(QPixmap.fromImage(image)))
        else:
            item.setToolTip(item.toolTip() + "\n" + tr("Ошибка декодирования"))

    def select_existing(self, internal_path: str):
        if not internal_path: return
        target = internal_path.strip().replace("\\", "/").strip("/").lower()
        if not Path(target).suffix:
            target += ".blp"
        for g in self.groups:
            for f in g.variants.values():
                if f.internal.lower() == target:
                    self._show_variant(g, f)
                    self._select_group_item(g)
                    return

    def _select_group_item(self, group: IconGroup):
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            if self.groups[i] is group:
                self.list_widget.setCurrentItem(item)
                self.list_widget.scrollToItem(item)
                return

    def _apply_filter(self, text: str):
        text = text.strip().lower()
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            group = self.groups[i]
            matches = text in item.text().lower() or any(
                text in variant.internal.lower() for variant in group.variants.values())
            item.setHidden(not matches)

    def _on_item_click(self, item):
        g = self.groups[self.list_widget.row(item)]
        self._show_variant(g, g.preferred())

    def _on_item_double_click(self, item):
        g = self.groups[self.list_widget.row(item)]
        if self._current_group is g and self._current_variant is not None:
            self.apply_requested.emit(
                self._current_variant.internal.replace("/", "\\"))
        else:
            self._show_variant(g, g.preferred())
            self.apply_requested.emit(
                g.preferred().internal.replace("/", "\\"))

    def _show_variant(self, group: IconGroup, variant: IconFile):
        self._current_group = group
        self._current_variant = variant

        try:
            pm = _blp_pixmap(variant.local, 256)
            if pm: self.preview.setPixmap(pm)
            else: self.preview.setText(tr("Ошибка декодирования"))
        except Exception:
            self.preview.setText(tr("Ошибка декодирования"))

        self.info_name.setText(group.title)
        self.info_variant.setText(
            tr("Вариант: {name}", name=_variant_label(variant.kind, variant.state)))
        internal_path = variant.internal.replace("/", "\\")
        self.info_path.setText(internal_path)
        self.path_selected.emit(internal_path)

        variants = [
            (_variant_label(k, s), group.variants[(k, s)])
            for (k, s) in VARIANT_ORDER if (k, s) in group.variants
        ]
        self.variant_strip.set_variants(variants, variant)

    def _on_variant_selected(self, f: IconFile):
        if self._current_group is None: return
        self._show_variant(self._current_group, f)


# ──────────────────────── dialog ────────────────────────

class BlpPickerDialog(QDialog):
    def __init__(self, current_value: str = "",
                 work_dir: Path | None = None, parent=None, owner=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Выбор иконки (BLP)"))
        self.resize(1000, 720)
        self._result = current_value
        self._std_loaded = False
        self.settings = AppSettings()

        self._buttons = QDialogButtonBox()
        if owner and work_dir:
            upload = self._buttons.addButton(tr("Загрузить…"), QDialogButtonBox.ActionRole)
            upload.clicked.connect(lambda: self.open_studio(owner))
        self._apply_btn = self._buttons.addButton(
            tr("Применить выбранную иконку"), QDialogButtonBox.AcceptRole)
        self._apply_btn.setStyleSheet(
            "QPushButton { padding: 8px 16px; font-weight: bold; "
            "background-color: #2d6cdf; color: white; border-radius: 4px; }"
            "QPushButton:hover { background-color: #3a7fe8; }"
            "QPushButton:disabled { background-color: #444; color: #888; }")
        self._apply_btn.setEnabled(bool(current_value))
        self._buttons.addButton(tr("Отмена"), QDialogButtonBox.RejectRole)
        self._buttons.accepted.connect(self._on_ok)
        self._buttons.rejected.connect(self.reject)

        self.value_edit = QLineEdit(current_value)
        self.value_edit.setPlaceholderText(
            tr("Кликните иконку → выберите вариант → «Применить»  "
            "или введите путь вручную"))
        self.value_edit.setStyleSheet(
            "QLineEdit { padding: 6px; font-family: monospace; "
            "background-color: #2b2b2b; color: #9ee29e; }")
        self.value_edit.textChanged.connect(
            lambda t: self._apply_btn.setEnabled(bool(t.strip())))

        self.pane_map = BlpPane()
        self.pane_std = BlpPane()
        self.pane_map.path_selected.connect(self._on_path_selected)
        self.pane_std.path_selected.connect(self._on_path_selected)
        self.pane_map.apply_requested.connect(self._on_apply_requested)
        self.pane_std.apply_requested.connect(self._on_apply_requested)

        self.tabs = QTabWidget()
        self.tabs.addTab(self.pane_map, tr("Карта"))
        from core.campaign_assets import with_library
        self.campaign_sources=with_library(work_dir,[])
        self.tabs.addTab(self.pane_std, tr("Игра и кампания") if self.campaign_sources else tr("Стандартные (MPQ)"))
        self.tabs.currentChanged.connect(self._on_tab_changed)

        if work_dir:
            self.pane_map.load_folder(work_dir)
            if current_value:
                self.pane_map.select_existing(current_value)

        top = QVBoxLayout()
        top_row = QHBoxLayout()
        top_row.addWidget(QLabel(tr("Текущая иконка:")))
        self.current_preview = QLabel("—")
        self.current_preview.setFixedSize(56, 56)
        self.current_preview.setAlignment(Qt.AlignCenter)
        self.current_preview.setStyleSheet(
            "background-color:#2b2b2b; color:#888; border:1px solid #555;")
        top_row.addWidget(self.current_preview)
        self._current_icon_cache = getattr(parent, "icons", None)
        self._current_icon_key = (
            self._current_icon_cache._normalize_icon_path(current_value).lower()
            if self._current_icon_cache else "")
        self._show_current_icon(current_value, work_dir)
        top_row.addWidget(QLabel(tr("Путь:")))
        top_row.addWidget(self.value_edit, 1)
        top.addLayout(top_row)
        hint = QLabel(tr("ЛКМ — выбрать. Двойной щелчок — применить."))
        hint.setStyleSheet("color:#888; font-size:10px;")
        top.addWidget(hint)

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.tabs, 1)
        lay.addWidget(self._buttons)

    def _show_current_icon(self, current_value: str, work_dir: Path | None):
        if not current_value:
            return
        if self._current_icon_cache is not None:
            self._current_icon_cache.signals.loaded.connect(
                self._on_current_icon_loaded)
            self._current_icon_cache.preload([current_value])
            icon = self._current_icon_cache.get(current_value)
            pixmap = icon.pixmap(56, 56)
            if not pixmap.isNull():
                self.current_preview.setPixmap(pixmap)

    def _on_current_icon_loaded(self, key: str, width: int, height: int,
                                rgba: bytes):
        if key != self._current_icon_key:
            return
        image = QImage(rgba, width, height, QImage.Format_RGBA8888).copy()
        if image.isNull():
            return
        pixmap = QPixmap.fromImage(image).scaled(
            56, 56, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.current_preview.setPixmap(pixmap)

    def _on_tab_changed(self, idx):
        if idx == 1 and not self._std_loaded:
            self._std_loaded = True
            self._load_std_icons()

    def _load_std_icons(self):
        self.pane_std.info_name.setText(
            tr("Загрузка стандартных иконок из MPQ..."))
        game_mpqs = [*self.campaign_sources,*self.settings.discovered_game_mpqs()]
        if not game_mpqs:
            self.pane_std.info_name.setText(
                tr("MPQ игры не найдены. Укажите папку WC3 в Настройках."))
            return

        self.pane_std.info_name.setText(
            tr("Сканирую {count} игровых MPQ в фоне...", count=len(game_mpqs)))
        self._icon_scan_job = _GameIconScanJob(game_mpqs)
        self._icon_scan_job.signals.finished.connect(self._on_game_icons_scanned)
        QThreadPool.globalInstance().start(self._icon_scan_job)

    def _on_game_icons_scanned(self, all_files, errors):
        if not all_files:
            message = tr("Иконки в MPQ не найдены.")
            if errors:
                message += "\n" + "\n".join(errors[:3])
            self.pane_std.info_name.setText(message)
            return
        self.pane_std.load_files(all_files)
        if self.value_edit.text().strip():
            self.pane_std.select_existing(self.value_edit.text().strip())

    def _on_path_selected(self, path: str):
        self.value_edit.setText(path)

    def _on_apply_requested(self, path: str):
        if not path: return
        self.value_edit.setText(path)
        self._on_ok()

    def open_studio(self,owner):
        from ui.icon_studio import IconStudio
        studio = IconStudio(owner,self)
        if studio.exec():
            self._on_apply_requested(studio.selected)

    def _on_ok(self):
        path = self.value_edit.text().strip()
        if not path:
            return
        self._result = path
        self.accept()

    def selected(self) -> str:
        return self._result


def pick_blp(parent, current: str, work_dir: Path | None, *, owner=None) -> str | None:
    dlg = BlpPickerDialog(current, work_dir, parent, owner)
    if dlg.exec() == QDialog.Accepted:
        return dlg.selected()
    return None
