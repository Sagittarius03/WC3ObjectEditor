"""Chapter-owned squad commands and a side-effect-free order log."""

from pathlib import Path

from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.ai_script import ACTIONS, FIELDS, StepError, parameters, plan_steps, validate_step
from core.scene_map import resources
from ui.editor_tools import RowFilter, action, confirm_delete, mark_cell, message
from ui.trigger_icons import icon


def table(headers):
    grid = QTableWidget(0, len(headers))
    grid.setHorizontalHeaderLabels(headers)
    grid.setEditTriggers(QAbstractItemView.NoEditTriggers)
    grid.setSelectionBehavior(QAbstractItemView.SelectRows)
    grid.setSelectionMode(QAbstractItemView.SingleSelection)
    grid.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    for i, size in enumerate([100, 175, 145]):
        grid.horizontalHeader().setSectionResizeMode(i, QHeaderView.Interactive)
        grid.setColumnWidth(i, size)
    return grid


def fill(grid, rows):
    # Keep existing items and the current selection when editing a single step.
    with QSignalBlocker(grid):
        grid.setRowCount(len(rows))
        for r, values in enumerate(rows):
            for c, value in enumerate(values):
                cell = grid.item(r, c)
                if cell is None:
                    cell = QTableWidgetItem()
                    grid.setItem(r, c, cell)
                cell.setText(value)
                cell.setToolTip(value)


class OrderLog(QWidget):
    def __init__(self, *, navigate=None):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.summary = QLabel()
        self.grid = table(["Старт, с", "Действие", "Отряд", "Параметры"])
        self.origins = []
        self.navigate = navigate
        if navigate:
            self.grid.cellActivated.connect(self.open_source)
            self.grid.setToolTip("Двойной щелчок или Enter открывает исходный приказ.")
        self.search = RowFilter(self.grid, "Поиск в журнале приказов", "Нет приказов")
        layout.addWidget(self.search)
        layout.addWidget(self.grid, 1)
        layout.addWidget(self.summary)

    def open_source(self, row, column):
        if self.navigate and 0 <= row < len(self.origins):
            self.navigate(*self.origins[row])

    def show_plan(self, plan):
        self.origins = plan.origins
        fill(
            self.grid,
            [
                (f"{t / 1000:.3f}", action, name or "—", detail)
                for t, action, name, detail in plan.trace
            ],
        )
        self.search.apply()
        status = "Предпросмотр не выполняет игровые команды."
        if self.navigate:
            status += "    Enter · к приказу"
        message(
            self.summary,
            f"Действий · {len(plan.trace)}    Последняя отметка · "
            f"{max(plan.events, default=0) / 1000:g} с    " + status,
        )

    def error(self, text):
        self.origins = []
        fill(self.grid, [])
        self.search.apply()
        message(self.summary, text, error=True)


