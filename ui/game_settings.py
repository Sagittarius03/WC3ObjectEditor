"""Editors for the two map-specific Warcraft III profile files."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from core.game_settings import MISC, SKIN, Profile, catalogue, map_strings, mask_chat, unmask_chat
from utils.i18n import tr


class _ValueEditor(QDialog):
    def __init__(self, setting, value, parent):
        super().__init__(parent)
        self.setWindowTitle(tr("Изменить значение"))
        self.resize(560, 160)
        self.setting = setting
        layout = QVBoxLayout(self)
        for text in (setting.label, f"[{setting.section}] {setting.field}", setting.hint):
            if text:
                label = QLabel(text)
                label.setTextFormat(Qt.PlainText)
                label.setWordWrap(True)
                layout.addWidget(label)
        row = QHBoxLayout()
        if setting.kind == "bool":
            self.control = QComboBox()
            self.control.addItem(tr("Нет"), "0")
            self.control.addItem(tr("Да"), "1")
            self.control.setCurrentIndex(int(value == "1"))
        elif setting.kind == "string" and (len(value) > 70 or setting.field in ("Tip", "Ubertip")):
            self.control = QPlainTextEdit(value)
            self.control.setTabChangesFocus(True)
            self.control.selectAll()
            self.resize(640, 340)
        else:
            self.control = QLineEdit(value.replace("\r\n", "|n").replace("\n", "|n"))
            self.control.selectAll()
        row.addWidget(self.control, 1)
        if setting.kind in ("icon", "unitList"):
            browse = QPushButton(tr("Выбрать…"))
            browse.clicked.connect(self._browse)
            row.addWidget(browse)
        layout.addLayout(row)
        if setting.kind.endswith(("List", "Table")):
            layout.addWidget(QLabel(tr("Разделяйте значения запятыми. Дробную часть вводите через точку.")))
        if setting.default:
            default = QLabel(tr("По умолчанию — {value}", value=setting.default))
            default.setTextFormat(Qt.PlainText)
            default.setWordWrap(True)
            default.setTextInteractionFlags(Qt.TextSelectableByMouse)
            layout.addWidget(default)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._validate)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _browse(self):
        owner = self.parent()
        if self.setting.kind == "icon":
            from ui.blp_picker import BlpPickerDialog
            dialog = BlpPickerDialog(self.control.text(), owner.session.extracted_dir, self)
        else:
            from ui.object_list_picker import ObjectListPickerDialog
            dialog = ObjectListPickerDialog(owner.db, "unit", self.control.text(), parent=self,
                                            icon_cache=owner.icons)
        if dialog.exec() == QDialog.Accepted:
            self.control.setText(dialog.selected())

    def _validate(self):
        if self.setting.kind == "bool":
            value = self.control.currentData()
        elif isinstance(self.control, QPlainTextEdit):
            value = self.control.toPlainText().replace("\n", "|n")
        else:
            value = self.control.text()
        try:
            self.value = self.setting.validate(value)
        except ValueError as error:
            QMessageBox.warning(self, self.windowTitle(), str(error))
            return
        self.accept()


class GameSettingsEditor(QDialog):
    def __init__(self, db, session, filename, assets, parent=None, *, can_apply=lambda: True):
        super().__init__(parent)
        self.db, self.session, self.can_apply = db, session, can_apply
        self.icons = getattr(parent, "icons", None)
        self.changed = False
        self.setWindowTitle(tr("Игровые константы") if filename == MISC else tr("Игровой интерфейс"))
        self.resize(960, 640)
        root = session.extracted_dir
        self.path = next((p for p in root.iterdir() if p.name.casefold() == filename.casefold()),
                         root / filename)
        self.original = self._read()
        self.unmasked = unmask_chat(self.original or b"") if filename == SKIN else self.original
        self.profile = Profile(self.unmasked or b"")
        self.values = self.profile.values.copy()
        self.resolver = map_strings(root)
        self.entries = catalogue(db._db, filename, assets.game_data, self.profile)
        self.names = {entry.id: (entry.section, entry.field) for entry in self.entries}
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        self.custom = QCheckBox(tr("Использовать нестандартные игровые константы") if filename == MISC
                                else tr("Использовать нестандартный игровой интерфейс"))
        self.custom.setChecked(self.original is not None)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Поиск по названию, переменной или значению…"))
        self.search.setClearButtonEnabled(True)
        top.addWidget(self.custom)
        top.addStretch()
        top.addWidget(self.search, 1)
        layout.addLayout(top)
        self.hide_chat = None
        if filename == SKIN:
            self.hide_chat = QCheckBox(tr("Скрыть стандартный чат Warcraft III"))
            self.hide_chat.setToolTip(tr(
                "Маскирует исходные строки у всех игроков. Для отображения реплик нужны триггеры карты. "
                "Не блокирует передачу сообщений. Изменения подписей применятся после снятия галочки."
            ))
            self.hide_chat.setChecked(self.unmasked != (self.original or b""))
            self.hide_chat.toggled.connect(lambda enabled: self.custom.setChecked(True) if enabled else None)
            self.custom.toggled.connect(self.hide_chat.setEnabled)
            layout.addWidget(self.hide_chat)
        if not assets.archives and not assets.loose:
            note = QLabel(tr("Для полного справочника укажите папку Warcraft III в настройках программы."))
            note.setWordWrap(True)
            layout.addWidget(note)
        self.table = QTableWidget(len(self.entries), 2)
        self.table.setHorizontalHeaderLabels([tr("Название"), tr("Значение")])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(24)
        self.table.setColumnWidth(0, 500)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.setAlternatingRowColors(True)
        layout.addWidget(self.table, 1)
        actions = QHBoxLayout()
        self.edit = QPushButton(tr("Изменить"))
        self.reset = QPushButton(tr("Обнулить"))
        self.reset.setToolTip(tr("Восстановить стандартное значение"))
        for button in (self.edit, self.reset):
            button.setAutoDefault(False)
            actions.addWidget(button)
        layout.addLayout(actions)
        footer = QHBoxLayout()
        self.raw = QCheckBox(tr("Показать названия переменных"))
        self.only_changed = QCheckBox(tr("Только изменённые"))
        footer.addWidget(self.raw)
        footer.addWidget(self.only_changed)
        footer.addStretch()
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        footer.addWidget(buttons)
        layout.addLayout(footer)
        buttons.accepted.connect(self._apply)
        buttons.rejected.connect(self.reject)
        self.table.currentCellChanged.connect(self._buttons)
        self.table.cellDoubleClicked.connect(self._edit)
        self.edit.clicked.connect(self._edit)
        self.reset.clicked.connect(self._reset)
        self.custom.toggled.connect(self._refresh)
        self.raw.toggled.connect(self._refresh)
        self.only_changed.toggled.connect(self._filter)
        self.search.textChanged.connect(self._filter)
        QShortcut(QKeySequence.Find, self, activated=self.search.setFocus)
        for shortcut, action in (("Return", self._edit), ("Enter", self._edit), ("Delete", self._reset)):
            QShortcut(QKeySequence(shortcut), self.table, context=Qt.WidgetShortcut, activated=action)
        self._refresh()

    def _read(self):
        return self.path.read_bytes() if self.path.is_file() else None

    def _refresh(self):
        self.table.setUpdatesEnabled(False)
        for row, entry in enumerate(self.entries):
            self._display(row, entry)
        self.table.setUpdatesEnabled(True)
        self._filter()

    def _display(self, row, entry):
        modified = entry.id in self.values and self.custom.isChecked()
        value = self.values[entry.id] if modified else entry.default
        shown = self.resolver.resolve(value)
        if entry.kind == "bool":
            shown = {"0": tr("Нет"), "1": tr("Да")}.get(value, value)
        raw = self.raw.isChecked()
        tooltip = f"[{entry.section}] {entry.field}\n{entry.label}\n{shown}"
        if entry.hint:
            tooltip += "\n" + entry.hint
        for col, content in enumerate((entry.field if raw else entry.label, value if raw else shown)):
            item = QTableWidgetItem(content)
            item.setToolTip(tooltip)
            if modified:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            self.table.setItem(row, col, item)

    def _filter(self):
        words = self.search.text().casefold().split()
        first = -1
        for row, entry in enumerate(self.entries):
            hide = self.only_changed.isChecked() and entry.id not in self.values
            if words:
                text = self.table.item(row, 1).toolTip().casefold()
                hide |= not all(word in text for word in words)
            self.table.setRowHidden(row, hide)
            if not hide and first < 0:
                first = row
        if self.table.currentRow() < 0 or self.table.isRowHidden(self.table.currentRow()):
            self.table.setCurrentCell(first, 0)
        self._buttons()

    def _buttons(self):
        row = self.table.currentRow()
        active = self.custom.isChecked() and row >= 0 and not self.table.isRowHidden(row)
        self.edit.setEnabled(active)
        self.reset.setEnabled(active and self.entries[row].id in self.values)

    def _edit(self):
        if not self.edit.isEnabled():
            return
        row = self.table.currentRow()
        entry = self.entries[row]
        old = self.values.get(entry.id, entry.default)
        value = old if self.raw.isChecked() else self.resolver.resolve(old)
        editor = _ValueEditor(entry, value, self)
        accepted = editor.exec() == QDialog.Accepted
        editor.deleteLater()
        if accepted and editor.value != value.replace("\r\n", "|n").replace("\n", "|n"):
            if editor.value == entry.default:
                self.values.pop(entry.id, None)
            else:
                self.values[entry.id] = editor.value
            self._display(row, entry)
            self._filter()

    def _reset(self):
        if self.reset.isEnabled():
            row = self.table.currentRow()
            entry = self.entries[row]
            self.values.pop(entry.id)
            self._display(row, entry)
            self._filter()

    def _apply(self):
        if not self.can_apply():
            QMessageBox.information(self, self.windowTitle(), tr("Дождитесь окончания операции с картой."))
            return
        try:
            if self.custom.isChecked():
                if self.values == self.profile.values and self.original is not None:
                    data = self.unmasked
                else:
                    data = self.profile.render(self.values, self.names)
                    if not data:
                        data = b"[Misc]\r\n" if self.path.name.casefold() == MISC.casefold() else b"[CustomSkin]\r\n"
                if self.hide_chat and self.hide_chat.isChecked():
                    data = mask_chat(data)
            else:
                if self.profile.values and QMessageBox.question(
                        self, self.windowTitle(), tr("Удалить все нестандартные значения этого раздела из карты?"),
                        QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                    return
                data = None
            if data != self.original:
                if self._read() != self.original:
                    raise ValueError(tr("Файл изменился. Откройте редактор заново."))
                self.session.write_map_files({self.path.name: data})
                self.changed = True
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, self.windowTitle(), str(error))
            return
        self.accept()
