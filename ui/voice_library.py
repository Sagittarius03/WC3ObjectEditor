"""Pronunciation and voice set dialogs."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.pronunciation import pronounce, validate_rules


def action(layout, title, slot):
    button = QPushButton(title)
    button.setAutoDefault(False)
    button.clicked.connect(slot)
    layout.addWidget(button)
    return button


class DictionaryDialog(QDialog):
    def __init__(self, parent, common, profile, example):
        super().__init__(parent)
        self.setWindowTitle("Словарь произношения")
        self.resize(660, 490)
        self.profile = profile
        page = QVBoxLayout(self)
        self.tabs = QTabWidget()
        page.addWidget(self.tabs, 1)
        self.tables = []
        for title, entries in (
            ("Все персонажи", common),
            (profile.name, profile.lexicon),
        ):
            tab = QWidget()
            box = QVBoxLayout(tab)
            table = QTableWidget(0, 2)
            table.setHorizontalHeaderLabels(["В сценарии", "Как произносить"])
            table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
            table.setSelectionBehavior(QAbstractItemView.SelectRows)
            box.addWidget(table, 1)
            self.tables.append(table)
            for key, value in entries.items():
                self.append(table, key, value)
            table.itemChanged.connect(self.refresh)
            self.tabs.addTab(tab, title)
        tools = QHBoxLayout()
        page.addLayout(tools)
        action(tools, "+ Добавить", self.add)
        action(tools, "Удалить выбранные", self.remove)
        tools.addStretch()
        note = QLabel(
            "Пример для Silero — «замок» → «з+амок». Для Qwen используйте написание по звучанию. Правила персонажа имеют приоритет над общими для той же фразы."
        )
        note.setWordWrap(True)
        page.addWidget(note)
        self.example = QLineEdit(example)
        self.example.setPlaceholderText("Введите фразу для проверки…")
        self.example.textChanged.connect(self.refresh)
        page.addWidget(self.example)
        self.preview = QLabel()
        self.preview.setTextFormat(Qt.PlainText)
        self.preview.setWordWrap(True)
        self.preview.setStyleSheet("padding:9px;background:#1c3040;color:#bce0fc")
        page.addWidget(self.preview)
        bottom = QHBoxLayout()
        page.addLayout(bottom)
        bottom.addStretch()
        action(bottom, "Отмена", self.reject)
        self.save = action(bottom, "Сохранить", self.accept)
        self.refresh()

    def append(self, table, key="", value=""):
        row = table.rowCount()
        table.insertRow(row)
        for column, entry in enumerate((key, value)):
            table.setItem(row, column, QTableWidgetItem(entry))

    def add(self):
        table = self.tables[self.tabs.currentIndex()]
        self.append(table)
        table.setCurrentCell(table.rowCount() - 1, 0)
        table.editItem(table.currentItem())

    def remove(self):
        table = self.tables[self.tabs.currentIndex()]
        for row in sorted({idx.row() for idx in table.selectedIndexes()}, reverse=True):
            table.removeRow(row)
        self.refresh()

    def rules(self, table):
        result = {}
        for row in range(table.rowCount()):
            word, value = (
                table.item(row, i).text().strip() if table.item(row, i) else ""
                for i in range(2)
            )
            if word in result:
                raise ValueError(f"Повторяется запись «{word}».")
            result[word] = value
        return validate_rules(result)

    def refresh(self, *_):
        try:
            self.common, self.personal = map(self.rules, self.tables)
            result = pronounce(
                self.example.text(), self.common, self.personal, self.profile.engine
            )
            self.preview.setText(
                f"{self.profile.name}   ·   {result or 'Здесь появится текст для синтеза'}"
            )
            self.save.setEnabled(True)
        except ValueError as exc:
            self.preview.setText(str(exc))
            self.save.setEnabled(False)


class PackDialog(QDialog):
    def __init__(self, parent, profiles, *, active=None, export=False):
        super().__init__(parent)
        self.profiles = profiles
        self.export = export
        self.setWindowTitle(
            "Экспорт набора голосов" if export else "Импорт набора голосов"
        )
        self.resize(520, 460)
        layout = QVBoxLayout(self)
        folder = QComboBox()
        folder.addItem("Все папки", None)
        for name in sorted({p.folder for p in profiles}, key=str.casefold):
            folder.addItem(name, name)
        layout.addWidget(folder)
        self.items = QListWidget()
        layout.addWidget(self.items, 1)
        for p in profiles:
            item = QListWidgetItem(
                f"{p.name}   ·   {p.folder}" + ("   ·   WAV" if p.reference else "")
            )
            item.setCheckState(
                Qt.Checked if not export or p == active else Qt.Unchecked
            )
            self.items.addItem(item)
        folder.currentIndexChanged.connect(
            lambda: self.show_folder(folder.currentData())
        )
        tools = QHBoxLayout()
        layout.addLayout(tools)
        action(tools, "Выбрать все", lambda: self.check(Qt.Checked))
        action(tools, "Снять выбор", lambda: self.check(Qt.Unchecked))
        tools.addStretch()
        self.common = QCheckBox("Добавить общий словарь к выбранным голосам")
        self.common.setChecked(True)
        if export:
            layout.addWidget(self.common)
        else:
            self.common.hide()
        note = QLabel(
            "В набор войдут сохранённые профили и закреплённые записи WAV. Модели и дубли останутся на компьютере."
            if export
            else "Точные совпадения пропускаются. Если под таким именем уже есть другой голос, у нового появится номер."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self.consent = QCheckBox("Разрешаю включить выбранные образцы голоса в архив")
        self.consent.toggled.connect(self.refresh)
        layout.addWidget(self.consent)
        bottom = QHBoxLayout()
        layout.addLayout(bottom)
        self.count = QLabel()
        bottom.addWidget(self.count)
        bottom.addStretch()
        action(bottom, "Отмена", self.reject)
        self.ok = action(
            bottom, "Сохранить…" if export else "Импортировать", self.accept
        )
        self.items.itemChanged.connect(self.refresh)
        self.refresh()

    def selected(self):
        return [
            p
            for i, p in enumerate(self.profiles)
            if not self.items.item(i).isHidden()
            and self.items.item(i).checkState() == Qt.Checked
        ]

    def show_folder(self, folder):
        for i, p in enumerate(self.profiles):
            self.items.item(i).setHidden(bool(folder and p.folder != folder))
        self.refresh()

    def check(self, state):
        self.items.blockSignals(True)
        for i in range(self.items.count()):
            item = self.items.item(i)
            if not item.isHidden():
                item.setCheckState(state)
        self.items.blockSignals(False)
        self.refresh()

    def refresh(self, *_):
        selected = self.selected()
        samples = {p.reference for p in selected if p.reference}
        consent = self.export and bool(samples)
        self.consent.setVisible(consent)
        self.count.setText(f"Профилей — {len(selected)} · WAV — {len(samples)}")
        self.ok.setEnabled(bool(selected) and (not consent or self.consent.isChecked()))
