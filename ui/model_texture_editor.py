"""Edit the texture paths stored in a map model."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

from PySide6.QtCore import QObject, QRunnable, QStringListModel, Qt, QThreadPool, QTimer, Signal, Slot
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QCompleter, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QToolTip, QVBoxLayout,
)

from core.mpq import MPQ
from ui.model_preview import TEXTURE_EXTS, _TextureLoad, _read, texture_tooltip
from utils.i18n import tr
from utils.model_textures import ModelTextureData


class _PathResults(QObject):
    loaded = Signal(list)


class _TexturePaths(QRunnable):
    def __init__(self, assets, stop):
        super().__init__()
        self.assets, self.stop = assets, stop
        self.result = _PathResults()

    def run(self):
        known = {}

        def add(value):
            path = value.replace("/", "\\")
            if path.casefold().endswith(TEXTURE_EXTS):
                known.setdefault(path.casefold(), path)

        for root in (self.assets.map_root, *self.assets.loose):
            if not root:
                continue
            try:
                for path in root.rglob("*"):
                    if self.stop.is_set():
                        return
                    if path.suffix.casefold() in TEXTURE_EXTS and path.is_file():
                        add(path.relative_to(root).as_posix())
            except OSError:
                continue
        self.result.loaded.emit(sorted(known.values(), key=str.casefold))
        for archive in self.assets.archives:
            if self.stop.is_set():
                return
            try:
                with TemporaryDirectory(prefix="wc3_texture_paths_") as temp, MPQ(archive) as mpq:
                    for entry in mpq.listfile(Path(temp)):
                        if self.stop.is_set():
                            return
                        add(entry)
            except Exception:
                continue
        if not self.stop.is_set():
            self.result.loaded.emit(sorted(known.values(), key=str.casefold))


class ModelTextureEditor(QDialog):
    def __init__(self, path, assets, source, parent, *, can_save=lambda: True):
        super().__init__(parent)
        self.setWindowTitle(tr("Текстуры модели · {name}", name=path.name))
        self.resize(680, 460)
        self.changed = False
        self._can_save = can_save
        self._file = path
        self._model = ModelTextureData(_read(path))
        self._paths = [slot.path for slot in self._model.slots]
        self._assets, self._source = assets, source
        self._stop = Event()
        self._hover_stop = Event()
        self._hover_id = 0
        self._hover_item = None
        self._hover_cache = {}
        self._hover_timer = QTimer(self, singleShot=True, interval=150)
        self._hover_timer.timeout.connect(self._load_hover)

        self.items = QListWidget()
        self.items.setMouseTracking(True)
        self.items.currentRowChanged.connect(self._select)
        self.items.itemEntered.connect(self._hover)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText(tr("Путь текстуры в карте или игре"))
        self._suggestions = QStringListModel(self)
        completer = QCompleter(self._suggestions, self)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        completer.setFilterMode(Qt.MatchContains)
        self.edit.setCompleter(completer)
        self.edit.textChanged.connect(self._update_buttons)

        self.add = QPushButton(tr("Добавить слот"))
        self.apply = QPushButton(tr("Изменить путь"))
        self.remove = QPushButton(tr("Удалить путь"))
        self.add.clicked.connect(self._add)
        self.apply.clicked.connect(self._apply)
        self.remove.clicked.connect(self._remove)
        for button in (self.add, self.apply, self.remove):
            button.setAutoDefault(False)
        self.edit.returnPressed.connect(self._apply_or_add)
        controls = QHBoxLayout()
        controls.addWidget(self.add)
        controls.addWidget(self.apply)
        controls.addWidget(self.remove)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setAutoDefault(False)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        note = QLabel(tr("Изменения применяются ко всем объектам, использующим этот файл. "
                         "При удалении пути слот остаётся пустым, чтобы сохранить привязки материалов."))
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addWidget(self.items, 1)
        layout.addWidget(self.edit)
        layout.addLayout(controls)
        layout.addWidget(buttons)
        self._refresh()
        self.finished.connect(self._stop_work)
        job = _TexturePaths(assets, self._stop)
        job.result.loaded.connect(self._suggestions.setStringList)
        QThreadPool.globalInstance().start(job)

    def _stop_work(self):
        self._stop.set()
        self._hover_stop.set()
        self._hover_timer.stop()

    def _refresh(self, row=0):
        self._hover_timer.stop()
        self._hover_stop.set()
        self._hover_id += 1
        self._hover_item = None
        self.items.clear()
        for index, path in enumerate(self._paths):
            team = self._replaceable(index)
            label = path or (tr("Заменяемая текстура {id}", id=team) if team else tr("Пустой слот"))
            item = QListWidgetItem(f"{index + 1} · {label}")
            item.setData(Qt.UserRole, path)
            if path:
                item.setToolTip(self._hover_cache.get(path, texture_tooltip(path)))
            self.items.addItem(item)
        self.items.setCurrentRow(row if self._paths else -1)
        self._select(self.items.currentRow())

    def _replaceable(self, row):
        return self._model.slots[row].replaceable_id if 0 <= row < len(self._model.slots) else 0

    def _select(self, row):
        self.edit.setText(self._paths[row] if 0 <= row < len(self._paths) else "")
        self._update_buttons()

    def _update_buttons(self):
        row = self.items.currentRow()
        has_path = bool(self.edit.text().strip())
        editable = row >= 0 and not self._replaceable(row)
        self.add.setEnabled(has_path)
        self.apply.setEnabled(editable and has_path)
        self.remove.setEnabled(editable and bool(self._paths[row]))

    def _apply_or_add(self):
        if self.apply.isEnabled():
            self._apply()
        elif self.add.isEnabled():
            self._add()

    def _validated(self, paths):
        try:
            return self._model.render(paths)
        except ValueError as exc:
            QMessageBox.warning(self, tr("Текстуры модели"), str(exc))
            return None

    def _add(self):
        path = self.edit.text().strip().replace("/", "\\")
        if not path:
            return
        paths = [*self._paths, path]
        if self._validated(paths) is not None:
            self._paths = paths
            self._refresh(len(paths) - 1)

    def _apply(self):
        row = self.items.currentRow()
        path = self.edit.text().strip().replace("/", "\\")
        if row < 0 or self._replaceable(row) or not path:
            return
        paths = self._paths.copy()
        paths[row] = path
        if self._validated(paths) is not None:
            self._paths = paths
            self._refresh(row)

    def _remove(self):
        row = self.items.currentRow()
        if row < 0 or self._replaceable(row):
            return
        if row >= len(self._model.slots):
            self._paths.pop(row)
        else:
            self._paths[row] = ""
        self._refresh(min(row, len(self._paths) - 1))

    def _hover(self, item):
        self._hover_stop.set()
        self._hover_stop = Event()
        self._hover_id += 1
        self._hover_timer.stop()
        self._hover_item = item
        path = item.data(Qt.UserRole)
        if path and path not in self._hover_cache:
            self._hover_timer.start()

    def _load_hover(self):
        path = self._hover_item.data(Qt.UserRole)
        job = _TextureLoad(self._assets, [path], self._source, self._hover_id, self._hover_stop)
        job.result.texture.connect(self._hover_ready)
        QThreadPool.globalInstance().start(job)

    @Slot(int, str, str)
    def _hover_ready(self, request, path, encoded):
        if request != self._hover_id or self._hover_item is None:
            return
        tip = texture_tooltip(path, encoded)
        self._hover_cache[path] = tip
        self._hover_item.setToolTip(tip)
        point = QCursor.pos()
        if encoded and self.items.itemAt(self.items.viewport().mapFromGlobal(point)) is self._hover_item:
            QToolTip.showText(point, tip, self.items)

    def _save(self):
        row = self.items.currentRow()
        value = self.edit.text().strip().replace("/", "\\")
        if row >= 0 and not self._replaceable(row) and value:
            self._paths[row] = value
        content = self._validated(self._paths)
        if content is None:
            return
        if content != self._model.data:
            if not self._can_save():
                QMessageBox.information(self, tr("Текстуры модели"),
                                        tr("Дождитесь окончания операции с картой."))
                return
            try:
                if _read(self._file) != self._model.data:
                    raise ValueError(tr("Файл изменился. Откройте редактор текстур заново."))
                with TemporaryDirectory(prefix=".model_edit_", dir=self._file.parent) as temp:
                    staged = Path(temp) / self._file.name
                    staged.write_bytes(content)
                    staged.replace(self._file)
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, tr("Текстуры модели"), str(exc))
                return
            self.changed = True
        self.accept()
