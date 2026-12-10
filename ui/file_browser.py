# file_browser.py
"""Обозреватель файлов карты.

Возможности:
  • Навигация: [⌂ Корень] [↑ Вверх] + breadcrumb + Backspace/Alt+↑;
  • Двойной клик по папке (в дереве или списке) — переход внутрь;
    одиночный клик — только выделение (чтобы можно было перетащить);
  • Групповые операции: Копировать / Вырезать / Вставить / Удалить /
    Переименовать / Переместить в папку...;
  • Drag & Drop между папками (в списке и на дерево слева) — Qt
    использует Qt.MoveAction по умолчанию;
  • Автопересборка war3map.imp после ЛЮБОЙ операции (debounce 200 мс);
  • Защита war3map.* / war3map.db от удаления/перемещения/переименования.

Все операции работают на extracted_dir. При следующем Save из редактора
repack синхронизирует изменения с MPQ: drop_missing удалит из архива
то, чего нет в extracted_dir; add добавит новое.
"""
from __future__ import annotations

from utils.i18n import tr
import shutil
from pathlib import Path

from PySide6.QtCore import (
    Qt, QModelIndex, QDir, QSize, QTimer, QSortFilterProxyModel,
    QItemSelectionModel,
)
from PySide6.QtGui import QAction, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QTreeView, QListView,
    QPushButton, QLabel, QFileDialog, QInputDialog, QMessageBox,
    QDialogButtonBox, QFileSystemModel, QAbstractItemView, QSplitter,
    QWidget, QMenu, QToolButton, QCheckBox, QPlainTextEdit, QScrollArea,
)

from core.mpq import _write_imp


# ─────────────────────────── helpers ───────────────────────────

def _is_protected_name(name: str) -> bool:
    """Файлы, которые нельзя удалять/перемещать/переименовывать."""
    lower = name.casefold()
    if lower == "war3map.db":
        return True
    if lower.startswith("war3map.") and lower != "war3map.imp":
        return True
    return False


def _is_system_map_file(name: str) -> bool:
    lower = name.casefold()
    return (lower.startswith("war3map") or lower.startswith("war3campaign")
            or lower in {"(listfile)", "(attributes)", "(signature)"})


def _resolve_conflict(dst: Path) -> Path:
    if not dst.exists():
        return dst
    i = 1
    while True:
        cand = dst.parent / f"{dst.stem}_{i}{dst.suffix}"
        if not cand.exists():
            return cand
        i += 1