class StepDialog(QDialog):
    def __init__(self, panel, step, names):
        super().__init__(panel)
        self.owner = panel
        self.setWindowTitle("Команда отряда")
        self.setWindowIcon(icon("action"))
        self.resize(480, 345)
        layout = QVBoxLayout(self)
        self.form = QFormLayout()
        layout.addLayout(self.form)
        self.kind = QComboBox()
        for kind, label in ACTIONS.items():
            self.kind.addItem(label, kind)
        self.kind.setCurrentIndex(self.kind.findData(step.get("action", "recruit")))
        self.form.addRow("Действие", self.kind)
        self.kind.setAccessibleName("Действие")
        self.inputs = {}
        self.rows = {}
        self.squad = QComboBox(editable=True)
        self.squad.addItems(names)
        self.squad.setEditText(step.get("squad", names[-1] if names else "Авангард"))
        self.add_field("squad", "Отряд", self.squad)
        self.add_field("player", "Игрок", self.spin(1, 12, step.get("player", 2)))
        unit = QLineEdit(step.get("unit", "hfoo"))
        select = action(self, "Из карты…", "unit", self.pick_unit)
        select.setEnabled(bool(panel.root and getattr(panel.director.main, "db", None)))
        unit_row = QWidget()
        row = QHBoxLayout(unit_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(unit)
        row.addWidget(select)
        self.add_field("unit", "ID юнита", unit, unit_row)
        self.add_field("count", "Количество", self.spin(1, 100, step.get("count", 3)))
        self.add_field("ms", "Ожидание, мс", self.spin(1, 86400000, step.get("ms", 3000)))
        for axis in ("x", "y"):
            self.add_field(axis, axis.upper(), self.spin(-100000, 100000, step.get(axis, 0)))
        self.trigger = QComboBox(editable=True)
        self.trigger.addItems(panel.triggers or [])
        self.trigger.lineEdit().setPlaceholderText("gg_trg_…")
        if "trigger" in step:
            self.trigger.setEditText(step["trigger"])
        self.add_field("trigger", "Триггер карты", self.trigger)
        self.pick = action(self, "Выбрать точку на карте…", "map", self.pick_point)
        self.pick.setEnabled(panel.root is not None)
        self.form.addRow(self.pick)
        self.note = QLabel()
        layout.addWidget(self.note)
        layout.addStretch()
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Применить")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.kind.currentIndexChanged.connect(self.fields)
        self.fields()

    @staticmethod
    def spin(low, high, value):
        box = QSpinBox()
        box.setRange(low, high)
        box.setValue(value)
        return box

    def add_field(self, key, label, widget, container=None):
        self.inputs[key] = widget
        self.rows[key] = container or widget
        widget.setAccessibleName(label)
        self.form.addRow(label, self.rows[key])

    def fields(self):
        kind = self.kind.currentData()
        for key, widget in self.rows.items():
            self.form.setRowVisible(widget, key in FIELDS[kind])
        self.pick.setVisible("x" in FIELDS[kind])
        text = {
            "recruit": "Новое имя создаёт отряд. Повторный сбор с тем же именем добавляет бойцов того же игрока.",
            "wait": "Сдвигает последующие команды отрядов. Старт обычных волн не меняется.",
            "stop": "Прервать движение, атаку или патрулирование. Дальше бойцы реагируют на врагов самостоятельно.",
            "patrol": "Бойцы патрулируют путь между текущим местом и выбранной точкой до следующего приказа.",
            "guard": "Приказ удерживать текущую позицию. Чтобы дождаться прибытия, добавьте ожидание перед командой.",
            "retreat": "Отряд вернётся к точке своего первого сбора.",
            "signal": "Выполнить триггер с проверкой условий. Не вызывайте сам триггер сценария.",
        }.get(
            kind, "Приказ выдаётся сразу. Перед следующим приказом отряду можно добавить ожидание."
        )
        if not self.owner.root and ("x" in FIELDS[kind] or kind == "signal"):
            text += " Для выбора из карты откройте соответствующую главу."
        message(self.note, text)

    def pick_unit(self):
        from ui.object_list_picker import ObjectListPickerDialog

        host = self.owner.director.main
        dlg = ObjectListPickerDialog(
            host.db,
            "unit",
            self.inputs["unit"].text(),
            self.owner.root,
            self,
            multi=False,
            icon_cache=host.icons,
        )
        if dlg.exec():
            self.inputs["unit"].setText(dlg.selected())
        dlg.deleteLater()

    def pick_point(self):
        from ui.voice_blocking import Stage

        try:
            stage = Stage(self.owner.root)
        except (OSError, ValueError) as exc:
            message(self.note, str(exc), error=True)
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Щёлкните по карте для выбора точки")
        dlg.resize(590, 530)
        QVBoxLayout(dlg).addWidget(stage)
        stage.origin = (self.inputs["x"].value(), self.inputs["y"].value())

        def choose(x, y):
            self.inputs["x"].setValue(round(x))
            self.inputs["y"].setValue(round(y))
            dlg.accept()

        stage.picked.connect(choose)
        dlg.exec()
        dlg.deleteLater()

    def accept(self):
        kind = self.kind.currentData()
        result = {"action": kind}
        for key in FIELDS[kind]:
            widget = self.inputs[key]
            if isinstance(widget, QSpinBox):
                result[key] = widget.value()
            elif isinstance(widget, QComboBox):
                result[key] = widget.currentText().strip()
            else:
                result[key] = widget.text().strip()
        try:
            validate_step(result, 0)
            if (
                kind == "signal"
                and self.owner.triggers is not None
                and result["trigger"] not in self.owner.triggers
            ):
                raise ValueError("Выберите существующий триггер открытой карты.")
        except ValueError as exc:
            message(self.note, str(exc).removeprefix("Команда 1. "), error=True)
            return
        self.step = result
        super().accept()


class ScriptPanel(QWidget):
    def __init__(self, director):
        super().__init__()
        self.director = director
        self.root = None
        self.triggers = None
        self.problem = None
        box = QVBoxLayout(self)
        from ui.screen_fit import CommandRow
        tools = CommandRow()
        box.addLayout(tools)
        self.actions = {}
        for label, symbol, slot in [
            ("Команда…", "add", lambda: self.edit(True)),
            ("Изменить…", "edit", lambda: self.edit(False)),
            ("Дублировать", "copy", self.duplicate),
            ("Выше", "up", lambda: self.move(-1)),
            ("Ниже", "down", lambda: self.move(1)),
            ("Убрать", "delete", self.remove),
        ]:
            button = action(self, label, symbol, slot)
            self.actions[symbol] = button
            tools.addWidget(button)
        self.example = action(self, "Пример атаки", "action", self.demo)
        tools.addWidget(self.example)
        self.grid = table(["Старт, с", "Команда", "Отряд", "Параметры"])
        self.search = RowFilter(
            self.grid, "Поиск по отрядам и командам", "Добавьте команду или пример"
        )
        box.addWidget(self.search)
        box.addWidget(self.grid, 1)
        self.note = QLabel()
        box.addWidget(self.note)
        self.search.filtered.connect(self.controls)
        self.grid.currentCellChanged.connect(self.controls)
        self.grid.cellDoubleClicked.connect(lambda *_: self.edit(False))

    def bind(self, chapter):
        self.chapter = chapter
        session = getattr(self.director.main, "session", None)
        self.root = None
        self.triggers = None
        self.resource_error = ""
        if session and (
            not chapter.path or chapter.path.resolve() == Path(session.map_path).resolve()
        ):
            self.root = session.extracted_dir
            try:
                _, self.triggers, _ = resources(self.root)
            except (ValueError, OSError) as exc:
                self.resource_error = str(exc)
        self.refresh()

    def controls(self):
        row = self.grid.currentRow()
        valid = row >= 0 and not self.grid.isRowHidden(row)
        moving = valid and not self.search.edit.text().strip()
        for key in ("edit", "copy", "delete"):
            self.actions[key].setEnabled(valid)
        self.actions["up"].setEnabled(moving and row > 0)
        self.actions["down"].setEnabled(moving and row + 1 < self.grid.rowCount())
        self.example.setEnabled(not self.grid.rowCount())

    def refresh(self):
        rows = []
        now = 0
        for step in self.chapter.steps:
            rows.append(
                (
                    f"{now / 1000:.3f}",
                    ACTIONS[step["action"]],
                    step.get("squad", "—"),
                    parameters(step),
                )
            )
            now += step.get("ms", 0)
        fill(self.grid, rows)
        self.search.apply()
        self.problem = None
        for i in range(len(rows)):
            cell = self.grid.item(i, 1)
            if cell.data(Qt.DecorationRole):
                mark_cell(cell)
        try:
            plan_steps(self.chapter.steps, self.triggers)
        except StepError as exc:
            self.problem = exc
            mark_cell(self.grid.item(exc.row, 1), str(exc))
            message(self.note, str(exc), error=True)
            return
        if self.resource_error:
            message(self.note, self.resource_error, error=True)
        elif rows:
            message(
                self.note,
                f"Команд · {len(rows)}   Ожидание · {now / 1000:g} с   Волны и отряды стартуют одновременно.",
            )
        else:
            message(
                self.note,
                "Начните со сбора отряда. Пример добавит четырёх пехотинцев, охрану, ожидание и атаку.",
            )

    def changed(self, row):
        self.director.mark()
        self.refresh()
        self.search.reveal(min(row, self.grid.rowCount() - 1))
        self.director.preview()

    def edit(self, new):
        steps = self.chapter.steps
        row = self.grid.currentRow()
        if not new and row < 0:
            return
        names = list(dict.fromkeys(s["squad"] for s in steps if s["action"] == "recruit"))
        initial = {"action": "wait"} if new and steps else {}
        dlg = StepDialog(self, initial if new else steps[row], names)
        if dlg.exec():
            if new:
                row = len(steps)
                steps.append(dlg.step)
            else:
                steps[row] = dlg.step
            self.changed(row)
        dlg.deleteLater()

    def duplicate(self):
        row = self.grid.currentRow()
        if row >= 0:
            steps = self.chapter.steps
            steps.insert(row + 1, steps[row].copy())
            self.changed(row + 1)

    def move(self, delta):
        row = self.grid.currentRow()
        target = row + delta
        steps = self.chapter.steps
        if row >= 0 and 0 <= target < len(steps):
            steps.insert(target, steps.pop(row))
            self.changed(target)

    def remove(self):
        row = self.grid.currentRow()
        if row >= 0 and confirm_delete(self, f"Убрать команду {row + 1} из сценария отрядов?"):
            self.chapter.steps.pop(row)
            self.changed(row)

    def demo(self):
        if self.chapter.steps:
            return
        self.chapter.steps.extend(
            [
                dict(action="recruit", squad="Авангард", player=2, unit="hfoo", count=4, x=0, y=0),
                dict(action="guard", squad="Авангард"),
                dict(action="wait", ms=5000),
                dict(action="attack", squad="Авангард", x=512, y=0),
            ]
        )
        self.changed(0)
