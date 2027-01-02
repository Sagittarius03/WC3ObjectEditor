# map_editor.py
"""
Qt-редактор карты WC3 (v26).
"""
from __future__ import annotations
from utils.i18n import install_qt_translation, tr
from utils.app_logging import configure_logging, install_exception_logger, log_directory
from collections import OrderedDict
import json
import logging
import hashlib
import math
import os
import re
import shlex
import shutil
import sqlite3
import struct
import sys
import threading
import uuid
import datetime
from pathlib import Path
from utils.spellcheck import attach_spellchecker, get_default_checker

from PySide6.QtCore import (
    Qt, QModelIndex, QAbstractItemModel, QMimeData, QItemSelectionModel,
    QSortFilterProxyModel, QSettings, QSize,
    QObject, Signal, QRunnable, QThread, QThreadPool, QTimer, QProcess,
)
from PySide6.QtGui import (
    QIcon, QAction, QActionGroup, QPixmap, QImage, QColor, QKeySequence, QPalette,
    QSyntaxHighlighter, QTextCharFormat, QFont, QTextCursor, QTextDocument, QShortcut,
)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QSplitter,
    QTreeView, QLineEdit, QPushButton, QComboBox, QLabel,
    QToolBar, QStatusBar, QProgressBar, QFileDialog, QMessageBox,
    QInputDialog, QMenu, QDialog, QDialogButtonBox, QCheckBox, QTableWidget,
    QTableWidgetItem, QStyledItemDelegate, QSpinBox, QDoubleSpinBox,
    QAbstractItemView, QDockWidget, QToolButton,
    QHeaderView, QTextEdit, QPlainTextEdit, QListWidget, QListWidgetItem,
)

from core.map_db import MapSession
from core.game_settings import MISC, SKIN
from core.trigger_project import verify_game_script

from utils.undo_redo import UndoStack, UndoEntry
from core.mpq import MPQ, open_mpyq_archive
from ui.field_preview import HoverPreview, field_icon
from ui.blp_picker import pick_blp
from utils import asset_cache
from ui.asset_warmup import AssetWarmup
from ui.model_preview import invalidate_shared_assets, shared_assets
from ui.model_picker import pick_model
from ui.property_views import PropertyViews, VIEWS, category
from ui.model_gallery import ModelGallery
from ui.color_picker import edit_text_with_colors
from ui.file_browser import FileBrowserDialog
from ui.app_updates import AppUpdates
from ui.field_filter import FieldFilterWidget, FilterCondition, matches, classify
from utils.settings import AppSettings, SettingsDialog
from ui.map_info_editor import MapInfoEditor
from ui.map_release_dialog import MapReleaseDialog
from ui.folder_manager import FolderManagerDialog
from ui.object_list_picker import ObjectListPickerDialog
from ui.relationship_graph import RelationshipGraphDialog
from ui.trigger_editor import TriggerEditorDialog, compile_map_script
from core.api_inventory import audit, LibraryReport
from ui.field_editors import (
    _guess_editor_kind, configure_int_spin, configure_real_spin,
    DropdownPickerDialog, FlagsPopupDialog,
    StringListDialog,
)
from utils.mdx_tools import process_mdx_extraction, texture_directory, texture_rules

from core import portals
from core.object_db import (
    ObjectDB, ObjectRow, FieldMeta, FieldValue, EDITABLE_KINDS, KIND_LABELS,
    NAME_FIELDS, ICON_FIELDS, GROUP_FIELDS, LEVELED_KINDS,   # ← добавить
)

MIME_OBJECT = "application/x-wc3-object"


class SaveOptionsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Что сохранить в карту?"))
        layout = QVBoxLayout(self)
        
        self.checks = {}
        files = {
            "w3i": "Информация о карте (w3i)",
            "w3u": "Юниты (w3u)",
            "w3t": "Предметы (w3t)",
            "w3b": "Разрушаемые (w3b)",
            "w3d": "Декорации (w3d)",
            "w3a": "Способности (w3a)",
            "w3h": "Эффекты (w3h)",
            "w3q": "Улучшения (w3q)"
        }
        for k, v in files.items():
            cb = QCheckBox(v)
            cb.setChecked(True)
            if k == "w3i":
                cb.setEnabled(False)
                cb.setToolTip("Обязательный файл карты: всегда создаётся заново.")
                cb.setText(v + " (обязательный, всегда обновляется)")
            self.checks[k] = cb
            layout.addWidget(cb)
            
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def selected(self):
        return {k for k, cb in self.checks.items() if cb.isChecked()}


class JassHighlighter(QSyntaxHighlighter):
    def __init__(self, document):
        super().__init__(document)
        self.rules = []
        def add(pattern, color, bold=False):
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(color))
            if bold:
                fmt.setFontWeight(QFont.Bold)
            self.rules.append((re.compile(pattern, re.IGNORECASE), fmt))
        add(r"\b(function|endfunction|takes|returns|nothing|globals|endglobals|"
            r"local|set|call|if|then|else|elseif|endif|loop|endloop|exitwhen|"
            r"return|constant|native|type|extends|array|and|or|not)\b", "#72a7ff", True)
        add(r"\b(true|false|null)\b", "#d58cff")
        add(r"\b(Get|Set|Create|Destroy|Kill|Unit|Player|Trigger|Timer|Group|"
            r"Order|Add|Remove|Save|Load)[A-Za-z0-9_]*\b", "#68c6a0")
        add(r"'[^'\n]{4}'", "#f0b66b")
        add(r'"(?:[^"\\]|\\.)*"', "#d8a0a0")
        add(r"//.*$", "#7f9a83")

    def highlightBlock(self, text):
        for pattern, fmt in self.rules:
            for match in pattern.finditer(text):
                self.setFormat(match.start(), match.end() - match.start(), fmt)


class JassViewerDialog(QDialog):
    def __init__(self, path, db, navigate_cb, parent=None):
        super().__init__(parent)
        self.db = db
        self.navigate_cb = navigate_cb
        self.setWindowTitle(f"Просмотр JASS — {Path(path).name}")
        self.resize(1100, 760)
        layout = QVBoxLayout(self)
        toolbar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Найти в скрипте..."))
        next_button = QPushButton(tr("Далее"))
        prev_button = QPushButton(tr("Назад"))
        self.rawcode = QLineEdit()
        self.rawcode.setPlaceholderText("rawcode или выделите его в тексте")
        open_button = QPushButton(tr("Открыть объект"))
        toolbar.addWidget(self.search, 2)
        toolbar.addWidget(prev_button)
        toolbar.addWidget(next_button)
        toolbar.addSpacing(12)
        toolbar.addWidget(self.rawcode, 1)
        toolbar.addWidget(open_button)
        layout.addLayout(toolbar)
        self.editor = QPlainTextEdit()
        self.editor.setReadOnly(True)
        self.editor.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.editor.setFont(QFont("Consolas", 10))
        layout.addWidget(self.editor, 1)
        self.status = QLabel(tr("Только чтение"))
        layout.addWidget(self.status)
        try:
            text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
        except OSError as exc:
            text = f"Не удалось прочитать war3map.j: {exc}"
            self.status.setText(tr("Ошибка чтения"))
        self.editor.setPlainText(text)
        self.highlighter = JassHighlighter(self.editor.document())
        next_button.clicked.connect(lambda: self._find(False))
        prev_button.clicked.connect(lambda: self._find(True))
        self.search.returnPressed.connect(lambda: self._find(False))
        open_button.clicked.connect(self._open_rawcode)

    def _find(self, backward):
        query = self.search.text()
        if not query:
            return
        flags = QTextDocument.FindBackward if backward else QTextDocument.FindFlags()
        if not self.editor.find(query, flags):
            cursor = self.editor.textCursor()
            cursor.movePosition(QTextCursor.End if backward else QTextCursor.Start)
            self.editor.setTextCursor(cursor)
            if self.editor.find(query, flags):
                self.status.setText(f"Найдено: {query}")
            else:
                self.status.setText(f"Не найдено: {query}")
        else:
            self.status.setText(f"Найдено: {query}")

    def _open_rawcode(self):
        text = self.rawcode.text().strip()
        if not text:
            text = self.editor.textCursor().selectedText()
        match = re.search(r"[A-Za-z0-9_]{4}", text)
        if not match:
            QMessageBox.information(self, "Rawcode", "Введите rawcode из четырёх символов или выделите его в скрипте.")
            return
        code = match.group(0)
        found = [(kind, self.db.get_object(kind, code)) for kind in EDITABLE_KINDS]
        found = [(kind, obj) for kind, obj in found if obj]
        if not found:
            QMessageBox.information(self, "Rawcode", f"Объект '{code}' не найден.")
            return
        if len(found) == 1:
            kind, obj = found[0]
        else:
            labels = [f"{tr(KIND_LABELS.get(kind, kind))} — {obj.label}" for kind, obj in found]
            selected, ok = QInputDialog.getItem(self, tr("Выберите объект"), "Rawcode найден в нескольких типах:", labels, 0, False)
            if not ok:
                return
            kind, obj = found[labels.index(selected)]
        self.navigate_cb(kind, obj.object_id)
        self.status.setText(f"Переход: {kind}/{obj.object_id}")


class JassSourcesDialog(QDialog):
    BEGIN = "// >>> Codex JASS imports >>>"
    END = "// <<< Codex JASS imports <<<"
    IMPORT_RE = re.compile(r"^\s*//!\s*import\s+[\"']([^\"']+)[\"'].*$", re.IGNORECASE)

    def __init__(self, extracted_dir, parent=None):
        super().__init__(parent)
        self.root = Path(extracted_dir)
        self.script_path = self.root / "war3map.j"
        self.modified = False
        self.pending_files = {}
        self.encoding = "utf-8"
        self.bom = False
        if self.script_path.is_file():
            raw = self.script_path.read_bytes()
            self.bom = raw.startswith(b"\xef\xbb\xbf")
            if self.bom:
                self.encoding = "utf-8-sig"
                self.text = raw.decode("utf-8-sig", errors="replace")
            else:
                try:
                    self.text = raw.decode("utf-8")
                except UnicodeDecodeError:
                    self.encoding = "cp1252"
                    self.text = raw.decode("cp1252", errors="replace")
        else:
            self.text = "// Warcraft III map script\n"
        self.setWindowTitle(tr("JASS: подключённые исходники"))
        self.resize(760, 520)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Порядок //! import важен: файлы компонуются в указанной последовательности."))
        self.table = QTableWidget(0, 2, self)
        self.table.setHorizontalHeaderLabels([tr("Путь"), tr("Состояние")])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        layout.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.add_files = QPushButton("Импортировать .j…")
        self.add_folder = QPushButton("Импортировать папку…")
        self.add_path = QPushButton("Добавить путь…")
        self.up = QPushButton("Выше")
        self.down = QPushButton("Ниже")
        self.remove = QPushButton("Убрать из списка")
        for button in (self.add_files, self.add_folder, self.add_path, self.up, self.down, self.remove):
            row.addWidget(button)
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.add_files.clicked.connect(self._import_files)
        self.add_folder.clicked.connect(self._import_folder)
        self.add_path.clicked.connect(self._add_path)
        self.up.clicked.connect(lambda: self._move(-1))
        self.down.clicked.connect(lambda: self._move(1))
        self.remove.clicked.connect(self._remove)
        self._load_imports()

    def _load_imports(self):
        marker = re.search(re.escape(self.BEGIN) + r"(.*?)" + re.escape(self.END),
                           self.text, re.DOTALL)
        self.managed_block = bool(marker)
        source = marker.group(1) if marker else self.text
        self.original_lines = self.text.splitlines()
        self.import_line_indices = ([] if marker else
            [i for i, line in enumerate(self.original_lines) if self.IMPORT_RE.match(line)])
        self.paths = [match.group(1) for line in source.splitlines()
                      if (match := self.IMPORT_RE.match(line))]
        self.paths_before_edit = list(self.paths)
        self._refresh()

    def _path_exists(self, internal):
        if internal.casefold() in {path.casefold() for path in self.pending_files}:
            return True
        candidate = self.root / Path(internal.replace("\\", "/"))
        return candidate.is_file()

    def _refresh(self):
        self.table.setRowCount(len(self.paths))
        for row, path in enumerate(self.paths):
            self.table.setItem(row, 0, QTableWidgetItem(path))
            queued = path.casefold() in {p.casefold() for p in self.pending_files}
            self.table.setItem(row, 1, QTableWidgetItem(
                tr("Будет импортирован") if queued else
                (tr("Файл найден") if self._path_exists(path) else "Внешний путь / файл не найден")))

    def _import_files(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "Импортировать JASS-исходники", "", "JASS (*.j);;Все файлы (*)")
        if not files:
            return
        for source in files:
            source_path = Path(source)
            relative_folder = Path("war3mapImported") / "Jass"
            target = self.root / relative_folder / source_path.name
            stem, suffix, counter = target.stem, target.suffix, 2
            while (target.exists() or any(
                    p.casefold() == (relative_folder / target.name).as_posix().replace("/", "\\").casefold()
                    for p in self.pending_files)) and target.resolve() != source_path.resolve():
                target = self.root / relative_folder / f"{stem}_{counter}{suffix}"
                counter += 1
            relative = target.relative_to(self.root).as_posix().replace("/", "\\")
            if target.resolve() != source_path.resolve():
                self.pending_files[relative] = str(source_path)
            if relative.casefold() not in {p.casefold() for p in self.paths}:
                self.paths.append(relative)
        self._refresh()

    def _import_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Выберите папку с JASS-исходниками")
        if not folder:
            return
        source_root = Path(folder)
        files = sorted(p for p in source_root.rglob("*.j") if p.is_file())
        if not files:
            QMessageBox.information(self, tr("JASS-исходники"), "В выбранной папке нет .j файлов.")
            return
        target_root = Path("war3mapImported") / "Jass" / source_root.name
        for source_path in files:
            target = self.root / target_root / source_path.relative_to(source_root)
            target.parent.mkdir(parents=True, exist_ok=True)
            relative = target.relative_to(self.root).as_posix().replace("/", "\\")
            self.pending_files[relative] = str(source_path)
            if relative.casefold() not in {p.casefold() for p in self.paths}:
                self.paths.append(relative)
        self._refresh()

    def _add_path(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Выбрать существующий JASS-исходник", str(self.root),
            "JASS (*.j);;Все файлы (*)")
        if not path:
            return
        candidate = Path(path)
        try:
            relative = candidate.resolve().relative_to(self.root.resolve()).as_posix().replace("/", "\\")
        except ValueError:
            relative = str(candidate)
        if relative.casefold() not in {p.casefold() for p in self.paths}:
            self.paths.append(relative)
        self._refresh()

    def _move(self, direction):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        row = rows[0].row()
        target = row + direction
        if not 0 <= target < len(self.paths):
            return
        self.paths[row], self.paths[target] = self.paths[target], self.paths[row]
        self._refresh()
        self.table.selectRow(target)

    def _remove(self):
        rows = sorted((index.row() for index in self.table.selectionModel().selectedRows()), reverse=True)
        for row in rows:
            del self.paths[row]
        self._refresh()

    def _save(self):
        directives = [f'//! import "{path}"' for path in self.paths]
        if self.managed_block:
            block = "\n".join([self.BEGIN, *directives, self.END])
            updated = re.sub(re.escape(self.BEGIN) + r".*?" + re.escape(self.END),
                             block, self.text, count=1, flags=re.DOTALL)
        else:
            lines = list(self.original_lines)
            slots = self.import_line_indices
            for index, slot in enumerate(slots):
                lines[slot] = directives[index] if index < len(directives) else ""
            extra = directives[len(slots):]
            if extra:
                insert_at = slots[-1] + 1 if slots else 0
                lines[insert_at:insert_at] = extra
            updated = "\n".join(lines)
        if self.text.endswith("\n") and not updated.endswith("\n"):
            updated += "\n"
        self.modified = updated != self.text or not self.script_path.exists()
        copied_targets = []
        active_paths = {path.casefold() for path in self.paths}
        previous_paths = {path.casefold(): path for path in self.paths_before_edit}
        managed_root = (self.root / "war3mapImported" / "Jass").resolve()
        try:
            for relative, source in self.pending_files.items():
                if relative.casefold() not in active_paths:
                    continue
                target = self.root / Path(relative.replace("\\", "/"))
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
                copied_targets.append(target)
            temp_path = self.script_path.with_name(self.script_path.name + ".tmp")
            temp_path.write_bytes(updated.encode(self.encoding))
            temp_path.replace(self.script_path)
        except (OSError, UnicodeEncodeError) as exc:
            try:
                if "temp_path" in locals() and temp_path.exists():
                    temp_path.unlink()
            except OSError:
                pass
            for target in copied_targets:
                try:
                    target.unlink()
                except OSError:
                    pass
            QMessageBox.critical(self, tr("JASS: источники"), f"Не удалось сохранить war3map.j: {exc}")
            return
        for key, old_path in previous_paths.items():
            if key in active_paths:
                continue
            candidate = (self.root / Path(old_path.replace("\\", "/"))).resolve()
            if candidate == managed_root or managed_root not in candidate.parents:
                continue
            try:
                candidate.unlink(missing_ok=True)
            except OSError:
                pass
        if managed_root.is_dir():
            for folder in sorted(managed_root.rglob("*"), key=lambda p: len(p.parts), reverse=True):
                if folder.is_dir():
                    try:
                        folder.rmdir()
                    except OSError:
                        pass
        self.text = updated
        self.paths_before_edit = list(self.paths)
        self.accept()


# ═══════════════════════════════════════════════════════════
#  Icon cache
# ═══════════════════════════════════════════════════════════

class _IconSignals(QObject):
    failed = Signal(str)
    loaded = Signal(str, int, int, bytes)


class _IconLoader(QRunnable):
    def __init__(self, cache: "IconCache", key: str, blp_path: str):
        super().__init__()
        self.cache = cache
        self.key = key
        self.blp_path = blp_path

    def run(self):
        try:
            res = self.cache._load_icon_data(self.blp_path)
            if res:
                w, h, rgba = res
                try:
                    self.cache.signals.loaded.emit(self.key, w, h, rgba)
                except RuntimeError:
                    pass
                return
        except Exception as exc:
            self.cache._report_icon_failure(self.blp_path, str(exc))
        try:
            self.cache.signals.failed.emit(self.key)
        except RuntimeError:
            pass


class IconCache(QObject):
    def __init__(self, root: Path, game_mpqs: list[Path | str] | None = None):
        super().__init__()
        self.root = root
        priority = {"war3xlocal.mpq": 0, "war3patch.mpq": 1, "war3x.mpq": 2, "war3.mpq": 3}
        self._game_mpqs = sorted(
            (Path(p) for p in (game_mpqs or []) if str(p).strip()),
            key=lambda p: (priority.get(p.name.lower(), 3), p.name.lower()),
        )
        self.assets = shared_assets(root, self._game_mpqs)
        project_root = Path(__file__).resolve().parent
        self._loose_icon_roots = [
            p for p in (project_root / "Work", project_root / "data" / "Work")
            if p.is_dir()
        ]
        archive_stamp = []
        for archive in self._game_mpqs:
            try:
                stat = archive.stat()
                archive_stamp.append(
                    f"{archive.resolve()}|{stat.st_size}|{stat.st_mtime_ns}")
            except OSError:
                archive_stamp.append(str(archive))
        cache_namespace = hashlib.sha1(
            "\n".join(sorted(archive_stamp)).encode("utf-8")
        ).hexdigest()[:20]
        self._game_cache_dir = (
            Path.home() / ".cache" / "wc3_game_icons" / cache_namespace)
        self._game_cache_dir.mkdir(parents=True, exist_ok=True)
        self._cache: dict[str, QIcon] = {}
        self._pending: set[str] = set()
        self._reported_icon_errors: set[str] = set()
        self._error_lock = threading.Lock()
        self._loose_icon_paths: dict[str, Path] | None = None
        self._loose_icons_by_name: dict[str, Path | None] = {}
        self._loose_scan_lock = threading.Lock()
        self._pool = QThreadPool()
        self._pool.setMaxThreadCount(2)
        self._placeholder = self._make_placeholder()
        self.signals = _IconSignals(self)
        self.signals.loaded.connect(self.on_loaded)
        self.signals.failed.connect(self._on_failed)

    @staticmethod
    def _make_placeholder() -> QIcon:
        pm = QPixmap(48, 48)
        pm.fill(QColor(70, 70, 70))
        return QIcon(pm)

    @staticmethod
    def _normalize_icon_path(path: str) -> str:
        rel = "/".join(part for part in str(path).strip().replace("\\", "/").split("/")
                       if part and part != ".")
        if not rel or ":" in rel or ".." in rel.split("/"):
            return ""
        return rel if Path(rel).suffix else rel + ".blp"

    def _find_local(self, rel: str) -> Path | None:
        normalized = self._normalize_icon_path(rel)
        cache_key = hashlib.sha1(
            normalized.lower().encode("utf-8")).hexdigest()
        # Prefer the path-specific cache entry: many WC3 icons share a
        # basename across folders (BTNSelect.blp, for example).
        cached_exact = (self._game_cache_dir / cache_key /
                        Path(normalized).name)
        for cand in (self.root / rel,
                     self.root / rel.lower(),
                     self.root / Path(normalized).name):
            if cand.is_file():
                return cand
        return cached_exact if cached_exact.is_file() else None

    def _load_icon_data(self, blp_path: str):
        errors = []
        rel = self._normalize_icon_path(blp_path)
        local = self._find_local(rel)
        if local:
            try:
                return asset_cache.prepared_icon(local.read_bytes())
            except Exception as exc:
                errors.append(f"cache {local}: {exc}")

        loose_index = self._ensure_loose_icon_index()
        loose_path = loose_index.get(rel.lower())
        if loose_path is None:
            loose_path = self._loose_icons_by_name.get(Path(rel).name.lower())
        if loose_path and loose_path.is_file():
            try:
                return asset_cache.prepared_icon(loose_path.read_bytes())
            except Exception as exc:
                errors.append(f"Work {loose_path}: {exc}")

        if not self._game_mpqs:
            reason = ("; ".join(errors) if errors else
                      "MPQ игры не настроены, а в Work файл не найден")
            self._report_icon_failure(blp_path, reason)
            return None
        try:
            data = self.assets.texture(rel, (None, None, None), threading.Event(), game_only=True)
            if data:
                return asset_cache.prepared_icon(data)
        except (OSError, ValueError) as exc:
            errors.append(str(exc))
        internal = rel.replace("/", "\\")
        cache_key = hashlib.sha1(rel.lower().encode("utf-8")).hexdigest()
        cache_dir = self._game_cache_dir / cache_key
        from ui.blp_picker import _game_icon_cache_dir

        for mpq_path in self._game_mpqs:
            try:
                cached = _game_icon_cache_dir(mpq_path) / rel
                if cached.is_file():
                    try:
                        return asset_cache.prepared_icon(cached.read_bytes())
                    except (OSError, ValueError) as exc:
                        errors.append(f"{cached}: {exc}")
                with MPQ(mpq_path) as mpq:
                    # Keep each internal path in its own cache directory.
                    # Different MPQ folders often contain identical
                    # basenames, and parallel extraction into one flat
                    # directory can overwrite another icon mid-decode.
                    p = mpq.extract(internal, cache_dir, verbose=False)
                    if not p or not Path(p).is_file():
                        p = mpq._extract_via_mpyq(
                            internal, cache_dir, verbose=False)
                if p and Path(p).is_file():
                    return asset_cache.prepared_icon(Path(p).read_bytes())
                errors.append(f"{mpq_path.name}: файл не извлечён")
            except Exception as exc:
                errors.append(f"{mpq_path.name}: {exc}")
        self._report_icon_failure(
            blp_path, "; ".join(errors) or "файл отсутствует в MPQ")
        return None

    def _ensure_loose_icon_index(self) -> dict[str, Path]:
        """Index already-extracted game assets in Work without blocking UI."""
        if self._loose_icon_paths is not None:
            return self._loose_icon_paths
        with self._loose_scan_lock:
            if self._loose_icon_paths is not None:
                return self._loose_icon_paths
            found: dict[str, Path] = {}
            priority = {"war3xlocal.mpq": 0, "war3patch.mpq": 1,
                        "war3x.mpq": 2, "war3.mpq": 3}
            archives = []
            for root in self._loose_icon_roots:
                archives.extend(p for p in root.iterdir()
                                if p.is_dir() and p.name.lower().endswith(".mpq"))
                # Also accept a directly extracted ReplaceableTextures tree.
                if (root / "ReplaceableTextures").is_dir():
                    archives.append(root)
            archives = sorted(set(archives), key=lambda p: (
                priority.get(p.name.lower(), 3), str(p).lower()))
            for archive in archives:
                try:
                    for icon in archive.rglob("*.blp"):
                        if not icon.is_file():
                            continue
                        try:
                            key = icon.relative_to(archive).as_posix().lower()
                        except ValueError:
                            continue
                        found.setdefault(key, icon)
                except OSError as exc:
                    print(f"[icons] Work scan failed for {archive}: {exc}")
            for key, path in found.items():
                name = key.rsplit("/", 1)[-1]
                if self._loose_icons_by_name.setdefault(name, path) != path:
                    self._loose_icons_by_name[name] = None
            self._loose_icon_paths = found
            if found:
                print(f"[icons] найдено BLP в Work: {len(found)}")
            return found

    def _report_icon_failure(self, blp_path: str, reason: str):
        key = blp_path.replace("\\", "/").lower()
        with self._error_lock:
            if key in self._reported_icon_errors:
                return
            self._reported_icon_errors.add(key)
        print(f"[icons] не удалось загрузить {blp_path}: {reason}")

    def preload(self, paths):
        """Queue unique icons for background loading; safe to call repeatedly."""
        for blp_path in paths:
            if not blp_path:
                continue
            rel = self._normalize_icon_path(blp_path)
            key = rel.lower()
            if (not key or key in self._cache or key in self._pending
                    or key in self._reported_icon_errors):
                continue
            self._pending.add(key)
            self._pool.start(_IconLoader(self, key, rel))

    def _create_icon(self, key: str, w: int, h: int, rgba: bytes):
        # QImage may borrow the Python bytes buffer. Detach before creating
        # the cached pixmap so the worker result can be released safely.
        img = QImage(rgba, w, h, QImage.Format_RGBA8888).copy()
        if not img.isNull():
            if max(w, h) > 48:
                img = img.scaled(48, 48, Qt.KeepAspectRatio,
                                 Qt.SmoothTransformation)
            self._cache[key] = QIcon(QPixmap.fromImage(img))

    def on_loaded(self, key: str, w: int, h: int, rgba: bytes):
        self._pending.discard(key)
        self._create_icon(key, w, h, rgba)

    def _on_failed(self, key: str):
        self._pending.discard(key)

    def get(self, blp_path: str) -> QIcon:
        if not blp_path:
            return self._placeholder
        key = self._normalize_icon_path(blp_path).lower()
        if key not in self._cache:
            self.preload([blp_path])
        return self._cache.get(key, self._placeholder)


class _MapOpenSignals(QObject):
    finished = Signal(object, object)


class _MapOpenTask(QRunnable):
    def __init__(self, path: str):
        super().__init__()
        self.path = path
        self.signals = _MapOpenSignals()

    def run(self):
        try:
            session = MapSession(self.path)
            session.open(use_cache=True)
            try:
                session.api_report = audit(session.extracted_dir, AppSettings().trigger_data(session.work_dir))
            except Exception as exc:
                session.api_report = LibraryReport(error=str(exc))
            self.signals.finished.emit(session, None)
        except Exception as exc:
            self.signals.finished.emit(None, exc)


class _MapSaveSignals(QObject):
    finished = Signal(object, object)


class _TriggerSaveTask(QRunnable):
    def __init__(self, session, dialog, project, edits, output):
        super().__init__()
        self.session, self.dialog = session, dialog
        self.project, self.edits, self.output = project, edits, output
        self.signals = _MapSaveSignals()

    def run(self):
        try:
            changed = self.project.write(self.edits, self.output, commit=self.session.save_triggers)
        except Exception as exc:
            self.signals.finished.emit(False, exc)
        else:
            self.signals.finished.emit(changed, None)


class _MapSaveTask(QRunnable):
    def __init__(self, session, *, in_place, out_path, only,
                 offer_save_as=False, adopt_out_path=False, is_autosave=False):
        super().__init__()
        self.session = session
        self.in_place = in_place
        self.out_path = out_path
        self.only = only
        self.offer_save_as = offer_save_as
        self.adopt_out_path = adopt_out_path
        self.is_autosave = is_autosave
        self.offer_save_as = offer_save_as
        self.adopt_out_path = adopt_out_path
        self.is_autosave = is_autosave
        self.signals = _MapSaveSignals()

    def run(self):
        try:
            result = self.session.save(in_place=self.in_place,
                                       out_path=self.out_path, only=self.only)
            self.signals.finished.emit(result, None)
        except Exception as exc:
            self.signals.finished.emit(None, exc)


class _MapSplitTask(QRunnable):
    def __init__(self, session, map_out, mix_out, mix_template):
        super().__init__()
        self.session = session
        self.map_out = Path(map_out)
        self.mix_out = Path(mix_out)
        self.mix_template = Path(mix_template)
        self.signals = _MapSaveSignals()

    def run(self):
        try:
            from tempfile import TemporaryDirectory
            from core.map_split import create_system_only_map

            with TemporaryDirectory(prefix="mix_map_snapshot_") as temp_name:
                snapshot = Path(temp_name) / self.session.map_path.name
                self.session.save(in_place=False, out_path=snapshot)
                result = create_system_only_map(
                    snapshot, self.session.extracted_dir,
                    self.map_out, self.mix_out, self.mix_template)
            self.signals.finished.emit(result, None)
        except Exception as exc:
            self.signals.finished.emit(None, exc)


class _MapReleaseTask(QRunnable):
    def __init__(self, session, output_map, options, *, output_mix=None,
                 mix_template=None):
        super().__init__()
        self.session = session
        self.output_map = Path(output_map)
        self.output_mix = Path(output_mix) if output_mix else None
        self.options = options
        self.mix_template = Path(mix_template) if mix_template else None
        self.signals = _MapSaveSignals()

    def run(self):
        mpq_logger = logging.getLogger("core.mpq")
        previous_level = mpq_logger.level
        mpq_logger.setLevel(logging.DEBUG)
        try:
            from core.map_release import build_map_release
            result = build_map_release(
                self.session, self.output_map, self.options,
                mix_template=self.mix_template, output_mix=self.output_mix)
            self.signals.finished.emit(result, None)
        except Exception as exc:
            logging.getLogger("app.map_release").exception("Map release failed")
            self.signals.finished.emit(None, exc)
        finally:
            mpq_logger.setLevel(previous_level)


class _TerrainPreloadSignals(QObject):
    finished = Signal(object, object)
    progress = Signal(object, str, int)


class _TerrainPreloadTask(QRunnable):
    """Parse terrain data after the map opens so the editor can start instantly."""
    def __init__(self, session, game_archives):
        super().__init__()
        self.session = session
        self.asset_revision = getattr(session, "_asset_revision", 0)
        from ui.model_preview import archive_priority
        self.game_archives = sorted(map(Path, game_archives), key=archive_priority)
        self.signals = _TerrainPreloadSignals()

    def run(self):
        try:
            from tempfile import TemporaryDirectory
            from core.mpq import MPQ
            from core.terrain import FILES, Pathing, Placements, Terrain, read_tile_catalog
            from importers.assemble_slk import parse_slk
            from core.terrain_texture_cache import decode_terrain_texture
            root = self.session.extracted_dir
            self.signals.progress.emit(self.session, "Чтение файлов ландшафта карты…", 5)
            raw = {name: (root / name).read_bytes() for name in FILES}
            self.signals.progress.emit(self.session, "Разбор рельефа, проходимости и объектов…", 20)
            terrain = Terrain(raw[FILES[0]])
            prepared = {
                "asset_revision": self.asset_revision,
                "terrain": (raw, terrain, Pathing(raw[FILES[1]], terrain),
                            Placements(raw[FILES[2]], False), Placements(raw[FILES[3]], True)),
                "catalog": {},
                "tile_decodes": {},
                "water_offset": -1.5 if terrain.main.decode("ascii", errors="replace") + "Sha" == "OSha" else -.7,
            }
            with TemporaryDirectory(prefix="terrain_preload_", dir=self.session.work_dir) as tmp:
                def read_game_file(game, internal_name):
                    # Terrain metadata is a tiny read-only subset. Read it
                    # directly with mpyq so opening the terrain editor does
                    # not launch MPQEditor through Wine for each SLK lookup.
                    try:
                        with open_mpyq_archive(game) as archive:
                            payload = archive.read_file(internal_name)
                    except Exception:
                        payload = None
                    if payload is not None:
                        output = Path(tmp) / f"{game.stem}_{Path(internal_name).name}"
                        output.write_bytes(payload)
                        return output
                    # Opening terrain must not spawn MPQEditor/Wine once per
                    # SLK or texture. Try the native reader only here.
                    with MPQ(game) as archive:
                        return archive._extract_via_mpyq(
                            internal_name, Path(tmp), verbose=False)

                self.signals.progress.emit(self.session, "Загрузка палитры покрытий…", 40)
                for game in reversed(self.game_archives):
                    try:
                        table = read_game_file(game, r"TerrainArt\Terrain.slk")
                        if table:
                            prepared["catalog"].update(read_tile_catalog(table.read_bytes()))
                    except (OSError, RuntimeError):
                        continue
                local_catalog = root / "TerrainArt" / "Terrain.slk"
                if local_catalog.is_file():
                    prepared["catalog"].update(read_tile_catalog(local_catalog.read_bytes()))

                water_key = terrain.main.decode("ascii", errors="replace") + "Sha"
                self.signals.progress.emit(self.session, "Подготовка параметров воды…", 58)
                water_override = root / "TerrainArt" / "Water.slk"
                water_art = ""
                for game in [None, *self.game_archives]:
                    try:
                        if game is None:
                            table = water_override if water_override.is_file() else None
                        else:
                            table = read_game_file(game, r"TerrainArt\Water.slk")
                        if table is not None:
                            rows, _ = parse_slk(table)
                            found = False
                            for row in rows:
                                if row.get("waterID") == water_key:
                                    value = float(row["height"])
                                    if math.isfinite(value):
                                        prepared["water_offset"] = value
                                        water_art = row.get("texFile", "")
                                        found = True
                                        break
                            if found:
                                break
                    except (OSError, RuntimeError, KeyError, ValueError):
                        continue
                assets = shared_assets(root, self.game_archives)
                if water_art:
                    try:
                        water_path = water_art if water_art.lower().endswith(".blp") else water_art+"00.blp"
                        data = assets.texture(water_path, (None, None, None), threading.Event())
                        if data:
                            prepared["water_art"] = decode_terrain_texture(data)
                    except (OSError, ValueError, RuntimeError):
                        pass
                self.signals.progress.emit(self.session, "Декодирование текстур ландшафта…", 72)
                for rawcode in terrain.tiles:
                    prepared["tile_decodes"][rawcode] = None
                    spec = prepared["catalog"].get(rawcode)
                    if not spec or not spec[1]:
                        continue
                    try:
                        data = assets.texture(spec[1], (None, None, None), threading.Event())
                        if data and data[:4] in (b"BLP1", b"BLP2"):
                            prepared["tile_decodes"][rawcode] = decode_terrain_texture(data)
                    except (OSError, ValueError, RuntimeError):
                        continue
            self.signals.progress.emit(self.session, "Завершение подготовки ландшафта…", 96)
            self.signals.finished.emit(self.session, prepared)
        except Exception as exc:
            self.signals.finished.emit(self.session, exc)