def _is_inside(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


# ─────────────────────────── model ───────────────────────────

class W3MapFileSystemModel(QFileSystemModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFilter(QDir.AllDirs | QDir.Files | QDir.NoDotAndDotDot)
        self.setReadOnly(False)

    def flags(self, index):
        flags = super().flags(index)
        if index.isValid() and _is_protected_name(self.fileName(index)):
            flags &= ~Qt.ItemIsEditable
            flags &= ~Qt.ItemIsDragEnabled
            flags &= ~Qt.ItemIsDropEnabled
        return flags


class W3MapFileFilterProxy(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.show_system_files = False
        self.setDynamicSortFilter(True)
        self.setRecursiveFilteringEnabled(True)

    def filterAcceptsRow(self, source_row, source_parent):
        model = self.sourceModel()
        index = model.index(source_row, 0, source_parent)
        if not index.isValid():
            return False
        if model.isDir(index) or self.show_system_files:
            return True
        return not _is_system_map_file(model.fileName(index))


# ─────────────────────────── dialog ───────────────────────────

class FileBrowserDialog(QDialog):
    def __init__(self, extracted_dir: Path, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Файлы карты"))
        self.resize(1100, 750)

        self._root = Path(extracted_dir).resolve()
        self._modified = False
        self._current_dir = self._root
        self._clipboard: list[Path] = []
        self._clipboard_is_cut = False

        # Модель
        self.model = W3MapFileSystemModel(self)
        self.model.setRootPath(str(self._root))
        self.model.fileRenamed.connect(self._on_file_renamed)
        self.proxy = W3MapFileFilterProxy(self)
        self.proxy.setSourceModel(self.model)

        # Левый tree
        self.tree = QTreeView()
        self.tree.setModel(self.proxy)
        self.tree.setRootIndex(self.proxy.mapFromSource(self.model.index(str(self._root))))
        self.tree.setColumnHidden(1, True)
        self.tree.setColumnHidden(2, True)
        self.tree.setColumnHidden(3, True)
        self.tree.setHeaderHidden(True)
        self.tree.setDragDropMode(QAbstractItemView.DragDrop)
        self.tree.setDefaultDropAction(Qt.MoveAction)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        # Двойной клик в дереве — навигация. Одиночный клик — только
        # выделение (чтобы можно было перетащить папку в корень).
        self.tree.doubleClicked.connect(self._on_tree_double_click)

        # Правый list
        self.list_view = QListView()
        self.list_view.setModel(self.proxy)
        self.list_view.setViewMode(QListView.IconMode)
        self.list_view.setIconSize(QSize(32, 32))
        self.list_view.setGridSize(QSize(100, 80))
        self.list_view.setResizeMode(QListView.Adjust)
        self.list_view.setDragDropMode(QAbstractItemView.DragDrop)
        self.list_view.setDefaultDropAction(Qt.MoveAction)
        self.list_view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list_view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list_view.customContextMenuRequested.connect(self._list_menu)
        self.list_view.doubleClicked.connect(self._on_double_click)

        # Навигация
        self.root_btn = QToolButton()
        self.root_btn.setText("⌂")
        self.root_btn.setToolTip("В корень карты")
        self.root_btn.clicked.connect(self._navigate_root)

        self.up_btn = QToolButton()
        self.up_btn.setText("↑")
        self.up_btn.setToolTip("На уровень вверх (Backspace / Alt+↑)")
        self.up_btn.clicked.connect(self._navigate_up)

        self.breadcrumb_widget = QWidget()
        self.breadcrumb_layout = QHBoxLayout(self.breadcrumb_widget)
        self.breadcrumb_layout.setContentsMargins(0, 0, 0, 0)
        self.breadcrumb_layout.setSpacing(2)
        self.breadcrumb_layout.addStretch(1)

        nav_bar = QHBoxLayout()
        nav_bar.setContentsMargins(0, 0, 0, 0)
        nav_bar.addWidget(self.root_btn)
        nav_bar.addWidget(self.up_btn)
        nav_bar.addWidget(self.breadcrumb_widget, 1)

        # Splitter
        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self.tree)

        right_w = QWidget()
        right_l = QVBoxLayout(right_w)
        right_l.setContentsMargins(0, 0, 0, 0)
        right_l.addLayout(nav_bar)
        right_l.addWidget(self.list_view, 1)

        splitter.addWidget(right_w)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 3)

        # Кнопки
        self.add_file_btn = QPushButton("Добавить файл...")
        self.add_folder_btn = QPushButton("Добавить папку...")
        self.mkdir_btn = QPushButton("Создать папку...")
        self.move_to_btn = QPushButton("Переместить в...")
        self.delete_btn = QPushButton(tr("Удалить"))
        self.rebuild_imp_btn = QPushButton("Пересобрать imp")
        self.show_system_files = QCheckBox("Показать системные файлы карты")
        self.show_system_files.setChecked(False)
        self.show_system_files.toggled.connect(self._set_show_system_files)

        row = QHBoxLayout()
        row.addWidget(self.add_file_btn)
        row.addWidget(self.add_folder_btn)
        row.addWidget(self.mkdir_btn)
        row.addWidget(self.move_to_btn)
        row.addWidget(self.delete_btn)
        row.addWidget(self.show_system_files)
        row.addStretch(1)
        row.addWidget(self.rebuild_imp_btn)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.addLayout(row)
        lay.addWidget(splitter, 1)
        lay.addWidget(buttons)

        self.add_file_btn.clicked.connect(self._add_file)
        self.add_folder_btn.clicked.connect(self._add_folder)
        self.mkdir_btn.clicked.connect(self._mkdir)
        self.move_to_btn.clicked.connect(self._move_to_dialog)
        self.delete_btn.clicked.connect(self._delete)
        self.rebuild_imp_btn.clicked.connect(self._rebuild_imp)

        self.list_view.selectionModel().selectionChanged.connect(
            self._on_list_selection_changed)

        # Debounce imp
        self._imp_timer = QTimer(self)
        self._imp_timer.setSingleShot(True)
        self._imp_timer.setInterval(200)
        self._imp_timer.timeout.connect(self._rebuild_imp)

        self._setup_actions()
        self._navigate_to(self._root)

    # ─────────── shortcuts ───────────

    def _setup_actions(self):
        def mk(shortcut, slot):
            a = QAction(self.list_view)
            if isinstance(shortcut, (list, tuple)):
                a.setShortcuts([QKeySequence(s) for s in shortcut])
            else:
                a.setShortcut(QKeySequence(shortcut))
            a.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            a.triggered.connect(slot)
            self.list_view.addAction(a)
            return a

        self.act_copy = mk(QKeySequence.Copy, self._copy_selection)
        self.act_cut = mk(QKeySequence.Cut, self._cut_selection)
        self.act_paste = mk(QKeySequence.Paste, self._paste)
        self.act_delete = mk(QKeySequence.Delete, self._delete)
        self.act_rename = mk(Qt.Key_F2, self._rename_selected)
        self.act_up = mk([Qt.Key_Backspace, "Alt+Up"], self._navigate_up)

    # ─────────── навигация ───────────

    def _source_index(self, index: QModelIndex) -> QModelIndex:
        if index.isValid() and index.model() is self.proxy:
            return self.proxy.mapToSource(index)
        return index

    def _path(self, index: QModelIndex) -> Path:
        source_index = self._source_index(index)
        return Path(self.model.filePath(source_index)) if source_index.isValid() else self._root

    def _set_show_system_files(self, show: bool):
        self.proxy.show_system_files = bool(show)
        self.proxy.invalidateFilter()
        self._navigate_to(self._current_dir)

    def _navigate_to(self, path: Path):
        try:
            path = Path(path).resolve()
        except OSError:
            return

        if not _is_inside(path, self._root):
            path = self._root
        if not path.is_dir():
            path = path.parent

        self._current_dir = path
        idx = self.proxy.mapFromSource(self.model.index(str(path)))
        if idx.isValid():
            self.list_view.setRootIndex(idx)
            # Развернуть родителей в дереве
            parent = idx.parent()
            while parent.isValid():
                self.tree.setExpanded(parent, True)
                parent = parent.parent()
            # Не меняем текущий индекс, чтобы не сломать выделение
            # папок при перемещении. Просто скроллим к нужному.

        self._update_breadcrumb()
        self._update_delete_button()
        self.up_btn.setEnabled(path != self._root)

    def _navigate_root(self):
        self._navigate_to(self._root)

    def _navigate_up(self):
        if self._current_dir == self._root:
            return
        self._navigate_to(self._current_dir.parent)

    def _on_tree_double_click(self, index):
        """Двойной клик в дереве — навигация внутрь папки."""
        if not index.isValid():
            return
        p = self._path(index)
        if p.is_dir():
            self._navigate_to(p)

    def _on_double_click(self, index):
        """Двойной клик в списке — навигация внутрь папки."""
        if not index.isValid():
            return
        p = self._path(index)
        if p.is_file():
            self._open_preview(p)
        if p.is_dir():
            self._navigate_to(p)

    def _open_preview(self, path: Path):
        suffix = path.suffix.casefold()
        if suffix in {".mdx", ".mdl"}:
            self._preview_model(path)
        elif suffix in {".blp", ".png", ".jpg", ".jpeg", ".bmp", ".tga"}:
            self._preview_image(path)
        elif suffix in {
            ".txt", ".j", ".ai", ".pld", ".lua", ".ini", ".slk",
            ".fdf", ".toc", ".xml", ".json", ".wts", ".cfg", ".md",
        }:
            self._edit_text(path)
        else:
            self._preview_hex(path)

    def _preview_model(self, path: Path):
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Предпросмотр модели — {path.name}")
        dialog.resize(960, 720)
        layout = QVBoxLayout(dialog)
        try:
            from ui.model_preview import ModelPreview
            from utils.settings import AppSettings
            preview = ModelPreview(self._root, AppSettings().discovered_game_mpqs(), dialog)
            layout.addWidget(preview, 1)
            preview.load(str(path))
        except Exception as exc:
            QMessageBox.warning(self, tr("Предпросмотр модели"), str(exc))
            return
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(dialog.reject)
        buttons.accepted.connect(dialog.accept)
        layout.addWidget(buttons)
        dialog.exec()

    def _preview_image(self, path: Path):
        try:
            from PIL import Image
            import io
            if path.suffix.casefold() == ".blp":
                from blp import decode_blp_file
                decoded = decode_blp_file(path)
                image = Image.frombytes("RGBA", (decoded.width, decoded.height), decoded.rgba)
            else:
                with Image.open(path) as source:
                    image = source.convert("RGBA")
            dimensions = image.size
            image.thumbnail((1600, 1100), Image.Resampling.LANCZOS)
            stream = io.BytesIO()
            image.save(stream, format="PNG")
            pixmap = QPixmap()
            if not pixmap.loadFromData(stream.getvalue(), "PNG"):
                raise ValueError("Формат изображения не удалось прочитать.")
        except Exception as exc:
            QMessageBox.warning(self, tr("Предпросмотр изображения"),
                                f"Не удалось открыть {path.name}:\n{exc}")
            return

        dialog = QDialog(self)
        dialog.setWindowTitle(f"Предпросмотр изображения — {path.name}")
        dialog.resize(920, 700)
        layout = QVBoxLayout(dialog)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        label = QLabel()
        label.setAlignment(Qt.AlignCenter)
        label.setPixmap(pixmap)
        scroll.setWidget(label)
        layout.addWidget(scroll, 1)
        layout.addWidget(QLabel(f"{dimensions[0]} × {dimensions[1]} px"))
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(dialog.reject)
        buttons.accepted.connect(dialog.accept)
        layout.addWidget(buttons)
        dialog.exec()

    def _edit_text(self, path: Path):
        try:
            if path.stat().st_size > 8 * 1024 * 1024:
                raise ValueError("Текстовый файл больше 8 МБ.")
            raw = path.read_bytes()
            text = None
            encoding = "utf-8"
            for candidate in ("utf-8-sig", "cp1251", "cp1252"):
                try:
                    text = raw.decode(candidate)
                    encoding = candidate
                    break
                except UnicodeDecodeError:
                    continue
            if text is None:
                raise ValueError("Файл не удалось декодировать как текст.")
        except Exception as exc:
            QMessageBox.warning(self, tr("Текстовый файл"), str(exc))
            return

        dialog = QDialog(self)
        dialog.setWindowTitle(f"Текстовый файл — {path.name}")
        dialog.resize(900, 680)
        layout = QVBoxLayout(dialog)
        editor = QPlainTextEdit()
        editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        editor.setStyleSheet("font-family: monospace;")
        editor.setPlainText(text)
        layout.addWidget(editor, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText(tr("Сохранить файл"))
        buttons.accepted.connect(lambda: self._save_text_file(path, editor, encoding, dialog))
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()

    def _save_text_file(self, path: Path, editor: QPlainTextEdit,
                        encoding: str, dialog: QDialog):
        try:
            path.write_bytes(editor.toPlainText().encode(encoding))
            self._modified = True
            self._rebuild_imp()
            dialog.accept()
        except Exception as exc:
            QMessageBox.critical(self, tr("Ошибка сохранения"), str(exc))

    def _preview_hex(self, path: Path):
        try:
            with path.open("rb") as stream:
                data = stream.read(512)
            size = path.stat().st_size
            lines = [f"Файл: {path.name}", f"Размер: {size} байт", ""]
            for offset in range(0, len(data), 16):
                chunk = data[offset:offset + 16]
                hex_part = " ".join(f"{value:02X}" for value in chunk)
                text_part = "".join(chr(value) if 32 <= value < 127 else "."
                                    for value in chunk)
                lines.append(f"{offset:08X}  {hex_part:<47}  {text_part}")
        except OSError as exc:
            QMessageBox.warning(self, tr("Предпросмотр файла"), str(exc))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Сведения о файле — {path.name}")
        layout = QVBoxLayout(dialog)
        editor = QPlainTextEdit("\n".join(lines))
        editor.setReadOnly(True)
        editor.setStyleSheet("font-family: monospace;")
        layout.addWidget(editor)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(dialog.reject)
        buttons.accepted.connect(dialog.accept)
        layout.addWidget(buttons)
        dialog.resize(720, 420)
        dialog.exec()

    def _update_breadcrumb(self):
        while self.breadcrumb_layout.count():
            it = self.breadcrumb_layout.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()

        try:
            rel = self._current_dir.relative_to(self._root)
            parts = [] if str(rel) == "." else list(rel.parts)
        except ValueError:
            parts = []

        crumbs = [(tr("Карта"), self._root)]
        accum = self._root
        for part in parts:
            accum = accum / part
            crumbs.append((part, accum))

        for i, (label, path) in enumerate(crumbs):
            if i > 0:
                sep = QLabel("/")
                sep.setStyleSheet("color:#888; padding:0 2px;")
                self.breadcrumb_layout.addWidget(sep)

            is_last = (i == len(crumbs) - 1)
            if is_last:
                lbl = QLabel(label)
                lbl.setStyleSheet(
                    "color:#ddd; padding:2px 6px; font-weight:bold;")
                self.breadcrumb_layout.addWidget(lbl)
            else:
                btn = QPushButton(label)
                btn.setFlat(True)
                btn.setCursor(Qt.PointingHandCursor)
                btn.setStyleSheet(
                    "QPushButton { background:transparent; color:#6cb8ff; "
                    "padding:2px 6px; border:none; }"
                    "QPushButton:hover { text-decoration:underline; }")
                btn.clicked.connect(
                    lambda _=False, p=path: self._navigate_to(p))
                self.breadcrumb_layout.addWidget(btn)

        self.breadcrumb_layout.addStretch(1)

    # ─────────── выбор ───────────

    def _selected_paths(self) -> list[Path]:
        return [self._path(idx)
                for idx in self.list_view.selectedIndexes()
                if idx.isValid()]

    def _current_target_dir(self) -> Path:
        sel = self._selected_paths()
        if len(sel) == 1 and sel[0].is_dir():
            return sel[0]
        return self._current_dir

    def _on_list_selection_changed(self, *_):
        self._update_delete_button()

    def _update_delete_button(self):
        allowed = [p for p in self._selected_paths()
                   if not _is_protected_name(p.name)]
        enabled = bool(allowed)
        self.delete_btn.setEnabled(enabled)
        if hasattr(self, "act_delete"):
            self.act_delete.setEnabled(enabled)

    # ─────────── copy / cut / paste ───────────

    def _copy_selection(self):
        paths = [p for p in self._selected_paths()
                 if not _is_protected_name(p.name)]
        if not paths:
            return
        self._clipboard = paths
        self._clipboard_is_cut = False

    def _cut_selection(self):
        paths = [p for p in self._selected_paths()
                 if not _is_protected_name(p.name)]
        if not paths:
            return
        self._clipboard = paths
        self._clipboard_is_cut = True

    def _paste(self, target_dir: Path | None = None):
        if not self._clipboard:
            return
        dest = (target_dir if target_dir is not None
                else self._current_target_dir())
        if not dest.is_dir():
            QMessageBox.warning(self, tr("Ошибка"),
                                "Целевая папка не существует.")
            return

        errors: list[str] = []
        done = 0
        for src in list(self._clipboard):
            if not src.exists():
                errors.append(f"{src.name}: источник не найден")
                continue
            if src.is_dir() and _is_inside(dest, src):
                errors.append(
                    f"{src.name}: нельзя вставить папку в саму себя")
                continue
            target = dest / src.name
            if target.resolve() == src.resolve():
                continue
            if target.exists():
                target = _resolve_conflict(target)
            try:
                if self._clipboard_is_cut:
                    shutil.move(str(src), str(target))
                else:
                    if src.is_dir():
                        shutil.copytree(str(src), str(target))
                    else:
                        shutil.copy2(str(src), str(target))
                done += 1
            except Exception as e:
                errors.append(f"{src.name}: {e}")

        if self._clipboard_is_cut:
            self._clipboard = []
            self._clipboard_is_cut = False

        if done:
            self._modified = True
            self._rebuild_imp()
        if errors:
            QMessageBox.warning(
                self, tr("Ошибки вставки"),
                f"Вставлено: {done}\nОшибок: {len(errors)}\n\n"
                + "\n".join(errors[:10]))

    # ─────────── move to... ───────────

    def _move_to_dialog(self):
        sel = [p for p in self._selected_paths()
               if not _is_protected_name(p.name)]
        if not sel:
            QMessageBox.information(
                self, "Переместить",
                "Сначала выберите файлы или папки.")
            return

        dlg = QFileDialog(self, tr("Переместить в папку"))
        dlg.setFileMode(QFileDialog.Directory)
        dlg.setOption(QFileDialog.ShowDirsOnly, True)
        dlg.setDirectory(str(self._current_dir))
        if dlg.exec() != QDialog.Accepted:
            return

        target_dir = Path(dlg.selectedFiles()[0]).resolve()
        if not _is_inside(target_dir, self._root):
            QMessageBox.warning(
                self, tr("Ошибка"),
                "Целевая папка должна быть внутри карты.")
            return

        errors: list[str] = []
        done = 0
        for src in sel:
            if src.is_dir() and _is_inside(target_dir, src):
                errors.append(
                    f"{src.name}: нельзя переместить папку в саму себя")
                continue
            dst = target_dir / src.name
            if dst.resolve() == src.resolve():
                continue
            if dst.exists():
                dst = _resolve_conflict(dst)
            try:
                shutil.move(str(src), str(dst))
                done += 1
            except Exception as e:
                errors.append(f"{src.name}: {e}")

        if done:
            self._modified = True
            self._rebuild_imp()
            self._navigate_to(target_dir)
        if errors:
            QMessageBox.warning(
                self, "Ошибки перемещения",
                f"Перемещено: {done}\nОшибок: {len(errors)}\n\n"
                + "\n".join(errors[:10]))

    # ─────────── delete / rename ───────────

    def _delete(self):
        paths = self._selected_paths()
        if not paths:
            return
        allowed = [p for p in paths if not _is_protected_name(p.name)]
        if not allowed:
            QMessageBox.information(
                self, "Удаление",
                "Выбраны только защищённые файлы карты — "
                "удалить нельзя.")
            return
        if QMessageBox.question(
                self, tr("Удалить"),
                f"Удалить {len(allowed)} файл(ов)/папок БЕЗВОЗВРАТНО?"
        ) != QMessageBox.Yes:
            return

        errors: list[str] = []
        done = 0
        for p in allowed:
            try:
                if p.is_dir():
                    shutil.rmtree(p)
                else:
                    p.unlink()
                done += 1
            except Exception as e:
                errors.append(f"{p.name}: {e}")

        if done:
            self._modified = True
            self._rebuild_imp()
            if not self._current_dir.exists():
                self._navigate_root()
        if errors:
            QMessageBox.critical(
                self, "Ошибки удаления",
                f"Удалено: {done}\nОшибок: {len(errors)}\n\n"
                + "\n".join(errors[:10]))

    def _rename_selected(self):
        sel = self._selected_paths()
        if len(sel) != 1:
            return
        p = sel[0]
        if _is_protected_name(p.name):
            return
        new_name, ok = QInputDialog.getText(
            self, tr("Переименовать"), "Новое имя:", text=p.name)
        if not ok or not new_name or new_name == p.name:
            return
        new_path = p.parent / new_name
        if new_path.exists():
            QMessageBox.warning(
                self, tr("Ошибка"),
                "Файл с таким именем уже существует.")
            return
        try:
            p.rename(new_path)
            self._modified = True
            self._rebuild_imp()
        except Exception as e:
            QMessageBox.critical(self, tr("Ошибка"), str(e))

    # ─────────── add ───────────

    def _mkdir(self):
        d = self._current_dir
        name, ok = QInputDialog.getText(
            self, "Создать папку", "Имя папки:")
        if ok and name:
            try:
                (d / name).mkdir(parents=True, exist_ok=True)
                self._modified = True
                self._rebuild_imp()
            except Exception as e:
                QMessageBox.critical(self, tr("Ошибка"), str(e))

    def _add_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Файл для импорта", str(self._current_dir))
        if not path:
            return
        src = Path(path)
        dst = self._current_dir / src.name
        if dst.exists():
            QMessageBox.warning(
                self, tr("Ошибка"),
                "Файл с таким именем уже существует.")
            return
        try:
            dst.write_bytes(src.read_bytes())
            self._modified = True
            self._rebuild_imp()
        except Exception as e:
            QMessageBox.critical(self, tr("Ошибка"), str(e))

    def _add_folder(self):
        path = QFileDialog.getExistingDirectory(
            self, "Папка для импорта", str(self._current_dir))
        if not path:
            return
        src = Path(path)
        dst_base = self._current_dir / src.name
        if dst_base.exists():
            if QMessageBox.question(
                    self, "Папка существует",
                    f"Папка '{src.name}' уже существует. Объединить?"
            ) != QMessageBox.Yes:
                return
        count = 0
        for f in src.rglob("*"):
            if f.is_file():
                rel = f.relative_to(src)
                dst = dst_base / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                try:
                    dst.write_bytes(f.read_bytes())
                    count += 1
                except Exception as e:
                    QMessageBox.warning(self, tr("Ошибка"), f"{dst}: {e}")
        if count:
            self._modified = True
            self._rebuild_imp()

    # ─────────── imp / model ───────────

    def _on_file_renamed(self, *_):
        self._modified = True
        if not self._current_dir.exists():
            self._navigate_root()
        if not self._imp_timer.isActive():
            self._imp_timer.start()

    def _rebuild_imp(self):
        imp = self._root / "war3map.imp"
        try:
            if imp.exists():
                imp.unlink()
            _write_imp(self._root)
        except Exception as e:
            print(f"[file_browser] rebuild_imp: {e}")

    # ─────────── context menus ───────────

    def _list_menu(self, pos):
        idx = self.list_view.indexAt(pos)
        if idx.isValid() and not self.list_view.selectionModel().isSelected(idx):
            self.list_view.selectionModel().select(
                idx, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
        menu = QMenu(self)
        a_copy = menu.addAction(tr("Копировать"))
        a_cut = menu.addAction("Вырезать")
        a_paste = menu.addAction(tr("Вставить"))
        a_paste.setEnabled(bool(self._clipboard))
        menu.addSeparator()
        a_rename = menu.addAction(tr("Переименовать"))
        a_move_to = menu.addAction("Переместить в...")
        a_delete = menu.addAction(tr("Удалить"))
        menu.addSeparator()
        a_open = menu.addAction("Открыть папку")
        a_preview = menu.addAction("Предпросмотр / текстовый редактор")

        sel = self._selected_paths()
        has_sel = bool(sel) or idx.isValid()
        if not has_sel:
            for a in (a_copy, a_cut, a_rename, a_delete, a_open,
                      a_move_to, a_preview):
                a.setEnabled(False)
        if len(sel) != 1:
            a_rename.setEnabled(False)
        if not any(not _is_protected_name(p.name) for p in sel):
            a_delete.setEnabled(False)
            a_copy.setEnabled(False)
            a_cut.setEnabled(False)
            a_move_to.setEnabled(False)
        if not (len(sel) == 1 and sel[0].is_dir()):
            a_open.setEnabled(False)
        if not (len(sel) == 1 and sel[0].is_file()):
            a_preview.setEnabled(False)

        chosen = menu.exec(self.list_view.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        if chosen == a_copy:      self._copy_selection()
        elif chosen == a_cut:     self._cut_selection()
        elif chosen == a_paste:   self._paste()
        elif chosen == a_rename:  self._rename_selected()
        elif chosen == a_move_to: self._move_to_dialog()
        elif chosen == a_delete:  self._delete()
        elif chosen == a_open:    self._navigate_to(sel[0])
        elif chosen == a_preview: self._open_preview(sel[0])

    def _tree_menu(self, pos):
        idx = self.tree.indexAt(pos)
        menu = QMenu(self)
        a_paste = menu.addAction(tr("Вставить сюда"))
        a_paste.setEnabled(bool(self._clipboard) and idx.isValid())
        a_new_folder = menu.addAction("Создать папку...")
        menu.addSeparator()
        a_open = menu.addAction("Открыть в списке")
        a_open.setEnabled(idx.isValid())

        chosen = menu.exec(self.tree.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        if chosen == a_paste and idx.isValid():
            p = self._path(idx)
            if p.is_dir():
                self._paste(target_dir=p)
        elif chosen == a_new_folder:
            base = (self._path(idx)
                    if idx.isValid() else self._root)
            name, ok = QInputDialog.getText(
                self, "Создать папку", "Имя папки:")
            if ok and name:
                try:
                    (base / name).mkdir(parents=True, exist_ok=True)
                    self._modified = True
                    self._rebuild_imp()
                except Exception as e:
                    QMessageBox.critical(self, tr("Ошибка"), str(e))
        elif chosen == a_open and idx.isValid():
            p = self._path(idx)
            if p.is_dir():
                self._navigate_to(p)

    # ─────────── properties ───────────

    @property
    def modified(self) -> bool:
        return self._modified

    def rebuild_imp(self):
        self._rebuild_imp()
