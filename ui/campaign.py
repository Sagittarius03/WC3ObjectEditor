"""Campaign build progress and cross-chapter bindings."""

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from core.campaign import build_campaign, candidates, read_script


class HeroDialog(QDialog):
    def __init__(self, parent, maps):
        super().__init__(parent)
        self.maps = maps
        self.setWindowTitle("Перенос героев между главами")
        self.resize(940, 460)
        self.choices = []
        for m in maps:
            try:
                self.choices.append(candidates(read_script(m.path)[1]))
            except Exception as exc:
                raise ValueError(f"{m.title} · {exc}") from exc
        box = QVBoxLayout(self)
        note = QLabel(
            "Одна строка — один герой. Выберите его в соседних главах. В новой главе сохранятся её владелец, точка и направление. Для первого запуска без сохранения используется герой карты."
        )
        note.setWordWrap(True)
        box.addWidget(note)
        row = QHBoxLayout()
        box.addLayout(row)
        add = QPushButton("+ Герой")
        add.clicked.connect(lambda: self.append(""))
        remove = QPushButton("Убрать строку")
        remove.clicked.connect(lambda: self.grid.removeRow(self.grid.currentRow()))
        row.addWidget(add)
        row.addWidget(remove)
        row.addStretch()
        self.grid = QTableWidget(0, len(maps) + 1)
        self.grid.setHorizontalHeaderLabels(
            ["Имя для переноса", *[f"{i} · {m.title}" for i, m in enumerate(maps, 1)]]
        )
        self.grid.horizontalHeader().setDefaultSectionSize(310)
        self.grid.setColumnWidth(0, 190)
        self.grid.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        box.addWidget(self.grid)
        for slot in dict.fromkeys(slot for m in maps for slot in m.heroes):
            self.append(slot)
        if not self.grid.rowCount():
            self.append("")
        hint = QLabel(
            "Список берётся из сохранённого JASS карты. Поддерживаются стандартные вызовы CreateUnit в функциях расстановки. Для переноса нужны одинаковые ID и доступный вызов CustomVictoryBJ в исходной главе."
        )
        hint.setWordWrap(True)
        box.addWidget(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)

    def append(self, slot):
        r = self.grid.rowCount()
        self.grid.insertRow(r)
        self.grid.setItem(r, 0, QTableWidgetItem(slot or f"Герой {r + 1}"))
        for i, (m, choices) in enumerate(zip(self.maps, self.choices, strict=True), 1):
            combo = QComboBox()
            combo.addItem("— Нет в главе —" if choices else "Нет доступных героев", "")
            for token, hero in choices.items():
                combo.addItem(hero.label, token)
            value = m.heroes.get(slot, "")
            if value and value not in choices:
                combo.addItem("Не найден · " + value, value)
            combo.setCurrentIndex(combo.findData(value))
            self.grid.setCellWidget(r, i, combo)
        self.grid.setCurrentCell(r, 0)

    def bindings(self):
        result = [{} for _ in self.maps]
        names = set()
        for row in range(self.grid.rowCount()):
            slot = self.grid.item(row, 0).text().strip()
            if not slot or slot.casefold() in names:
                raise ValueError("Задайте разные имена героев.")
            names.add(slot.casefold())
            selected = []
            codes = set()
            for col, opts in enumerate(self.choices):
                token = self.grid.cellWidget(row, col + 1).currentData()
                if not token:
                    continue
                if token not in opts:
                    raise ValueError(f"Обновите привязку «{slot}» в главе {col + 1}.")
                if token in result[col].values():
                    raise ValueError(f"Один герой назначен дважды в главе {col + 1}.")
                result[col][slot] = token
                codes.add(opts[token].code)
                selected.append(col)
            if selected and (
                len(selected) < 2
                or selected[-1] - selected[0] + 1 != len(selected)
                or len(codes) > 1
            ):
                raise ValueError(
                    f"«{slot}» требует одинакового ID в двух или более последовательных главах."
                )
        return result

    def accept(self):
        try:
            bindings = self.bindings()
        except ValueError as exc:
            QMessageBox.warning(self, "Герои", str(exc))
            return
        for chapter, values in zip(self.maps, bindings, strict=True):
            chapter.heroes = values
        super().accept()


class Build(QThread):
    progress = Signal(str)

    def __init__(self, parent, chapters, campaign, path):
        super().__init__(parent)
        self.inputs = chapters, campaign, path
        self.error = None
        self.warnings = []

    def run(self):
        try:
            self.warnings = build_campaign(*self.inputs, progress=self.progress.emit)
        except Exception as exc:  # noqa: BLE001 - show archive or compiler diagnostics in the dialog
            self.error = str(exc) or type(exc).__name__


class BuildDialog(QDialog):
    def __init__(self, parent, chapters, campaign, path):
        super().__init__(parent)
        self.setWindowTitle("Сборка W3N")
        self.setWindowFlag(Qt.WindowCloseButtonHint, False)
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
        label = QLabel("Проверка проекта…")
        label.setTextFormat(Qt.PlainText)
        layout.addWidget(label)
        bar = QProgressBar()
        bar.setRange(0, 0)
        layout.addWidget(bar)
        self.job = Build(self, chapters, campaign, path)
        self.job.progress.connect(label.setText)
        self.job.finished.connect(self.accept)

    def reject(self):
        if not self.job.isRunning():
            super().reject()