class _BalanceMapTask(QRunnable):
    def __init__(self, session, teams, distance, output, executable, settings):
        super().__init__()
        self.args = (session, teams, distance, output, settings.trigger_compiler_path("jass"),
                     {name: settings.trigger_script_path(name) for name in ("common", "blizzard")})
        self.executable = executable
        self.signals = _MapSaveSignals()

    def run(self):
        from core.balance_arena import build_arena
        try:
            archive = build_arena(*self.args)
            self.signals.finished.emit((archive, self.executable), None)
        except Exception as exc:
            self.signals.finished.emit(None, exc)


class _TestMapTask(QRunnable):
    def __init__(self, session, out_path, executable, language, compilers, args, scripts,
                 trigger_data=b""):
        super().__init__()
        self.session, self.out_path = session, out_path
        self.executable = executable
        self.language, self.compilers, self.args, self.scripts = language, compilers, args, scripts
        self.trigger_data = trigger_data
        self.signals = _MapSaveSignals()

    def _prepare_files(self, stage, compiled):
        from core.scenario import classic_test_setup

        root = self.session.extracted_dir
        script, info = root / "war3map.j", root / "war3map.w3i"
        if compiled is None and not script.is_file():
            return {}
        code = compiled if compiled is not None else script.read_bytes()
        files = {}
        if (Path(self.executable).name.lower() == "war3.exe" and info.is_file()
                and not (root / "war3map.lua").is_file() and not (root / "Scripts/war3map.j").is_file()):
            original = info.read_bytes()
            data, code = classic_test_setup(original, code)
            if data != original:
                files[info.name] = stage / info.name
                files[info.name].write_bytes(data)
        files[script.name] = stage / script.name
        files[script.name].write_bytes(code)
        try:
            verify_game_script(stage, self.compilers["jass"], self.scripts)
        except Exception as exc:
            raise _TestMapCompileError(str(exc)) from exc
        return files

    def run(self):
        from tempfile import TemporaryDirectory

        try:
            root = self.session.extracted_dir
            try:
                compiled = compile_map_script(root, self.language, self.compilers,
                                              self.args, self.scripts, self.trigger_data)
            except Exception as exc:
                raise _TestMapCompileError(str(exc)) from exc
            with TemporaryDirectory(prefix="wc3_f9_", dir=self.session.work_dir) as stage:
                result = self.session.save(in_place=False, out_path=self.out_path,
                    only={"w3i", "w3u", "w3t", "w3b", "w3d", "w3a", "w3h", "w3q"},
                    prepare_test=lambda: self._prepare_files(Path(stage), compiled))
            self.signals.finished.emit((result, self.executable), None)
        except Exception as exc:
            self.signals.finished.emit(None, exc)


class _TestMapCompileError(RuntimeError):
    """Compilation failed, so the test map must not be launched."""


def _wine_test_launch(executable, archive):
    """Return Wine program arguments and working directory for a test map."""
    executable = Path(executable).resolve()
    archive = Path(archive).resolve()
    game_dir = executable.parent
    if executable.name.lower() == "war3.exe":
        relative_path = archive.relative_to(game_dir)
        return (str(executable), [str(executable), "-loadfile", str(relative_path), "-window"],
                str(game_dir))
    return (str(executable), ["-launch", "-loadfile", str(archive)], str(game_dir))


class _TreeLoadSignals(QObject):
    finished = Signal(int, object, object, object)


def _tree_object_matches(obj, conditions, logic, field_cache):
    obj_cache = field_cache.get(obj.object_id, {})
    results = []
    for cond in conditions:
        if cond.field_id == "__object_id":
            value = obj.object_id
        elif cond.field_id == "__display_name":
            value = obj.display_name
        elif cond.field_id == "__editor_suffix":
            value = obj.editor_suffix
        elif cond.field_id == "__folder_path":
            value = obj.folder_path or ""
        else:
            value = obj_cache.get(cond.field_id)
        results.append(matches(cond, value))
    return all(results) if logic == "and" else any(results)


class _TreeLoadTask(QRunnable):
    def __init__(self, generation, db_path, kinds, kind_filter, tokens,
                 only_mod, only_cus, conditions, logic, snapshots=None):
        super().__init__()
        self.generation = generation
        self.db_path = db_path
        self.kinds = kinds
        self.kind_filter = kind_filter
        self.tokens = tokens
        self.only_mod = only_mod
        self.only_cus = only_cus
        self.conditions = conditions
        self.logic = logic
        self.snapshots = dict(snapshots or {})
        self.signals = _TreeLoadSignals()

    def run(self):
        db = None

        def database():
            nonlocal db
            if db is None:
                db = ObjectDB(self.db_path)
                db.connect()
            return db

        try:
            by_kind = {}
            for kind in self.kinds:
                if self.kind_filter and kind != self.kind_filter:
                    continue
                if kind not in self.snapshots:
                    source = database()
                    self.snapshots[kind] = tuple(source.list_standard(kind) + source.list_custom(kind))
                objects = self.snapshots[kind]
                applicable = [c for c in self.conditions if c.kind == kind]
                field_ids = sorted({c.field_id for c in applicable if not c.field_id.startswith("__")})
                field_cache = database().bulk_effective_values(kind, field_ids) if field_ids else {}
                filtered = []
                for obj in objects:
                    if self.only_mod and not obj.is_modified:
                        continue
                    if self.only_cus and not obj.is_custom:
                        continue
                    if self.tokens:
                        search_text = obj.search_text
                        if not all(token in search_text for token in self.tokens):
                            continue
                    if applicable and not _tree_object_matches(
                            obj, applicable, self.logic, field_cache):
                        continue
                    filtered.append(obj)
                if filtered:
                    by_kind[kind] = filtered
            self.signals.finished.emit(self.generation, by_kind, self.snapshots, None)
        except Exception as exc:
            self.signals.finished.emit(self.generation, None, None, exc)
        finally:
            if db is not None:
                db.close()


class _RefCheckSignals(QObject):
    finished = Signal(object, object)


class _RefCheckTask(QRunnable):
    def __init__(self, db_path):
        super().__init__()
        self.db_path = db_path
        self.signals = _RefCheckSignals()

    def run(self):
        db = None
        try:
            db = ObjectDB(self.db_path)
            db.connect()
            total = []
            for kind in EDITABLE_KINDS:
                total.extend((kind, oid, fid, missing)
                             for oid, fid, missing
                             in db.list_dangling_refs_all(kind))
            self.signals.finished.emit(total, None)
        except Exception as exc:
            self.signals.finished.emit(None, exc)
        finally:
            if db is not None:
                db.close()


class _DonorOpenSignals(QObject):
    finished = Signal(object, object)


class _DonorOpenTask(QRunnable):
    def __init__(self, source_class, path):
        super().__init__()
        self.source_class = source_class
        self.path = path
        self.signals = _DonorOpenSignals()

    def run(self):
        source = None
        try:
            source = self.source_class(self.path)
            source.__enter__()
            source.db.close()
            source._db = None
            self.signals.finished.emit(source, None)
        except Exception as exc:
            if source is not None:
                try:
                    source.__exit__(type(exc), exc, exc.__traceback__)
                except Exception:
                    pass
            self.signals.finished.emit(None, exc)


class _ImportObjectsSignals(QObject):
    finished = Signal(int, str, object, object, object)


class _ImportObjectsTask(QRunnable):
    def __init__(self, generation, source_db_path, target_db_path, kind):
        super().__init__()
        self.generation = generation
        self.source_db_path = source_db_path
        self.target_db_path = target_db_path
        self.kind = kind
        self.signals = _ImportObjectsSignals()

    def run(self):
        source_db = target_db = None
        try:
            from importers.import_objects import ImportItem, ObjectImporter
            from types import SimpleNamespace
            source_db = ObjectDB(self.source_db_path)
            target_db = ObjectDB(self.target_db_path)
            source_db.connect()
            target_db.connect()
            objects = source_db.list_custom(self.kind)
            items = [ImportItem(kind=self.kind, object_id=row.object_id)
                     for row in objects]
            importer = ObjectImporter(SimpleNamespace(db=source_db),
                                      target_db)
            plan = importer.analyze(items)
            self.signals.finished.emit(self.generation, self.kind,
                                       objects, plan, None)
        except Exception as exc:
            self.signals.finished.emit(self.generation, self.kind,
                                       None, None, exc)
        finally:
            if source_db is not None:
                source_db.close()
            if target_db is not None:
                target_db.close()


class _ImportApplySignals(QObject):
    finished = Signal(object, object, object)


class _ImportApplyTask(QRunnable):
    def __init__(self, source_db_path, target_db_path, items):
        super().__init__()
        self.source_db_path = source_db_path
        self.target_db_path = target_db_path
        self.items = items
        self.signals = _ImportApplySignals()

    def run(self):
        source_db = target_db = None
        try:
            from importers.import_objects import ObjectImporter
            from types import SimpleNamespace
            source_db = ObjectDB(self.source_db_path)
            target_db = ObjectDB(self.target_db_path)
            source_db.connect()
            target_db.connect()
            importer = ObjectImporter(SimpleNamespace(db=source_db),
                                      target_db)
            plan = importer.analyze(self.items)
            result = importer.apply(plan)
            target_db.commit()
            self.signals.finished.emit(result, plan, None)
        except Exception as exc:
            self.signals.finished.emit(None, None, exc)
        finally:
            if source_db is not None:
                source_db.close()
            if target_db is not None:
                target_db.close()


class _MdxSignals(QObject):
    log = Signal(str)
    finished = Signal(object)
    analyzed = Signal(object)


class _MdxTask(QRunnable):
    def __init__(self, source, destination, texture_dir="Textures", rules_text="",
                 resources=None, analyze=False):
        super().__init__()
        self.source = source
        self.destination = destination
        self.texture_dir = texture_dir
        self.rules_text = rules_text
        self.resources = resources
        self.analyze = analyze
        self.signals = _MdxSignals()

    def run(self):
        try:
            result = process_mdx_extraction(
                self.source, self.destination, self.signals.log.emit,
                texture_dir=self.texture_dir, rules_text=self.rules_text,
                resources=self.resources, analyze=self.analyze)
            if self.analyze:
                self.signals.analyzed.emit(result)
            self.signals.finished.emit(None)
        except Exception as exc:
            self.signals.finished.emit(exc)


# ═══════════════════════════════════════════════════════════
#  Object tree model
# ═══════════════════════════════════════════════════════════

class _Node:
    __slots__ = ("parent", "children", "data", "row")

    def __init__(self, parent=None):
        self.parent = parent
        self.children = []
        self.data = {}
        self.row = 0


class ObjectTreeModel(QAbstractItemModel):
    objects_dropped = Signal(list, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._root = _Node()
        self._icons: IconCache | None = None

    def set_icon_cache(self, cache):
        self._icons = cache

    def rebuild(self, by_kind, folders=None):
        self.beginResetModel()
        root = _Node()
        for kind in EDITABLE_KINDS:
            objs = by_kind.get(kind, [])
            paths = set((folders or {}).get(kind, ()))
            user_paths = {"/".join(path.split("/")[:i]) for path in paths
                          for i in range(1, len(path.split("/")) + 1)}
            if not objs and not paths:
                continue
            kn = _Node(root)
            kn.data = {"type": "kind", "kind": kind,
                       "label": tr(KIND_LABELS.get(kind, kind))}
            root.children.append(kn)
            std = [o for o in objs if not o.is_modified and not o.is_custom]
            mod = [o for o in objs if o.is_modified and not o.is_custom]
            cus = [o for o in objs if o.is_custom]
            for label, subset, skey in [
                (tr("Стандартные"), std, "standard"),
                (tr("Изменённые"), mod, "modified"),
                (tr("Кастомные"), cus, "custom"),
            ]:
                if not subset and not (skey == "custom" and paths):
                    continue
                sn = _Node(kn)
                sn.data = {"type": "section", "kind": kind,
                           "section": skey, "label": label,
                           "count": len(subset)}
                kn.children.append(sn)
                objects_by_path: dict[str, list[ObjectRow]] = {}
                if skey == "custom":
                    objects_by_path.update((path, []) for path in paths)
                for o in subset:
                    key = o.group_key or "Другое"
                    objects_by_path.setdefault(key, []).append(o)
                for lst in objects_by_path.values():
                    lst.sort(key=lambda obj: obj.display_name.casefold())
                self._build_nested_groups(sn, kind, skey, "", objects_by_path, user_paths)
        self._assign(root)
        self._root = root
        self.endResetModel()

    def _build_nested_groups(self, parent_node, kind, section,
                             path_prefix, objects_by_path, folders):
        all_paths: set[str] = set(objects_by_path.keys())
        for p in list(all_paths):
            parts = p.split("/")
            for i in range(1, len(parts) + 1):
                all_paths.add("/".join(parts[:i]))

        if path_prefix == "":
            children = {p.split("/")[0] for p in all_paths}
        else:
            children = set()
            for p in all_paths:
                if not p.startswith(path_prefix + "/"):
                    continue
                rest = p[len(path_prefix) + 1:]
                children.add(rest.split("/")[0])

        for child_name in sorted(children):
            child_path = (f"{path_prefix}/{child_name}"
                          if path_prefix else child_name)
            gn = _Node(parent_node)
            gn.data = {"type": "group", "kind": kind, "section": section,
                       "group": child_path, "label": child_name,
                       "user_folder": section != "standard" and child_path in folders}
            parent_node.children.append(gn)
            for o in objects_by_path.get(child_path, []):
                on = _Node(gn)
                on.data = {"type": "object", "obj": o}
                gn.children.append(on)
            self._build_nested_groups(gn, kind, section, child_path,
                                      objects_by_path, folders)

    def _assign(self, node):
        for i, ch in enumerate(node.children):
            ch.row = i
            self._assign(ch)

    def index(self, row, column, parent=QModelIndex()):
        if not self.hasIndex(row, column, parent):
            return QModelIndex()
        pn = self._node(parent)
        if row < 0 or row >= len(pn.children):
            return QModelIndex()
        return self.createIndex(row, column, pn.children[row])

    def parent(self, index):
        if not index.isValid():
            return QModelIndex()
        node = index.internalPointer()
        if node is None or node.parent is None or node.parent is self._root:
            return QModelIndex()
        p = node.parent
        return self.createIndex(p.row, 0, p)

    def rowCount(self, parent=QModelIndex()):
        if parent.column() > 0:
            return 0
        return len(self._node(parent).children)

    def columnCount(self, parent=QModelIndex()):
        return 1

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        node = index.internalPointer()
        if node is None:
            return None
        t = node.data.get("type")

        if role == Qt.DisplayRole:
            if t == "kind":
                return node.data.get("label", "")
            if t == "section":
                return (f"{node.data.get('label', '')} "
                        f"({node.data.get('count', 0)})")
            if t == "group":
                return node.data.get("label", "")
            if t == "object":
                o = node.data.get("obj")
                if o:
                    return f"{o.display_name} ({o.object_id})"
            return ""

        if role == Qt.DecorationRole and t == "object" and self._icons:
            o = node.data.get("obj")
            if o:
                return self._icons.get(o.icon_path)

        if role == Qt.ToolTipRole and t == "object":
            o = node.data.get("obj")
            if o:
                state = ("кастомный" if o.is_custom
                         else "модифицированный" if o.is_modified
                         else "стандарт")
                return (f"{o.display_name} ({o.object_id})\n"
                        f"{state} | {o.kind}\n"
                        f"folder: {o.folder_path or '—'}")
        if role == Qt.UserRole and t == "object":
            return node.data.get("obj")
        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemIsDropEnabled
        node = index.internalPointer()
        if node is None:
            return Qt.ItemIsDropEnabled
        t = node.data.get("type")
        if t == "object":
            return (Qt.ItemIsEnabled | Qt.ItemIsSelectable
                    | Qt.ItemIsDragEnabled | Qt.ItemIsDropEnabled)
        if node.data.get("user_folder"):
            return Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDropEnabled | Qt.ItemIsDragEnabled
        if t in ("group", "section", "kind"):
            return Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDropEnabled
        return Qt.ItemIsEnabled

    def node_from_index(self, index):
        return self._node(index)

    def _node(self, index):
        return index.internalPointer() if index.isValid() else self._root

    def supportedDragActions(self):
        return Qt.MoveAction

    def supportedDropActions(self):
        return Qt.MoveAction

    def mimeTypes(self):
        return [MIME_OBJECT]

    def mimeData(self, indexes):
        items = []
        seen: set[tuple[str, str]] = set()
        for idx in indexes:
            if idx.column() != 0:
                continue
            node = self._node(idx)
            if node and node.data.get("user_folder"):
                items.append({"kind": node.data["kind"], "folder": node.data["group"]})
                continue
            if node is None or node.data.get("type") != "object":
                continue
            obj = node.data.get("obj")
            if obj is None:
                continue
            key = (obj.kind, obj.object_id)
            if key in seen:
                continue
            seen.add(key)
            items.append({"kind": obj.kind, "object_id": obj.object_id})
        if not items:
            return None
        md = QMimeData()
        md.setData(MIME_OBJECT, json.dumps(items).encode("utf-8"))
        return md

    def dropMimeData(self, data, action, row, column, parent):
        if not data.hasFormat(MIME_OBJECT):
            return False
        try:
            items = json.loads(bytes(data.data(MIME_OBJECT)).decode("utf-8"))
        except Exception:
            return False
        if not items:
            return False
        if any("folder" in item for item in items):
            target = self._node(parent).data if parent.isValid() else {}
            if len(items) != 1 or target.get("kind", items[0]["kind"]) != items[0]["kind"]:
                return False
            if target.get("type") == "group" and not target.get("user_folder"):
                return False
        target_folder = self._folder_for_drop(parent)
        self.objects_dropped.emit(items, target_folder)
        return True

    def _folder_for_drop(self, parent_index) -> str | None:
        if not parent_index.isValid():
            return None
        node = parent_index.internalPointer()
        if node is None:
            return None
        t = node.data.get("type")
        if t == "group":
            return node.data.get("group")
        if t == "object":
            obj = node.data.get("obj")
            return obj.folder_path if obj else None
        return None

    def removeRows(self, row, count, parent=QModelIndex()):
        return False


# ═══════════════════════════════════════════════════════════
#  Field tree model + sort proxy
# ═══════════════════════════════════════════════════════════

class _FieldNode:
    __slots__ = ("parent", "children", "data", "row", "fv", "is_group")

    def __init__(self, parent=None):
        self.parent = parent
        self.children: list["_FieldNode"] = []
        self.data: dict = {}
        self.row = 0
        self.fv: FieldValue | None = None
        self.is_group = False


_INT_TYPES = {
    "int", "leaderBoard", "teamColor", "deathType", "channelType",
    "attackBits", "difficulty", "version", "versionFlags",
}
_REAL_TYPES = {"real", "unreal"}
_RAWCODE_TYPES = {"unitCode", "abilCode", "itemCode",
                  "upgradeCode", "destructableCode"}
_RAWCODE_KIND = {
    "unitCode": "unit", "abilCode": "ability", "itemCode": "item",
    "upgradeCode": "upgrade", "destructableCode": "destructable",
}

COL_MOD, COL_FIELD, COL_DISPLAY, COL_VALUE = 0, 1, 2, 3


class FieldTreeModel(QAbstractItemModel):
    COLS = ["●", tr("Поле (ID)"), tr("Отображаемое имя"), tr("Значение")]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.parent_owner = parent
        self._root = _FieldNode()
        self._kind = ""
        self._oid = ""
        self._db: ObjectDB | None = None
        self._edit_cb = None

    def set_db(self, db):
        self._db = db
        self._field_cache = OrderedDict()
        self._field_revision = None

    def set_edit_callback(self, cb):
        self._edit_cb = cb

    def clear(self):
        self.beginResetModel()
        self._kind = ""
        self._oid = ""
        self._root = _FieldNode()
        self.endResetModel()

    def set_object(self, db, kind, oid, include_empty: bool = False):
        if db is not self._db or not hasattr(self, "_field_cache"):
            self.set_db(db)
        revision = db.revision()
        if revision != self._field_revision:
            self._field_cache.clear()
            self._field_revision = revision
        key = kind, oid, include_empty
        if key not in self._field_cache:
            self._field_cache[key] = db.list_object_fields_bulk(kind, oid, include_empty=include_empty)
            if len(self._field_cache) > 32:
                self._field_cache.popitem(last=False)
        else:
            self._field_cache.move_to_end(key)
        hidden = {field_id for field_id, _ in db.hidden_fields(kind)}
        fields = [fv for fv in self._field_cache[key] if fv.field_id not in hidden]
        self.beginResetModel()
        self._db = db
        self._kind = kind
        self._oid = oid
        self._build(fields)
        self.endResetModel()

    def _build(self, fields: list[FieldValue]):
        root = _FieldNode()
        common: list[FieldValue] = []
        leveled: list[FieldValue] = []

        # Правило: level == 0 → поле не зависит от уровня (в common);
        #          level >  0 → привязано к уровню (в сворачиваемую группу).
        # Группируем по уровню только для «левелед»-типов
        # (ability / doodad / upgrade). Для unit/item/buff/destructable
        # понятия «уровень» в редакторе нет — все поля общие.
        is_leveled_kind = self._kind in LEVELED_KINDS
        level_word = tr("Вариация") if self._kind == "doodad" else tr("Уровень")

        for fv in fields:
            if is_leveled_kind and fv.level > 0:
                leveled.append(fv)
            else:
                common.append(fv)

        for fv in common:
            n = _FieldNode(root)
            n.fv = fv
            root.children.append(n)

        if leveled:
            by_level: dict[int, list[FieldValue]] = {}
            for fv in leveled:
                by_level.setdefault(fv.level, []).append(fv)
            for lvl in sorted(by_level.keys()):
                g = _FieldNode(root)
                g.is_group = True
                g.data = {"level": lvl, "label": f"{level_word} {lvl}"}
                root.children.append(g)
                for fv in by_level[lvl]:
                    n = _FieldNode(g)
                    n.fv = fv
                    g.children.append(n)

        self._assign(root)
        self._root = root

    def _assign(self, node):
        for i, ch in enumerate(node.children):
            ch.row = i
            self._assign(ch)

    def index(self, row, column, parent=QModelIndex()):
        if not self.hasIndex(row, column, parent):
            return QModelIndex()
        pn = self._node(parent)
        if row < 0 or row >= len(pn.children):
            return QModelIndex()
        return self.createIndex(row, column, pn.children[row])

    def parent(self, index):
        if not index.isValid():
            return QModelIndex()
        node = index.internalPointer()
        if node is None or node.parent is None or node.parent is self._root:
            return QModelIndex()
        p = node.parent
        return self.createIndex(p.row, 0, p)

    def rowCount(self, parent=QModelIndex()):
        if parent.column() > 0:
            return 0
        return len(self._node(parent).children)

    def columnCount(self, parent=QModelIndex()):
        return len(self.COLS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return self.COLS[section]
        return None

    def _node(self, index):
        return index.internalPointer() if index.isValid() else self._root

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        node = index.internalPointer()
        if node is None:
            return None
        col = index.column()
        if node.is_group:
            if role == Qt.DisplayRole and col == COL_FIELD:
                return node.data.get("label", "")
            if role == Qt.ForegroundRole:
                return QColor(160, 200, 255)
            return None
        fv = node.fv
        if fv is None:
            return None
        if role == Qt.DecorationRole and col in (COL_DISPLAY,COL_VALUE):
            return field_icon(getattr(self.parent_owner, "icons", None),fv,col == COL_VALUE)
        meta = fv.meta
        if role == Qt.DisplayRole:
            if col == COL_MOD:
                return "●" if fv.source == "modified" else ""
            if col == COL_FIELD:
                field_name = meta.field_name if meta else fv.field_id
                if field_name and field_name.lower() != fv.field_id.lower():
                    return f"{field_name} ({fv.field_id})"
                return fv.field_id
            if col == COL_DISPLAY:
                return meta.display_name if meta else ""
            if col == COL_VALUE:
                return self._format_value(fv, meta)
        if role == Qt.ForegroundRole:
            ref_kind = _RAWCODE_KIND.get(meta.type_code if meta else "")
            if col == COL_VALUE and ref_kind and fv.value:
                ref_id = str(fv.value).split(",", 1)[0].strip()
                if ref_id and self._db and self._db.get_object(ref_kind, ref_id) is None:
                    return QColor(255, 90, 90)
            if fv.source == "modified":
                return QColor(210, 140, 30)
            if fv.source == "empty":
                return QColor(140, 140, 140)
        if role == Qt.UserRole:
            return fv
        if role == Qt.ToolTipRole:
            parts = []
            if meta:
                parts.append(f"id_code: {fv.field_id}")
                if meta.field_name:
                    parts.append(f"field: {meta.field_name}")
                if meta.slk:
                    parts.append(f"slk: {meta.slk}")
                parts.append(f"type: {meta.type_code}")
                if meta.category:
                    parts.append(f"category: {meta.category}")
                if meta.min_val is not None or meta.max_val is not None:
                    parts.append(f"range: {meta.min_val}..{meta.max_val}")
                if meta.can_be_empty:
                    parts.append("can_be_empty: yes")
                if meta.use_specific:
                    parts.append(f"use_specific: {meta.use_specific}")
                ref_kind = _RAWCODE_KIND.get(meta.type_code)
                if ref_kind and fv.value:
                    ref_id = str(fv.value).split(",", 1)[0].strip()
                    if ref_id and self._db and self._db.get_object(ref_kind, ref_id) is None:
                        parts.append(f"ОШИБКА: объект {ref_kind}/{ref_id} не найден")
                if meta.repeat_val and meta.repeat_val > 1:
                    parts.append(f"repeat_val: {meta.repeat_val}")
            parts.append(f"level: {fv.level}  pointer: {fv.pointer}")
            parts.append(f"source: {fv.source}")
            return "\n".join(parts)
        if role == Qt.EditRole and col == COL_VALUE:
            return "" if fv.value is None else str(fv.value)
        return None

    def _format_value(self, fv: FieldValue, meta: FieldMeta | None) -> str:
        if fv.value is None:
            return ""
        tc = (meta.type_code if meta else "") or ""
        if tc in _RAWCODE_TYPES or tc in ("unitList", "abilList"):
            return self._format_codes(fv.value, tc)
        return str(fv.value)

    def _format_codes(self, raw, tc: str) -> str:
        code_kind = {
            "unitCode": "unit", "abilCode": "ability", "itemCode": "item",
            "upgradeCode": "upgrade", "destructableCode": "destructable",
            "unitList": "unit", "abilList": "ability",
        }.get(tc)
        if not code_kind or self._db is None:
            return str(raw)
        out = []
        for part in str(raw).split(","):
            code = part.strip()
            if not code:
                continue
            try:
                name = self._db._display_name(code_kind, code)
            except Exception:
                name = ""
            if name and name != code:
                out.append(f"{name} ({code})")
            else:
                out.append(code)
        return ", ".join(out) if out else str(raw)

    def flags(self, index):
        if not index.isValid():
            return Qt.NoItemFlags
        node = index.internalPointer()
        if node is None:
            return Qt.NoItemFlags
        if node.is_group:
            return Qt.ItemIsEnabled
        base = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        if index.column() == COL_VALUE:
            return base | Qt.ItemIsEditable
        return base

    def setData(self, index, value, role=Qt.EditRole):
        if role != Qt.EditRole or not index.isValid() or index.column() != COL_VALUE:
            return False
        node = index.internalPointer()
        fv = node.fv if node else None
        if fv is None or self._edit_cb is None:
            return False
        try:
            if self._edit_cb(self._kind, self._oid, fv, value, fv.meta) is False:
                return False
            self.dataChanged.emit(index, index, [Qt.DisplayRole, Qt.EditRole])
            idx_mod = self.createIndex(index.row(), COL_MOD, node)
            self.dataChanged.emit(idx_mod, idx_mod, [Qt.DisplayRole])
            return True
        except Exception as e:
            QMessageBox.warning(None, tr("Ошибка редактирования"), str(e))
            return False

    def update_field_value(self, kind, oid, field_id, level, pointer,
                           new_value):
        if kind != self._kind or oid != self._oid:
            return
        def walk(node):
            for child in node.children:
                if child.fv is not None:
                    f = child.fv
                    if (f.field_id == field_id
                            and f.level == level
                            and f.pointer == pointer):
                        f.value = new_value
                        f.source = "modified"
                        return child
                found = walk(child)
                if found:
                    return found
            return None
        target = walk(self._root)
        if target is not None:
            idx = self.createIndex(target.row, COL_VALUE, target)
            self.dataChanged.emit(idx, idx, [Qt.DisplayRole, Qt.EditRole])
            idx_mod = self.createIndex(target.row, COL_MOD, target)
            self.dataChanged.emit(idx_mod, idx_mod, [Qt.DisplayRole])


class FieldSortProxy(QSortFilterProxyModel):
    _category = ""
    compact_ids = False

    def data(self, index, role=Qt.DisplayRole):
        if self.compact_ids and role == Qt.DisplayRole and index.column() == COL_FIELD:
            field = super().data(index, Qt.UserRole)
            if field:
                return field.field_id
        return super().data(index, role)

    def set_category(self, value):
        if self._category == value:
            return False
        if hasattr(self, "endFilterChange"):
            self.beginFilterChange()
            self._category = value
            self.endFilterChange(QSortFilterProxyModel.Direction.Rows)
        else:
            self._category = value
            self.invalidateFilter()
        return True

    def filterAcceptsRow(self, row, parent):
        if self._category:
            model = self.sourceModel()
            field = model.index(row, 0, parent).data(Qt.UserRole)
            # Recursive filtering keeps only levels with matching children.
            if not field or category(field) != self._category:
                return False
        return super().filterAcceptsRow(row, parent)

    def lessThan(self, left, right):
        src = self.sourceModel()
        if not isinstance(src, FieldTreeModel):
            return super().lessThan(left, right)
        l_node = src._node(left)
        r_node = src._node(right)
        if l_node is None or r_node is None:
            return super().lessThan(left, right)
        l_grp = l_node.is_group
        r_grp = r_node.is_group
        if l_grp and not r_grp: return True
        if not l_grp and r_grp: return False
        if l_grp and r_grp:
            ll = l_node.data.get("level", 0) or 0
            rl = r_node.data.get("level", 0) or 0
            return ll < rl
        col = left.column()
        l_fv = l_node.fv
        r_fv = r_node.fv
        if col == COL_MOD:
            l_mod = bool(l_fv and l_fv.source == "modified")
            r_mod = bool(r_fv and r_fv.source == "modified")
            if l_mod != r_mod:
                return l_mod
            l_fid = l_fv.field_id if l_fv else ""
            r_fid = r_fv.field_id if r_fv else ""
            return l_fid < r_fid
        l_val = left.data(Qt.DisplayRole) or ""
        r_val = right.data(Qt.DisplayRole) or ""
        return str(l_val).lower() < str(r_val).lower()


# ═══════════════════════════════════════════════════════════
#  FieldEditorDelegate
# ═══════════════════════════════════════════════════════════

class FieldEditorDelegate(QStyledItemDelegate):
    def __init__(self, db, work_dir, get_ref_ids_cb=None, parent=None):
        super().__init__(parent)
        self._db: ObjectDB = db
        self._work_dir = work_dir
        self._get_ref_ids = get_ref_ids_cb
        self._kind = ""

    def set_kind(self, kind):
        self._kind = kind or ""

    def createEditor(self, parent, option, index):
        if index.column() != COL_VALUE:
            return None
        fv = index.data(Qt.UserRole)
        if fv is None or fv.meta is None:
            return QLineEdit(parent)

        tc = fv.meta.type_code or "string"
        kind = (self._db.get_field_editor_kind(self._kind, fv.field_id, tc)
                or _guess_editor_kind(tc))

        if kind in ("icon_picker", "model_picker", "object_picker",
                    "string_list", "int_list", "real_list", "flags",
                    "dropdown"):
            return None

        if kind == "checkbox":
            return QCheckBox(parent)
        if kind == "int_spin":
            w = QSpinBox(parent)
            configure_int_spin(w, fv.meta)
            return w
        if kind == "real_spin":
            w = QDoubleSpinBox(parent)
            configure_real_spin(w, fv.meta, is_unreal=(tc == "unreal"))
            return w
        if kind == "char":
            w = QLineEdit(parent)
            w.setMaxLength(1)
            return w
        return QLineEdit(parent)

    def setEditorData(self, editor, index):
        fv = index.data(Qt.UserRole)
        if fv is None:
            return
        value = fv.value
        if isinstance(editor, QCheckBox):
            try:
                s = str(value or "0").strip().lower()
                editor.setChecked(s in ("1", "true", "yes", "y", "on"))
            except (TypeError, ValueError):
                editor.setChecked(False)
        elif isinstance(editor, QSpinBox):
            try:
                editor.setValue(int(value or 0))
            except (TypeError, ValueError):
                editor.setValue(0)
        elif isinstance(editor, QDoubleSpinBox):
            try:
                editor.setValue(float(value or 0))
            except (TypeError, ValueError):
                editor.setValue(0.0)
        elif isinstance(editor, QLineEdit):
            editor.setText("" if value is None else str(value))

    def setModelData(self, editor, model, index):
        if isinstance(editor, QCheckBox):
            value = 1 if editor.isChecked() else 0
        elif isinstance(editor, (QSpinBox, QDoubleSpinBox)):
            value = editor.value() if editor.cleanText().strip() else ""
        elif isinstance(editor, QLineEdit):
            value = editor.text()
        else:
            return
        model.setData(index, value, Qt.EditRole)


# ═══════════════════════════════════════════════════════════
#  ImportDialog
# ═══════════════════════════════════════════════════════════

class ImportDialog(QDialog):
    def __init__(self, target_db, target_session=None,
                 default_strategy="rename", parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Импорт объектов из другой карты"))
        self.resize(1100, 720)
        self._target_db = target_db
        self._target_session = target_session
        self._importer = None
        self._source = None
        self._row_info = []
        self._default_strategy = default_strategy
        self._current_plan = None
        self._source_objects_cache: dict[str, list] = {}
        self._source_open_pool = QThreadPool(self)
        self._source_open_pool.setMaxThreadCount(1)
        self._source_open_task = None
        self._objects_load_task = None
        self._objects_load_generation = 0
        self._apply_task = None

        from importers.import_objects import (
            ImportSource, ObjectImporter, ImportItem,
            ImportStrategy, STRATEGY_LABELS, collect_import_files,
        )
        self._ImportSource = ImportSource
        self._ObjectImporter = ObjectImporter
        self._ImportItem = ImportItem
        self._ImportStrategy = ImportStrategy
        self._STRATEGY_LABELS = STRATEGY_LABELS
        self._collect_import_files = collect_import_files

        self.source_edit = QLineEdit()
        self.source_edit.setReadOnly(True)
        self.source_btn = QPushButton(tr("Выбрать карту..."))
        self.kind_combo = QComboBox()
        for k in EDITABLE_KINDS:
            self.kind_combo.addItem(tr(KIND_LABELS.get(k, k)), k)
        self.kind_combo.currentIndexChanged.connect(self._reload_objects)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["✓", "ID", tr("Название"), tr("Статус"), tr("Стратегия"), tr("Новый ID")])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 30)
        self.table.setColumnWidth(1, 60)
        self.table.setColumnWidth(2, 220)
        self.table.setColumnWidth(3, 100)
        self.table.setColumnWidth(4, 200)

        self.sel_all_btn = QPushButton(tr("Все"))
        self.sel_none_btn = QPushButton("Ничего")
        self.sel_all_btn.clicked.connect(lambda: self._set_all_checks(True))
        self.sel_none_btn.clicked.connect(lambda: self._set_all_checks(False))

        self.dangling_label = QLabel("")
        self.dangling_label.setStyleSheet(
            "color:#ffb380; font-size:11px; padding:4px;")
        self.dangling_label.setWordWrap(True)

        self.deps_btn = QPushButton(tr("Импортировать зависимости"))
        self.deps_btn.setEnabled(False)
        self.deps_btn.setStyleSheet(
            "QPushButton { background-color:#3a2a1a; color:#ffb380; "
            "border:1px solid #ffb380; padding:4px 10px; "
            "border-radius:3px; }"
            "QPushButton:hover { background-color:#4a3a2a; }")
        self.deps_btn.clicked.connect(self._import_dependencies)

        self.files_btn = QPushButton(tr("Файлы для импорта..."))
        self.files_btn.setEnabled(False)
        self.files_btn.setToolTip(
            "Показывает активы (модели/иконки/звуки), указанные в полях "
            "выбранных объектов, которых нет в target-карте.")
        self.files_btn.clicked.connect(self._show_import_files)

        self.status = QLabel(tr("Выберите карту-донор."))
        self.buttons = QDialogButtonBox()
        self.apply_btn = self.buttons.addButton(
            tr("Импортировать"), QDialogButtonBox.AcceptRole)
        self.buttons.addButton(QDialogButtonBox.Cancel)
        self.apply_btn.setEnabled(False)

        top = QHBoxLayout()
        top.addWidget(QLabel(tr("Донор:")))
        top.addWidget(self.source_edit, 1)
        top.addWidget(self.source_btn)
        mid = QHBoxLayout()
        mid.addWidget(QLabel(tr("Тип:")))
        mid.addWidget(self.kind_combo, 1)
        mid.addWidget(self.sel_all_btn)
        mid.addWidget(self.sel_none_btn)
        mid.addWidget(self.deps_btn)
        mid.addWidget(self.files_btn)

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addLayout(mid)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.dangling_label)
        layout.addWidget(self.status)
        layout.addWidget(self.buttons)

        self.source_btn.clicked.connect(self._choose_source)
        self.buttons.accepted.connect(self._apply)
        self.buttons.rejected.connect(self.reject)

    def reject(self):
        if self._apply_task is not None:
            return
        super().reject()

    def _choose_source(self):
        if self._source_open_task is not None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Карта-донор"), "",
            "Warcraft III (*.w3x *.w3m *.mpq *.w3n)")
        if not path:
            return
        self.source_edit.setText(path)
        self.status.setText(tr("Открываю донора..."))
        self.source_btn.setEnabled(False)
        self.apply_btn.setEnabled(False)
        if self._source is not None:
            try:
                self._source.__exit__(None, None, None)
            except Exception:
                pass
            self._source = None
            self._importer = None
        task = _DonorOpenTask(self._ImportSource, path)
        task.signals.finished.connect(self._on_source_open_finished)
        self._source_open_task = task
        self._source_open_pool.start(task)

    def _on_source_open_finished(self, source, error):
        self._source_open_task = None
        self.source_btn.setEnabled(True)
        if error is not None:
            self.status.setText(f"Ошибка: {error}")
            self.apply_btn.setEnabled(False)
            return
        try:
            self._source = source
            self._source._db = ObjectDB(source.db_path)
            self._source._db.connect()
            self._importer = self._ObjectImporter(
                self._source, self._target_db)
        except Exception as exc:
            try:
                source.__exit__(type(exc), exc, exc.__traceback__)
            except Exception:
                pass
            self._source = None
            self._importer = None
            self.status.setText(f"Ошибка чтения базы донора: {exc}")
            self.apply_btn.setEnabled(False)
            return
        self.status.setText(tr("Донор открыт."))
        self._source_objects_cache.clear()
        self._reload_objects()

    def _reload_objects(self):
        self.table.setRowCount(0)
        self._row_info = []
        self.dangling_label.setText("")
        self.deps_btn.setEnabled(False)
        self.files_btn.setEnabled(False)
        self._current_plan = None
        if self._importer is None:
            return
        kind = self.kind_combo.currentData()
        self._objects_load_generation += 1
        generation = self._objects_load_generation
        if self._objects_load_task is not None:
            self._source_open_pool.tryTake(self._objects_load_task)
        self.source_btn.setEnabled(False)
        self.kind_combo.setEnabled(False)
        self.status.setText(f"Загружаю объекты типа «{tr(KIND_LABELS.get(kind, kind))}»...")
        task = _ImportObjectsTask(
            generation, self._source.db_path, self._target_db.db_path, kind)
        task.signals.finished.connect(self._on_source_objects_loaded)
        self._objects_load_task = task
        self._source_open_pool.start(task)

    def _on_source_objects_loaded(self, generation, kind, objs, plan, error):
        if generation != self._objects_load_generation:
            return
        self._objects_load_task = None
        self.source_btn.setEnabled(True)
        self.kind_combo.setEnabled(True)
        if error is not None:
            self.status.setText(f"Ошибка чтения: {error}")
            self.apply_btn.setEnabled(False)
            return
        self._source_objects_cache[kind] = objs
        self._populate_source_objects(kind, objs, plan)

    def _populate_source_objects(self, kind, objs, plan):
        self._current_plan = plan
        conflicts = {(c.kind, c.object_id): c for c in plan.conflicts}

        self.table.setRowCount(len(objs))
        for i, row in enumerate(objs):
            c = conflicts.get((kind, row.object_id))
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            chk.setCheckState(Qt.Checked)
            self.table.setItem(i, 0, chk)
            self.table.setItem(i, 1, QTableWidgetItem(row.object_id))
            self.table.setItem(i, 2, QTableWidgetItem(row.display_name))
            self.table.setItem(
                i, 3, QTableWidgetItem("OK" if c is None else tr("КОНФЛИКТ")))
            strat_combo = QComboBox()
            if c is None:
                strat_combo.addItem("новый", "new")
                strat_combo.setEnabled(False)
            else:
                for s in self._ImportStrategy:
                    strat_combo.addItem(self._STRATEGY_LABELS[s], s.value)
                idx = strat_combo.findData(self._default_strategy)
                if idx >= 0:
                    strat_combo.setCurrentIndex(idx)
            self.table.setCellWidget(i, 4, strat_combo)
            target_edit = QLineEdit(c.suggested_id if c else "")
            target_edit.setEnabled(
                c is not None and strat_combo.currentData() == "rename")
            self.table.setCellWidget(i, 5, target_edit)
            strat_combo.currentIndexChanged.connect(
                lambda _idx, te=target_edit, sc=strat_combo,
                       k=kind, oid=row.object_id:
                    self._on_strategy_changed(te, sc, k, oid))
            target_edit.textChanged.connect(
                lambda _t, te=target_edit, k=kind, oid=row.object_id:
                    self._validate_target_id(te, k, oid))
            self._row_info.append((kind, row.object_id, c,
                                   strat_combo, target_edit))
            self._validate_target_id(target_edit, kind, row.object_id)

        self.apply_btn.setEnabled(bool(objs))
        self.files_btn.setEnabled(bool(objs))

        # dangling-ссылки
        dangling = plan.dangling_refs
        if dangling:
            groups: dict[str, list] = {}
            for d in dangling:
                groups.setdefault(d.missing_kind, []).append(d)
            parts = []
            for kk, lst in groups.items():
                ids = ", ".join(sorted({d.missing_id for d in lst})[:8])
                parts.append(f"{tr(KIND_LABELS.get(kk, kk))}: {ids}")
            self.dangling_label.setText(
                f"⚠ Потенциальные висячие ссылки "
                f"({len(dangling)}): " + "; ".join(parts)
                + ("  …" if len(dangling) > 8 else ""))
            self.deps_btn.setEnabled(True)
        else:
            self.dangling_label.setText("")

        self.status.setText(
            f"Доступно: {len(objs)}  |  конфликтов: {len(plan.conflicts)}  "
            f"|  висячих ссылок: {len(plan.dangling_refs)}")

    def _on_strategy_changed(self, target_edit, strat_combo, kind, oid):
        target_edit.setEnabled(strat_combo.currentData() == "rename")
        self._validate_target_id(target_edit, kind, oid)

    def _validate_target_id(self, target_edit: QLineEdit, kind, oid):
        sv = self._strategy_value_for(kind, oid)
        if sv != "rename":
            target_edit.setStyleSheet("")
            return
        text = target_edit.text().strip()
        ok, reason = self._validate_id(kind, text)
        if not ok:
            target_edit.setStyleSheet(
                "QLineEdit { border:1px solid #ff6060; "
                "background-color:#3a1a1a; color:#ffb0b0; }")
            target_edit.setToolTip(reason)
        else:
            target_edit.setStyleSheet(
                "QLineEdit { border:1px solid #60c060; }")
            target_edit.setToolTip("")

    def _strategy_value_for(self, kind, oid) -> str:
        for kk, o, c, sc, te in self._row_info:
            if kk == kind and o == oid:
                return sc.currentData()
        return ""

    def _validate_id(self, kind, new_id) -> tuple[bool, str]:
        if not new_id:
            return False, "пустой ID"
        if len(new_id) != 4:
            return False, tr("ID должен быть 4 символа")
        if not all(ch.isalnum() or ch == "_" for ch in new_id):
            return False, "только A-Z, a-z, 0-9, _"
        if self._target_db.get_object(kind, new_id):
            return False, f"ID '{new_id}' уже занят в target"
        # и не должен быть в текущем плане
        for kk, o, c, sc, te in self._row_info:
            if kk == kind and sc.currentData() == "rename":
                if te.text().strip() == new_id and o != "self":
                    pass  # сложная логика — не проверяем коллизии между строками
        return True, ""

    def _set_all_checks(self, checked):
        for i in range(self.table.rowCount()):
            self.table.item(i, 0).setCheckState(
                Qt.Checked if checked else Qt.Unchecked)

    def _import_dependencies(self):
        if self._current_plan is None or self._importer is None:
            return
        # Соберём id всех missing_id по kind
        needed: dict[str, set[str]] = {}
        for d in self._current_plan.dangling_refs:
            needed.setdefault(d.missing_kind, set()).add(d.missing_id)
        if not needed:
            return

        added_total = 0
        source_db = self._importer.source.db

        for kk, ids in needed.items():
            # что уже есть в таблице (по текущему виду — только один kind
            # показан; переключим combo и вызовем _reload_objects)
            for oid in ids:
                src_row = source_db.get_object(kk, oid)
                if not src_row:
                    continue
                # перейти к этому kind, чтобы строка появилась
                if self.kind_combo.currentData() != kk:
                    idx = self.kind_combo.findData(kk)
                    if idx >= 0:
                        # запомним, что надо отметить
                        pass
                added_total += 1

        if added_total == 0:
            QMessageBox.information(
                self, tr("Зависимости"),
                "Не удалось найти объекты в доноре по ссылкам.")
            return

        # Простая стратегия: переключаемся на первый kind, где есть
        # недостающие объекты, перезагружаем таблицу и отмечаем нужные.
        first_kind = next(iter(needed.keys()))
        idx = self.kind_combo.findData(first_kind)
        if idx >= 0:
            self.kind_combo.setCurrentIndex(idx)

        target_ids = needed[first_kind]
        for i, (kk, oid, c, sc, te) in enumerate(self._row_info):
            if oid in target_ids:
                self.table.item(i, 0).setCheckState(Qt.Checked)

        QMessageBox.information(
            self, tr("Зависимости"),
            f"Отмечено зависимостей для '{tr(KIND_LABELS.get(first_kind, first_kind))}': "
            f"{len(target_ids)}.\n"
            f"При необходимости переключите тип и отметьте остальные вручную.")

    def _show_import_files(self):
        """Диалог с файлами выбранных объектов, которых нет в target-карте."""
        if self._importer is None:
            return
        if self._target_session is None:
            QMessageBox.warning(
                self, tr("Файлы"),
                "Нет доступа к target-сессии — файлы не перенести.")
            return

        source_dir = self._importer.source.work_dir
        target_dir = self._target_session.extracted_dir

        # Собрать активы по выбранным объектам
        files: dict[str, set[str]] = {}  # внутренний путь -> источники
        for i in range(self.table.rowCount()):
            if self.table.item(i, 0).checkState() != Qt.Checked:
                continue
            kind, oid, c, sc, te = self._row_info[i]
            try:
                assets = self._collect_import_files(
                    self._importer.source.db, kind, oid)
            except Exception:
                assets = set()
            for asset in assets:
                files.setdefault(asset, set()).add(f"{kind}/{oid}")

        if not files:
            QMessageBox.information(
                self, tr("Файлы"),
                "У выбранных объектов нет активов (Model/Image/Sound).")
            return

        missing: list[tuple[str, Path]] = []
        for internal in files:
            rel = internal.replace("\\", "/")
            src = source_dir / rel
            if not src.is_file():
                # поищем по basename
                base = Path(rel).name
                found = None
                for p in source_dir.rglob(base):
                    if p.is_file():
                        found = p
                        break
                if found is None:
                    continue
                src = found
            dst = target_dir / rel
            if not dst.is_file():
                missing.append((internal, src))

        if not missing:
            QMessageBox.information(
                self, tr("Файлы"),
                "Все активы уже есть в target-карте.")
            return

        # Диалог с чекбоксами
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("Файлы для переноса в карту"))
        dlg.resize(800, 520)
        table = QTableWidget(len(missing), 3)
        table.setHorizontalHeaderLabels(["✓", tr("Путь в карте"), tr("Источник")])
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        for r, (internal, src) in enumerate(missing):
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            chk.setCheckState(Qt.Checked)
            table.setItem(r, 0, chk)
            table.setItem(r, 1, QTableWidgetItem(internal))
            table.setItem(r, 2, QTableWidgetItem(str(src)))
        b = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        b.button(QDialogButtonBox.Ok).setText("Перенести")
        b.accepted.connect(dlg.accept)
        b.rejected.connect(dlg.reject)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel(
            f"Найдено {len(missing)} активов, отсутствующих в target-карте."))
        lay.addWidget(table, 1)
        lay.addWidget(b)
        if dlg.exec() != QDialog.Accepted:
            return

        copied = 0
        for r in range(table.rowCount()):
            if table.item(r, 0).checkState() != Qt.Checked:
                continue
            internal = table.item(r, 1).text()
            src = Path(table.item(r, 2).text())
            rel = internal.replace("\\", "/")
            dst = target_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.copy2(src, dst)
                copied += 1
            except Exception as e:
                QMessageBox.warning(
                    self, tr("Файл"),
                    f"{internal}: {e}")
        QMessageBox.information(
            self, tr("Файлы"),
            f"Скопировано: {copied}.\n"
            f"Файлы попадут в .w3x при следующем «Сохранить».")

    def _apply(self):
        if self._importer is None:
            return
        items = []
        for i in range(self.table.rowCount()):
            if self.table.item(i, 0).checkState() != Qt.Checked:
                continue
            kind, oid, c, sc, te = self._row_info[i]
            if c is None:
                items.append(self._ImportItem(kind=kind, object_id=oid))
            else:
                sv = sc.currentData()
                strategy = (self._ImportStrategy.RENAME if sv == "new"
                            else self._ImportStrategy(sv))
                target_id = (te.text().strip()
                             if strategy == self._ImportStrategy.RENAME
                             else "")
                if strategy == self._ImportStrategy.RENAME:
                    ok, reason = self._validate_id(kind, target_id)
                    if not ok:
                        QMessageBox.warning(
                            self, tr("Неверный ID"),
                            f"{kind}/{oid} → '{target_id}': {reason}")
                        return
                items.append(self._ImportItem(
                    kind=kind, object_id=oid, strategy=strategy,
                    target_id=target_id))
        if not items:
            QMessageBox.information(self, tr("Импорт"), tr("Не выбрано объектов."))
            return
        parent = self.parent()
        target_path = self._target_db.db_path
        try:
            self._target_db.commit()
            self._target_db.close()
            if parent is not None and hasattr(parent, "db"):
                parent.db = None
                parent._tree_generation += 1
                parent._discard_queued_tree_loads()
            task = _ImportApplyTask(self._source.db_path, target_path, items)
            task.signals.finished.connect(self._on_import_applied)
            self._apply_task = task
            self.setEnabled(False)
            if parent is not None and hasattr(parent, "_set_busy_ui"):
                parent._set_busy_ui(True)
                parent.progress.setVisible(True)
                parent.progress.setRange(0, 0)
                parent.status.showMessage(tr("Импортирую объекты в фоне..."))
                parent._data_pool.start(task)
            else:
                self._source_open_pool.start(task)
        except Exception as exc:
            self.setEnabled(True)
            if parent is not None and hasattr(parent, "_reopen_object_db"):
                try:
                    self._target_db = parent._reopen_object_db()
                    self._importer = self._ObjectImporter(
                        self._source, self._target_db)
                except Exception:
                    pass
                parent._set_busy_ui(False)
                parent.progress.setVisible(False)
            QMessageBox.critical(self, tr("Ошибка импорта"), str(exc))

    def _on_import_applied(self, result, plan, error):
        self._apply_task = None
        parent = self.parent()
        if parent is not None and hasattr(parent, "_set_busy_ui"):
            parent._set_busy_ui(False)
            parent.progress.setVisible(False)
        self.setEnabled(True)
        if parent is not None and hasattr(parent, "_reopen_object_db"):
            try:
                self._target_db = parent._reopen_object_db()
                self._importer = self._ObjectImporter(
                    self._source, self._target_db)
            except Exception as exc:
                error = error or exc
        if error is not None:
            QMessageBox.critical(self, tr("Ошибка импорта"), str(error))
            return

        if parent is not None:
            parent._dirty = True
            parent._update_title()
            parent._reload_tree()
        msg = (f"Импортировано: {len(result.imported)}\n"
               f"Объединено: {len(result.merged)}\n"
               f"Пропущено: {len(result.skipped)}\n"
               f"Ошибок: {len(result.failed)}")
        if result.failed:
            msg += "\n\n" + "\n".join(
                f"{k}/{i}: {e}" for k, i, e in result.failed[:5])
        if plan.dangling_refs:
            msg += f"\n\nПотенциальных висячих ссылок: {len(plan.dangling_refs)}"
        QMessageBox.information(self, tr("Импорт завершён"), msg)
        self.accept()

