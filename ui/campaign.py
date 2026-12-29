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
from ui.trigger_icons import icon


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
        add = QPushButton(icon("unit"), "Добавить героя")
        add.clicked.connect(lambda: self.append(""))
        remove = QPushButton(icon("delete"), "Убрать строку")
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


class StoryDialog(QDialog):
    def __init__(self, parent, maps, campaign):
        from core.campaign import variables

        super().__init__(parent)
        self.setWindowTitle("Сюжет кампании")
        self.setWindowIcon(icon("branch"))
        self.resize(850, 570)
        self.maps = maps
        self.campaign = campaign
        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(
                "Общие переменные · сохраняются при победе и загружаются после InitGlobals"
            )
        )
        self.fields = QTableWidget(0, 2)
        self.fields.setHorizontalHeaderLabels(["Переносить", "Тип"])
        self.fields.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.fields.setEditTriggers(QTableWidget.NoEditTriggers)
        layout.addWidget(self.fields)
        self.routes = QTableWidget(len(maps) - 1, 4)
        self.routes.setHorizontalHeaderLabels(
            ["Глава", "Если выполнено", "Тогда", "Иначе"]
        )
        self.routes.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.routes.setEditTriggers(QTableWidget.NoEditTriggers)
        layout.addWidget(
            QLabel("Переход при победе · условие проверяется в исходной главе")
        )
        layout.addWidget(self.routes)
        available = []
        for chapter in maps:
            try:
                available.append(variables(read_script(chapter.path)[1]))
            except Exception as exc:
                raise ValueError(f"{chapter.title} · {exc}") from exc
        self.shared = {
            name: kind
            for name, kind in available[0].items()
            if all(values.get(name) == kind for values in available)
        }
        for i, (name, kind) in enumerate(
            sorted((campaign.variables | self.shared).items())
        ):
            self.fields.insertRow(i)
            item = QTableWidgetItem(name)
            item.setCheckState(
                Qt.Checked if name in campaign.variables else Qt.Unchecked
            )
            self.fields.setItem(i, 0, item)
            self.fields.setItem(
                i,
                1,
                QTableWidgetItem(
                    ("Флаг" if kind == "boolean" else "Целое число")
                    if name in self.shared
                    else "Нет во всех главах · снимите отметку"
                ),
            )
        for i, chapter in enumerate(maps[:-1]):
            self.routes.setItem(i, 0, QTableWidgetItem(chapter.title))
            self.routes.setItem(i, 3, QTableWidgetItem(maps[i + 1].title))
            flag = QComboBox()
            flag.addItem("Без условия", "")
            for name, kind in sorted(available[i].items()):
                if kind == "boolean":
                    flag.addItem(name, name)
            dest = QComboBox()
            dest.addItem("Конец кампании", "@end")
            for other in maps[i + 2 :]:
                dest.addItem(other.title, other.path.name)
            for column, combo, value in [
                (1, flag, chapter.condition),
                (2, dest, chapter.destination),
            ]:
                if value:
                    if combo.findData(value) < 0:
                        combo.addItem("Недоступно · " + value, None)
                    combo.setCurrentIndex(
                        combo.findData(value)
                        if combo.findData(value) >= 0
                        else combo.count() - 1
                    )
                self.routes.setCellWidget(i, column, combo)
            flag.currentIndexChanged.connect(
                lambda idx, w=dest: w.setEnabled(bool(idx))
            )
            dest.setEnabled(bool(flag.currentIndex()))
        note = QLabel(
            "Для переноса создайте во всех картах одинаковые переменные udg_ типов boolean или integer. Для развилки достаточно флага в текущей главе. Можно перейти вперёд через главу или закончить кампанию."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def accept(self):
        names = [
            self.fields.item(i, 0).text()
            for i in range(self.fields.rowCount())
            if self.fields.item(i, 0).checkState() == Qt.Checked
        ]
        routes = []
        for i in range(self.routes.rowCount()):
            flag = self.routes.cellWidget(i, 1).currentData()
            dest = self.routes.cellWidget(i, 2).currentData() if flag else ""
            if flag is None or dest is None or any(n not in self.shared for n in names):
                QMessageBox.warning(
                    self, "Сюжет", "Замените недоступные переходы или переменные."
                )
                return
            routes.append((flag, dest))
        self.campaign.variables = {n: self.shared[n] for n in names}
        for m, (flag, dest) in zip(self.maps, [*routes, ("", "")], strict=True):
            m.condition, m.destination = flag, dest
        super().accept()