# ═══════════════════════════════════════════════════════════
#  Validation rule editor
# ═══════════════════════════════════════════════════════════

class ValidationRuleDialog(QDialog):
    OPS = [(tr("Всегда"), "always"), ("=", "="), ("≠", "!="),
           ("<", "<"), ("≤", "<="), (">", ">"), ("≥", ">="),
           (tr("содержит"), "contains"), ("содержит член списка", "has_member")]

    def __init__(self, db, rule=None, parent=None):
        super().__init__(parent)
        self.db = db
        self.rule = rule or {}
        self.setWindowTitle(tr("Новое правило проверки") if rule is None else tr("Правило проверки"))
        layout = QVBoxLayout(self)
        self.name = QLineEdit(self.rule.get("name", ""))
        self.source_kind = QComboBox()
        self.target_kind = QComboBox()
        for kind in EDITABLE_KINDS:
            label = tr(KIND_LABELS.get(kind, kind))
            self.source_kind.addItem(label, kind)
            self.target_kind.addItem(label, kind)
        self.trigger_field = QComboBox()
        self.trigger_op = QComboBox()
        self.trigger_value = QLineEdit()
        self.scope = QComboBox()
        self.scope.addItem("Поле этого же объекта", "same")
        self.scope.addItem("Наличие объекта на карте", "exists")
        self.requirement_field = QComboBox()
        self.requirement_op = QComboBox()
        self.requirement_value = QLineEdit()
        for label, value in self.OPS:
            self.trigger_op.addItem(label, value)
        for label, value in self.OPS[1:]:
            self.requirement_op.addItem(label, value)
        layout.addWidget(QLabel(tr("Название правила:"))); layout.addWidget(self.name)
        layout.addWidget(QLabel("Для типа объектов:")); layout.addWidget(self.source_kind)
        layout.addWidget(QLabel("Условие запуска · поле / оператор / значение:"))
        trigger_row = QHBoxLayout()
        trigger_row.addWidget(self.trigger_field, 2)
        trigger_row.addWidget(self.trigger_op, 1)
        trigger_row.addWidget(self.trigger_value, 2)
        layout.addLayout(trigger_row)
        layout.addWidget(QLabel("Что требуется:")); layout.addWidget(self.scope)
        target_row = QHBoxLayout()
        target_row.addWidget(self.target_kind, 1)
        target_row.addWidget(self.requirement_field, 2)
        target_row.addWidget(self.requirement_op, 1)
        target_row.addWidget(self.requirement_value, 2)
        layout.addLayout(target_row)
        layout.addWidget(QLabel("Для условия «Всегда» поле и значение запуска игнорируются."))
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.source_kind.currentIndexChanged.connect(self._source_changed)
        self.scope.currentIndexChanged.connect(self._scope_changed)
        self.target_kind.currentIndexChanged.connect(self._target_changed)
        self._source_changed()
        self._load_rule()
        self.resize(780, 460)

    def _fill_fields(self, combo, kind, selected=None):
        combo.blockSignals(True)
        combo.clear()
        for meta in self.db.list_metadata(kind):
            combo.addItem(f"{meta.display_name or meta.field_id} ({meta.field_id})", meta.field_id)
        if selected and combo.findData(selected) < 0:
            combo.addItem(selected, selected)
        if selected:
            index = combo.findData(selected)
            if index >= 0:
                combo.setCurrentIndex(index)
        combo.blockSignals(False)

    def _source_changed(self, *_):
        kind = self.source_kind.currentData()
        trigger = self.rule.get("trigger", {})
        req = self.rule.get("requirement", {})
        self._fill_fields(self.trigger_field, kind, trigger.get("field"))
        self._fill_fields(self.requirement_field, kind, req.get("field"))
        self.target_kind.setCurrentIndex(max(0, self.target_kind.findData(kind)))
        self._scope_changed()

    def _scope_changed(self, *_):
        same = self.scope.currentData() == "same"
        self.target_kind.setEnabled(not same)
        if same:
            kind = self.source_kind.currentData()
            self._fill_fields(self.requirement_field, kind,
                              self.rule.get("requirement", {}).get("field"))

    def _target_changed(self, *_):
        if self.scope.currentData() == "exists":
            self._fill_fields(self.requirement_field, self.target_kind.currentData(),
                              self.rule.get("requirement", {}).get("field"))

    def _load_rule(self):
        if not self.rule:
            return
        self.name.setText(self.rule.get("name", ""))
        source = self.rule.get("source_kind", "unit")
        self.source_kind.setCurrentIndex(max(0, self.source_kind.findData(source)))
        trigger = self.rule.get("trigger", {})
        self.trigger_field.setCurrentIndex(max(0, self.trigger_field.findData(trigger.get("field"))))
        self.trigger_op.setCurrentIndex(max(0, self.trigger_op.findData(trigger.get("op", "always"))))
        self.trigger_value.setText(str(trigger.get("value", "")))
        req = self.rule.get("requirement", {})
        self.scope.setCurrentIndex(max(0, self.scope.findData(req.get("scope", "same"))))
        self.target_kind.setCurrentIndex(max(0, self.target_kind.findData(req.get("kind", source))))
        self._scope_changed()
        self._target_changed()
        self.requirement_field.setCurrentIndex(max(0, self.requirement_field.findData(req.get("field"))))
        self.requirement_op.setCurrentIndex(max(0, self.requirement_op.findData(req.get("op", "="))))
        self.requirement_value.setText(str(req.get("value", "")))

    def _save(self):
        name = self.name.text().strip()
        if not name:
            QMessageBox.warning(self, tr("Правило проверки"), "Введите название правила.")
            return
        self.rule = {
            "name": name,
            "source_kind": self.source_kind.currentData(),
            "trigger": {"field": self.trigger_field.currentData(),
                        "op": self.trigger_op.currentData(),
                        "value": self.trigger_value.text()},
            "requirement": {"scope": self.scope.currentData(),
                            "kind": self.target_kind.currentData(),
                            "field": self.requirement_field.currentData(),
                            "op": self.requirement_op.currentData(),
                            "value": self.requirement_value.text()},
        }
        self.accept()


# ═══════════════════════════════════════════════════════════
#  MainWindow
# ═══════════════════════════════════════════════════════════

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        from ui.screen_fit import install
        install(QApplication.instance())
        self.setWindowTitle("WC3 Map Editor")
        self.resize(1500, 860)
        self.settings = QSettings("wc3tools", "map_editor")
        self.app_settings = AppSettings()
        self.session: MapSession | None = None
        self.db: ObjectDB | None = None
        self.icons: IconCache | None = None
        self._data_pool = QThreadPool(self)
        # Map reimport and tree reads share the same work DB. A single
        # background worker keeps them ordered without blocking the UI.
        self._data_pool.setMaxThreadCount(1)
        self._terrain_preload_pool = QThreadPool(self)
        self._terrain_preload_pool.setMaxThreadCount(1)
        self._terrain_preload_session = None
        self._asset_warmup_pool = QThreadPool(self)
        self._asset_warmup_pool.setMaxThreadCount(1)
        self._asset_warmup_pool.setThreadPriority(QThread.LowPriority)
        self._asset_warmup = None
        self._open_task = None
        self._save_task = None
        self._terrain_open_task = None
        self._terrain_progress_dialog = None
        self._terrain_progress_label = None
        self._terrain_progress_bar = None
        self._terrain_build_dialog = None
        self._terrain_build_pending = False
        self._open_regions_after_terrain = False
        self._save_callback = None
        self._graph_dialog = None
        self._tool_windows = {}
        self._ref_check_task = None
        self._tree_tasks = {}
        self._tree_preserve_fields = False
        self._tree_snapshots = {}
        self._tree_generation = 0
        self.undo = UndoStack()
        self._dirty = False

        self._selection: tuple[str, str] | None = None
        self._selections: list[tuple[str, str]] = []
        self._clipboard: list[dict] = []
        self._field_clipboard: dict | None = None

        self._tree_initialized = False
        self._icon_update_timer = QTimer(self)
        self._icon_update_timer.setSingleShot(True)
        self._icon_update_timer.setInterval(100)
        self._icon_update_timer.timeout.connect(self._flush_icon_update)

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(250)
        self._search_timer.timeout.connect(lambda: self._reload_tree(reuse_objects=True))

        self._notes_timer = QTimer(self)
        self._notes_timer.setSingleShot(True)
        self._notes_timer.setInterval(500)
        self._notes_timer.timeout.connect(self._save_notes)
        self._autosave_timer = QTimer(self)
        self._autosave_timer.timeout.connect(self._autosave_if_needed)
        self._configure_autosave()

        self._build_ui()
        self._restart_update = None
        self._updates = AppUpdates(self)
        self._add_update_action()
        self._restore_geometry()
        self.undo.add_listener(self._refresh_undo_actions)

    def _add_update_action(self):
        action = QAction(tr("Проверить обновления GitHub…"), self)
        action.triggered.connect(lambda: self._updates.check(manual=True))
        automatic = QAction(tr("Автоматически проверять обновления"), self)
        automatic.setCheckable(True)
        automatic.setChecked(self._updates.automatic)
        automatic.toggled.connect(self._updates.set_automatic)
        self._updates.automatic_changed.connect(automatic.setChecked)
        about = QAction(tr("О программе…"), self)
        about.triggered.connect(self._show_about_dialog)
        self._add_workbench_menu(tr("Справка"), [about, None, action, automatic])

    def _show_about_dialog(self):
        from ui.about_dialog import AboutDialog
        AboutDialog(self).exec()

    def restart_for_update(self, launch):
        self._restart_update = launch
        self.close()

    def _build_ui(self):
        tb = QToolBar(tr("Главная панель"))
        tb.setMovable(False)
        tb.setIconSize(QSize(20, 20))
        tb.setObjectName("workbenchToolbar")
        self.addToolBar(tb)

        # ══════════════════════════════════════════════════
        #  Категория: Карта
        # ══════════════════════════════════════════════════
        self.act_new_map = QAction(tr("Новая карта…"), self)
        self.act_new_map.setShortcut(QKeySequence.New)
        self.act_new_map.triggered.connect(self.new_map)
        self.act_open = QAction(tr("Открыть карту..."), self)
        self.act_open.setShortcut(QKeySequence.Open)
        self.act_open.triggered.connect(self.open_map)

        self.act_save = QAction(tr("Сохранить"), self)
        self.act_save.setShortcut(QKeySequence.Save)
        self.act_save.triggered.connect(lambda: self.save_map(False))

        self.act_save_as = QAction(tr("Сохранить как..."), self)
        self.act_save_as.setShortcut(QKeySequence.SaveAs)
        self.act_save_as.triggered.connect(lambda: self.save_map(True))

        self.act_split_map_mix = QAction(tr("Создать системную карту и MIX..."), self)
        self.act_split_map_mix.triggered.connect(self._create_system_map_mix)

        self.act_test_map = QAction(tr("Протестировать карту"), self)
        self.act_balance = QAction(tr("Тест баланса"), self)
        self.act_balance.triggered.connect(self._open_balance)
        self.act_test_map.setShortcut(QKeySequence("F9"))
        self.act_test_map.triggered.connect(self._test_map)

        self.act_release_map = QAction(tr("Релиз карты"), self)
        self.act_release_map.triggered.connect(self._release_map)

        self.act_map_info = QAction(tr("Свойства карты..."), self)
        self.act_map_info.triggered.connect(self._open_map_info)
        self.act_scenario = QAction(tr("Свойства сценария…"), self)
        self.act_scenario.triggered.connect(self._open_scenario)
        self.act_item_tables = QAction(tr("Таблицы предметов"), self)
        self.act_constants = QAction(tr("Игровые константы"), self)
        self.act_interface = QAction(tr("Игровой интерфейс"), self)
        for action, key in ((self.act_item_tables, "item-tables"), (self.act_constants, MISC),
                            (self.act_interface, SKIN)):
            action.triggered.connect(lambda checked=False, name=key: self._open_game_editor(name))
        self.act_terrain = QAction(tr("Ландшафт…"), self)
        self.act_terrain.triggered.connect(self._open_terrain)
        self.act_regions = QAction(tr("Области карты…"), self)
        self.act_regions.triggered.connect(self._open_regions)
        self.act_regions = QAction(tr("Области карты…"), self)
        self.act_regions.triggered.connect(self._open_regions)

        self.act_folders = QAction(tr("Папки..."), self)
        self.act_folders.triggered.connect(self._open_folders)

        self.act_settings = QAction(tr("Настройки..."), self)
        self.act_settings.triggered.connect(self._open_settings)

        # ══════════════════════════════════════════════════
        #  Категория: Файлы карты
        # ══════════════════════════════════════════════════
        self.act_mdx_extract = QAction(tr("Распаковать MDX..."), self)
        self.act_mdx_extract.triggered.connect(self._open_mdx_extractor)

        self.act_diagnostics = QAction(tr("Центр диагностики карты…"), self)
        self.act_diagnostics.triggered.connect(self._open_diagnostics)
        self.act_cleanup = QAction(tr("Очистка мусора..."), self)
        self.act_cleanup.triggered.connect(self._open_cleanup)

        self.act_files = QAction(tr("Файлы карты..."), self)
        self.act_files.triggered.connect(self._open_files)

        self.act_jass = QAction(tr("Просмотр war3map.j..."), self)
        self.act_jass.triggered.connect(self._open_jass_viewer)
        self.act_jass_sources = QAction(tr("JASS-исходники и импорты..."), self)
        self.act_jass_sources.triggered.connect(self._open_jass_sources)
        self.act_trigger_editor = QAction(tr("Редактор триггеров..."), self)
        self.act_trigger_editor.triggered.connect(self._open_trigger_editor)
        self.act_api_report = QAction(tr("Библиотеки TriggerAPI…"), self)
        self.act_api_report.triggered.connect(self._show_api_report)
        self.act_api_report.setEnabled(False)
        self.act_relationship_graph = QAction(tr("Карта связей объектов..."), self)
        self.act_relationship_graph.triggered.connect(self._open_relationship_graph)

        # ══════════════════════════════════════════════════
        #  Undo / Redo (плоские кнопки на тулбаре)
        # ══════════════════════════════════════════════════
        self.act_undo = QAction(tr("Отменить"), self)
        self.act_undo.setShortcut(QKeySequence.Undo)
        self.act_undo.triggered.connect(self._do_undo)

        self.act_redo = QAction(tr("Повторить"), self)
        self.act_redo.setShortcut(QKeySequence.Redo)
        self.act_redo.triggered.connect(self._do_redo)

        # ══════════════════════════════════════════════════
        #  Категория: Объекты
        # ══════════════════════════════════════════════════
        self.act_new = QAction(tr("Новый объект"), self)
        self.act_new.triggered.connect(self._new_object)

        self.act_import = QAction(tr("Импорт из карты..."), self)
        self.act_import.triggered.connect(self._open_import)

        self.act_bulk_edit = QAction(tr("Массово изменить поле..."), self)
        self.act_bulk_edit.triggered.connect(lambda: self._bulk_edit_field())

        self.act_find_duplicates = QAction(tr("Найти похожие объекты..."), self)
        self.act_find_duplicates.triggered.connect(self._find_duplicates)

        self.act_compare_objects = QAction(tr("Сравнить / объединить объекты..."), self)
        self.act_compare_objects.triggered.connect(self._compare_selected_objects)

        self.act_hidden_fields = QAction(tr("Скрытые поля..."), self)
        self.act_hidden_fields.triggered.connect(self._manage_hidden_fields)

        self.act_field_availability = QAction(tr("Поля для типов объектов..."), self)
        self.act_field_availability.triggered.connect(self._manage_field_availability)

        self.act_export_overrides = QAction(tr("Экспорт правил JSON..."), self)
        self.act_export_overrides.triggered.connect(self._export_field_overrides)

        self.act_validation_rules = QAction(tr("Правила валидации..."), self)
        self.act_validation_rules.triggered.connect(self._manage_validation_rules)

        self.act_effect_meta = QAction(tr("Справочник параметров эффектов..."), self)
        self.act_effect_meta.triggered.connect(self._show_effect_field_metadata)

        # ══════════════════════════════════════════════════
        #  Категория: Инструменты (проверки, орфография)
        # ══════════════════════════════════════════════════
        self.act_check_refs = QAction(tr("Проверить ссылки"), self)
        self.act_check_refs.triggered.connect(self._check_refs)

        self.act_reload_template = QAction(tr("Перезалить SLK из шаблона"), self)
        self.act_reload_template.triggered.connect(self._reload_from_template)

        self.act_spellcheck = QAction(tr("Проверка орфографии..."), self)
        self.act_spellcheck.triggered.connect(self._show_spellcheck_diag)

        # ══════════════════════════════════════════════════
        #  Категория: Вид (переключатели доков)
        # ══════════════════════════════════════════════════
        self.act_filter = QAction(tr("Фильтр по полям"), self)
        self.act_filter.setCheckable(True)

        self.act_notes = QAction(tr("Заметки"), self)
        self.act_notes.setCheckable(True)
        self.act_object_explorer = QAction(tr("Проводник объектов"), self)
        self.act_object_explorer.setCheckable(True)
        self.act_object_explorer.setChecked(True)
        self.property_actions = {}
        self.property_group = QActionGroup(self)
        for key, label in VIEWS.items():
            action = QAction(tr("Свойства объекта") + " · " + tr(label), self)
            action.setCheckable(True)
            self.property_group.addAction(action)
            action.triggered.connect(lambda _=False, mode=key: self.property_views.set_mode(mode))
            self.property_actions[key] = action

        self._tree_mode_actions = {}
        for mode, label in (("tiny", "Очень компактный"),
                            ("compact", "Компактный"),
                            ("medium", "Средний"),
                            ("large", "Крупный"),
                            ("huge", "Очень крупный")):
            action = QAction(tr("Дерево объектов: {mode}", mode=label), self)
            action.setCheckable(True)
            action.triggered.connect(
                lambda _checked=False, selected_mode=mode: self._set_tree_mode(selected_mode))
            self._tree_mode_actions[mode] = action
        tree_mode = self.settings.value("object_tree_mode", "compact", type=str)

        # ══════════════════════════════════════════════════
        #  Сборка тулбара
        #     [Карта] [Файлы карты]  |  ↶ ↷  |  [Объекты] [Инструменты]  |  [Вид]
        # ══════════════════════════════════════════════════
        self._workbench_commands = []
        self._add_workbench_menu(tr("Карта"), [
            self.act_new_map, self.act_open,
            self.act_save,
            self.act_save_as,
            self.act_split_map_mix,
            None,
            self.act_map_info, self.act_scenario,
            self.act_item_tables, self.act_constants, self.act_interface,
            None,
            self.act_terrain, self.act_regions, self.act_diagnostics,
            self.act_folders,
            None,
            self.act_settings,
        ])

        self._add_workbench_menu(tr("Файлы карты"), [
            self.act_mdx_extract,
            self.act_cleanup,
            self.act_files,
            self.act_jass,
            self.act_jass_sources,
            self.act_trigger_editor,
            self.act_api_report,
        ])
        self._add_workbench_menu(tr("Правка"), [self.act_undo, self.act_redo])

        self._add_workbench_menu(tr("Объекты"), [
            self.act_new,
            self.act_import,
            None,
            self.act_bulk_edit,
            self.act_find_duplicates,
            self.act_compare_objects,
            None,
            self.act_field_availability,
            self.act_hidden_fields,
            self.act_export_overrides,
            self.act_validation_rules,
            self.act_effect_meta,
        ])

        self.act_workshop = QAction(tr("Мастерская ИИ…"), self)
        self.act_workshop.triggered.connect(self._open_workshop)
        self.act_voice = QAction(tr("Студия озвучки…"), self)
        self.act_voice.triggered.connect(self._open_voice_studio)
        self.act_dialogues = QAction(tr("Диалоги…"), self)
        self.act_dialogues.triggered.connect(self._open_dialogues)
        self.act_scene = QAction(tr("Катсцены…"), self)
        self.act_scene.triggered.connect(self._open_scene)
        self.act_campaign = QAction(tr("Кампания…"), self)
        self.act_campaign.triggered.connect(lambda: self._open_director(0))
        self.act_waves = QAction(tr("ИИ · волны и отряды…"), self)
        self.act_waves.triggered.connect(lambda: self._open_director(1))
        self._add_workbench_menu(tr("Инструменты"), [
            self.act_workshop, self.act_voice, self.act_dialogues, self.act_scene, self.act_campaign, self.act_waves,
            self.act_test_map,
            self.act_balance,
            self.act_release_map,
            None,
            self.act_check_refs,
            self.act_reload_template,
            None,
            self.act_spellcheck,
        ])

        self._add_workbench_menu(tr("Вид"), [
            *self.property_actions.values(),
            None,
            self.act_object_explorer,
            self.act_relationship_graph,
            *self._tree_mode_actions.values(),
            self.act_filter,
            self.act_notes,
        ])

        self.workspace_map = QLabel()
        self.workspace_map.setObjectName("workspaceMap")
        self.workspace_map.setTextFormat(Qt.PlainText)
        tb.addWidget(self.workspace_map)
        command_action = QAction(tr("Поиск команд…"), self)
        command_action.setShortcut(QKeySequence("Ctrl+Shift+P"))
        command_action.triggered.connect(self._show_command_palette)
        tb.addAction(command_action)
        tb.widgetForAction(command_action).setObjectName("commandSearch")
        tb.addSeparator()
        tb.addAction(self.act_test_map)
        tb.widgetForAction(self.act_test_map).setObjectName("primaryAction")
        tb.addAction(self.act_balance)
        tb.addAction(self.act_release_map)
        self._update_title()

        # ── object tree ──
        self.tree_model = ObjectTreeModel(self)
        self.tree_model.objects_dropped.connect(self._on_objects_dropped_deferred)
        self.tree = QTreeView()
        self.tree.setObjectName("objectTree")
        rename = QShortcut(QKeySequence("F2"), self.tree)
        rename.setContext(Qt.WidgetShortcut)
        rename.activated.connect(self._rename_tree_item)
        self.tree.setModel(self.tree_model)
        self.tree.setUniformRowHeights(True)
        self._set_tree_mode(tree_mode, persist=False)
        self.tree.setHeaderHidden(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.clicked.connect(self._on_tree_clicked)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)

        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setDragEnabled(True)
        self.tree.setAcceptDrops(True)
        self.tree.setDropIndicatorShown(True)
        self.tree.setDragDropMode(QAbstractItemView.DragDrop)
        self.tree.setDefaultDropAction(Qt.MoveAction)
        self.tree.setDragDropOverwriteMode(False)

        sm = self.tree.selectionModel()
        sm.currentChanged.connect(self._on_tree_select)
        sm.selectionChanged.connect(self._on_tree_selection_changed)

        self.act_copy = QAction(self.tree)
        self.act_copy.setShortcut(QKeySequence.Copy)
        self.act_copy.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        self.act_copy.triggered.connect(self._copy_selection)
        self.tree.addAction(self.act_copy)

        self.act_paste = QAction(self.tree)
        self.act_paste.setShortcut(QKeySequence.Paste)
        self.act_paste.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        self.act_paste.triggered.connect(lambda: self._paste())
        self.tree.addAction(self.act_paste)

        self.act_duplicate = QAction(self.tree)
        self.act_duplicate.setShortcut(QKeySequence("Ctrl+D"))
        self.act_duplicate.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        self.act_duplicate.triggered.connect(self._duplicate_selection)
        self.tree.addAction(self.act_duplicate)

        self.act_delete = QAction(self.tree)
        self.act_delete.setShortcut(QKeySequence.Delete)
        self.act_delete.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        self.act_delete.triggered.connect(self._bulk_delete)
        self.tree.addAction(self.act_delete)

        # ── field tree ──
        self.field_model = FieldTreeModel(self)
        self.field_model.set_edit_callback(self.apply_field_edit)
        self.field_model.set_db(None)
        self._field_group_expansion: dict[tuple[str, str, int], bool] = {}

        self.field_proxy = FieldSortProxy(self)
        self.field_proxy.setSourceModel(self.field_model)
        self.field_proxy.setFilterKeyColumn(-1)
        self.field_proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        try:
            self.field_proxy.setRecursiveFilteringEnabled(True)
        except AttributeError:
            pass

        self.field_table = QTreeView()
        self.field_table.setObjectName("fieldTree")
        self.field_table.setModel(self.field_proxy)
        self.field_table.setIconSize(QSize(22,22))
        self.field_hover = HoverPreview(self.field_table,self)
        self.field_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.field_table.setAlternatingRowColors(True)
        self.field_table.setEditTriggers(QAbstractItemView.EditKeyPressed)
        self.field_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.field_table.customContextMenuRequested.connect(self._field_menu)
        self.field_table.doubleClicked.connect(self._on_field_double_click)
        self.field_table.setRootIsDecorated(True)
        self.field_table.setIndentation(18)
        self.field_table.setSortingEnabled(True)
        self.field_table.sortByColumn(COL_MOD, Qt.AscendingOrder)
        self._delegate: FieldEditorDelegate | None = None

        # Shortcuts для копирования/вставки полей
        self.act_field_copy = QAction(self.field_table)
        self.act_field_copy.setShortcut(QKeySequence.Copy)
        self.act_field_copy.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        self.act_field_copy.triggered.connect(self._copy_field_value)
        self.field_table.addAction(self.act_field_copy)

        self.act_field_paste = QAction(self.field_table)
        self.act_field_paste.setShortcut(QKeySequence.Paste)
        self.act_field_paste.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        self.act_field_paste.triggered.connect(self._paste_field_value)
        self.field_table.addAction(self.act_field_paste)

        self.field_filter_edit = QLineEdit()
        self.field_filter_edit.setPlaceholderText(
            tr("Фильтр полей (id / имя / значение)"))
        self.field_filter_edit.setAccessibleName(tr("Фильтр полей"))
        self.field_filter_edit.setClearButtonEnabled(True)
        self.field_filter_edit.textChanged.connect(self._on_field_filter_change)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText(
            tr("Имя, ID или EditorSuffix"))
        self.search_edit.setAccessibleName(tr("Поиск объектов"))
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(
            lambda: self._search_timer.start())
        left = QWidget()
        left.setObjectName("explorerPane")
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(0)

        icon_root = Path(__file__).resolve().parent / "assets" / "icons" / "workspace"
        self.act_new.setIcon(QIcon(str(icon_root / "object-add.svg")))
        self.new_object_button = QToolButton(left)
        self.new_object_button.setDefaultAction(self.act_new)
        self.new_object_button.setAccessibleName(tr("Новый объект"))
        self.object_filter_button = QToolButton(left)
        self.object_filter_button.setObjectName("objectFilterButton")
        self.object_filter_button.setIcon(QIcon(str(icon_root / "filter.svg")))
        self.object_filter_button.setCheckable(True)
        self.object_filter_button.setPopupMode(QToolButton.InstantPopup)
        self.object_filter_button.setAccessibleName(tr("Фильтры объектов"))
        self.object_filter_button.setToolTip(self.object_filter_button.accessibleName())

        filter_menu = QMenu(self.object_filter_button)
        kind_menu = filter_menu.addMenu(tr("Тип объекта"))
        self.object_kind_group = QActionGroup(kind_menu)
        self._object_kind_actions = {}
        for kind in (None, *EDITABLE_KINDS):
            label = tr("Все типы") if kind is None else tr(KIND_LABELS.get(kind, kind))
            action = kind_menu.addAction(label)
            action.setCheckable(True)
            action.setData(kind)
            self.object_kind_group.addAction(action)
            self._object_kind_actions[kind] = action
        self._object_kind_actions[None].setChecked(True)
        for action in self._object_kind_actions.values():
            action.toggled.connect(self._update_object_filter_button)
        self.object_kind_group.triggered.connect(lambda: self._search_timer.start())
        filter_menu.addSeparator()
        self.act_only_modified = filter_menu.addAction(tr("Только изменённые"))
        self.act_only_custom = filter_menu.addAction(tr("Только кастомные"))
        for action in (self.act_only_modified, self.act_only_custom):
            action.setCheckable(True)
            action.toggled.connect(lambda: self._search_timer.start())
            action.toggled.connect(self._update_object_filter_button)
        filter_menu.addSeparator()
        filter_menu.addAction(self.act_filter)
        self.object_filter_button.setMenu(filter_menu)

        explorer_header = QHBoxLayout()
        explorer_header.setContentsMargins(0, 3, 8, 3)
        explorer_header.addWidget(self._panel_heading(tr("Проводник объектов")), 1)
        explorer_header.addWidget(self.new_object_button)
        explorer_header.addWidget(self.object_filter_button)
        ll.addLayout(explorer_header)

        object_search = QHBoxLayout()
        object_search.setContentsMargins(8, 0, 8, 6)
        object_search.addWidget(self.search_edit, 1)
        ll.addLayout(object_search)
        ll.addWidget(self.tree, 1)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        property_header = QHBoxLayout()
        property_header.setContentsMargins(0, 3, 8, 3)
        property_header.addWidget(self._panel_heading(tr("Свойства объекта")))
        property_header.addWidget(self.field_filter_edit, 1)
        rl.addLayout(property_header)
        self.property_views = PropertyViews(self)
        rl.addWidget(self.property_views, 1)

        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([300, 900])
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setCollapsible(0, False)
        splitter.setCollapsible(1, False)
        self.act_object_explorer.toggled.connect(left.setVisible)

        central = QWidget()
        cl = QHBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        rail = QWidget()
        rail.setObjectName("activityRail")
        rail_layout = QVBoxLayout(rail)
        rail_layout.setContentsMargins(4, 5, 4, 5)
        for target, icon, label in (
            (self.act_object_explorer, "objects", tr("Объекты")),
            (self.act_files, "files", tr("Файлы карты")),
            (self.act_terrain, "terrain", tr("Ландшафт")),
            (self.act_trigger_editor, "triggers", tr("Редактор триггеров")),
            (self.act_workshop, "workshop", tr("Мастерская ИИ · фракции, иконки и баланс")),
            (self.act_voice, "voice", tr("Студия озвучки")),
            (self.act_dialogues, "dialogue", tr("Диалоги")),
            (self.act_scene, "scene", tr("Катсцены")),
            (self.act_campaign, "campaign", tr("Кампания")),
            (self.act_waves, "waves", tr("ИИ · волны и отряды")),
            (self.act_notes, "notes", tr("Заметки к карте")),
            (self.act_settings, "settings", tr("Настройки")),
        ):
            if icon == "notes":
                rail_layout.addStretch()
            button = QToolButton()
            target.setIcon(QIcon(str(icon_root / f"{icon}.svg")))
            button.setDefaultAction(target)
            button.setToolTip(label)
            button.setAccessibleName(label)
            button.setIconSize(QSize(20, 20))
            button.setFixedSize(36, 36)
            rail_layout.addWidget(button)
        from ui.screen_fit import scrollable
        rail_layout.setSpacing(3)
        rail_view = scrollable(rail)
        rail_view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        def fit_rail():
            rail_view.setFixedWidth(rail.sizeHint().width() + (
                rail_view.verticalScrollBar().sizeHint().width()
                if rail_view.verticalScrollBar().maximum() else 0))
        rail_view.verticalScrollBar().rangeChanged.connect(fit_rail)
        fit_rail()
        cl.addWidget(rail_view)
        column = QVBoxLayout()
        column.setContentsMargins(0,0,0,0)
        self.campaign_strip=QWidget()
        bar=QHBoxLayout(self.campaign_strip)
        bar.setContentsMargins(4,3,4,3)
        def nav(text,tip,callback):
            b=QPushButton(text)
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.clicked.connect(callback)
            bar.addWidget(b)
            return b
        self.campaign_home=nav("Кампания","Открыть проект кампании",lambda:self._open_director(0))
        self.prev_chapter=nav("‹","Предыдущая глава",lambda:self._switch_chapter(self.chapter_choice.currentIndex()-1))
        self.chapter_choice=QComboBox()
        self.chapter_choice.setAccessibleName("Открытая глава кампании")
        self.chapter_choice.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.chapter_choice.setMinimumContentsLength(10)
        self.chapter_choice.activated.connect(self._switch_chapter)
        bar.addWidget(self.chapter_choice,1)
        self.next_chapter=nav("›","Следующая глава",lambda:self._switch_chapter(self.chapter_choice.currentIndex()+1))
        nav("Собрать W3N…","Собрать кампанию из сохранённых карт",self._build_project)
        self.campaign_strip.hide()
        column.addWidget(self.campaign_strip)
        column.addWidget(splitter,1)
        cl.addLayout(column,1)
        self.setCentralWidget(central)

        # ── Продвинутый фильтр (док) ──
        self.filter_widget = FieldFilterWidget()
        self.filter_widget.changed.connect(self._search_timer.start)
        self.filter_widget.changed.connect(self._update_object_filter_button)
        self.filter_dock = QDockWidget(tr("Продвинутый фильтр"), self)
        self.filter_dock.setWidget(self.filter_widget)
        self.addDockWidget(Qt.RightDockWidgetArea, self.filter_dock)
        self.filter_dock.setVisible(False)
        self.act_filter.toggled.connect(self.filter_dock.setVisible)
        self.filter_dock.visibilityChanged.connect(self.act_filter.setChecked)

        # ── Заметки (док) ──
        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setPlaceholderText(
            tr("Заметки к карте (автосохранение через 0.5 с)..."))
        self.notes_edit.setFont(QFont("Consolas", 10))
        attach_spellchecker(self.notes_edit)

        self.notes_dock = QDockWidget(tr("Заметки"), self)
        self.notes_dock.setWidget(self.notes_edit)
        self.addDockWidget(Qt.BottomDockWidgetArea, self.notes_dock)
        self.notes_dock.setVisible(False)
        self.act_notes.toggled.connect(self.notes_dock.setVisible)
        self.notes_dock.visibilityChanged.connect(self.act_notes.setChecked)
        self.notes_edit.textChanged.connect(self._on_notes_changed)

        # ── Строка состояния ──
        self.status = QStatusBar()
        from ui.screen_fit import search_window
        locate=QToolButton()
        locate.setText("Найти в окне")
        locate.setToolTip("Найти поле или кнопку в любом окне редактора · Ctrl+Shift+K")
        locate.clicked.connect(lambda:search_window(self))
        self.status.addPermanentWidget(locate)
        self.setStatusBar(self.status)

        self.spell_status_label = QLabel(tr("Орфография: ?"))
        self.spell_status_label.setStyleSheet("color:#888; font-size:11px;")
        self.status.addPermanentWidget(self.spell_status_label)
        self._update_spell_status()

        self.progress = QProgressBar()
        self.progress.setMaximumWidth(240)
        self.progress.setVisible(False)
        self.mpq_status_label = QLabel(tr("MPQ: неизвестно"))
        self.status.addPermanentWidget(self.progress)
        self.status.addPermanentWidget(self.mpq_status_label)
        self._refresh_mpq_status()
        self.status.showMessage(tr("Готово"))
        self._refresh_undo_actions()
        self._update_clipboard_actions()    

    def _update_object_filter_button(self):
        active = (self._object_kind() is not None
                  or self.act_only_modified.isChecked() or self.act_only_custom.isChecked()
                  or bool(self.filter_widget.conditions()))
        self.object_filter_button.setChecked(active)
        self.object_filter_button.setToolTip(
            tr("Фильтры объектов включены") if active else tr("Фильтры объектов"))

    def _object_kind(self):
        checked = self.object_kind_group.checkedAction()
        return checked.data() if checked else None

    def _set_tree_mode(self, mode: str, persist: bool = True):
        sizes = {
            "tiny": (16, 0, 18),
            "compact": (20, 2, 24),
            "medium": (28, 3, 34),
            "large": (36, 4, 44),
            "huge": (44, 6, 56),
        }
        if mode not in sizes:
            mode = "compact"
        icon_size, padding, row_height = sizes[mode]
        for key, action in getattr(self, "_tree_mode_actions", {}).items():
            action.setChecked(key == mode)
        if hasattr(self, "tree"):
            self.tree.setIconSize(QSize(icon_size, icon_size))
            self.tree.setStyleSheet(
                f"QTreeView#objectTree::item {{ padding: {padding}px 4px; "
                f"min-height: {row_height}px; }}")
        if persist and hasattr(self, "settings"):
            self.settings.setValue("object_tree_mode", mode)

    def _add_workbench_menu(self, title, actions):
        menu = self.menuBar().addMenu(title)
        for action in actions:
            if action is None:
                menu.addSeparator()
            else:
                menu.addAction(action)
                self._workbench_commands.append((title, action))

    @staticmethod
    def _panel_heading(text):
        heading = QLabel(text)
        heading.setObjectName("panelHeading")
        return heading

    def _show_command_palette(self):
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("Поиск команд"))
        dialog.resize(560, 340)
        layout = QVBoxLayout(dialog)
        query = QLineEdit()
        query.setPlaceholderText(tr("Введите название команды…"))
        commands = QListWidget()
        layout.addWidget(query)
        layout.addWidget(commands, 1)
        for group, action in self._workbench_commands:
            if not action.isEnabled():
                continue
            item = QListWidgetItem(f"{group}  ›  {action.text()}", commands)
            item.setData(Qt.UserRole, action)

        def filter_commands(value):
            words = value.casefold().split()
            commands.setCurrentRow(-1)
            for row in range(commands.count()):
                item = commands.item(row)
                item.setHidden(not all(word in item.text().casefold() for word in words))
                if not item.isHidden() and commands.currentRow() < 0:
                    commands.setCurrentItem(item)

        commands.itemActivated.connect(dialog.accept)
        query.returnPressed.connect(lambda: dialog.accept() if commands.currentItem() else None)
        query.textChanged.connect(filter_commands)
        focus_results = QShortcut(QKeySequence("Down"), query)
        focus_results.setContext(Qt.WidgetShortcut)
        focus_results.activated.connect(lambda: commands.setFocus() if commands.currentItem() else None)
        filter_commands("")
        query.setFocus()
        if commands.count() and dialog.exec() and (item := commands.currentItem()) is not None:
            action = item.data(Qt.UserRole)
            if action.isEnabled():
                action.trigger()

    # ═══ open / save ══════════════════════════════════════

    def _raise_tool(self, key):
        dialog = self._tool_windows.get(key)
        if dialog is None:
            return False
        if dialog.isMinimized():
            dialog.setWindowState(dialog.windowState() & ~Qt.WindowMinimized)
        dialog.raise_()
        dialog.activateWindow()
        return True

    def _show_tool(self, key, dialog, finished=None):
        dialog.setWindowFlags(Qt.Window | Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)
        dialog.setWindowModality(Qt.NonModal)
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        self._tool_windows[key] = dialog

        def on_finished(result):
            self._tool_windows.pop(key, None)
            if key=="director":self._sync_campaign()
            if finished is not None:
                finished(result)

        dialog.finished.connect(on_finished)
        dialog.show()

    def _sync_campaign(self):
        d=self._tool_windows.get("director")
        if d is None or len(d.chapters)<2:
            self.campaign_strip.hide()
            return
        active=Path(self.session.map_path).resolve() if self.session else None
        self.campaign_home.setToolTip("Открыть проект · "+d.campaign.title)
        self.campaign_home.setText("Кампания"+(" *" if d.dirty else ""))
        selected=-1
        box=self.chapter_choice
        box.clear()
        for i,c in enumerate(d.chapters[1:]):
            box.addItem(f"{i+1:02}   {c.title}",str(c.path))
            box.setItemData(i,str(c.path),Qt.ToolTipRole)
            if c.path.resolve()==active:selected=i
        box.setPlaceholderText("Открыть главу…")
        box.setCurrentIndex(selected)
        box.setToolTip(d.campaign.title+" · "+(box.currentText() or "Выберите карту"))
        self.prev_chapter.setEnabled(selected>0)
        self.next_chapter.setEnabled(selected+1<box.count())
        self.campaign_strip.show()

    def _build_project(self):
        if self._raise_tool("director"):
            self._tool_windows["director"].build()

    def _switch_chapter(self,index):
        d=self._tool_windows.get("director")
        self._sync_campaign()
        if d is None or not 0<=index<len(d.chapters)-1:return
        if self._open_task or self._save_task or self._file_import_busy():
            self.status.showMessage("Дождитесь окончания работы с текущей картой.")
            return
        path=d.chapters[index+1].path.resolve()
        if not path.is_file():
            QMessageBox.warning(self,"Кампания",f"Не найдена карта {path}. Замените файл главы в проекте.")
            return
        def activate():
            if self._tool_windows.get("director") is not d:return
            d.grid.selectRow(index)
            if not d.isMinimized():d.showMinimized()
            self.raise_()
            self.activateWindow()
            if not self.session or path!=Path(self.session.map_path).resolve():
                self._open_path(str(path))
        if self.session and Path(self.session.map_path).resolve()==path:
            activate()
        elif self._close_tool_windows(keep=d) and self._maybe_save(activate):
            activate()

    def _asset_archives(self):
        sources=list(self.app_settings.discovered_game_mpqs())
        if not self.session:return sources
        path=Path(self.session.map_path).resolve()
        d=self._tool_windows.get("director")
        if d and any(c.path.resolve()==path for c in d.chapters[1:]):
            project=d.campaign
            shared=project.shared or project.container
            if shared and Path(shared).is_file():return [Path(shared),*sources]
        from core.campaign_assets import with_library
        return with_library(self.session.extracted_dir,sources)

    def _close_tool_windows(self,keep=None):
        for dialog in tuple(self._tool_windows.values()):
            if dialog is keep:continue
            dialog.close()
            if dialog.isVisible():
                return False
        return True

    def new_map(self):
        from PySide6.QtWidgets import QFormLayout
        from core.new_map import LANDSCAPES, SIZES, create_map
        from core.map_db import work_dir_for
        if self._save_task is not None or self._open_task is not None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Новая карта")
        dialog.setMinimumWidth(410)
        form = QFormLayout(dialog)
        title = QLineEdit("Новая карта")
        form.addRow("Название", title)
        theme = QComboBox()
        for key, (label, *_) in LANDSCAPES.items():
            theme.addItem(label, key)
        form.addRow("Ландшафт", theme)
        width, height = QComboBox(), QComboBox()
        for label, box in (("Ширина", width), ("Высота", height)):
            for size in SIZES:
                box.addItem(str(size), size)
            box.setCurrentText("128")
            form.addRow(label, box)
        form.addRow(QLabel("Ровная карта • один игрок • старт в центре"))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Создать…")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        last = self.settings.value("last_path", "", type=str)
        folder = Path(last).parent if last else Path.home()
        while dialog.exec():
            filename, _ = QFileDialog.getSaveFileName(self, "Создать новую карту",
                str(folder / "NewMap.w3x"),
                "Warcraft III (*.w3x)", options=QFileDialog.DontConfirmOverwrite)
            if not filename:
                continue
            path = Path(filename if filename.lower().endswith(".w3x") else filename + ".w3x")
            if path.exists() or work_dir_for(path).exists():
                QMessageBox.warning(self, "Новая карта", "Карта или её рабочая папка уже существует. Выберите другое имя.")
                continue
            try:
                create_map(path, title.text(), theme.currentData(), width.currentData(), height.currentData())
            except (ValueError, OSError) as exc:
                QMessageBox.warning(self, "Новая карта", str(exc))
                continue
            if self._close_tool_windows() and self._maybe_save(lambda: self._open_path(str(path))):
                self._open_path(str(path))
            return

    def open_map(self):
        if self._save_task is not None or self._open_task is not None:
            return
        start = self.settings.value("last_path", "", type=str) or str(Path.home())
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Открыть карту WC3"), start,
            tr("Warcraft III (*.w3x *.w3m *.mpq *.w3n);;Все файлы (*)"))
        if path and Path(path).suffix.lower()=='.w3n':
            self._open_path(path)
            return
        director=self._tool_windows.get("director")
        if path and director:
            for i,c in enumerate(director.chapters[1:]):
                if c.path.resolve()==Path(path).resolve():
                    self._switch_chapter(i)
                    return
        if path and self._close_tool_windows() and self._maybe_save(lambda: self._open_path(path)):
            self._open_path(path)

    def _open_path(self, path: str):
        if Path(path).suffix.lower()=='.w3n':
            self._open_director(0)
            self._tool_windows["director"].import_w3n(Path(path))
            return
        if self._open_task is not None:
            return
        if self._graph_dialog is not None:
            self._graph_dialog.close()
            self._graph_dialog = None
        self._tree_generation += 1
        self._discard_queued_tree_loads()
        if self.session is not None:
            self._close_session()
        self.status.showMessage(f"Открываю: {path}")
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        task = _MapOpenTask(path)
        task.signals.finished.connect(self._on_map_open_finished)
        self._open_task = task
        self._data_pool.start(task)

    def _on_map_open_finished(self, session, error):
        self._open_task = None
        if error is not None:
            import traceback
            traceback.print_exception(type(error), error, error.__traceback__)
            self.progress.setVisible(False)
            QMessageBox.critical(self, tr("Ошибка открытия"), str(error))
            self.status.showMessage(tr("Ошибка открытия"))
            return
        try:
            self.session = session
            self._sync_campaign()
            self.act_api_report.setText(session.api_report.summary + "…")
            self.act_api_report.setEnabled(True)
            invalidate_shared_assets(session.extracted_dir)
            self.db = ObjectDB(self.session.db_path)
            self.db.connect()
            game_mpqs = self._asset_archives()
            self.icons = IconCache(self.session.extracted_dir, game_mpqs)
            self.icons.signals.loaded.connect(self._on_icon_loaded)
            self.act_balance.setIcon(self.icons.get("ReplaceableTextures/CommandButtons/BTNBattleRoar.blp"))
            self.tree_model.set_icon_cache(self.icons)
            self._start_asset_warmup()
            self.field_model.set_db(self.db)
            if self._delegate is not None:
                self.field_table.setItemDelegate(None)
            self._delegate = FieldEditorDelegate(
                self.db, self.session.extracted_dir, self._get_ref_ids, self)
            self.field_table.setItemDelegate(self._delegate)
            self.filter_widget.set_db(self.db)
            self.undo.clear()
            self._dirty = False
            self.settings.setValue("last_path", str(session.map_path))
            self._reload_tree()
            self._update_title()
            self._update_spell_status()
            self._load_notes()

            if self.app_settings.terrain_preload_enabled():
                self._start_terrain_preload(self.session)

            self.status.showMessage(
                f"{session.api_report.summary} · Карта открыта, загружаю дерево: {session.map_path}")
            if self.session._metadata_is_empty():
                QMessageBox.warning(
                    self, "Метаданные не загружены",
                    "Metadata/SLK-таблицы пусты. Имена, иконки и поля "
                    "не будут отображаться.\n\n"
                    "Нажмите «Перезалить SLK из шаблона» в тулбаре или "
                    "запустите:\n"
                    "  python launcher.py full --map <map> "
                    "--db wc3_metadata.db\n"
                    "и откройте карту снова.")
        except Exception as e:
            import traceback
            traceback.print_exc()
            QMessageBox.critical(self, tr("Ошибка открытия"), str(e))
            self.status.showMessage(tr("Ошибка открытия"))
            self._close_session()
            self.progress.setVisible(False)

    def save_map(self, save_as=False, on_saved=None) -> bool:
        if self.session is None:
            return False
        if self._save_task is not None or self._file_import_busy():
            return False
        trigger = self._tool_windows.get("triggers")
        if trigger is not None and trigger.is_compiling:
            self.status.showMessage(tr("Дождитесь завершения компиляции триггеров."), 5000)
            return False

        # Гарантируем, что последние заметки уже в БД до commit/close.
        self._flush_notes()

        out_path = None
        if save_as:
            default = str(self.session.map_path.with_name(
                self.session.map_path.stem + "_patched"
                + self.session.map_path.suffix))
            out_path, _ = QFileDialog.getSaveFileName(
                self, tr("Сохранить как"), default,
                "Warcraft III Map (*.w3x *.w3m)")
            if not out_path:
                return False

        # ── NEW: спросить, какие w3x писать ──
        dlg = SaveOptionsDialog(self)
        if dlg.exec() != QDialog.Accepted:
            return False
        only = dlg.selected() | {"w3i"}
        if not only:
            QMessageBox.information(
                self, tr("Сохранение"),
                "Ни один файл не выбран — сохранять нечего.")
            return False
        # ─────────────────────────────────────

        if self._save_task is not None:
            QMessageBox.information(
                self, tr("Сохранение"),
                tr("Автосохранение уже выполняется. Повторите ручное сохранение после его завершения."))
            return False

        # As with F9 and release, take the current terrain only after the user
        # accepts the save dialogs. Cancelling must leave the undo stack intact.
        terrain_editor = self._tool_windows.get("terrain")
        if terrain_editor is not None and not terrain_editor.save():
            return False

        self.status.showMessage(tr("Сохранение..."))
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        try:
            if self.db is not None:
                self.db.commit()
            task = _MapSaveTask(self.session, in_place=not save_as,
                                out_path=out_path, only=only,
                                offer_save_as=not save_as,
                                adopt_out_path=save_as)
            task.signals.finished.connect(self._on_map_save_finished)
            self._save_task = task
            self._save_callback = on_saved
            self._set_busy_ui(True)
            self._data_pool.start(task)
            return True
        except Exception as e:
            QMessageBox.critical(self, tr("Ошибка сохранения"), str(e))
            self.status.showMessage(tr("Ошибка сохранения"))
            self.progress.setVisible(False)
            return False

    def _configure_autosave(self):
        if not hasattr(self, "_autosave_timer"):
            return
        self._autosave_timer.stop()
        if self.app_settings.autosave_enabled():
            self._autosave_timer.start(
                self.app_settings.autosave_interval_minutes() * 60_000)

    def _release_map(self):
        if self.session is None or self.db is None:
            QMessageBox.information(self, tr("Релиз карты"), tr("Сначала откройте карту."))
            return
        if self._save_task is not None or self._open_task is not None or self._file_import_busy():
            QMessageBox.information(
                self, tr("Релиз карты"), tr("Дождитесь завершения текущей операции."))
            return
        trigger = self._tool_windows.get("triggers")
        if trigger is not None:
            if trigger.is_compiling:
                QMessageBox.information(
                    self, tr("Релиз карты"), tr("Дождитесь завершения компиляции триггеров."))
                return
            if trigger.has_unpublished_edits():
                QMessageBox.information(
                    self, tr("Релиз карты"),
                    tr("В редакторе триггеров есть несохранённые изменения. "
                       "Скомпилируйте и сохраните их, затем повторите создание релиза."))
                return
        terrain_editor = self._tool_windows.get("terrain")
        if terrain_editor is not None and not terrain_editor.save():
            return

        dialog = MapReleaseDialog(self.db, self, session=self.session)
        if dialog.exec() != QDialog.Accepted:
            return
        options = dialog.options()
        should_protect = any(options[key] for key in (
            "protect_editor_data", "protect_scripts_and_names", "remove_map_db"))
        if should_protect and QMessageBox.warning(
                self, tr("Протект карты"),
                tr("Защита применяется к релизной копии. Сохраните исходную карту "
                   "для дальнейшего редактирования. Продолжить?"),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return

        source = self.session.map_path
        default_map = source.with_name(source.stem + "_release" + source.suffix)
        map_path, _ = QFileDialog.getSaveFileName(
            self, tr("Сохранить релизную карту"), str(default_map),
            tr("Карты Warcraft III (*.w3x *.w3m)"))
        if not map_path:
            return
        map_out = Path(map_path).resolve()
        if map_out == source.resolve() or map_out.exists():
            QMessageBox.warning(
                self, tr("Релиз карты"),
                tr("Выберите новый путь: исходная карта защищена от перезаписи, "
                   "а существующий файл не будет заменён."))
            return

        mix_out = None
        mix_template = None
        if options["pack_mix"]:
            default_mix = map_out.with_suffix(".mix")
            mix_path, _ = QFileDialog.getSaveFileName(
                self, tr("Сохранить MIX с ресурсами карты"), str(default_mix),
                tr("MIX контейнер (*.mix)"))
            if not mix_path:
                return
            mix_out = Path(mix_path).resolve()
            if mix_out in (source.resolve(), map_out) or mix_out.exists():
                QMessageBox.warning(
                    self, tr("Релиз карты"),
                    tr("Выберите новый путь для MIX, отличный от карты и исходника."))
                return
            mix_template = Path(__file__).resolve().parent / "advanced.mix"
            if not mix_template.is_file():
                selected, _ = QFileDialog.getOpenFileName(
                    self, tr("Выбрать шаблон MIX"), str(source.parent),
                    tr("MIX контейнер (*.mix)"))
                if not selected:
                    return
                mix_template = Path(selected)

        self._flush_notes()
        self.db.commit()
        task = _MapReleaseTask(
            self.session, map_out, options, output_mix=mix_out,
            mix_template=mix_template)
        task.signals.finished.connect(self._on_map_release_finished)
        self._save_task = task
        self._set_busy_ui(True)
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.status.showMessage(tr("Подготовка релизной версии карты..."))
        self._data_pool.start(task)

    def _on_map_release_finished(self, result, error):
        self._save_task = None
        self._set_busy_ui(False)
        self.progress.setVisible(False)
        if error is not None:
            QMessageBox.critical(
                self, tr("Ошибка релиза карты"),
                tr("Не удалось подготовить релизную карту:\n{error}\n\nЛог: {log}",
                   error=error, log=log_directory() / "application.log"))
            self.status.showMessage(tr("Не удалось подготовить релиз карты"))
            return
        map_out, mix_out, warnings = result
        message = tr("Релизная карта готова:\n{map}", map=map_out)
        if mix_out:
            message += tr("\nMIX с ресурсами карты:\n{mix}", mix=mix_out)
        if warnings:
            message += "\n\n" + "\n".join(warnings)
        QMessageBox.information(self, tr("Релиз карты готов"), message)
        self.status.showMessage(tr("Релиз карты готов: {map}", map=map_out), 10000)

    def _open_balance(self):
        if self.session is None or self.db is None:
            QMessageBox.information(self, tr("Тест баланса"), tr("Сначала откройте карту."))
            return
        if not self._raise_tool("balance"):
            from ui.balance import BalanceDialog
            self._show_tool("balance", BalanceDialog(self))

    def launch_balance(self, teams, distance):
        if self._save_task is not None or self._open_task is not None or self._file_import_busy():
            QMessageBox.information(self, tr("Тест баланса"), tr("Дождитесь завершения текущей операции."))
            return
        executable = self.app_settings.wc3_executable()
        if not executable or (sys.platform.startswith("linux") and not self.app_settings.wine_executable()):
            QMessageBox.warning(self, tr("Тест баланса"), tr("Проверьте путь к Warcraft III и настройки запуска."))
            return
        game = Path(executable).resolve()
        folder = (game.parent / "Maps" / "Test" / "ObjectEditor" if game.name.lower() == "war3.exe"
                  else self.session.work_dir / "tested_maps")
        output = folder / f"Balance{uuid.uuid4().hex[:8]}.w3x"
        self.db.commit()
        task = _BalanceMapTask(self.session, teams, distance, output, executable, self.app_settings)
        task.signals.finished.connect(self._on_test_map_saved)
        self._save_task = task
        self._set_busy_ui(True)
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.status.showMessage(tr("Сборка арены для теста баланса…"))
        self._data_pool.start(task)

    def _test_map(self):
        if self.session is None:
            QMessageBox.information(self, tr("Тест карты"), tr("Сначала откройте карту."))
            return
        if self._save_task is not None or self._open_task is not None or self._file_import_busy():
            QMessageBox.information(self, tr("Тест карты"), tr("Дождитесь завершения текущей операции."))
            return
        triggers = self._tool_windows.get("triggers")
        if triggers is not None and triggers.is_compiling:
            self.status.showMessage(tr("Дождитесь завершения компиляции триггеров."), 5000)
            return
        if triggers is not None and triggers.has_unpublished_edits():
            self._raise_tool("triggers")
            if QMessageBox.question(triggers, tr("Тест карты"),
                    tr("Правки триггеров ещё не попали в карту. Запустить последнюю сохранённую версию?"),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
                return
        executable = self.app_settings.wc3_executable()
        if not executable:
            QMessageBox.warning(self, tr("Тест карты"),
                tr("Не найден Warcraft III.exe. Укажите его в настройках вместе с папкой игры."))
            return
        if sys.platform.startswith("linux") and not self.app_settings.wine_executable():
            QMessageBox.warning(self, tr("Тест карты"),
                tr("Для запуска Warcraft III в Linux не найден Wine. Установите wine/wine64 "
                   "или укажите путь к нему в настройках."))
            return
        terrain_editor = self._tool_windows.get("terrain")
        if terrain_editor is not None and not terrain_editor.save():
            # The test archive is built from the session's extracted files;
            # apply the live terrain editor state before taking that snapshot.
            return
        self._flush_notes()
        if self.db is not None:
            self.db.commit()
        game_dir = Path(executable).resolve().parent
        classic = Path(executable).name.lower() == "war3.exe"
        test_dir = (game_dir / "Maps" / "Test" / "ObjectEditor"
                    if classic else self.session.work_dir / "tested_maps")
        try:
            test_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            QMessageBox.critical(self, tr("Тест карты"), str(exc))
            return
        suffix = self.session.map_path.suffix
        if classic:
            # Keep the argument short and ASCII even when the map name is not.
            out_path = test_dir / f"OE{uuid.uuid4().hex[:8]}{suffix.lower()}"
        else:
            stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            out_path = test_dir / f"{self.session.map_path.stem}_test_{stamp}{suffix}"
        language = QSettings("wc3tools", "map_editor").value("trigger/language", "vjass", type=str)
        compilers = {kind: self.app_settings.trigger_compiler_path(kind)
                     for kind in ("jass", "cjass")}
        compiler_args = {kind: self.app_settings.trigger_compiler_args(kind)
                         for kind in ("jass", "cjass")}
        task = _TestMapTask(
            self.session, out_path, executable, language, compilers, compiler_args,
            {name: self.app_settings.trigger_script_path(name)
             for name in ("common", "blizzard")},
            self.app_settings.trigger_data(self.session.work_dir))
        task.signals.finished.connect(self._on_test_map_saved)
        self._save_task = task
        self._set_busy_ui(True)
        self.progress.setVisible(True); self.progress.setRange(0, 0)
        self.status.showMessage(tr("Сборка тестовой копии карты..."))
        self._data_pool.start(task)

    def _on_test_map_saved(self, result, error):
        self._save_task = None
        self._set_busy_ui(False)
        self.progress.setVisible(False)
        if error is not None:
            if isinstance(error, _TestMapCompileError):
                QMessageBox.warning(self, tr("Ошибки компиляции триггеров"),
                    tr("Карта не загружена. Исправьте ошибки компиляции и повторите тестирование.\n\n{error}",
                       error=str(error)))
            else:
                QMessageBox.critical(self, tr("Тест карты"), f"Не удалось собрать копию карты:\n{error}")
            self.status.showMessage(tr("Не удалось подготовить тестовую карту"))
            return
        archive, executable = result
        game_dir = Path(executable).resolve().parent
        if sys.platform.startswith("linux"):
            wine = self.app_settings.wine_executable()
            program, args, cwd = _wine_test_launch(executable, archive)
            started = QProcess.startDetached(wine, [program, *args[1:]], cwd)
        elif Path(executable).name.lower() == "war3.exe":
            relative_path = Path(archive).relative_to(game_dir)
            process = QProcess(self)
            process.setProgram(executable)
            process.setWorkingDirectory(str(game_dir))
            # Classic expects the map argument first, as in the World Editor command.
            process.setNativeArguments(f'-loadfile "{relative_path}" -window')
            try:
                started = process.startDetached()
            finally:
                process.deleteLater()
        else:
            started = QProcess.startDetached(
                executable, ["-launch", "-loadfile", str(archive)], str(game_dir))
        # PySide can return a bool for the instance overload and (ok, pid)
        # for the static overload. A failed (False, 0) tuple is still truthy.
        ok = started[0] if isinstance(started, tuple) else started
        if not ok:
            QMessageBox.critical(self, tr("Тест карты"), f"Не удалось запустить Warcraft III:\n{executable}")
            self.status.showMessage(tr("Не удалось запустить Warcraft III"))
            return
        self.status.showMessage(f"Warcraft III запущен · {archive}", 8000)

    def _autosave_if_needed(self):
        if (not self.app_settings.autosave_enabled() or not self._dirty
                or self.session is None or self.db is None
                or self._save_task is not None or self._open_task is not None
                or "triggers" in self._tool_windows or self._file_import_busy()):
            return
        try:
            self._flush_notes()
            self.db.commit()
            task = _MapSaveTask(
                self.session, in_place=True, out_path=None,
                only={"w3i", "w3u", "w3t", "w3b", "w3d", "w3a", "w3h", "w3q"},
                offer_save_as=True, is_autosave=True)
            task.signals.finished.connect(self._on_map_save_finished)
            self._save_task = task
            self._save_callback = None
            self._set_busy_ui(True)
            self.status.showMessage(tr("Автосохранение карты..."))
            self.progress.setVisible(True)
            self.progress.setRange(0, 0)
            self._data_pool.start(task)
        except Exception as exc:
            self.status.showMessage(f"Ошибка автосохранения: {exc}")

    def _set_busy_ui(self, busy: bool):
        central = self.centralWidget()
        if central is not None:
            central.setEnabled(not busy)
        self.menuBar().setEnabled(not busy)
        for toolbar in self.findChildren(QToolBar):
            toolbar.setEnabled(not busy)
        for dock in self.findChildren(QDockWidget):
            dock.setEnabled(not busy)
        for dialog in self._tool_windows.values():
            dialog.setEnabled(not busy)

    def _reopen_object_db(self):
        if self.session is None:
            return None
        self.db = ObjectDB(self.session.db_path)
        self.db.connect()
        self.field_model.set_db(self.db)
        if self._delegate is not None:
            self._delegate._db = self.db
        self.filter_widget.set_db(self.db)
        return self.db

    def _on_map_save_finished(self, result, error):
        task = self._save_task
        task = self._save_task
        self._save_task = None
        callback = self._save_callback
        self._save_callback = None
        self._set_busy_ui(False)
        self.progress.setVisible(False)
        if error is not None:
            import traceback
            traceback.print_exception(type(error), error, error.__traceback__)
            if (task is not None and task.in_place and task.offer_save_as):
                prompt = QMessageBox(self)
                prompt.setIcon(QMessageBox.Icon.Warning)
                prompt.setWindowTitle(tr("Не удалось сохранить исходную карту"))
                prompt.setText(
                    tr("Не удалось безопасно проверить или заменить исходный MPQ. "
                       "Изменения остались в открытой сессии; исходный файл не заменён.")
                    + "\n\n" + str(error))
                prompt.setInformativeText(tr("Сохранить текущую работу в отдельный файл?"))
                save_as_button = prompt.addButton(
                    tr("Сохранить как…"), QMessageBox.ButtonRole.AcceptRole)
                prompt.addButton(QMessageBox.StandardButton.Cancel)
                prompt.exec()
                self.status.showMessage(tr("Ошибка сохранения исходной карты"))
                if prompt.clickedButton() is save_as_button:
                    self.save_map(True, on_saved=callback)
                elif task.is_autosave and hasattr(self, "_autosave_timer"):
                    self._autosave_timer.stop()
                    self.status.showMessage(
                        tr("Автосохранение приостановлено после конфликта MPQ"))
                return
            QMessageBox.critical(self, tr("Ошибка сохранения"), str(error))
            self.status.showMessage(tr("Ошибка сохранения"))
            return
        if task is not None and task.adopt_out_path and self.session is not None:
            try:
                self.session.adopt_saved_path(result)
                self.settings.setValue("last_path", str(self.session.map_path))
            except OSError as exc:
                QMessageBox.warning(
                    self, tr("Сохранено с предупреждением"),
                    tr("Карта сохранена, но не удалось обновить путь активной сессии: ")
                    + str(exc))
        if task is not None and task.adopt_out_path and self.session is not None:
            try:
                self.session.adopt_saved_path(result)
                self.settings.setValue("last_path", str(self.session.map_path))
            except OSError as exc:
                QMessageBox.warning(
                    self, tr("Сохранено с предупреждением"),
                    tr("Карта сохранена, но не удалось обновить путь активной сессии: ")
                    + str(exc))
        self._dirty = False
        self._update_title()
        self.status.showMessage(f"Сохранено: {result}")
        if callback is not None:
            callback()

    def _create_system_map_mix(self):
        if self.session is None:
            QMessageBox.information(self, tr("MIX"), tr("Сначала откройте карту."))
            return
        if self._save_task is not None or self._open_task is not None:
            QMessageBox.information(
                self, tr("MIX"), tr("Дождитесь завершения текущей операции."))
            return
        trigger = self._tool_windows.get("triggers")
        if trigger is not None and trigger.is_compiling:
            QMessageBox.information(
                self, tr("MIX"), tr("Дождитесь завершения компиляции триггеров."))
            return
        terrain_editor = self._tool_windows.get("terrain")
        if terrain_editor is not None and not terrain_editor.save():
            return

        source = self.session.map_path
        default_map = source.with_name(source.stem + "_system" + source.suffix)
        map_out, _ = QFileDialog.getSaveFileName(
            self, tr("Сохранить системную карту"), str(default_map),
            tr("Карты Warcraft III (*.w3x *.w3m)"))
        if not map_out:
            return
        default_mix = Path(map_out).with_suffix(".mix")
        mix_out, _ = QFileDialog.getSaveFileName(
            self, tr("Сохранить MIX с файлами карты"), str(default_mix),
            tr("MIX контейнер (*.mix)"))
        if not mix_out:
            return
        map_out_path, mix_out_path = Path(map_out).resolve(), Path(mix_out).resolve()
        if (map_out_path == source or mix_out_path == source
                or map_out_path == mix_out_path):
            QMessageBox.warning(
                self, tr("MIX"),
                tr("Выходные файлы должны иметь разные пути и не совпадать с исходной картой."))
            return
        if map_out_path.exists() or mix_out_path.exists():
            QMessageBox.warning(
                self, tr("MIX"),
                tr("Файл назначения уже существует. Выберите новые имена, чтобы сохранить его."))
            return

        template = Path(__file__).resolve().parent / "advanced.mix"
        if not template.is_file():
            selected, _ = QFileDialog.getOpenFileName(
                self, tr("Выбрать шаблон MIX"), str(source.parent),
                tr("MIX контейнер (*.mix)"))
            if not selected:
                return
            template = Path(selected)

        self._flush_notes()
        if self.db is not None:
            self.db.commit()
        task = _MapSplitTask(self.session, map_out_path, mix_out_path, template)
        task.signals.finished.connect(self._on_system_map_mix_finished)
        self._save_task = task
        self._set_busy_ui(True)
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.status.showMessage(tr("Сборка системной карты и MIX..."))
        self._data_pool.start(task)

    def _on_system_map_mix_finished(self, result, error):
        self._save_task = None
        self._set_busy_ui(False)
        self.progress.setVisible(False)
        if error is not None:
            QMessageBox.critical(
                self, tr("Сборка MIX"),
                tr("Не удалось создать системную карту и MIX:\n{error}", error=error))
            self.status.showMessage(tr("Не удалось собрать карту и MIX"))
            return
        map_out, mix_out = result
        QMessageBox.information(
            self, tr("Сборка MIX"),
            tr("Готово. Системная карта: {map}\nMIX с файлами карты: {mix}",
               map=map_out, mix=mix_out))
        self.status.showMessage(tr("Созданы системная карта и MIX"))
    
    def _open_mdx_extractor(self):
        if self._raise_tool("mdx"):
            return
        class MdxDialog(QDialog):
            def __init__(self, parent=None):
                super().__init__(parent)
                self.setWindowTitle("Распаковка MDX и настройка текстур")
                self.resize(860, 760)
                layout = QVBoxLayout(self)
                
                self.src_edit = QLineEdit()
                self.src_btn = QPushButton(tr("Обзор..."))
                self.dst_edit = QLineEdit()
                self.dst_btn = QPushButton(tr("Обзор..."))
                
                row1 = QHBoxLayout()
                row1.addWidget(QLabel("Исходник (папка с архивами):"))
                row1.addWidget(self.src_edit, 1)
                row1.addWidget(self.src_btn)
                
                row2 = QHBoxLayout()
                row2.addWidget(QLabel("Куда распаковать:"))
                row2.addWidget(self.dst_edit, 1)
                row2.addWidget(self.dst_btn)
                
                self.log = QTextEdit()
                self.log.setReadOnly(True)
                self.log.setStyleSheet("background-color: #1e1e1e; color: #ddd; font-family: monospace;")
                
                self.btn_run = QPushButton("Запустить")
                self.btn_run.setStyleSheet("background-color: #2d6cdf; color: white; font-weight: bold; padding: 6px;")
                self.pool = QThreadPool(self)
                self.pool.setMaxThreadCount(1)
                self.job = None
                
                layout.addLayout(row1)
                layout.addLayout(row2)
                self.settings = QSettings("wc3tools", "map_editor")
                self.texture_edit = QLineEdit(self.settings.value("mdx/texture_dir", "Textures", type=str))
                self.texture_edit.setPlaceholderText(r"Например, Models\Units\Skins")
                folders = QHBoxLayout()
                folders.addWidget(QLabel("Папка текстур внутри карты"))
                folders.addWidget(self.texture_edit, 1)
                layout.addLayout(folders)
                layout.addWidget(QLabel("Путь задаётся от папки распаковки. Точка означает корень. "
                                        "Иконки сохраняются в ReplaceableTextures."))
                self.rules_edit = QPlainTextEdit()
                self.rules_edit.setMaximumHeight(82)
                self.rules_edit.setPlaceholderText("Orc*.blp = Units\\Orcs\\Skins\nHuman*.blp = Units\\Human\\Skins")
                self.rules_edit.setPlainText(self.settings.value("mdx/texture_rules", "", type=str))
                layout.addWidget(QLabel("Дополнительные папки по имени BLP (необязательно, по одному правилу в строке)"))
                layout.addWidget(self.rules_edit)
                from ui.resource_options import ResourcePanel
                from PySide6.QtWidgets import QTabWidget, QScrollArea
                self.resource_panel = ResourcePanel()
                self.resource_panel.analyze.clicked.connect(lambda: self._run(analyze=True))
                scroll = QScrollArea()
                scroll.setWidgetResizable(True)
                scroll.setWidget(self.resource_panel)
                self.tabs = QTabWidget()
                self.tabs.addTab(scroll, tr("Модели и текстуры"))
                self.tabs.addTab(self.log, tr("Журнал"))
                layout.addWidget(self.tabs, 1)
                layout.addWidget(self.btn_run)
                
                self.src_btn.clicked.connect(self._pick_src)
                self.dst_btn.clicked.connect(self._pick_dst)
                self.btn_run.clicked.connect(self._run)
                
            def _pick_src(self):
                p = QFileDialog.getExistingDirectory(self, "Исходная папка")
                if p: self.src_edit.setText(p)
                
            def _pick_dst(self):
                p = QFileDialog.getExistingDirectory(self, "Куда распаковать")
                if p: self.dst_edit.setText(p)
                
            def _log(self, text):
                self.log.append(text)

            def _finished(self, error):
                self.job = None
                self.btn_run.setEnabled(True)
                self.resource_panel.analyze.setEnabled(True)
                if error is not None:
                    QMessageBox.critical(self, "Ошибка распаковки", str(error))
                
            def _run(self, checked=False, *, analyze=False):
                from dataclasses import replace
                src = self.src_edit.text().strip()
                dst = self.dst_edit.text().strip()
                if analyze and src and not dst:
                    dst = str(Path(src) / ".mdx-analysis")
                if not src or not dst:
                    QMessageBox.warning(self, tr("Ошибка"), "Укажите папки")
                    return
                if not os.path.isdir(src):
                    QMessageBox.warning(self, tr("Ошибка"), "Исходная папка не найдена")
                    return
                rules = self.rules_edit.toPlainText()
                try:
                    folder = texture_directory(self.texture_edit.text())
                    texture_rules(rules)
                except ValueError as exc:
                    QMessageBox.warning(self, "Папки текстур", str(exc))
                    return
                self.settings.setValue("mdx/texture_dir", folder)
                self.settings.setValue("mdx/texture_rules", rules)
                self.btn_run.setEnabled(False)
                self.resource_panel.analyze.setEnabled(False)
                self.log.clear()
                self.tabs.setCurrentIndex(1)
                options = self.resource_panel.options()
                if analyze:
                    options = replace(options, report=True)
                self.job = _MdxTask(src, dst, folder, rules, options, analyze)
                self.job.signals.analyzed.connect(self.resource_panel.show_analysis)
                self.job.signals.log.connect(self._log)
                self.job.signals.finished.connect(self._finished)
                self.pool.start(self.job)
                
        dlg = MdxDialog(self)
        self._show_tool("mdx", dlg)

    # ═══ меню / действия ═════════════════════════════════

    def _file_import_busy(self):
        dialog = self._tool_windows.get("files")
        if dialog is not None and dialog.is_importing:
            self.status.showMessage("Дождитесь завершения операции с файлами карты.", 5000)
            return True
        return False

    def _open_voice_studio(self):
        if self._raise_tool("voice"):
            return
        self._show_tool("voice", self._make_voice_studio())

    def _open_dialogues(self):
        self._open_voice_studio()
        self._tool_windows["voice"].open_dialogue(workspace=True)

    def _open_director(self, tab):
        from ui.director import Director
        if not self._raise_tool("director"):
            self._show_tool("director", Director(self))
        self._tool_windows["director"].tabs.setCurrentIndex(tab)

    def _open_scene(self):
        from ui.director import Cast
        if self.session is None:
            QMessageBox.information(self, tr("Катсцены"), tr("Сначала откройте карту."))
            return
        current = self._tool_windows.get("voice")
        studio = current or self._make_voice_studio()
        studio.player.stop()
        studio.sample_player.stop()
        cast = Cast(studio)
        cast.exec()
        cast.deleteLater()
        if getattr(studio, "goto_trigger", False):
            studio.goto_trigger = False
            self._open_trigger_editor()
            self.status.showMessage("Выберите пустую строку в функции действий после local и нажмите «Действия → Вставить катсцену».", 12000)
        if current is None:
            studio.deleteLater()

    def _make_voice_studio(self):
        from ui.voice_studio import VoiceStudio
        from core.voice_studio import import_take

        session = self.session

        def apply_assets(operation, *args, **kwargs):
            if (self.session is not session or session is None or self._open_task is not None
                    or self._save_task is not None or self._file_import_busy()):
                raise ValueError("Дождитесь завершения операций с картой.")
            name = operation(session, *args, **kwargs)
            self.session._asset_revision = getattr(self.session, "_asset_revision", 0) + 1
            self._dirty = True
            self._update_title()
            self._refresh_warmed_assets()
            return name

        def add_to_map(path, **kwargs):
            return apply_assets(import_take, path, **kwargs)

        dialog = VoiceStudio(self, add_to_map if session else None,
                             session=session, apply_assets=apply_assets if session else None)
        dialog.object_db = self.db
        dialog.game_icons = self.icons or IconCache(
            dialog.root / "game-icons", self._asset_archives())
        dialog.terrain_archives = self._terrain_archives(session) if session else None
        return dialog

    def _open_files(self):
        if self.session is None or self._raise_tool("files"):
            return
        dlg = FileBrowserDialog(self.session.extracted_dir, self, map_path=self.session.map_path,
                                can_import=lambda: self._save_task is None and self._open_task is None)

        def files_changed():
            self.session._asset_revision = getattr(self.session, "_asset_revision", 0) + 1
            self.session._terrain_preloaded = None
            self._dirty = True
            self._update_title()

        def assets_changed(changes):
            self.session.register_imports(changes.added, changes.removed)
            files_changed()
            self._refresh_warmed_assets()

        dlg.assets_changed.connect(assets_changed)

        def finished(_result):
            if not dlg.modified:
                return
            files_changed()
            self.icons = IconCache(
                self.session.extracted_dir,
                self._asset_archives())
            self.icons.signals.loaded.connect(self._on_icon_loaded)
            self.act_balance.setIcon(self.icons.get("ReplaceableTextures/CommandButtons/BTNBattleRoar.blp"))
            self.tree_model.set_icon_cache(self.icons)
            self._reload_tree()
            self._reload_field_table()

        self._show_tool("files", dlg, finished)

    def _open_jass_viewer(self):
        if self._raise_tool("jass-viewer"):
            return
        if self.session is None or self.db is None:
            QMessageBox.information(self, tr("Просмотр JASS"), tr("Сначала откройте карту."))
            return
        path = self.session.extracted_dir / "war3map.j"
        if not path.is_file():
            QMessageBox.information(self, tr("Просмотр JASS"),
                                    "В карте не найден файл war3map.j.")
            return
        self._show_tool("jass-viewer", JassViewerDialog(path, self.db, self._navigate_to_object, self))

    def _open_relationship_graph(self):
        if self.db is None:
            QMessageBox.information(self, tr("Карта связей"), tr("Сначала откройте карту."))
            return
        if self._graph_dialog is not None:
            self._graph_dialog.set_start(self._selection)
            self._graph_dialog.raise_()
            self._graph_dialog.activateWindow()
            return
        start = self._selection
        self._graph_dialog = RelationshipGraphDialog(
            self.db, self.icons, start, self._navigate_to_object, self)
        self._show_tool("graph", self._graph_dialog,
                        lambda _result: setattr(self, "_graph_dialog", None))

    def _start_trigger_save(self, dialog, project, edits, output):
        if (self.session is None or self.session.extracted_dir.resolve() != dialog.map_root
                or self._save_task is not None or self._open_task is not None or self._file_import_busy()):
            raise RuntimeError(tr("Карта недоступна для записи. Дождитесь завершения текущей операции."))
        task = _TriggerSaveTask(self.session, dialog, project, edits, output)
        task.signals.finished.connect(self._on_triggers_saved)
        self._save_task = task
        self._set_busy_ui(True)
        self.progress.setRange(0, 0)
        self.progress.setVisible(True)
        self.status.showMessage(tr("Запись триггеров в карту…"))
        self._data_pool.start(task)
        return task

    def _on_triggers_saved(self, changed, error):
        task = self._save_task
        self._save_task = None
        self.progress.setVisible(False)
        self._set_busy_ui(False)
        self.status.clearMessage()
        if error is None and self.session is task.session:
            self.session.api_report = audit(self.session.extracted_dir, task.dialog.trigger_data)
            self.act_api_report.setText(self.session.api_report.summary + "…")
        task.dialog.finish_trigger_save(changed, error)

    def _show_api_report(self):
        if self.session is None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("Библиотеки TriggerAPI · открытая карта"))
        layout = QVBoxLayout(dialog)
        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setPlainText(self.session.api_report.text())
        layout.addWidget(view)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.resize(620, 460)
        dialog.exec()

    def _open_trigger_editor(self):
        if self._raise_tool("triggers"):
            return
        if self.session is None or self.db is None:
            QMessageBox.information(self, tr("Редактор скриптов"), tr("Сначала откройте карту."))
            return
        script = self.session.extracted_dir / "war3map.j"
        trigger_data, catalogue = self.app_settings.trigger_catalogue(self.session.work_dir)
        dialog = TriggerEditorDialog(
            script,
            {"jass": self.app_settings.trigger_compiler_path("jass"),
             "cjass": self.app_settings.trigger_compiler_path("cjass")},
            {"jass": self.app_settings.trigger_compiler_args("jass"),
             "cjass": self.app_settings.trigger_compiler_args("cjass")},
            {"common": self.app_settings.trigger_script_path("common"),
             "blizzard": self.app_settings.trigger_script_path("blizzard")},
            self.session.extracted_dir,
            self, trigger_data=trigger_data, catalogue=catalogue,
            object_db=self.db, work_dir=self.session.work_dir, save_handler=self._start_trigger_save)
        dialog.save_finished.connect(lambda changed: self._trigger_editor_saved(dialog, changed))
        def finished(result):
            if result == QDialog.Accepted:
                # This commit did not save any pending object or terrain edits.
                self._update_title()
                self.status.showMessage(tr("Триггеры и игровой скрипт сохранены в карте")
                                        if dialog.modified else tr("Изменений в триггерах нет"), 5000)
            if dialog.object_target:
                self._navigate_to_object(*dialog.object_target)

        self._show_tool("triggers", dialog, finished)

    def _trigger_editor_saved(self, dialog, changed):
        self._update_title()
        if dialog._saved_without_compile:
            message = tr("Триггеры сохранены; игровой war3map.j оставлен прежним из-за ошибок компиляции.")
        else:
            message = tr("Триггеры и игровой скрипт сохранены в карте") if changed else tr("Изменений в триггерах нет")
        self.status.showMessage(message, 5000)

    def _open_jass_sources(self):
        if self._raise_tool("jass-sources"):
            return
        if self.session is None or self.db is None:
            QMessageBox.information(self, tr("JASS-исходники"), tr("Сначала откройте карту."))
            return
        dialog = JassSourcesDialog(self.session.extracted_dir, self)
        def finished(result):
            if result != QDialog.Accepted or not dialog.modified:
                return
            self._dirty = True
            self._update_title()
            self.status.showMessage(
                "JASS-импорты обновлены. Для vJASS потребуется компиляция JassHelper.", 6000)

        self._show_tool("jass-sources", dialog, finished)

    def _open_folders(self):
        if self._raise_tool("folders"):
            return
        if self.db is None or not self._selection:
            QMessageBox.information(
                self, tr("Папки"), tr("Сначала выберите объект любого типа."))
            return
        dialog = FolderManagerDialog(self.db, self._selection[0], self)

        def finished(_result):
            self._dirty = True
            self._update_title()
            self._reload_tree()

        self._show_tool("folders", dialog, finished)

    def _open_terrain(self):
        if self._raise_tool("terrain"):
            return
        if self.session is None or self.db is None:
            QMessageBox.information(self, tr("Ландшафт"), tr("Сначала откройте карту."))
            return
        if self._save_task is not None or self._open_task is not None:
            QMessageBox.information(self, tr("Ландшафт"), tr("Дождитесь завершения текущей операции."))
            return
        if self._terrain_open_task is not None:
            if self._terrain_progress_dialog is not None:
                self._terrain_progress_dialog.show()
                self._terrain_progress_dialog.raise_()
            return
        prepared = getattr(self.session, "_terrain_preloaded", None)
        if isinstance(prepared, dict) and "terrain" in prepared:
            self._show_terrain_editor()
            return
        self._terrain_progress_dialog = QDialog(self)
        self._terrain_progress_dialog.setWindowTitle(tr("Загрузка ландшафта"))
        self._terrain_progress_dialog.setWindowModality(Qt.WindowModality.WindowModal)
        self._terrain_progress_dialog.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        progress_layout = QVBoxLayout(self._terrain_progress_dialog)
        self._terrain_progress_label = QLabel("Чтение файлов ландшафта карты…")
        self._terrain_progress_label.setWordWrap(True)
        self._terrain_progress_bar = QProgressBar()
        self._terrain_progress_bar.setRange(0, 100)
        self._terrain_progress_bar.setValue(0)
        progress_layout.addWidget(self._terrain_progress_label)
        progress_layout.addWidget(self._terrain_progress_bar)
        self._terrain_progress_dialog.resize(430, 110)
        self._terrain_progress_dialog.show()
        if self._terrain_preload_session is self.session:
            self._terrain_open_task = self._terrain_preload_task
            self._terrain_preload_task.signals.progress.connect(self._on_terrain_open_progress)
            return
        task = _TerrainPreloadTask(self.session, self._terrain_archives())
        task.signals.progress.connect(self._on_terrain_open_progress)
        task.signals.finished.connect(self._on_terrain_open_prepared)
        self._terrain_open_task = task
        self._terrain_preload_pool.start(task)

    def _on_terrain_open_progress(self, session, message, value):
        if session is not self.session or self._terrain_progress_dialog is None:
            return
        self._terrain_progress_label.setText(message)
        self._terrain_progress_bar.setValue(value)

    def _on_terrain_open_prepared(self, session, result):
        self._terrain_open_task = None
        if self._terrain_progress_dialog is not None:
            self._terrain_progress_dialog.close()
            self._terrain_progress_dialog.deleteLater()
            self._terrain_progress_dialog = None
            self._terrain_progress_label = None
            self._terrain_progress_bar = None
        if session is not self.session:
            return
        if isinstance(result, Exception):
            QMessageBox.critical(self, tr("Ландшафт"),
                                 tr("Не удалось подготовить ландшафт карты:\n{error}", error=result))
            return
        if result["asset_revision"] != getattr(session, "_asset_revision", 0):
            self._open_terrain()
            return
        session._terrain_preloaded = result
        self._show_terrain_editor()

    def _open_regions(self):
        terrain = self._tool_windows.get("terrain")
        if terrain is not None:
            terrain.open_regions()
            return
        if self.session is None or self.db is None:
            self._open_terrain()
            return
        if self._save_task is not None or self._open_task is not None:
            self._open_terrain()
            return
        self._open_regions_after_terrain = True
        self._open_terrain()

    def _open_regions(self):
        terrain = self._tool_windows.get("terrain")
        if terrain is not None:
            terrain.open_regions()
            return
        if self.session is None or self.db is None:
            self._open_terrain()
            return
        if self._save_task is not None or self._open_task is not None:
            self._open_terrain()
            return
        self._open_regions_after_terrain = True
        self._open_terrain()

    def _show_terrain_editor(self):
        if self.session is None or self.db is None:
            return
        if self._terrain_build_pending:
            if self._terrain_build_dialog is not None:
                self._terrain_build_dialog.raise_()
            return
        self._terrain_build_pending = True
        build_session = self.session
        progress = QDialog(self)
        progress.setWindowTitle(tr("Загрузка ландшафта"))
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        layout = QVBoxLayout(progress)
        layout.addWidget(QLabel(tr("Создание редактора ландшафта…"), progress))
        bar = QProgressBar(progress)
        bar.setRange(0, 0)
        layout.addWidget(bar)
        progress.resize(390, 90)
        self._terrain_build_dialog = progress
        progress.show()
        # Let Qt paint the progress window before constructing the editor and
        # initializing its WebEngine view on the GUI thread.
        QTimer.singleShot(0, lambda: self._construct_terrain_editor(build_session))

    def _construct_terrain_editor(self, build_session):
        progress, self._terrain_build_dialog = self._terrain_build_dialog, None
        self._terrain_build_pending = False
        if build_session is not self.session or self.db is None:
            if progress is not None:
                progress.close()
                progress.deleteLater()
            return
        try:
            from ui.terrain_editor import TerrainEditorDialog
            dialog = TerrainEditorDialog(
                self.session, self.db, self._terrain_archives(), self, icon_cache=self.icons)
        except Exception as exc:
            if progress is not None:
                progress.close()
                progress.deleteLater()
            QMessageBox.critical(self, tr("Ландшафт"), str(exc))
            return

        def applied():
            self._dirty = True
            self._update_title()

        dialog.changesApplied.connect(applied)
        dialog.variantsCreated.connect(self._safe_reload_tree)
        self._show_tool("terrain", dialog)
        if progress is not None:
            progress.close()
            progress.deleteLater()
        if self._open_regions_after_terrain:
            self._open_regions_after_terrain = False
            QTimer.singleShot(0, dialog.open_regions)

    def _terrain_archives(self, session=None):
        archives = self._asset_archives()
        if not archives:
            fallback = Path(r"D:\Games\Warcraft III")
            archives = [str(fallback / name) for name in
                        ("war3xlocal.mpq", "war3local.mpq", "war3patch.mpq",
                         "war3x.mpq", "war3.mpq")
                        if (fallback / name).is_file()]
        game_roots = dict.fromkeys(Path(archive).parent for archive in archives)
        mixes = []
        map_archives = []
        current = session or self.session
        if current is not None:
            source = Path(getattr(current, "_source_snapshot", current.map_path))
            if source.is_file():
                map_archives.append(source)
            companion = Path(current.map_path).with_suffix(".mix")
            if companion.is_file():
                mixes.append(companion)
        for root in game_roots:
            mixes.extend(sorted(root.glob("*.mix"), key=lambda path: path.name.casefold()))
        return list(dict.fromkeys([*map(str, map_archives), *map(str, mixes), *archives]))

    def _start_terrain_preload(self, session):
        self._terrain_preload_session = session
        self.status.showMessage("Подготовка ландшафта в фоне…")
        task = _TerrainPreloadTask(session, self._terrain_archives(session))
        self._terrain_preload_task = task
        task.signals.finished.connect(self._on_terrain_preloaded)
        self._terrain_preload_pool.start(task)

    def _start_asset_warmup(self):
        self._stop_asset_warmup()
        if self.session is not None and self.icons is not None:
            self._asset_warmup = AssetWarmup(self.icons.assets, self.session.db_path)
            self._asset_warmup_pool.start(self._asset_warmup)

    def _stop_asset_warmup(self):
        if self._asset_warmup is not None:
            self._asset_warmup.stop.set()
            self._asset_warmup = None
        self._asset_warmup_pool.clear()

    def _refresh_warmed_assets(self):
        if self.session is not None:
            invalidate_shared_assets(self.session.extracted_dir)
            self._start_asset_warmup()

    def _on_terrain_preloaded(self, session, result):
        if session is not self.session:
            return
        self._terrain_preload_session = None
        if self._terrain_open_task is self._terrain_preload_task:
            self._on_terrain_open_prepared(session, result)
            return
        if isinstance(result, Exception):
            self.status.showMessage(f"Не удалось предзагрузить ландшафт: {result}", 7000)
            return
        if result["asset_revision"] != getattr(session, "_asset_revision", 0):
            return
        session._terrain_preloaded = result
        self.status.showMessage("Ландшафт подготовлен в фоне", 5000)

    def _open_map_info(self):
        if self.db is None or self._raise_tool("map-info"):
            return
        try:
            dlg = MapInfoEditor(self.db, self, session=self.session)
        except Exception as e:
            import traceback
            traceback.print_exc()
            QMessageBox.critical(
                self, tr("Ошибка"),
                f"Не удалось открыть свойства карты:\n"
                f"{type(e).__name__}: {e}")
            return
        def finished(result):
            if result == QDialog.Accepted:
                self._dirty = True
                self._update_title()
                browser = self._tool_windows.get("files")
                if browser is not None:
                    browser._refresh_folder_sizes()

        self._show_tool("map-info", dlg, finished)

    def _open_scenario(self):
        if self.db is None or self.session is None or self._raise_tool("scenario"):
            return
        from ui.scenario_editor import ScenarioEditor

        def can_apply():
            trigger = self._tool_windows.get("triggers")
            return (self._save_task is None and self._open_task is None and not self._file_import_busy()
                    and not (trigger and trigger.is_compiling))

        try:
            dialog = ScenarioEditor(self.db, self.session.extracted_dir, self,
                                    can_apply=can_apply,
                                    write_files=self.session.write_map_files)
        except (OSError, ValueError, sqlite3.Error) as error:
            QMessageBox.warning(self, tr("Свойства сценария"), str(error))
            return

        def finished(result):
            if result == QDialog.Accepted:
                self._dirty = True
                self._update_title()

                trigger = self._tool_windows.get("triggers")
                if dialog.script_change and trigger is not None:
                    trigger.refresh_scenario(*dialog.script_change)
                terrain = self._tool_windows.get("terrain")
                if terrain is not None:
                    if dialog.script_change and terrain.script == dialog.script_change[0]:
                        terrain.script = dialog.script_change[1]
                    terrain.refresh_players()

        self._show_tool("scenario", dialog, finished)

    def _open_game_editor(self, key):
        if self.db is None or self.session is None:
            QMessageBox.information(self, tr("Карта"), tr("Сначала откройте карту."))
            return
        if self._raise_tool(key):
            return

        def can_apply():
            trigger = self._tool_windows.get("triggers")
            return (self._save_task is None and self._open_task is None and not self._file_import_busy()
                    and not (key == "item-tables" and trigger is not None and trigger.is_compiling))

        try:
            if key == "item-tables":
                from ui.item_tables import ItemTablesEditor
                dialog = ItemTablesEditor(self.db, self.session, self, can_apply=can_apply)
            else:
                from ui.game_settings import GameSettingsEditor
                assets = shared_assets(None, self._asset_archives())
                dialog = GameSettingsEditor(self.db, self.session, key, assets, self, can_apply=can_apply)
        except (OSError, ValueError, RuntimeError, struct.error, sqlite3.Error) as error:
            QMessageBox.warning(self, tr("Карта"), str(error))
            return

        def finished(result):
            if result == QDialog.Accepted and dialog.changed:
                self._dirty = True
                self._update_title()

        self._show_tool(key, dialog, finished)

    def _open_import(self):
        if self.db is None or not self._close_tool_windows():
            return
        dlg = ImportDialog(
            self.db,
            target_session=self.session,
            default_strategy=self.app_settings.default_import_strategy(),
            parent=self)
        dlg.setWindowFlags(Qt.Window | Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)
        if dlg.exec() == QDialog.Accepted:
            self._dirty = True
            self._update_title()
            self._reload_tree()
            self._reload_field_table()
          
    def _open_settings(self):
        if not self._raise_tool("settings"):
            self._show_tool("settings", SettingsDialog(self.app_settings, self))

    def _reload_from_template(self):
        if self.session is None:
            return
        if QMessageBox.question(
                self, tr("Перезалить SLK из шаблона"),
                "Все текущие правки в metadata и SLK-таблицах будут "
                "потеряны.\nПродолжить?") != QMessageBox.Yes:
            return
        try:
            ok = self.session.reload_from_template()
            if self.db is not None:
                self.db.close()
                self.db = ObjectDB(self.session.db_path)
                self.db.connect()
                self.filter_widget.set_db(self.db)
                self.field_model.set_db(self.db)
            self._reload_tree()
            self._reload_field_table()
            if not ok:
                QMessageBox.warning(
                    self, "Не удалось",
                    "Шаблон wc3_metadata.db не найден или пуст.")
        except Exception as e:
            QMessageBox.critical(self, tr("Ошибка"), str(e))

    def _check_refs(self):
        if self.db is None:
            return
        if self._ref_check_task is not None:
            return
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.status.showMessage(tr("Проверяю ссылки в фоне..."))
        task = _RefCheckTask(self.db.db_path)
        task.signals.finished.connect(self._on_ref_check_finished)
        self._ref_check_task = task
        self._data_pool.start(task)

    def _on_ref_check_finished(self, total, error):
        self._ref_check_task = None
        self.progress.setVisible(False)
        if error is not None:
            self.status.showMessage(f"Ошибка проверки: {error}")
            QMessageBox.critical(self, tr("Проверка ссылок"), str(error))
            return
        self.status.showMessage(tr("Проверка ссылок завершена"))
        if not total:
            QMessageBox.information(self, tr("Проверка ссылок"),
                                    tr("Висячих ссылок не найдено."))
            return
        text = "\n".join(
            f"{kind}/{oid}: {fid} → {missing}"
            for kind, oid, fid, missing in total[:50])
        if len(total) > 50:
            text += f"\n... и ещё {len(total) - 50}"
        QMessageBox.warning(self, f"Висячих ссылок: {len(total)}", text)

    def _new_object(self):
        idx = self.tree.currentIndex()
        kind = None
        folder_path = None
        if idx.isValid():
            node = self.tree_model.node_from_index(idx)
            t = node.data.get("type")
            if t in ("kind", "section", "group"):
                kind = node.data.get("kind")
                folder_path = self._folder_for_drop_node(node)
            elif t == "object":
                kind = node.data["obj"].kind
        if not kind:
            kind = self._object_kind() or "unit"
        self._create_object_in_folder(kind, folder_path)

    def _create_object_in_folder(self, kind, folder_path):
        if self.db is None or self.session is None:
            return
        dlg = ObjectListPickerDialog(
            self.db, kinds=[kind], current_value="",
            work_dir=self.session.extracted_dir,
            parent=self, multi=False, icon_cache=self.icons, show_templates=True)
        if dlg.exec() != QDialog.Accepted:
            return
        base_id = (dlg.selected() or "").strip()
        if not base_id:
            return

        try:
            suggested = self.db.suggest_id(kind, prefix=base_id[:1].lower())
        except Exception:
            suggested = ""

        prompt = f"Новый ID для {kind} (4 символа)\n"
        prompt += "Для героя введите ID с заглавной буквы, например H000."
        if folder_path:
            prompt += f"\n\nПапка · {folder_path}"
        new_id, ok = QInputDialog.getText(self, tr("Новый объект"), prompt, text=suggested)
        if not ok or not new_id:
            return
        new_id = new_id.strip()
        okv, reason = self.db.validate_id(kind, new_id)
        if not okv:
            QMessageBox.warning(self, tr("Неверный ID"), reason)
            return
        if folder_path is None:
            folder, ok = QInputDialog.getText(
                self, tr("Папка (опционально)"),
                "folder_path (например: Авалон/Пехота):", text="")
            folder_path = folder if ok and folder else None
        try:
            self.db.create_object(kind, base_id, new_id, folder_path=folder_path)
        except Exception as e:
            QMessageBox.critical(self, tr("Ошибка"), str(e))
            return
        self._dirty = True
        self._update_title()
        self._selection = (kind, new_id)
        self._reload_tree()

    def _do_undo(self):
        if self.undo.undo():
            self._dirty = True
            self._update_title()
            self._reload_after_edit()
            self.status.showMessage(tr("Отменено"))

    def _do_redo(self):
        if self.undo.redo():
            self._dirty = True
            self._update_title()
            self._reload_after_edit()
            self.status.showMessage(tr("Повторено"))

    # ═══ копирование / вставка ═══════════════════════════

    def _update_clipboard_actions(self):
        has_sel = bool(self._selections)
        self.act_copy.setEnabled(has_sel)
        self.act_duplicate.setEnabled(has_sel)
        self.act_paste.setEnabled(bool(self._clipboard))
        any_custom = False
        if self.db is not None:
            for k, o in self._selections:
                r = self.db.get_object(k, o)
                if r and r.is_custom:
                    any_custom = True
                    break
        self.act_delete.setEnabled(any_custom)

    def _copy_selection(self):
        if self.db is None or not self._selections:
            return
        self._clipboard = [
            {"kind": k, "object_id": o} for k, o in self._selections
        ]
        self._update_clipboard_actions()
        self.status.showMessage(f"Скопировано: {len(self._clipboard)}")

    def _paste(self, target_folder: str | None = None):
        if self.db is None or not self._clipboard:
            return
        created: list[tuple[str, str]] = []
        failed: list[tuple[str, str, str]] = []
        for item in self._clipboard:
            kind = item["kind"]
            src_id = item["object_id"]
            if target_folder is not None:
                folder = target_folder
            else:
                src_row = self.db.get_object(kind, src_id)
                folder = src_row.folder_path if src_row else None
            try:
                new_id = self.db.suggest_id(kind, source_id=src_id)
                self.db.clone_object(kind, src_id, new_id, folder)
                created.append((kind, new_id))
            except Exception as e:
                failed.append((kind, src_id, str(e)))

        if created:
            self._dirty = True
            self._update_title()
            self._reload_tree()
            self._select_objects(created)

        if failed:
            text = "\n".join(f"{k}/{i}: {err}" for k, i, err in failed[:5])
            QMessageBox.warning(
                self, tr("Ошибки вставки"),
                f"Вставлено: {len(created)}\nОшибок: {len(failed)}\n\n{text}")
        else:
            self.status.showMessage(f"Вставлено: {len(created)}")

    def _duplicate_selection(self):
        if not self._selections:
            return
        self._clipboard = [
            {"kind": k, "object_id": o} for k, o in self._selections
        ]
        self._update_clipboard_actions()
        self._paste()

    def _copy_field_value(self):
        idx = self.field_table.currentIndex()
        if not idx.isValid(): return
        src = self.field_proxy.mapToSource(idx)
        fv = src.data(Qt.UserRole)
        if not fv or not fv.meta: return
        
        self._field_clipboard = {
            "type_code": fv.meta.type_code,
            "value": fv.value
        }
        self.status.showMessage(f"Скопировано поле: {fv.field_id} ({fv.meta.type_code})")

    def _paste_field_value(self):
        if not self._field_clipboard: return
        idx = self.field_table.currentIndex()
        if not idx.isValid(): return
        src = self.field_proxy.mapToSource(idx)
        fv = src.data(Qt.UserRole)
        if not fv or not fv.meta: return
        
        if fv.meta.type_code != self._field_clipboard["type_code"]:
            QMessageBox.warning(self, tr("Несовпадение типов"),
                                f"Нельзя вставить '{self._field_clipboard['type_code']}' в '{fv.meta.type_code}'")
            return
            
        new_val = self._field_clipboard["value"]
        if str(new_val) == str(fv.value): return
        
        kind, oid = self._selection
        self.apply_field_edit(kind, oid, fv, new_val, fv.meta)
        self.status.showMessage(tr("Значение вставлено"))

    def _on_objects_dropped_deferred(self, items, target_folder):
        QTimer.singleShot(0, lambda: self._on_objects_dropped(items,
                                                               target_folder))

    def _on_objects_dropped(self, items, target_folder):
        if self.db is None or not items:
            return
        if len(items) == 1 and "folder" in items[0]:
            self._folder_action(items[0]["kind"], items[0]["folder"], "drop", target_folder)
            return
        moved = 0
        failed = 0
        for item in items:
            kind = item.get("kind")
            oid = item.get("object_id")
            if not kind or not oid:
                continue
            try:
                self.db.set_folder(kind, oid, target_folder)
                moved += 1
            except Exception as e:
                failed += 1
                print(f"[drop] {kind}/{oid}: {e}")
        if moved:
            self._dirty = True
            self._update_title()
            self._reload_tree()
            self.status.showMessage(
                f"Перемещено в папку: {moved}"
                f"{' (ошибок: ' + str(failed) + ')' if failed else ''}")

    # ═══ выбор в дереве ══════════════════════════════════

    def _on_tree_clicked(self, index):
        if not index.isValid():
            return
        node = self.tree_model.node_from_index(index)
        if node is None:
            return
        t = node.data.get("type")
        if t in ("kind", "section", "group"):
            modifiers = QApplication.keyboardModifiers()
            if not modifiers & (Qt.ControlModifier | Qt.ShiftModifier):
                self.tree.setExpanded(index, not self.tree.isExpanded(index))

    def _on_tree_select(self, current, _prev):
        if not current.isValid():
            return
        node = self.tree_model.node_from_index(current)
        t = node.data.get("type")
        if t in ("kind", "section", "group"):
            self._selection = None
            self.field_model.clear()
            self.filter_widget.set_kind(node.data.get("kind"))
            return
        if t != "object":
            return
        obj: ObjectRow = node.data["obj"]
        self._selection = (obj.kind, obj.object_id)
        self.filter_widget.set_kind(obj.kind)
        # Restoring the tree's current index also emits currentChanged. Only a
        # real object change should destroy an active delegate or RPG draft.
        if self.db is not None and not self._showing_fields(self._selection):
            self._set_field_object(obj.kind, obj.object_id)

    def _showing_fields(self, selection):
        model = self.field_model
        return model._db is self.db and (model._kind, model._oid) == selection

    def _on_tree_selection_changed(self, _selected, _deselected):
        self._selections = []
        sm = self.tree.selectionModel()
        if sm is None:
            self._update_clipboard_actions()
            return
        seen: set[tuple[str, str]] = set()
        for idx in sm.selectedIndexes():
            if idx.column() != 0:
                continue
            node = self.tree_model.node_from_index(idx)
            if node is None or node.data.get("type") != "object":
                continue
            obj = node.data.get("obj")
            if obj is None:
                continue
            key = (obj.kind, obj.object_id)
            if key in seen:
                continue
            seen.add(key)
            self._selections.append(key)
        self._update_clipboard_actions()

    def _expand_to(self, idx: QModelIndex):
        parent = idx.parent()
        while parent.isValid():
            self.tree.setExpanded(parent, True)
            parent = parent.parent()

    def _index_for(self, kind: str, oid: str) -> QModelIndex:
        def walk(node) -> QModelIndex:
            for child in node.children:
                if child.data.get("type") == "object":
                    obj = child.data.get("obj")
                    if obj and obj.kind == kind and obj.object_id == oid:
                        return self.tree_model.createIndex(child.row, 0, child)
                else:
                    idx = walk(child)
                    if idx.isValid():
                        return idx
            return QModelIndex()
        return walk(self.tree_model._root)

    def _select_object(self, kind, oid):
        self._selection = (kind, oid)
        idx = self._index_for(kind, oid)
        if idx.isValid():
            self._expand_to(idx)
            self.tree.setCurrentIndex(idx)
            self.tree.scrollTo(idx)

    def _select_objects(self, items: list[tuple[str, str]]):
        if not items:
            return
        sm = self.tree.selectionModel()
        if sm is None:
            return
        self.tree.blockSignals(True)
        try:
            sm.clearSelection()
            first_idx = QModelIndex()
            for kind, oid in items:
                idx = self._index_for(kind, oid)
                if not idx.isValid():
                    continue
                self._expand_to(idx)
                sm.select(
                    idx,
                    QItemSelectionModel.Select | QItemSelectionModel.Rows)
                if not first_idx.isValid():
                    first_idx = idx
            if first_idx.isValid():
                self.tree.setCurrentIndex(first_idx)
                self.tree.scrollTo(first_idx)
        finally:
            self.tree.blockSignals(False)
        self._selections = list(items)
        self._update_clipboard_actions()
        if items:
            self._selection = items[0]
            if self.db is not None and not self._showing_fields(items[0]):
                k, o = items[0]
                self._set_field_object(k, o)

    # ═══ контекстное меню ═══════════════════════════════

    def _rename_tree_item(self):
        idx = self.tree.currentIndex()
        if not idx.isValid() or not self.db:
            return
        data = idx.internalPointer().data
        if data.get("user_folder"):
            self._folder_action(data["kind"], data["group"], "rename")
        elif data.get("obj"):
            self._ctx_rename(data["obj"])

    def _folder_action(self, kind, path, action, target=None):
        parent, _, name = path.rpartition("/")
        try:
            if action == "delete":
                if QMessageBox.question(self, tr("Удалить папку"),
                        f"Удалить «{path}» и подпапки? Все объекты вернутся в стандартные группы.") != QMessageBox.Yes:
                    return
                self.db.delete_folder(kind, path)
            else:
                if action == "move":
                    options = ["(корень)"] + [p for p in self.db.list_folder_tree(kind)
                                               if p and p != path and not p.startswith(path + "/")]
                    target, ok = QInputDialog.getItem(self, tr("Переместить папку"), tr("В папку"), options, 0, False)
                    if not ok:
                        return
                    if target == options[0]:
                        target = ""
                elif action in ("new", "rename"):
                    target = path if action == "new" else parent
                    name, ok = QInputDialog.getText(self, tr("Папка"), tr("Название"),
                                                     text="" if action == "new" else name)
                    if not ok:
                        return
                    name = name.strip()
                    if not name or any(c in name for c in "/\\") or name in (".", ".."):
                        raise ValueError("Укажите одно имя без разделителей")
                dest = "/".join(filter(None, (target, name)))
                if action == "new":
                    if dest in self.db.list_folder_tree(kind) or not self.db.create_folder(kind, dest):
                        raise ValueError("Не удалось создать папку. Проверьте имя и наличие дубликатов.")
                else:
                    self.db.rename_folder(kind, path, dest)
        except (ValueError, sqlite3.Error) as exc:
            QMessageBox.warning(self, tr("Папки"), str(exc))
            return
        self._dirty = True
        self._update_title()
        self._reload_tree()

    def _tree_menu(self, pos):
        idx = self.tree.indexAt(pos)
        if not idx.isValid() or self.db is None:
            return
        sm = self.tree.selectionModel()
        if sm is not None and not sm.isSelected(idx):
            self.tree.setCurrentIndex(idx)
            sm.clearSelection()
            sm.select(idx,
                      QItemSelectionModel.Select | QItemSelectionModel.Rows)

        node = self.tree_model.node_from_index(idx)
        if node is None:
            return
        t = node.data.get("type")

        menu = QMenu(self)
        container = t in ("group", "section", "kind")
        if container:
            a_new = menu.addAction(tr("Новый объект"))
            a_new.setIcon(self.act_new.icon())
        a_preview = menu.addAction(tr("Предпросмотр моделей"))
        menu.addSeparator()

        if t == "object":
            n = len(self._selections)
            lbl_suf = f" ({n})" if n > 1 else ""
            a_copy = menu.addAction(tr("Копировать") + lbl_suf)
            a_dup = menu.addAction(tr("Дублировать") + lbl_suf)
            a_paste = menu.addAction(tr("Вставить"))
            a_paste.setEnabled(bool(self._clipboard))
            menu.addSeparator()

            a_rename = a_folder = a_portal = None
            if n == 1:
                obj: ObjectRow = node.data["obj"]
                a_rename = menu.addAction(tr("Переименовать..."))
                a_rename.setEnabled(obj.is_custom)
                a_folder = menu.addAction("folder_path...")
                if obj.kind == "unit":
                    skills = portals.abilities(self.db, obj.object_id)
                    a_portal = menu.addAction(tr("Является порталом"))
                    a_portal.setCheckable(True)
                    a_portal.setChecked("Awrp" in skills)

            a_move = menu.addAction(
                f"Переместить {n} в папку..." if n > 1
                else tr("Переместить в папку..."))
            a_incoming = None
            if n == 1:
                menu.addSeparator()
                a_incoming = menu.addAction(tr("Кто ссылается на объект..."))
                a_incoming.setToolTip("Показать ссылки, которые могут сломаться при удалении")

            menu.addSeparator()

            all_custom = True
            all_mod = True
            for k, o in self._selections:
                r = self.db.get_object(k, o)
                if r is None:
                    all_custom = all_mod = False
                    break
                if not r.is_custom:
                    all_custom = False
                if not (r.is_modified and not r.is_custom):
                    all_mod = False

            a_reset = menu.addAction(tr("Сбросить") + lbl_suf)
            a_reset.setEnabled(all_mod and n > 0)
            a_delete = menu.addAction(tr("Удалить") + lbl_suf)
            a_delete.setEnabled(all_custom and n > 0)

            a = menu.exec(self.tree.viewport().mapToGlobal(pos))
            if a is None:
                return
            if a == a_preview:
                self._show_model_gallery()
            elif a == a_copy:
                self._copy_selection()
            elif a == a_dup:
                self._duplicate_selection()
            elif a == a_paste:
                self._paste()
            elif a_portal is not None and a == a_portal:
                if a_portal.isChecked():
                    skills.append("Awrp")
                else:
                    skills = [skill for skill in skills if skill != "Awrp"]
                field = self.db.effective_field("unit", obj.object_id, "uabi")
                if field is None:
                    field = FieldValue("uabi", "", "standard", 3)
                self.apply_field_edit("unit", obj.object_id, field, ",".join(skills),
                                      self.db.get_metadata("unit", "uabi"))
                self._reload_field_table()
            elif a == a_rename and a_rename is not None:
                self._ctx_rename(node.data["obj"])
            elif a == a_folder and a_folder is not None:
                self._ctx_folder(node.data["obj"])
            elif a == a_move:
                self._move_to_folder()
            elif a == a_incoming and a_incoming is not None:
                obj = node.data["obj"]
                self._show_incoming_references(obj.kind, obj.object_id)
            elif a == a_reset:
                self._bulk_reset()
            elif a == a_delete:
                self._bulk_delete()

        elif container:
            kind = node.data["kind"]
            target_folder = self._folder_for_drop_node(node)
            path = target_folder if node.data.get("user_folder") else ""
            operations = {menu.addAction(tr("Новая папка…")): "new"}
            if path:
                operations[menu.addAction(tr("Переименовать папку…"))] = "rename"
                operations[menu.addAction(tr("Переместить папку…"))] = "move"
                operations[menu.addAction(tr("Удалить папку…"))] = "delete"
            a_bulk = menu.addAction(tr("Массовое изменение поля"))
            a_paste = menu.addAction(tr("Вставить сюда"))
            a_paste.setEnabled(bool(self._clipboard))
            a = menu.exec(self.tree.viewport().mapToGlobal(pos))
            if a in operations:
                self._folder_action(kind, path, operations[a])
            elif a == a_new:
                self._create_object_in_folder(kind, target_folder)
            elif a == a_preview:
                self._show_model_gallery()
            elif a == a_bulk:
                objects = self._objects_in_container(kind, node.data.get("section"),
                                                    node.data.get("group"))
                self._bulk_edit_field([(obj.kind, obj.object_id) for obj in objects])
            elif a == a_paste:
                self._paste(target_folder=target_folder)

    def _objects_in_container(self, kind, section, folder, objects=None):
        if self.db is None:
            return
        for obj in self.db.list_all(kind) if objects is None else objects:
            obj_section = ("custom" if obj.is_custom else
                           "modified" if obj.is_modified else "standard")
            group = obj.group_key or "Другое"
            if ((section is None or section == obj_section)
                    and (folder is None or group == folder or group.startswith(folder + "/"))):
                yield obj

    def _selected_gallery_objects(self):
        members = {}
        containers = {}
        for index in self.tree.selectionModel().selectedRows():
            node = self.tree_model.node_from_index(index)
            if node is None:
                continue
            data = node.data
            if data.get("type") == "object":
                obj = data["obj"]
                members[obj.kind, obj.object_id] = obj
            elif data.get("kind"):
                containers.setdefault(data["kind"], []).append(
                    (data.get("section"), data.get("group")))
        for kind, selections in containers.items():
            objects = self.db.list_all(kind)
            for section, folder in selections:
                for obj in self._objects_in_container(kind, section, folder, objects):
                    members[obj.kind, obj.object_id] = obj
        return sorted(members.values(), key=lambda obj: (
            EDITABLE_KINDS.index(obj.kind), (obj.group_key or "").casefold(),
            obj.display_name.casefold(), obj.object_id))

    def _gallery_entry(self, obj, path):
        animation = (str(self.db.effective_value("unit", obj.object_id, "uani") or "")
                     if obj.kind == "unit" else "")
        return obj, path, animation, self.db.preview_object_scale(obj.kind, obj.object_id)

    def _show_model_gallery(self):
        objects = self._selected_gallery_objects()
        if not objects:
            return
        paths = self.db.preview_model_paths(objects)
        entries = [self._gallery_entry(obj, paths.get((obj.kind, obj.object_id), ""))
                   for obj in objects]
        root = self.session.extracted_dir if self.session else None
        dialog = ModelGallery(entries, root, self._asset_archives(), self)
        dialog.edit_requested.connect(lambda row: self._open_gallery_editor(dialog, row))
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def _open_gallery_editor(self, gallery, row):
        if self.db is None or not 0 <= row < len(gallery.entries):
            return
        original = gallery.entries[row][0]
        kind, oid = original.kind, original.object_id
        obj = self.db.get_object(kind, oid)
        if obj is None:
            return
        key = (kind, oid)
        opened = gallery.quick_editors.get(key)
        if opened is not None:
            opened.raise_()
            opened.activateWindow()
            return
        dialog = QDialog(gallery)
        dialog.icons = self.icons
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.setWindowTitle(tr("Быстрое редактирование — {object}", object=obj.label))
        dialog.resize(850, 625)
        model = FieldTreeModel(dialog)
        proxy = FieldSortProxy(dialog)
        proxy.setSourceModel(model)
        proxy.setFilterKeyColumn(-1)
        proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        proxy.setRecursiveFilteringEnabled(True)
        view = QTreeView()
        view.setObjectName("fieldTree")
        view.setModel(proxy)
        view.model_hover = HoverPreview(view,self)
        if self.icons:
            self.icons.signals.loaded.connect(view.viewport().update)
        view.setIconSize(QSize(22,22))
        view.setAlternatingRowColors(True)
        view.setEditTriggers(QAbstractItemView.EditKeyPressed)
        root = self.session.extracted_dir if self.session else None
        delegate = FieldEditorDelegate(self.db, root, self._get_ref_ids, view)
        delegate.set_kind(kind)
        view.setItemDelegate(delegate)
        view.header().setSectionResizeMode(COL_MOD, QHeaderView.Fixed)
        view.header().resizeSection(COL_MOD, 24)
        view.header().setSectionResizeMode(COL_VALUE, QHeaderView.Stretch)
        search = QLineEdit()
        search.setPlaceholderText(tr("Фильтр полей (id / имя / значение)"))
        search.textChanged.connect(proxy.setFilterFixedString)
        close = QDialogButtonBox(QDialogButtonBox.Close)
        close.rejected.connect(dialog.close)

        changed = False

        def apply(_kind, _oid, field, value, meta):
            nonlocal changed
            if not self.apply_field_edit(kind, oid, field, value, meta):
                return False
            changed = True
            model.update_field_value(kind, oid, field.field_id, field.level, field.pointer, value)
            if field.field_id in ("alev", "glvl"):
                QTimer.singleShot(0, dialog, populate)
            return True

        def populate():
            model.set_object(self.db, kind, oid, include_empty=True)
            view.expandToDepth(0)

        def edit(index):
            field = index.data(Qt.UserRole)
            if field is not None:
                self._edit_object_field(kind, oid, field, view, index.siblingAtColumn(COL_VALUE),
                                        dialog, apply)

        def finished():
            gallery.quick_editors.pop(key, None)
            if not changed or gallery._closed or self.db is None:
                return
            fresh = self.db.get_object(kind, oid)
            if fresh is not None:
                path = self.db.preview_model_paths([fresh]).get(key, "")
                gallery.update_entry(row, self._gallery_entry(fresh, path))

        model.set_edit_callback(apply)
        view.doubleClicked.connect(edit)
        dialog.finished.connect(finished)
        layout = QVBoxLayout(dialog)
        layout.addWidget(search)
        layout.addWidget(view, 1)
        layout.addWidget(close)
        populate()
        gallery.quick_editors[key] = dialog
        dialog.show()
        dialog.raise_()

    def _folder_for_drop_node(self, node) -> str | None:
        t = node.data.get("type")
        if t == "group":
            return node.data.get("group")
        if t == "object":
            obj = node.data.get("obj")
            return obj.folder_path if obj else None
        return None

    def _ctx_copy(self, obj):
        try:
            suggested = self.db.suggest_id(obj.kind, source_id=obj.object_id)  # ← было prefix
        except Exception:
            suggested = ""
        new_id, ok = QInputDialog.getText(
            self, tr("Копия"),
            f"Новый ID для {obj.kind}/{obj.object_id}:", text=suggested)
        if not ok or not new_id:
            return
        new_id = new_id.strip()
        okv, reason = self.db.validate_id(obj.kind, new_id)
        if not okv:
            QMessageBox.warning(self, tr("Неверный ID"), reason)
            return
        try:
            self.db.clone_object(obj.kind, obj.object_id, new_id,
                                 folder_path=obj.folder_path)
        except Exception as e:
            QMessageBox.critical(self, tr("Ошибка"), str(e))
            return
        self._dirty = True
        self._update_title()
        self._reload_tree()
        self._select_object(obj.kind, new_id)

    def _ctx_rename(self, obj):
        new_id, ok = QInputDialog.getText(
            self, tr("Переименовать"),
            f"Новый ID для {obj.kind}/{obj.object_id}:",
            text=obj.object_id)
        if not ok or not new_id or new_id == obj.object_id:
            return
        new_id = new_id.strip()
        try:
            self.db.rename_object(obj.kind, obj.object_id, new_id)
        except Exception as e:
            QMessageBox.critical(self, tr("Ошибка"), str(e))
            return
        self._dirty = True
        self._update_title()
        self._reload_tree()
        self._select_object(obj.kind, new_id)

    def _ctx_folder(self, obj):
        text, ok = QInputDialog.getText(
            self, "folder_path",
            tr("Папка (пусто = сброс):"), text=obj.folder_path or "")
        if not ok:
            return
        try:
            self.db.set_folder(obj.kind, obj.object_id, text.strip() or None)
        except Exception as e:
            QMessageBox.critical(self, tr("Ошибка"), str(e))
            return
        self._dirty = True
        self._update_title()
        self._reload_tree()

    def _move_to_folder(self):
        if not self._selections or self.db is None:
            return
        first = self._selections[0]
        row = self.db.get_object(*first)
        init = row.folder_path if row and row.folder_path else ""
        text, ok = QInputDialog.getText(
            self, tr("Переместить в папку"),
            f"Папка для {len(self._selections)} объекта(ов)\n"
            f"(пусто = корень):", text=init)
        if not ok:
            return
        target = text.strip() or None
        moved = 0
        for kind, oid in self._selections:
            try:
                self.db.set_folder(kind, oid, target)
                moved += 1
            except Exception as e:
                print(f"[move] {kind}/{oid}: {e}")
        if moved:
            self._dirty = True
            self._update_title()
            self._reload_tree()

    def _bulk_reset(self):
        if not self._selections or self.db is None:
            return
        items = []
        for kind, oid in self._selections:
            r = self.db.get_object(kind, oid)
            if r and r.is_modified and not r.is_custom:
                items.append((kind, oid))
        if not items:
            return
        if QMessageBox.question(
                self, tr("Сброс"),
                f"Сбросить {len(items)} объектов до стандарта?"
        ) != QMessageBox.Yes:
            return
        for kind, oid in items:
            try:
                self.db.reset_to_standard(kind, oid)
            except Exception as e:
                print(f"[reset] {kind}/{oid}: {e}")
        self._dirty = True
        self._update_title()
        self._reload_tree()

    def _bulk_delete(self):
        if not self._selections or self.db is None:
            return
        items = []
        for kind, oid in self._selections:
            r = self.db.get_object(kind, oid)
            if r and r.is_custom:
                items.append((kind, oid))
        if not items:
            return
        if QMessageBox.question(
                self, tr("Удалить"),
                f"Удалить {len(items)} объектов?"
        ) != QMessageBox.Yes:
            return
        for kind, oid in items:
            try:
                self.db.delete_object(kind, oid)
            except Exception as e:
                print(f"[delete] {kind}/{oid}: {e}")
        self._dirty = True
        self._update_title()
        self._selection = None
        self._selections = []
        self.field_model.clear()
        self._reload_tree()

    # ═══ state preservation ══════════════════════════════

    def _collect_tree_state(self) -> set[tuple]:
        expanded: set[tuple] = set()
        def walk(node, path):
            for child in node.children:
                t = child.data.get("type")
                if t == "kind":
                    child_path = (child.data["kind"],)
                elif t == "section":
                    child_path = path + (child.data["section"],)
                elif t == "group":
                    child_path = path + (child.data["group"],)
                else:
                    walk(child, path)
                    continue
                idx = self.tree_model.createIndex(child.row, 0, child)
                if self.tree.isExpanded(idx):
                    expanded.add(child_path)
                walk(child, child_path)
        walk(self.tree_model._root, ())
        return expanded

    def _restore_tree_state(self, expanded: set[tuple]) -> None:
        def walk(node, path):
            for child in node.children:
                t = child.data.get("type")
                if t == "kind":
                    child_path = (child.data["kind"],)
                elif t == "section":
                    child_path = path + (child.data["section"],)
                elif t == "group":
                    child_path = path + (child.data["group"],)
                else:
                    walk(child, path)
                    continue
                if child_path in expanded:
                    idx = self.tree_model.createIndex(child.row, 0, child)
                    self.tree.setExpanded(idx, True)
                walk(child, child_path)
        walk(self.tree_model._root, ())

    # ═══ reload tree ═════════════════════════════════════

    def _reload_tree(self, *, preserve_selection_fields: bool = False, reuse_objects: bool = False):
        # Edits, imports and reloads invalidate the snapshot; search changes only
        # narrow the existing list. Field comparisons still read current values.
        if not reuse_objects:
            self._tree_snapshots.clear()
            self._search_timer.stop()
        if self.db is None:
            self.tree_model.rebuild({})
            return

        raw = self.search_edit.text().strip().lower().replace("ё", "е")
        tokens = [t for t in raw.split() if t]
        kind_filter = self._object_kind()
        only_mod = self.act_only_modified.isChecked()
        only_cus = self.act_only_custom.isChecked()
        conditions = self.filter_widget.conditions()
        logic = self.filter_widget.logic()

        self._tree_generation += 1
        generation = self._tree_generation
        self._discard_queued_tree_loads()
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.status.showMessage(tr("Загрузка объектов..."))
        task = _TreeLoadTask(
            generation, self.db.db_path, EDITABLE_KINDS, kind_filter,
            tokens, only_mod, only_cus, conditions, logic, self._tree_snapshots)
        task.signals.finished.connect(self._on_tree_load_finished)
        self._tree_tasks[generation] = task
        # Only the latest generation may apply its result.
        self._tree_preserve_fields = preserve_selection_fields or reuse_objects
        self._data_pool.start(task)

    def _discard_queued_tree_loads(self):
        for generation, task in list(self._tree_tasks.items()):
            if self._data_pool.tryTake(task):
                self._tree_tasks.pop(generation, None)

    def _on_tree_load_finished(self, generation, by_kind, snapshots, error):
        self._tree_tasks.pop(generation, None)
        if generation != self._tree_generation:
            return
        self.progress.setVisible(False)
        self.status.showMessage(tr("Готово") if error is None else
                                tr("Ошибка загрузки объектов"))
        if error is not None:
            QMessageBox.critical(self, tr("Ошибка загрузки объектов"), str(error))
            return

        self._tree_snapshots = snapshots
        # The user may have selected another object or opened a folder while
        # the worker was reading SQLite. Capture the live view before reset.
        sel = self._selection
        saved_expanded = self._collect_tree_state() if self._tree_initialized else None
        scroll = self.tree.verticalScrollBar().value()
        same = sel and self._showing_fields(sel)
        self.tree_model.rebuild(by_kind or {}, {k: self.db.list_folders(k) for k in EDITABLE_KINDS})
        if saved_expanded is not None:
            self._restore_tree_state(saved_expanded)
        else:
            self.tree.expandToDepth(0)
            self._tree_initialized = True
        self._selections = []
        if sel:
            self._select_object(sel[0], sel[1])
            if same and not self._tree_preserve_fields:
                self._reload_field_table()
            elif same:
                self.tree.verticalScrollBar().setValue(scroll)


    def _matches_cached(self, obj, conditions, logic, cache):
        obj_cache = cache.get(obj.object_id, {})
        results = []
        for c in conditions:
            if c.field_id == "__object_id":
                val = obj.object_id
            elif c.field_id == "__display_name":
                val = obj.display_name
            elif c.field_id == "__editor_suffix":
                val = obj.editor_suffix
            elif c.field_id == "__folder_path":
                val = obj.folder_path or ""
            else:
                val = obj_cache.get(c.field_id)
            results.append(matches(c, val))
        return all(results) if logic == "and" else any(results)

    # ═══ применение изменения поля ═══════════════════════

    def apply_field_edit(self, kind, oid, fv, new_value, meta):
        if meta is not None and not meta.can_be_empty:
            is_empty = new_value is None or (isinstance(new_value, str) and not new_value.strip())
            if is_empty:
                QMessageBox.warning(
                    self, tr("Поле не может быть пустым"),
                    f"Поле '{meta.field_name} ({meta.id_code})' "
                    f"не допускает пустое значение.\n"
                    f"Значение оставлено прежним.")
                self.field_model.update_field_value(
                    kind, oid, fv.field_id, fv.level, fv.pointer, fv.value)
                return False

        if fv.value_type in (0, 1, 2) and (new_value is None or not str(new_value).strip()):
            new_value = 0
        old_value = fv.value
        old_source = fv.source
        try:
            self.db.set_field(kind, oid, fv.field_id, new_value,
                              level=fv.level, pointer=fv.pointer)
        except Exception as e:
            raise RuntimeError(f"set_field: {e}")

        def undo_fn():
            if old_source == "modified":
                self.db.set_field(kind, oid, fv.field_id, old_value,
                                  level=fv.level, pointer=fv.pointer)
            else:
                self.db.clear_field(kind, oid, fv.field_id,
                                    level=fv.level, pointer=fv.pointer)

        def redo_fn():
            self.db.set_field(kind, oid, fv.field_id, new_value,
                              level=fv.level, pointer=fv.pointer)

        self.undo.push(UndoEntry(label=f"{kind}/{oid}/{fv.field_id}",
                                 undo_fn=undo_fn, redo_fn=redo_fn))
        self._dirty = True
        self._update_title()
        self.field_model.update_field_value(
            kind, oid, fv.field_id, fv.level, fv.pointer, new_value)

        if fv.field_id in ("alev", "glvl"):
            QTimer.singleShot(120, self._safe_reload_fields)
        elif self._should_rebuild_tree(kind, fv.field_id):
            QTimer.singleShot(120, self._safe_reload_tree)
        return True

    def _bulk_edit_field(self, objects=None):
        """Применить одно значение поля к выбранным или отфильтрованным объектам."""
        if self.db is None:
            return
        targets = list(dict.fromkeys(self._selections if objects is None else objects))
        if not targets:
            QMessageBox.information(self, tr("Массовое редактирование"),
                                    tr("Выберите объекты, которые нужно изменить."))
            return
        kinds = {kind for kind, _ in targets}
        if len(kinds) != 1:
            QMessageBox.information(self, tr("Массовое редактирование"),
                                    tr("Для одного массового изменения выберите объекты одного типа."))
            return
        kind = next(iter(kinds))
        fields = self.db.list_object_fields_bulk(kind, targets[0][1], include_empty=True)
        if not fields:
            QMessageBox.information(self, tr("Массовое редактирование"),
                                    tr("У объекта нет доступных полей."))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("Массовое редактирование"))
        form = QVBoxLayout(dialog)
        form.addWidget(QLabel(f"Выбрано объектов: {len(targets)} · тип: {tr(KIND_LABELS.get(kind, kind))}"))
        field_combo = QComboBox()
        for fv in fields:
            meta = fv.meta
            label = f"{meta.display_name or meta.field_id} ({fv.field_id})" if meta else fv.field_id
            field_combo.addItem(label, fv)
        form.addWidget(field_combo)
        value_edit = QLineEdit()
        value_edit.setPlaceholderText(tr("Новое значение"))
        form.addWidget(value_edit)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addWidget(buttons)
        dialog.resize(480, 150)
        if dialog.exec() != QDialog.Accepted:
            return
        selected_fv = field_combo.currentData()
        field_id, level, pointer = selected_fv.field_id, selected_fv.level, selected_fv.pointer
        value_text = value_edit.text()
        if selected_fv.meta and not selected_fv.meta.can_be_empty and not value_text.strip():
            QMessageBox.warning(self, tr("Массовое редактирование"),
                                tr("Это поле не допускает пустое значение."))
            return
        changes = []
        try:
            for target_kind, oid in targets:
                previous = next((f for f in self.db.list_object_fields_bulk(
                    target_kind, oid, include_empty=True)
                    if f.field_id == field_id and f.level == level and f.pointer == pointer), None)
                changes.append((target_kind, oid, previous))
                self.db.set_field(target_kind, oid, field_id, value_text,
                                  level=level, pointer=pointer)
        except Exception as exc:
            for target_kind, oid, previous in reversed(changes):
                if previous is not None and previous.source == "modified":
                    self.db.set_field(target_kind, oid, field_id, previous.value,
                                      level=level, pointer=pointer)
                else:
                    self.db.clear_field(target_kind, oid, field_id,
                                        level=level, pointer=pointer)
            QMessageBox.warning(self, tr("Массовое редактирование"), f"Изменения отменены: {exc}")
            return
        def restore(use_new):
            for target_kind, oid, previous in changes:
                if use_new:
                    self.db.set_field(target_kind, oid, field_id, value_text,
                                      level=level, pointer=pointer)
                elif previous is not None and previous.source == "modified":
                    self.db.set_field(target_kind, oid, field_id, previous.value,
                                      level=level, pointer=pointer)
                else:
                    self.db.clear_field(target_kind, oid, field_id,
                                        level=level, pointer=pointer)
        self.undo.push(UndoEntry(
            label=f"Пакет: {field_id} · {len(changes)} объектов",
            undo_fn=lambda: restore(False), redo_fn=lambda: restore(True)))
        self._dirty = True
        self._update_title()
        self._reload_tree(preserve_selection_fields=True)
        if self._selection and self._selection[0] == kind:
            self._set_field_object(*self._selection)

    def _find_duplicates(self):
        if self.db is None:
            return
        objects = [obj for kind in EDITABLE_KINDS for obj in self.db.list_all(kind)]
        pairs = {}
        def levenshtein(left, right):
            if len(left) < len(right):
                left, right = right, left
            previous = list(range(len(right) + 1))
            for i, ca in enumerate(left, 1):
                current = [i]
                for j, cb in enumerate(right, 1):
                    current.append(min(current[-1] + 1, previous[j] + 1,
                                       previous[j - 1] + (ca != cb)))
                previous = current
            return previous[-1]
        def add(a, b, reason):
            if a.kind == b.kind and a.object_id == b.object_id:
                return
            key = tuple(sorted(((a.kind, a.object_id), (b.kind, b.object_id))))
            pairs.setdefault(key, {"a": a, "b": b, "reasons": set()})["reasons"].add(reason)
        by_exact = {}
        by_folded = {}
        for obj in objects:
            name = (obj.display_name or "").strip()
            if not name:
                continue
            by_exact.setdefault((obj.kind, name), []).append(obj)
            by_folded.setdefault((obj.kind, name.casefold()), []).append(obj)
        for group in by_exact.values():
            for i, a in enumerate(group):
                for b in group[i + 1:]:
                    add(a, b, tr("Точное имя"))
        for group in by_folded.values():
            for i, a in enumerate(group):
                for b in group[i + 1:]:
                    add(a, b, "Без учёта регистра")
        # Fuzzy candidates are compared only within the same kind and with similar lengths.
        by_kind = {}
        for obj in objects:
            name = (obj.display_name or "").strip().casefold()
            if name:
                by_kind.setdefault(obj.kind, []).append((obj, name))
        for entries in by_kind.values():
            entries.sort(key=lambda item: len(item[1]))
            for i, (a, an) in enumerate(entries):
                for b, bn in entries[i + 1:]:
                    if len(bn) - len(an) > max(2, int(len(an) * .18)):
                        break
                    if an == bn:
                        continue
                    distance = levenshtein(an, bn)
                    if distance <= 2 and distance / max(len(an), len(bn), 1) <= .2:
                        add(a, b, tr("Похожее имя"))
        unit_rows = [o for o in objects if o.kind == "unit"]
        signatures = {}
        for obj in unit_rows:
            sig = tuple(str(self.db.effective_value("unit", obj.object_id, fid) or "").strip().casefold()
                        for fid in ("umdl", "uabi", "uhpm"))
            if any(sig):
                signatures.setdefault(sig, []).append(obj)
        for group in signatures.values():
            if len(group) > 1:
                for i, a in enumerate(group):
                    for b in group[i + 1:]:
                        add(a, b, "Совпадают umdl / uabi / uhpm")
        rows = sorted(pairs.values(), key=lambda p: (p["a"].kind, p["a"].display_name.lower()))
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Похожие объекты · {len(rows)} пар")
        layout = QVBoxLayout(dialog)
        table = QTableWidget(len(rows), 4, dialog)
        table.setHorizontalHeaderLabels([tr("Тип"), tr("Объект A"), tr("Объект B"), tr("Совпадение")])
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setAlternatingRowColors(True)
        for r, pair in enumerate(rows):
            a, b = pair["a"], pair["b"]
            values = [tr(KIND_LABELS.get(a.kind, a.kind)), a.label, b.label,
                      ", ".join(sorted(pair["reasons"]))]
            for c, value in enumerate(values):
                table.setItem(r, c, QTableWidgetItem(value))
            table.item(r, 1).setData(Qt.UserRole, (a.kind, a.object_id))
            table.item(r, 2).setData(Qt.UserRole, (b.kind, b.object_id))
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        table.cellDoubleClicked.connect(lambda row, col: self._select_duplicate_result(table, row, col, dialog))
        layout.addWidget(QLabel(tr("Дважды щёлкните объект, чтобы открыть его в дереве.")))
        layout.addWidget(table, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(dialog.reject)
        buttons.accepted.connect(dialog.accept)
        layout.addWidget(buttons)
        dialog.resize(1000, 600)
        dialog.exec()

    def _select_duplicate_result(self, table, row, column, dialog):
        item = table.item(row, 1 if column < 2 else 2)
        target = item.data(Qt.UserRole) if item else None
        if not target:
            return
        kind, oid = target
        self._object_kind_actions.get(kind, self._object_kind_actions[None]).setChecked(True)
        self.search_edit.clear()
        self.filter_widget._clear()
        self._selection = (kind, oid)
        self._reload_tree()
        dialog.accept()

    def _compare_selected_objects(self):
        if self.db is None:
            return
        selected = list(dict.fromkeys(self._selections))
        if len(selected) < 2 or len({k for k, _ in selected}) != 1:
            QMessageBox.information(self, tr("Сравнение объектов"),
                                    "Выберите не менее двух объектов одного типа. Первый будет эталоном.")
            return
        kind = selected[0][0]
        reference_id = selected[0][1]
        reference = self.db.list_object_fields_bulk(kind, reference_id, include_empty=True)
        targets = selected[1:]
        def key(f): return (f.field_id, f.level, f.pointer)
        ref_values = {key(f): f for f in reference}
        target_values = {oid: {key(f): f for f in self.db.list_object_fields_bulk(
            kind, oid, include_empty=True)} for _, oid in targets}
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Сравнение · эталон {reference_id} · целей {len(targets)}")
        layout = QVBoxLayout(dialog)
        table = QTableWidget(len(ref_values), 5, dialog)
        table.setHorizontalHeaderLabels([tr("Поле"), tr("Эталон"), tr("Цель"), tr("Статус"), tr("Действие")])
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setAlternatingRowColors(True)
        field_keys = list(ref_values)
        for row, field_key in enumerate(field_keys):
            ref = ref_values[field_key]
            meta = ref.meta
            label = f"{meta.display_name} ({ref.field_id})" if meta and meta.display_name else ref.field_id
            table.setItem(row, 0, QTableWidgetItem(label))
            table.item(row, 0).setData(Qt.UserRole, field_key)
            table.setItem(row, 1, QTableWidgetItem(str(ref.value if ref.value is not None else "")))
            vals = [mapping.get(field_key).value if mapping.get(field_key) else None
                    for mapping in target_values.values()]
            table.setItem(row, 2, QTableWidgetItem(
                str(vals[0] if len(vals) == 1 and vals[0] is not None else
                    (" · ".join(str(v) for v in vals) if any(v is not None for v in vals) else ""))))
            same = all(v == ref.value for v in vals)
            table.setItem(row, 3, QTableWidgetItem(tr("Совпадает") if same else tr("Различается")))
            action = QComboBox()
            action.addItems([tr("Оставить у цели"), tr("Взять из эталона"), tr("Пометить для просмотра")])
            action.setCurrentIndex(1 if not same else 0)
            table.setCellWidget(row, 4, action)
            action.currentIndexChanged.connect(
                lambda index, row=row, same=same: table.item(row, 3).setText(
                    "К просмотру" if index == 2 else (tr("Различается") if not same else tr("Совпадает"))))
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        layout.addWidget(QLabel(f"Эталон: {reference_id} · цели: {', '.join(oid for _, oid in targets)}"))
        layout.addWidget(table, 1)
        buttons = QHBoxLayout()
        apply_one = QPushButton(tr("Применить поле"))
        apply_all = QPushButton(tr("Применить всё выбранное"))
        close_button = QPushButton(tr("Закрыть"))
        buttons.addWidget(apply_one)
        buttons.addWidget(apply_all)
        buttons.addStretch(1)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)

        def apply_rows(row_ids):
            changes = []
            for row in row_ids:
                if table.cellWidget(row, 4).currentIndex() != 1:
                    continue
                field_key = table.item(row, 0).data(Qt.UserRole)
                source = ref_values[field_key]
                for _, oid in targets:
                    prev = target_values[oid].get(field_key)
                    changes.append((oid, field_key, prev, source.value))
            if not changes:
                self.status.showMessage("Нет полей, отмеченных для переноса", 3000)
                return
            try:
                for oid, (fid, level, pointer), _prev, value in changes:
                    self.db.set_field(kind, oid, fid, value, level=level, pointer=pointer)
            except Exception as exc:
                QMessageBox.warning(dialog, tr("Сравнение объектов"), f"Не удалось применить изменения: {exc}")
                return
            def restore(use_new):
                for oid, (fid, level, pointer), prev, new_value in changes:
                    if use_new:
                        self.db.set_field(kind, oid, fid, new_value, level=level, pointer=pointer)
                    elif prev is not None and prev.source == "modified":
                        self.db.set_field(kind, oid, fid, prev.value, level=level, pointer=pointer)
                    else:
                        self.db.clear_field(kind, oid, fid, level=level, pointer=pointer)
            self.undo.push(UndoEntry(
                label=f"Сравнение: перенос полей · {len(changes)} изменений",
                undo_fn=lambda: restore(False), redo_fn=lambda: restore(True)))
            self._dirty = True
            self._update_title()
            self._reload_tree(preserve_selection_fields=True)
            if self._selection in targets:
                self._reload_field_table()
            self.status.showMessage(f"Применено изменений: {len(changes)}", 4000)
        apply_one.clicked.connect(lambda: apply_rows([table.currentRow()] if table.currentRow() >= 0 else []))
        apply_all.clicked.connect(lambda: apply_rows(list(range(table.rowCount()))))
        close_button.clicked.connect(dialog.accept)
        dialog.resize(1100, 700)
        dialog.exec()

    def _safe_reload_tree(self):
        if QApplication.activeModalWidget() is not None:
            QTimer.singleShot(100, self._safe_reload_tree)
            return
        try:
            if self.field_table.state() == QAbstractItemView.EditingState:
                QTimer.singleShot(100, self._safe_reload_tree)
                return
        except RuntimeError:
            return
        try:
            if self.db is None:
                return
            self._reload_tree(preserve_selection_fields=True)
        except RuntimeError:
            pass

    def _safe_reload_fields(self):
        if QApplication.activeModalWidget() is not None:
            QTimer.singleShot(100, self._safe_reload_fields)
            return
        try:
            if self.field_table.state() == QAbstractItemView.EditingState:
                QTimer.singleShot(100, self._safe_reload_fields)
                return
        except RuntimeError:
            return
        try:
            self._reload_field_table()
        except RuntimeError:
            pass

    @staticmethod
    def _should_rebuild_tree(kind, fid):
        if NAME_FIELDS.get(kind) and fid in NAME_FIELDS[kind]:
            return True
        if fid in ICON_FIELDS.get(kind, []):
            return True
        if GROUP_FIELDS.get(kind) == fid:
            return True
        return False

    def _reload_field_table(self):
        if not self._selection or self.db is None:
            return
        kind, oid = self._selection
        self._set_field_object(kind, oid)

    def _capture_field_group_expansion(self):
        kind, oid = self.field_model._kind, self.field_model._oid
        if not kind or not oid:
            return
        for row, node in enumerate(self.field_model._root.children):
            if not node.is_group:
                continue
            source_index = self.field_model.index(row, 0)
            view_index = self.field_proxy.mapFromSource(source_index)
            if view_index.isValid():
                level = int(node.data["level"])
                self._field_group_expansion[(kind, oid, level)] = \
                    self.field_table.isExpanded(view_index)

    def _set_field_object(self, kind, oid):
        same = self._showing_fields((kind, oid))
        scroll = self.field_table.verticalScrollBar().value()
        self._capture_field_group_expansion()
        if self._delegate is not None:
            self._delegate.set_kind(kind)
        self.field_model.set_object(self.db, kind, oid, include_empty=False)
        self.field_table.expandAll()
        for row, node in enumerate(self.field_model._root.children):
            if not node.is_group:
                continue
            key = (kind, oid, int(node.data["level"]))
            if self._field_group_expansion.get(key, True) is False:
                source_index = self.field_model.index(row, 0)
                view_index = self.field_proxy.mapFromSource(source_index)
                if view_index.isValid():
                    self.field_table.setExpanded(view_index, False)
        if same:
            self.field_table.verticalScrollBar().setValue(scroll)

    def _reload_after_edit(self):
        self._reload_tree(preserve_selection_fields=True)
        self._reload_field_table()

    def _on_field_filter_change(self, text):
        self.field_proxy.setFilterFixedString(text)

    # ═══ double-click: обозреватели ═════════════════════

    def _on_field_double_click(self, idx):
        if not idx.isValid():
            return
        src = self.field_proxy.mapToSource(idx)
        fv = src.data(Qt.UserRole)
        if fv is None or fv.meta is None:
            return

        kind, oid = None, None
        if self._selection:
            kind, oid = self._selection
        if not kind or not oid:
            kind = self.field_model._kind or None
            oid = self.field_model._oid or None
        if not kind or not oid:
            return

        ref_kind = _RAWCODE_KIND.get(fv.meta.type_code)
        if ref_kind:
            ref_id = str(fv.value or "").split(",", 1)[0].strip()
            if ref_id and self.db.get_object(ref_kind, ref_id) is not None:
                self._navigate_to_object(ref_kind, ref_id)
                return

        edit_idx = idx
        if idx.column() != COL_VALUE:
            try:
                edit_idx = idx.sibling(idx.row(), COL_VALUE)
            except Exception:
                edit_idx = idx

        self._edit_object_field(kind, oid, fv, self.field_table, edit_idx,
                                self, self.apply_field_edit)

    def _edit_object_field(self, kind, oid, fv, view, edit_idx, dialog_parent, apply):
        meta = fv.meta
        if meta is None:
            view.edit(edit_idx)
            return
        spec = self.db.get_editor_spec(meta.type_code or "") or {}
        editor_kind = (self.db.get_field_editor_kind(kind, fv.field_id, meta.type_code)
                       or _guess_editor_kind(meta.type_code or "string"))
        current_str = "" if fv.value is None else str(fv.value)
        work_dir = self.session.extracted_dir if self.session else None

        if editor_kind == "checkbox":
            is_on = current_str.strip().lower() in (
                "1", "true", "yes", "y", "on")
            new = "0" if is_on else "1"
            apply(kind, oid, fv, new, meta)
            return

        if editor_kind == "icon_picker":
            icon_parts = [part.strip() for part in current_str.split(",")]
            picker_current = icon_parts[0] if icon_parts else current_str
            new = pick_blp(dialog_parent, picker_current, work_dir, owner=self)
            if new is not None and new != picker_current:
                if kind == "upgrade" and len(icon_parts) > 1:
                    new_value = ",".join([new, *icon_parts[1:]])
                else:
                    new_value = new
                apply(kind, oid, fv, new_value, meta)
            return

        if editor_kind == "model_picker":
            animation = str(self.db.effective_value(kind, oid, "uani") or "") if kind == "unit" else ""
            model_parts = ([part.strip() for part in current_str.split(",")]
                           if meta.type_code == "modelList" else [current_str])
            model_value = model_parts[0]

            def on_model_saved(changes):
                self.session.register_imports(changes.added, changes.removed)
                self.session._asset_revision = getattr(self.session, "_asset_revision", 0) + 1
                self.session._terrain_preloaded = None
                self._dirty = True
                self._update_title()
                self._refresh_warmed_assets()

            def can_edit_textures():
                return (self.session is not None and self._save_task is None
                        and self._open_task is None and not self._file_import_busy())

            new = pick_model(dialog_parent, model_value, work_dir, animation=animation,
                             assets_changed=on_model_saved, can_edit_textures=can_edit_textures)
            if new is not None and new != model_value:
                apply(kind, oid, fv, ",".join([new, *model_parts[1:]]), meta)
            return

        if editor_kind == "object_picker":
            ref = spec.get("ref_kind") or ""
            ref_kinds = [k.strip() for k in ref.split(",") if k.strip()]
            if not ref_kinds:
                ref_kinds = [meta.origin or "unit"]
            multi = bool(spec.get("multi_value"))
            dlg = ObjectListPickerDialog(
                self.db, kinds=ref_kinds, current_value=current_str,
                work_dir=work_dir, parent=dialog_parent, multi=multi,
                icon_cache=self.icons)
            if dlg.exec() == QDialog.Accepted:
                new = dlg.selected()
                if new != current_str:
                    apply(kind, oid, fv, new, meta)
            return

        if editor_kind == "dropdown":
            choices = self.db.get_field_choices(kind, fv.field_id)
            if not choices:
                text, ok = QInputDialog.getText(
                    dialog_parent,
                    meta.display_name or fv.field_id,
                    f"Значение для '{meta.display_name or fv.field_id}' "
                    f"({meta.type_code}):\n"
                    f"(нет списка вариантов — введите вручную)",
                    text=current_str)
                if ok and text != current_str:
                    apply(kind, oid, fv, text, meta)
                return
            dlg = DropdownPickerDialog(
                choices, current_str,
                title=meta.display_name or fv.field_id, parent=dialog_parent)
            if dlg.exec() == QDialog.Accepted:
                new = dlg.value()
                if new != current_str:
                    apply(kind, oid, fv, new, meta)
            return

        if editor_kind in ("string_list", "int_list", "real_list"):
            items = [x for x in current_str.split(",") if x.strip()]
            dlg = StringListDialog(items, mode=editor_kind,
                                   work_dir=work_dir, parent=dialog_parent,
                                   db=self.db, kind=kind)
            if dlg.exec() == QDialog.Accepted:
                new = dlg.value()
                if new != current_str:
                    apply(kind, oid, fv, new, meta)
            return

        if editor_kind == "flags":
            choices = self.db.get_field_choices(kind, fv.field_id)
            if not choices:
                view.edit(edit_idx)
                return
            dlg = FlagsPopupDialog(choices, current_str, dialog_parent)
            if dlg.exec() == QDialog.Accepted:
                new = dlg.value()
                if new != current_str:
                    apply(kind, oid, fv, new, meta)
            return

        if editor_kind == "text" and meta.type_code == "string":
            new = edit_text_with_colors(
                dialog_parent, current_str,
                db=self.db, work_dir=work_dir, kind=kind)
            if new is not None and new != current_str:
                apply(kind, oid, fv, new, meta)
            return

        view.edit(edit_idx)

    def _field_menu(self, pos):
        idx = self.field_table.indexAt(pos)
        if not idx.isValid() or self.db is None or not self._selection:
            return
        src = self.field_proxy.mapToSource(idx)
        fv = src.data(Qt.UserRole)
        if fv is None or fv.meta is None:
            return
        meta = fv.meta
        kind, oid = self._selection
        menu = QMenu(self)
        
        a_copy = menu.addAction(tr("Копировать значение"))
        a_paste = menu.addAction(tr("Вставить значение"))
        a_paste.setEnabled(self._field_clipboard is not None and 
                           self._field_clipboard["type_code"] == meta.type_code)
        menu.addSeparator()
        
        a_edit = menu.addAction(tr("Редактировать..."))
        a_edit_plain = None
        if meta.type_code == "string":
            a_edit_plain = menu.addAction(
                tr("Редактировать как текст (без цвета)"))
        menu.addSeparator()
        a_filter = menu.addAction(f"Добавить в фильтр: {fv.field_id}")
        ref_kind = {"unitCode": "unit", "abilCode": "ability", "itemCode": "item",
                    "upgradeCode": "upgrade", "destructableCode": "destructable"}.get(meta.type_code)
        a_open_ref = menu.addAction(tr("Открыть ссылочный объект")) if ref_kind else None
        asset_type = (meta.import_type or "").lower()
        a_asset_users = (menu.addAction(tr("Кто использует этот ассет..."))
                         if asset_type in ("image", "model", "sound") else None)
        menu.addSeparator()
        a_configure = menu.addAction(tr("Настроить метаданные поля..."))
        a_hide = menu.addAction(tr("Скрыть поле у меня"))
        a_empty = menu.addAction(tr("Очистить значение"))
        a_empty.setEnabled(meta.can_be_empty)
        a_clear = menu.addAction(tr("Сбросить поле"))
        a_clear.setEnabled(fv.source == "modified")
        
        a = menu.exec(self.field_table.viewport().mapToGlobal(pos))
        if a is None:
            return
            
        if a == a_copy:
            self._copy_field_value()
        elif a == a_paste:
            self._paste_field_value()
        elif a == a_empty:
            self.apply_field_edit(kind, oid, fv, "", meta)
        elif a == a_edit:
            self._on_field_double_click(idx)
        elif a_edit_plain is not None and a == a_edit_plain:
            if idx.column() != COL_VALUE:
                try:
                    idx = idx.sibling(idx.row(), COL_VALUE)
                except Exception:
                    pass
            self.field_table.edit(idx)
        elif a == a_filter:
            self._add_field_to_filter(fv, meta, kind)
        elif a == a_open_ref and a_open_ref is not None:
            value = str(fv.value or "").split(",", 1)[0].strip()
            if value and self.db.get_object(ref_kind, value):
                self._navigate_to_object(ref_kind, value)
            else:
                QMessageBox.information(self, "Ссылка на объект",
                                        f"Объект {value or tr('(пусто)')} не найден.")
        elif a == a_asset_users and a_asset_users is not None:
            self._show_asset_users(str(fv.value or ""), asset_type)
        elif a == a_configure:
            self._edit_field_metadata(kind, fv.field_id, meta)
        elif a == a_hide:
            self.db.set_field_hidden(kind, fv.field_id, True)
            self._reload_field_table()
            self.status.showMessage(f"Поле {fv.field_id} скрыто для типа {kind}", 3000)
        elif a == a_clear and fv.source == "modified":
            try:
                self.db.clear_field(kind, oid, fv.field_id,
                                    level=fv.level, pointer=fv.pointer)
            except Exception as e:
                QMessageBox.critical(self, tr("Ошибка"), str(e))
                return
            self._dirty = True
            self._update_title()
            self._reload_after_edit()

    def _edit_field_metadata(self, kind, field_id, meta):
        if self.db is None:
            return
        override = self.db.get_field_override(kind, field_id)
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Настройка поля · {field_id}")
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(f"Тип объекта: {tr(KIND_LABELS.get(kind, kind))} · поле: {field_id}"))
        layout.addWidget(QLabel("Подпись (пусто = подпись шаблона):"))
        allow_empty = QCheckBox(tr("Может ли поле быть пустым"))
        allow_empty.setChecked(meta.can_be_empty)
        allow_empty.setEnabled(field_id not in NAME_FIELDS.get(kind, ()))
        if meta.slk_empty is not None:
            allow_empty.setToolTip(f"SLK · canBeEmpty = {int(meta.slk_empty)}")
        label_edit = QLineEdit(override.get("display_name") or "")
        layout.addWidget(label_edit)
        layout.addWidget(allow_empty)
        layout.addWidget(QLabel("Редактор (по умолчанию = настройка шаблона):"))
        editor_combo = QComboBox()
        editor_combo.addItem(tr("По умолчанию"), "")
        tc = meta.type_code or "string"
        if tc in ("int", "bool", "char", "version", "versionFlags",
                  "leaderBoard", "teamColor", "deathType", "channelType",
                  "attackBits", "difficulty"):
            editor_options = [("Целое число", "int_spin"), ("Флажок", "checkbox"),
                              ("Выпадающий список", "dropdown"), (tr("Флаги"), "flags"),
                              ("Список целых", "int_list"), ("Текст", "text")]
        elif tc in ("real", "unreal"):
            editor_options = [("Дробное число", "real_spin"),
                              ("Выпадающий список", "dropdown"),
                              ("Список дробных", "real_list"), ("Текст", "text")]
        elif tc in ("unitCode", "abilCode", "itemCode", "upgradeCode", "destructableCode"):
            editor_options = [(tr("Выбор объекта"), "object_picker"),
                              ("Выпадающий список", "dropdown"), ("Текст", "text")]
        else:
            editor_options = [("Текст", "text"), ("Символ", "char"),
                              ("Выпадающий список", "dropdown"), (tr("Флаги"), "flags"),
                              (tr("Выбор иконки"), "icon_picker"), (tr("Выбор модели"), "model_picker"),
                              ("Список строк", "string_list")]
        for title, value in editor_options:
            editor_combo.addItem(title, value)
        current_editor = override.get("editor_kind") or ""
        editor_index = editor_combo.findData(current_editor)
        if editor_index < 0 and current_editor:
            editor_combo.addItem(f"Другой: {current_editor}", current_editor)
            editor_index = editor_combo.count() - 1
        editor_combo.setCurrentIndex(max(0, editor_index))
        layout.addWidget(editor_combo)
        layout.addWidget(QLabel("Дополнительные варианты списка (значение | подпись), по одному на строку:"))
        choices_edit = QPlainTextEdit()
        try:
            current_choices = json.loads(override.get("choices_json") or "[]")
        except (TypeError, ValueError):
            current_choices = []
        choices_edit.setPlainText("\n".join(
            f"{item.get('value', '')} | {item.get('label', item.get('value', ''))}"
            for item in current_choices if isinstance(item, dict)))
        choices_edit.setPlaceholderText("например:\n0 | Нет\n1 | Да")
        layout.addWidget(choices_edit, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.resize(600, 540)
        if dialog.exec() != QDialog.Accepted:
            return
        choices = []
        for line in choices_edit.toPlainText().splitlines():
            line = line.strip()
            if not line:
                continue
            if "|" in line:
                value, label = (part.strip() for part in line.split("|", 1))
            else:
                value = label = line
            if value:
                choices.append({"value": value, "label": label or value})
        choices_json = json.dumps(choices, ensure_ascii=False) if choices else None
        self.db.set_field_override(
            kind, field_id, label_edit.text(), editor_combo.currentData() or None,
            choices_json, allow_empty=allow_empty.isChecked())
        self._dirty = True
        self._update_title()
        self._reload_field_table()

    def _export_field_overrides(self):
        if self.db is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Экспорт переопределений полей", "field_overrides.json",
            "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as output:
                json.dump({"version": 1,
                           "fields": self.db.list_field_overrides(),
                           "enabled_fields": [
                               {"kind": kind, "source_origin": origin,
                                "field_id": field_id, "roles": sorted(roles)}
                               for kind in EDITABLE_KINDS
                               for (origin, field_id), roles in sorted(
                                   self.db.enabled_metadata_field_roles(kind).items())],
                           "validation_rules": self.db.list_validation_rules()},
                          output, ensure_ascii=False, indent=2)
        except Exception as exc:
            QMessageBox.critical(self, "Экспорт правил", str(exc))
            return
        self.status.showMessage(f"Правила экспортированы: {path}", 5000)

    def _show_effect_field_metadata(self):
        if self.db is None:
            QMessageBox.information(self, tr("Параметры эффектов"), tr("Сначала откройте карту."))
            return
        rows = self.db.list_effect_field_metadata()
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("Параметры эффектов"))
        dialog.resize(930, 600)
        layout = QVBoxLayout(dialog)
        search = QLineEdit()
        search.setPlaceholderText(tr("Поиск по коду, имени или типу эффекта…"))
        layout.addWidget(search)
        table = QTableWidget(len(rows), 7, dialog)
        table.setHorizontalHeaderLabels([
            tr("Код"), "Effect ID", tr("Данные"), tr("Описание"), tr("Тип"), tr("Диапазон"), tr("Источник")])
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setAlternatingRowColors(True)
        search_rows = []
        for r, (code, effect_id, data_type, comment, display_name,
                type_code, minimum, maximum, source) in enumerate(rows):
            values = (code, effect_id, data_type,
                      display_name or comment or "", type_code or "",
                      f"{minimum if minimum is not None else '—'} … "
                      f"{maximum if maximum is not None else '—'}", source or "")
            search_rows.append(" ".join((*map(str, values), comment or "")).casefold())
            for col, value in enumerate(values):
                table.setItem(r, col, QTableWidgetItem(str(value)))
        table.horizontalHeader().setStretchLastSection(True)
        table.resizeColumnsToContents()
        def filter_effects(text):
            words = text.casefold().split()
            for row, searchable in enumerate(search_rows):
                table.setRowHidden(row, not all(word in searchable for word in words))
        search.textChanged.connect(filter_effects)
        layout.addWidget(table)
        close = QDialogButtonBox(QDialogButtonBox.Close)
        close.rejected.connect(dialog.reject)
        close.accepted.connect(dialog.accept)
        layout.addWidget(close)
        dialog.exec()

    def _manage_validation_rules(self):
        if self.db is None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("Реестр правил валидации"))
        layout = QVBoxLayout(dialog)
        table = QTableWidget(0, 4, dialog)
        table.setHorizontalHeaderLabels([tr("Правило"), tr("Тип"), tr("Условие"), tr("Требование")])
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setAlternatingRowColors(True)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        layout.addWidget(table, 1)
        buttons = QHBoxLayout()
        add = QPushButton(tr("Добавить"))
        edit = QPushButton(tr("Изменить"))
        delete = QPushButton(tr("Удалить"))
        run = QPushButton(tr("Проверить карту"))
        close = QPushButton(tr("Закрыть"))
        for button in (add, edit, delete, run):
            buttons.addWidget(button)
        buttons.addStretch(1)
        buttons.addWidget(close)
        layout.addLayout(buttons)

        def refresh():
            records = self.db.list_validation_rules()
            table.setRowCount(len(records))
            for row, record in enumerate(records):
                rule = record["rule"]
                trigger = rule.get("trigger", {})
                req = rule.get("requirement", {})
                kind = rule.get("source_kind", "")
                trigger_text = (tr("Всегда") if trigger.get("op") == "always" else
                                f"{trigger.get('field')} {trigger.get('op')} {trigger.get('value')}")
                req_kind = req.get("kind", kind)
                req_text = f"{req_kind}.{req.get('field')} {req.get('op')} {req.get('value')}"
                if req.get("scope") == "exists":
                    req_text = "Есть объект: " + req_text
                else:
                    req_text = "То же: " + req_text
                values = [record["name"], tr(KIND_LABELS.get(kind, kind)), trigger_text, req_text]
                for col, value in enumerate(values):
                    item = QTableWidgetItem(str(value))
                    if col == 0:
                        item.setData(Qt.UserRole, record["pk"])
                        item.setData(Qt.UserRole + 1, rule)
                    table.setItem(row, col, item)
            return records

        def selected_record():
            rows = table.selectionModel().selectedRows()
            if not rows:
                return None
            item = table.item(rows[0].row(), 0)
            return (item.data(Qt.UserRole), item.data(Qt.UserRole + 1))

        def add_rule():
            editor = ValidationRuleDialog(self.db, parent=dialog)
            if editor.exec() == QDialog.Accepted:
                self.db.save_validation_rule(editor.rule["name"], editor.rule)
                refresh()

        def edit_rule():
            selected_rule = selected_record()
            if not selected_rule:
                return
            pk, rule = selected_rule
            editor = ValidationRuleDialog(self.db, rule=rule, parent=dialog)
            if editor.exec() == QDialog.Accepted:
                self.db.save_validation_rule(editor.rule["name"], editor.rule, pk)
                refresh()

        def delete_rule():
            selected_rule = selected_record()
            if selected_rule:
                self.db.delete_validation_rule(selected_rule[0])
                refresh()

        add.clicked.connect(add_rule)
        edit.clicked.connect(edit_rule)
        delete.clicked.connect(delete_rule)
        run.clicked.connect(lambda: self._run_validation_rules(dialog))
        close.clicked.connect(dialog.accept)
        refresh()
        dialog.resize(1000, 560)
        dialog.exec()

    def _run_validation_rules(self, parent=None):
        if self.db is None:
            return
        findings = []
        for record in self.db.list_validation_rules():
            if not record["enabled"]:
                continue
            rule = record["rule"]
            source_kind = rule.get("source_kind")
            trigger = rule.get("trigger", {})
            requirement = rule.get("requirement", {})
            if not source_kind or not requirement.get("field"):
                continue
            source_fields = [requirement["field"]]
            if trigger.get("op") != "always" and trigger.get("field"):
                source_fields.append(trigger["field"])
            source_values = self.db.bulk_effective_values(source_kind, list(set(source_fields)))
            source_objects = self.db.list_all(source_kind)
            target_kind = source_kind if requirement.get("scope") == "same" else requirement.get("kind")
            required_values = source_values
            target_objects = source_objects
            if requirement.get("scope") == "exists":
                target_objects = self.db.list_all(target_kind)
                required_values = self.db.bulk_effective_values(target_kind, [requirement["field"]])
            requirement_matches = False
            for target in target_objects:
                value = required_values.get(target.object_id, {}).get(requirement["field"])
                cond = FilterCondition(target_kind, requirement["field"],
                                       requirement.get("op", "="), requirement.get("value", ""))
                if matches(cond, value):
                    requirement_matches = True
                    break
            for obj in source_objects:
                values = source_values.get(obj.object_id, {})
                if trigger.get("op") != "always":
                    trigger_cond = FilterCondition(
                        source_kind, trigger.get("field", ""),
                        trigger.get("op", "="), trigger.get("value", ""))
                    if not matches(trigger_cond, values.get(trigger.get("field"))):
                        continue
                if requirement.get("scope") == "same":
                    cond = FilterCondition(source_kind, requirement["field"],
                                           requirement.get("op", "="), requirement.get("value", ""))
                    ok = matches(cond, values.get(requirement["field"]))
                else:
                    ok = requirement_matches
                if not ok:
                    findings.append((source_kind, obj.object_id, record["name"],
                                     "Не выполнено требование: " + str(requirement.get("field"))))
        self._show_validation_findings(findings, parent)

    def _show_validation_findings(self, findings, parent=None):
        dialog = QDialog(parent or self)
        dialog.setWindowTitle(f"Результаты проверки · замечаний {len(findings)}")
        layout = QVBoxLayout(dialog)
        if not findings:
            layout.addWidget(QLabel(tr("Нарушений правил не найдено.")))
        else:
            table = QTableWidget(len(findings), 4, dialog)
            table.setHorizontalHeaderLabels([tr("Тип"), tr("Объект"), tr("Правило"), tr("Сообщение")])
            table.setSelectionBehavior(QAbstractItemView.SelectRows)
            table.setEditTriggers(QAbstractItemView.NoEditTriggers)
            for row, (kind, oid, rule_name, message) in enumerate(findings):
                table.setItem(row, 0, QTableWidgetItem(tr(KIND_LABELS.get(kind, kind))))
                table.setItem(row, 1, QTableWidgetItem(oid))
                table.setItem(row, 2, QTableWidgetItem(rule_name))
                table.setItem(row, 3, QTableWidgetItem(message))
            table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
            table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
            table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
            table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
            table.cellDoubleClicked.connect(lambda row, _col: self._navigate_to_object(
                findings[row][0], findings[row][1], dialog))
            layout.addWidget(table, 1)
        close = QPushButton(tr("Закрыть"))
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        dialog.resize(920, 520)
        dialog.exec()

    def _manage_field_availability(self):
        if self.db is None:
            QMessageBox.information(self, tr("Поля объектов"), tr("Сначала откройте карту."))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("Поля для типов объектов"))
        dialog.resize(760, 580)
        layout = QVBoxLayout(dialog)
        kind = QComboBox(dialog)
        for code in EDITABLE_KINDS:
            kind.addItem(tr(KIND_LABELS.get(code, code)), code)
        if self._selection:
            kind.setCurrentIndex(max(0, kind.findData(self._selection[0])))
        layout.addWidget(QLabel(tr("Показывать выбранные поля у типа:")))
        layout.addWidget(kind)
        table = QTableWidget(0, 8, dialog)
        table.setHorizontalHeaderLabels([
            tr("Включить"), tr("Источник"), "Rawcode", tr("Название поля"),
            tr("Обычный юнит"), tr("Герой"), tr("Здание"), tr("Крип/животное")])
        table.setColumnWidth(0, 36)
        table.setColumnWidth(1, 120)
        table.setColumnWidth(2, 100)
        table.horizontalHeader().setStretchLastSection(True)
        table.setSortingEnabled(False)
        layout.addWidget(table, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        layout.addWidget(buttons)

        def refresh(*_):
            target = kind.currentData()
            enabled = self.db.enabled_metadata_field_roles(target)
            is_unit = target == "unit"
            table.setColumnHidden(0, is_unit)
            for col in range(4, 8):
                table.setColumnHidden(col, not is_unit)
            rows = self.db.metadata_fields_from_other_kinds(target)
            table.setRowCount(len(rows))
            for row, (origin, field_id, label) in enumerate(rows):
                key = (origin, field_id)
                roles = enabled.get(key, set())
                if is_unit and key in enabled and not roles:
                    roles = {"unit", "hero", "building", "creep"}
                check = QTableWidgetItem()
                check.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                check.setCheckState(Qt.Checked if key in enabled
                                    else Qt.Unchecked)
                check.setData(Qt.UserRole, key)
                table.setItem(row, 0, check)
                table.setItem(row, 1, QTableWidgetItem(tr(KIND_LABELS.get(origin, origin))))
                table.setItem(row, 2, QTableWidgetItem(field_id))
                table.setItem(row, 3, QTableWidgetItem(label))
                for col, role in enumerate(("unit", "hero", "building", "creep"), 4):
                    role_item = QTableWidgetItem()
                    role_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                    role_item.setCheckState(Qt.Checked if role in roles else Qt.Unchecked)
                    role_item.setData(Qt.UserRole, key)
                    table.setItem(row, col, role_item)

        kind.currentIndexChanged.connect(refresh)
        refresh()

        def accept_changes():
            target = kind.currentData()
            desired = {}
            for row in range(table.rowCount()):
                check = table.item(row, 0)
                key = tuple(check.data(Qt.UserRole)) if check else None
                if not key:
                    continue
                if target == "unit":
                    roles = {role for col, role in zip(
                        range(4, 8), ("unit", "hero", "building", "creep"))
                             if table.item(row, col).checkState() == Qt.Checked}
                    if roles:
                        desired[key] = roles
                elif check.checkState() == Qt.Checked:
                    desired[key] = {target}
            current = self.db.enabled_metadata_field_roles(target)
            if desired != current:
                self.db.set_enabled_metadata_field_roles(target, desired)
            dialog.accept()

        buttons.accepted.connect(accept_changes)
        buttons.rejected.connect(dialog.reject)
        if dialog.exec() == QDialog.Accepted:
            self._dirty = True
            self._update_title()
            self._reload_field_table()

    def _manage_hidden_fields(self):
        if self.db is None:
            return
        kind = self._selection[0] if self._selection else self._object_kind()
        if not kind:
            QMessageBox.information(self, tr("Скрытые поля"), tr("Выберите тип объекта."))
            return
        hidden = self.db.hidden_fields(kind)
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Скрытые поля · {tr(KIND_LABELS.get(kind, kind))}")
        layout = QVBoxLayout(dialog)
        table = QTableWidget(len(hidden), 2, dialog)
        table.setHorizontalHeaderLabels([tr("ID поля"), tr("Название")])
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        for row, (field_id, label) in enumerate(hidden):
            table.setItem(row, 0, QTableWidgetItem(field_id))
            table.setItem(row, 1, QTableWidgetItem(label))
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        layout.addWidget(table, 1)
        buttons = QHBoxLayout()
        restore = QPushButton(tr("Показать выбранные"))
        restore_all = QPushButton(tr("Показать все"))
        close = QPushButton(tr("Закрыть"))
        buttons.addWidget(restore)
        buttons.addWidget(restore_all)
        buttons.addStretch(1)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        def apply_restore(field_ids):
            for field_id in field_ids:
                self.db.set_field_hidden(kind, field_id, False)
            dialog.accept()
            self._reload_field_table()
        restore.clicked.connect(lambda: apply_restore([
            table.item(index.row(), 0).text()
            for index in table.selectionModel().selectedRows()]))
        restore_all.clicked.connect(lambda: apply_restore([field_id for field_id, _ in hidden]))
        close.clicked.connect(dialog.accept)
        dialog.resize(600, 480)
        dialog.exec()

    def _add_field_to_filter(self, fv, meta, kind):
        tc = classify(meta, fv.field_id)
        if tc in ("string", "special"):
            op = "equals"
        elif tc == "list":
            op = "has_member"
        else:
            op = "="
        cond = FilterCondition(
            kind=kind, field_id=fv.field_id, op=op,
            value=fv.value if fv.value is not None else "")
        self.filter_widget.add_condition(cond)
        self.filter_dock.show()

    def _show_incoming_references(self, target_kind, target_id):
        if self.db is None:
            return
        hits = []
        for source_kind, source_id, field_id, level, pointer in self.db.incoming_references(
                target_kind, target_id):
            value = self.db.effective_value(source_kind, source_id, field_id,
                                            level=level, pointer=pointer)
            source = self.db.get_object(source_kind, source_id)
            hits.append((source_kind, source_id, field_id, level,
                         str(value or ""), source))
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Входящие ссылки · {target_kind}/{target_id} · {len(hits)}")
        layout = QVBoxLayout(dialog)
        if hits:
            table = QTableWidget(len(hits), 5, dialog)
            table.setHorizontalHeaderLabels([tr("Тип"), tr("Ссылающийся объект"), tr("Поле"), tr("Уровень"), tr("Значение")])
            table.setSelectionBehavior(QAbstractItemView.SelectRows)
            table.setEditTriggers(QAbstractItemView.NoEditTriggers)
            table.setAlternatingRowColors(True)
            for row, (kind, oid, fid, level, raw, obj) in enumerate(hits):
                table.setItem(row, 0, QTableWidgetItem(tr(KIND_LABELS.get(kind, kind))))
                table.setItem(row, 1, QTableWidgetItem(obj.label if obj else oid))
                table.setItem(row, 2, QTableWidgetItem(fid))
                table.setItem(row, 3, QTableWidgetItem(str(level)))
                table.setItem(row, 4, QTableWidgetItem(raw))
            table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
            table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
            table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
            table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
            table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
            table.cellDoubleClicked.connect(lambda row, _col: self._navigate_to_object(
                hits[row][0], hits[row][1], dialog))
            layout.addWidget(table, 1)
            layout.addWidget(QLabel(tr("Дважды щёлкните строку, чтобы открыть ссылающийся объект.")))
        else:
            layout.addWidget(QLabel(tr("Ссылок на этот объект не найдено.")))
        close_button = QPushButton(tr("Закрыть"))
        close_button.clicked.connect(dialog.accept)
        layout.addWidget(close_button)
        dialog.resize(850, 520)
        dialog.exec()

    def _navigate_to_object(self, kind, object_id, dialog=None):
        self._object_kind_actions.get(kind, self._object_kind_actions[None]).setChecked(True)
        self.search_edit.clear()
        self.filter_widget._clear()
        self._selection = (kind, object_id)
        self._reload_tree()
        if dialog is not None:
            dialog.accept()

    def _show_asset_users(self, asset_path, asset_type=""):
        if self.db is None or not asset_path.strip():
            return
        rows = self.db.objects_using_asset(asset_path)
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Использования ассета · {len(rows)}")
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(f"{asset_type.title()}: {asset_path}"))
        if rows:
            table = QTableWidget(len(rows), 5, dialog)
            table.setHorizontalHeaderLabels([tr("Тип объекта"), tr("Объект"), tr("Поле"), tr("Уровень"), tr("Путь")])
            table.setSelectionBehavior(QAbstractItemView.SelectRows)
            table.setEditTriggers(QAbstractItemView.NoEditTriggers)
            table.setAlternatingRowColors(True)
            for row, (kind, oid, fid, level, row_type, path) in enumerate(rows):
                obj = self.db.get_object(kind, oid)
                table.setItem(row, 0, QTableWidgetItem(tr(KIND_LABELS.get(kind, kind))))
                table.setItem(row, 1, QTableWidgetItem(obj.label if obj else oid))
                table.setItem(row, 2, QTableWidgetItem(fid))
                table.setItem(row, 3, QTableWidgetItem(str(level)))
                table.setItem(row, 4, QTableWidgetItem(path))
            table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
            table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
            table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
            table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
            table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
            table.cellDoubleClicked.connect(lambda row, _col: self._navigate_to_object(
                rows[row][0], rows[row][1], dialog))
            layout.addWidget(table, 1)
            layout.addWidget(QLabel(tr("Дважды щёлкните строку, чтобы открыть объект.")))
        else:
            layout.addWidget(QLabel(tr("Использований не найдено.")))
        close_button = QPushButton(tr("Закрыть"))
        close_button.clicked.connect(dialog.accept)
        layout.addWidget(close_button)
        dialog.resize(900, 520)
        dialog.exec()

    def _get_ref_ids(self, kind):
        if self.db is None:
            return []
        ids: set[str] = set()
        if self.db._slk_table_exists.get(kind):
            try:
                for r in self.db._db.execute(
                        f'SELECT DISTINCT "object_id" FROM "{kind}" '
                        f'WHERE "object_id" IS NOT NULL '
                        f'AND "object_id" <> \'\''):
                    if r[0]:
                        ids.add(r[0])
            except Exception:
                pass
        try:
            for r in self.db._db.execute(
                    "SELECT object_id FROM map_object WHERE kind=?",
                    (kind,)):
                if r[0]:
                    ids.add(r[0])
        except Exception:
            pass
        return sorted(ids)

    def _on_icon_loaded(self, key: str, w: int, h: int, rgba: bytes):
        if self.icons is None or self.sender() is not self.icons.signals:
            return
        if not self._icon_update_timer.isActive():
            self._icon_update_timer.start()

    def _flush_icon_update(self):
        if self.icons:
            self.act_balance.setIcon(self.icons.get("ReplaceableTextures/CommandButtons/BTNBattleRoar.blp"))
            if self.property_views.mode == "rpg":
                self.property_views.card.refresh_icon()
        try:
            self.field_table.viewport().update()
            self.tree.viewport().update()
        except RuntimeError:
            pass

    def _update_spell_status(self) -> None:
        checker = get_default_checker()
        if checker.is_available():
            diag = checker.diagnostics()
            short = diag.splitlines()[-1] if diag else "активна"
            self.spell_status_label.setText(tr("Орфография: {status}", status=short))
            self.spell_status_label.setStyleSheet(
                "color:#9ee29e; font-size:11px;")
        else:
            self.spell_status_label.setText(tr("Орфография: НЕАКТИВНА"))
            self.spell_status_label.setStyleSheet(
                "color:#ffb380; font-size:11px;")

    def _show_spellcheck_diag(self) -> None:
        checker = get_default_checker()
        QMessageBox.information(
            self, tr("Проверка орфографии"),
            checker.diagnostics())

    def _refresh_mpq_status(self):
        text = self.app_settings.mpq_status_text()
        found = bool(self.app_settings.discovered_game_mpqs())
        self.mpq_status_label.setText(text)
        self.mpq_status_label.setStyleSheet(
            "color:#9ee29e;" if found else "color:#ffb380;")

    def _refresh_undo_actions(self):
        self.act_undo.setEnabled(self.undo.can_undo())
        self.act_redo.setEnabled(self.undo.can_redo())
        self.act_undo.setText(
            tr("Отменить: {action}", action=self.undo.undo_label()[:30])
            if self.undo.can_undo() else tr("Отменить"))
        self.act_redo.setText(
            tr("Повторить: {action}", action=self.undo.redo_label()[:30])
            if self.undo.can_redo() else tr("Повторить"))

    def _update_title(self):
        self.act_new.setEnabled(self.session is not None and self.db is not None)
        if self.session is None:
            self.setWindowTitle("WC3 Map Editor")
            self.workspace_map.setText(tr("Карта не открыта"))
            self.workspace_map.setToolTip("")
            return
        mark = "*" if self._dirty else ""
        name = f"{mark}{self.session.map_path.name}"
        self.workspace_map.setText(self.workspace_map.fontMetrics().elidedText(name, Qt.ElideMiddle, 250))
        self.workspace_map.setToolTip(name)
        self.setWindowTitle(
            f"{mark}{self.session.map_path.name} — WC3 Map Editor")

    def _close_session(self):
        self._stop_asset_warmup()
        self._tree_generation += 1
        self._tree_snapshots.clear()
        self._search_timer.stop()
        self._discard_queued_tree_loads()
        session = self.session
        # Let readers release SQLite/asset handles before removing the
        # extracted tree. All of these pools may have work tied to this map.
        for pool_name in ("_data_pool", "_source_open_pool", "_terrain_preload_pool"):
            pool = getattr(self, pool_name, None)
            if pool is not None:
                pool.waitForDone()
        self._asset_warmup_pool.waitForDone(250)
        if self.icons is not None:
            self.icons._pool.clear()
            self.icons._pool.waitForDone()
            self.icons = None
        if self.db is not None:
            self.db.close()
            self.db = None
        try:
            self.notes_edit.blockSignals(True)
            self.notes_edit.setPlainText("")
            self.notes_edit.blockSignals(False)
        except RuntimeError:
            pass 
            
        self.session = None
        self.act_api_report.setEnabled(False)
        self.act_api_report.setText(tr("Библиотеки TriggerAPI…"))
        if session is not None:
            try:
                if isinstance(session, MapSession):
                    session.cleanup(keep_extracted=not self._dirty)
                else:
                    session.cleanup()
            except OSError as exc:
                self.status.showMessage(f"Не удалось удалить рабочую папку: {exc}", 10000)
        self._selection = None
        self._selections = []
        self._tree_initialized = False
        self._clipboard = []
        self._field_clipboard = None
        self.tree_model.set_icon_cache(None)
        self.tree_model.rebuild({})
        self.field_model.clear()
        self.field_model.set_db(None)
        self.filter_widget.set_db(None)

    def _maybe_save(self, after_save=None) -> bool:
        if not self._dirty or self.session is None:
            return True
        r = QMessageBox.question(
            self, tr("Несохранённые изменения"),
            tr("БД изменена, но не сохранена в карту. Сохранить?"),
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            self.save_map(False, on_saved=after_save)
            return False
        if r == QMessageBox.Discard:
            return True
        return False

    def _restore_geometry(self):
        g = self.settings.value("geometry")
        if g is not None:
            self.restoreGeometry(g)

    def closeEvent(self, event):
        update, self._restart_update = self._restart_update, None
        if self._open_task is not None:
            event.ignore()
            self.status.showMessage(tr("Дождитесь завершения открытия карты."))
            return
        if self._save_task is not None:
            event.ignore()
            return
        if not self._close_tool_windows():
            event.ignore()
            return
        # Сохраняем последние заметки в БД до диалога о несохранённых
        # изменениях — иначе при «Cancel» они потеряются.
        self._flush_notes()
        after_save = (lambda: self.restart_for_update(update)) if update else self.close
        if not self._maybe_save(after_save):
            event.ignore()
            return
        if update is not None and not update():
            event.ignore()
            return
        self.settings.setValue("geometry", self.saveGeometry())
        self._close_session()
        event.accept()

    def _on_notes_changed(self) -> None:
        if self.db is None:
            return
        if not self._dirty:
            self._dirty = True
            self._update_title()
        self._notes_timer.start()

    def _flush_notes(self) -> None:
        """Принудительно записать заметки в БД (не дожидаясь таймера)."""
        if self._notes_timer.isActive():
            self._notes_timer.stop()
        self._save_notes()

    def _save_notes(self) -> None:
        if self.db is None:
            return
        text = self.notes_edit.toPlainText()
        try:
            self.db._db.execute(
                "INSERT INTO map_notes (pk, content, updated_at) "
                "VALUES (1, ?, datetime('now')) "
                "ON CONFLICT(pk) DO UPDATE SET "
                "content=excluded.content, updated_at=excluded.updated_at",
                (text,),
            )
            self.db.commit()
        except Exception as e:
            print(f"[notes] save: {e}")

    def _load_notes(self) -> None:
        if self.db is None:
            self.notes_edit.setPlainText("")
            return
        try:
            row = self.db._db.execute(
                "SELECT content FROM map_notes WHERE pk=1"
            ).fetchone()
        except Exception:
            row = None
        self.notes_edit.blockSignals(True)
        self.notes_edit.setPlainText(row[0] if row and row[0] else "")
        self.notes_edit.blockSignals(False)

    def _open_diagnostics(self):
        if self._raise_tool("diagnostics"):
            return
        if self.session is None or self.db is None:
            QMessageBox.information(self, tr("Диагностика"), tr("Сначала откройте карту."))
            return
        from ui.map_diagnostics import DiagnosticsDialog
        self._show_tool("diagnostics", DiagnosticsDialog(self))

    def _open_workshop(self):
        if self._raise_tool("workshop"):
            self._tool_windows["workshop"].refresh()
            return
        if sys.platform != "win32":
            QMessageBox.information(self, tr("Мастерская ИИ"), tr("Локальная сборка Мастерской предназначена для Windows."))
            return
        from ui.workshop import WorkshopDialog
        self._show_tool("workshop", WorkshopDialog(self))

    def _open_cleanup(self):
        if self.session is None or self.db is None or self._raise_tool("cleanup"):
            return
        from ui.cleanup import CleanupDialog
        dlg = CleanupDialog(self.db, self.session, self)
        def cleaned():
            self._dirty = True
            self._update_title()
            self._reload_tree()

        dlg.changesApplied.connect(cleaned)
        self._show_tool("cleanup", dlg)

def apply_dark_theme(app):
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 10))
    palette = QPalette()
    for role, color in (
        (QPalette.Window, "#141619"),
        (QPalette.WindowText, "#e1e4e9"),
        (QPalette.Base, "#17191e"),
        (QPalette.AlternateBase, "#1b1e24"),
        (QPalette.ToolTipBase, "#22262e"),
        (QPalette.ToolTipText, "#f1eee8"),
        (QPalette.Text, "#e1e4e9"),
        (QPalette.Button, "#20242b"),
        (QPalette.ButtonText, "#e1e4e9"),
        (QPalette.BrightText, "#ff9898"),
        (QPalette.Link, "#edbd6e"),
        (QPalette.Highlight, "#393024"),
        (QPalette.HighlightedText, "#fff2dc"),
        (QPalette.PlaceholderText, "#9ca6b5"),
    ):
        palette.setColor(role, QColor(color))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        palette.setColor(QPalette.Disabled, role, QColor("#7b879b"))
    app.setPalette(palette)
    app.setStyleSheet("""
        QMenuBar, QToolBar, QStatusBar { background: #101216; }
        QMenuBar::item { padding: 5px 9px; }
        QMenuBar::item:selected { background: #393024; }
        QToolBar { border: 0; border-bottom: 1px solid #2b3038; spacing: 5px; padding: 5px 8px; }
        QToolBar::separator { background: #343a44; width: 1px; margin: 4px 6px; }
        QStatusBar { border-top: 1px solid #343a44; }
        QStatusBar::item { border: 0; }
        QMenu { background: #191c21; border: 1px solid #343a44; padding: 4px; }
        QMenu::item { padding: 6px 24px 6px 12px; border-radius: 4px; }
        QMenu::item:selected { background: #393024; }
        QTableWidget { gridline-color: #30343c; }
        QHeaderView::section {
            background: #1b1e24; border: 0; border-bottom: 1px solid #343a44;
            padding: 6px 8px;
        }
        QTreeView#objectTree::item { padding: 2px 4px; }
        QTreeView#fieldTree::item { padding: 5px 6px; min-height: 24px; }
        QTreeView#objectTree::branch, QTreeView#fieldTree::branch { background: transparent; }
        QTreeView, QTableWidget, QListWidget, QGraphicsView {
            border: 1px solid #2b3038;
        }
        QTreeView#objectTree { background: #101216; alternate-background-color: #141619; border: 0; }
        QTreeView#fieldTree { border: 0; }
        QSplitter::handle, QMainWindow::separator { background: #2b3038; }
        QWidget#activityRail, QWidget#explorerPane { background: #101216; }
        QWidget#activityRail { border-right: 1px solid #2b3038; }
        #activityRail QToolButton { background: transparent; border: 1px solid transparent; padding: 0; }
        #activityRail QToolButton:hover, #activityRail QToolButton:checked {
            background: #393024; border-color: #6a5030;
        }
        QLabel#panelHeading, QLabel#workspaceMap {
            color: #c7cfda; padding: 7px 9px; font-weight: 600;
        }
        QToolButton#commandSearch { min-width: 166px; }
        QToolButton#primaryAction, QPushButton#compileSave {
            background: #dbab54; border-color: #dbab54; color: #18130c; font-weight: bold;
        }
        QToolButton#primaryAction:disabled, QPushButton#compileSave:disabled {
            background: #403a31; border-color: #524736; color: #aba398;
        }
        QDockWidget::title { background: #101216; padding: 6px; border-bottom: 1px solid #2b3038; }
        QPushButton, QToolButton {
            background: #20242b; border: 1px solid #343a44;
            border-radius: 4px; padding: 5px 9px;
        }
        QToolButton[popupMode="2"] { padding-right: 17px; }
        QToolButton#objectFilterButton:checked { background: #393024; border-color: #9a7639; }
        QPushButton:hover, QToolButton:hover { border-color: #dca94d; }
        QPushButton:pressed, QToolButton:pressed { background: #393024; }
        QPushButton:disabled, QToolButton:disabled {
            background: #1b1e24; border-color: #2b3038;
        }
        QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {
            background: #17191e; border: 1px solid #343a44;
            border-radius: 4px; padding: 5px;
        }
        QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
            border-color: #dca94d;
        }
        QTabWidget::pane { border: 1px solid #2b3038; }
        QTabBar::tab {
            background: #101216; padding: 7px 12px;
            border-top: 2px solid transparent;
        }
        QTabBar::tab:selected { background: #1b1e24; border-top-color: #dca94d; }
        QScrollBar:vertical { background: #15171b; width: 11px; }
        QScrollBar:horizontal { background: #15171b; height: 11px; }
        QScrollBar::handle { background: #424852; min-width: 24px; min-height: 24px; }
        QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
        QToolTip { color: #f1eee8; background: #22262e; border: 1px solid #424852; padding: 4px; }
    """)


def _install_bundled_api_samples() -> None:
    """Copy bundled API examples beside the executable without replacing user files."""
    if not getattr(sys, "frozen", False):
        return
    executable_dir = Path(sys.executable).resolve().parent
    bundle_root = Path(getattr(sys, "_MEIPASS", executable_dir))
    candidates = (bundle_root / "APIs", executable_dir / "_internal" / "APIs")
    source = next((path for path in candidates if path.is_dir()), None)
    if source is None:
        logging.getLogger("app").warning(
            "Bundled API examples were not found in %s", candidates)
        return
    target = executable_dir / "APIs"
    from core.api_packages import install_bundled_packages
    install_bundled_packages(source, target)


def main() -> None:
    log_path = configure_logging()
    install_exception_logger()
    logging.getLogger("app").info("Application started; log file: %s", log_path)
    _install_bundled_api_samples()
    if os.name == "nt":
        from ctypes import windll

        # Compiler child processes inherit these flags. Report native faults
        # through their exit status instead of waiting on a Windows dialog.
        sem_failcriticalerrors = 0x0001
        sem_nogpfault_errorbox = 0x0002
        kernel = windll.kernel32
        kernel.SetErrorMode(kernel.GetErrorMode() | sem_failcriticalerrors | sem_nogpfault_errorbox)
    if sys.platform.startswith("linux") and Path("/proc/driver/nvidia/gpus").is_dir():
        # On Linux/NVIDIA, Chromium cannot import GBM buffers and switches to
        # Vulkan. Keep both Qt RHI and ANGLE on Vulkan; ANGLE's default OpenGL
        # renderer cannot create a backing context on this driver setup.
        backend = os.environ.get("QSG_RHI_BACKEND")
        if backend is None:
            os.environ["QSG_RHI_BACKEND"] = "vulkan"
            backend = "vulkan"
        if backend.casefold() == "vulkan":
            # This optional override can request device extensions that the
            # installed Vulkan ICD does not expose (reported by the user's log).
            os.environ.pop("QT_VULKAN_DEVICE_EXTENSIONS", None)
            flags = shlex.split(os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", ""))
            if not any(flag.startswith("--use-gl=") for flag in flags):
                flags.append("--use-gl=angle")
            if not any(flag.startswith("--use-angle=") for flag in flags):
                flags.append("--use-angle=vulkan")
            if not any(flag.startswith("--use-vulkan=") for flag in flags):
                flags.append("--use-vulkan=native")
            feature_flag = next((i for i, flag in enumerate(flags)
                                 if flag.startswith("--enable-features=")), None)
            if feature_flag is None:
                flags.append("--enable-features=Vulkan")
            else:
                features = flags[feature_flag].partition("=")[2].split(",")
                if "Vulkan" not in features:
                    features.append("Vulkan")
                    flags[feature_flag] = "--enable-features=" + ",".join(features)
            os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = shlex.join(flags)
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv)
    icon_path = Path(__file__).resolve().with_name("icon.ico")
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))
    app.setApplicationName("WC3 Map Editor")
    app.setOrganizationName("wc3tools")
    install_qt_translation(app)
    apply_dark_theme(app)
    w = MainWindow()
    w.show()
    w._updates.start()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
