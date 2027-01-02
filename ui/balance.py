"""Balance workbench for the currently open map."""

import json
from dataclasses import asdict, replace
from html import escape
from pathlib import Path
from threading import Event

from PySide6.QtCore import (
    QBuffer,
    QEvent,
    QIODevice,
    QObject,
    QRunnable,
    QSaveFile,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from core.balance import Entry, max_level, read_unit, rules, simulate, totals
from ui.object_list_picker import ObjectListPickerDialog

COLORS = ("#ff7975", "#76b4ff")
METRICS = [
    ("count", "Состав", "Militia"),
    ("gold", "Золото", "ChestOfGold"),
    ("wood", "Дерево", "BundleOfLumber"),
    ("food", "Пища", "Farm"),
    ("cost", "Мана призыва", "SummonWaterElemental"),
    ("time", "Подготовка ≈", "HumanBuild"),
    ("hp", "Здоровье", "HealthStone"),
    ("troops", "ОЗ войск и героев", "Peasant"),
    ("buildings", "ОЗ зданий", "HumanBarracks"),
    ("summons", "ОЗ призванных", "SummonWaterElemental"),
    ("mana", "Запас маны", "ManaStone"),
    ("low", "Урон за залп", "Attack"),
    ("dps", "Урон / с", "ClawsOfAttack"),
]
ART = {k: icon for k, _, icon in METRICS}


def path(icon):
    return f"ReplaceableTextures/CommandButtons/BTN{icon}.blp"


def spin(value, low=1, high=9999):
    widget = QSpinBox()
    widget.setButtonSymbols(QSpinBox.PlusMinus)
    widget.setRange(low, high)
    widget.setValue(value)
    widget.setKeyboardTracking(False)
    return widget


def fmt(value):
    return f"{value:,.0f}".replace(",", " ")


class Signals(QObject):
    progress = Signal(int)
    done = Signal(object, object)


class Summary(QRunnable):
    def __init__(self, sides):
        super().__init__()
        self.teams = [(tuple(side.units), side.queues.value()) for side in sides]
        self.signals = Signals()

    def run(self):
        try:
            self.signals.done.emit([totals(*team) for team in self.teams], None)
        except ArithmeticError as error:
            self.signals.done.emit(None, error)


class Trial(QRunnable):
    def __init__(self, *args):
        super().__init__()
        self.args = args
        self.cancel = Event()
        self.signals = Signals()

    def run(self):
        try:
            result = simulate(*self.args, self.cancel, self.signals.progress.emit)
        except Exception as error:  # noqa: BLE001 - report worker failures in the dialog
            self.signals.done.emit(None, error)
        else:
            self.signals.done.emit(result, None)


class Army(QWidget):
    def __init__(self, dialog, index):
        super().__init__()
        self.dialog = dialog
        self.entries = []
        self.units = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.title = QLabel("Фракция " + "AB"[index])
        self.title.setStyleSheet(
            f"font-weight:bold;font-size:16px;color:{COLORS[index]}"
        )
        row.addWidget(self.title)
        row.addStretch()
        row.addWidget(dialog.button("Добавить", "SelectUnit", self.add))
        layout.addLayout(row)
        table = self.table = QTableWidget(0, 5)
        table.setHorizontalHeaderLabels(["", "Название", "Кол-во", "Ур.", ""])
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setIconSize(QSize(32, 32))
        table.setAlternatingRowColors(True)
        table.verticalHeader().hide()
        table.verticalHeader().setDefaultSectionSize(42)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        table.horizontalHeader().setMinimumSectionSize(30)
        for col, width in ((0, 42), (2, 68), (3, 62), (4, 36)):
            table.setColumnWidth(col, width)
        table.viewport().installEventFilter(self)
        table.currentCellChanged.connect(self.selection)
        layout.addWidget(table)
        settings = QGridLayout()
        layout.addLayout(settings)
        self.summon = QCheckBox("Призыв")
        self.learn = QCheckBox("Изучить навыки героя на арене")
        self.copy = dialog.button("Копия", "Militia", self.duplicate)
        self.learn.setToolTip(
            "Автораспределение очков по доступным навыкам. Только для Warcraft III."
        )
        dialog.graphics.extend(
            [(self.summon, "SummonWaterElemental"), (self.learn, "TomeOfRetraining")]
        )
        self.summon.setToolTip(
            "Заменяет стоимость обучения и время подготовки расходом маны."
        )
        settings.addWidget(self.summon, 0, 0, 1, 2)
        settings.addWidget(self.copy, 0, 2, 1, 2)
        self.price = spin(0, 0, 1000000)
        self.batch = spin(1)
        settings.addWidget(dialog.label("Мана", "ManaBurn"), 1, 0)
        settings.addWidget(self.price, 1, 1)
        settings.addWidget(dialog.label("За раз", "SummonWaterElemental"), 1, 2)
        settings.addWidget(self.batch, 1, 3)
        settings.addWidget(self.learn, 2, 0, 1, 4)
        self.queues = spin(1, 1, 100)
        settings.addWidget(dialog.label("Очереди подготовки", "HumanBuild"), 3, 0, 1, 3)
        settings.addWidget(self.queues, 3, 3)
        self.queues.setToolTip(
            "Параллельные очереди строительства и обучения без требований и добычи ресурсов."
        )
        self.queues.valueChanged.connect(dialog.update_summary)
        for widget in (self.summon, self.learn, self.price, self.batch):
            (
                widget.clicked if isinstance(widget, QCheckBox) else widget.valueChanged
            ).connect(self.options)
        self.selection()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.ToolTip:
            row = self.table.rowAt(
                self.table.viewport().mapFromGlobal(event.globalPos()).y()
            )
            if 0 <= row < len(self.units):
                QToolTip.showText(
                    event.globalPos(), self.dialog.tooltip(self.units[row]), self.table
                )
                return True
        return super().eventFilter(obj, event)

    def add(self):
        picker = ObjectListPickerDialog(
            self.dialog.editor.db,
            kinds=["unit"],
            multi=True,
            parent=self,
            work_dir=self.dialog.root,
            icon_cache=self.dialog.icons,
        )
        if picker.exec() == QDialog.Accepted:
            try:
                new = [
                    Entry(x.strip()) for x in picker.selected().split(",") if x.strip()
                ]
                self.assign(self.entries + new, len(self.entries))
            except ValueError as exc:
                QMessageBox.warning(self, "Фракция", str(exc))

    def duplicate(self):
        i = self.table.currentRow()
        if i >= 0:
            self.assign(
                self.entries[: i + 1] + [self.entries[i]] + self.entries[i + 1 :], i + 1
            )

    def remove(self, i):
        self.assign(self.entries[:i] + self.entries[i + 1 :], i)

    def assign(self, entries, selected=0):
        units = [self.dialog.unit(e) for e in entries]
        self.entries, self.units = entries, units
        table = self.table
        table.setRowCount(0)
        table.setRowCount(len(entries))
        for i, u in enumerate(units):
            e = u.entry
            table.setItem(i, 0, QTableWidgetItem())
            table.setItem(i, 1, QTableWidgetItem(u.name))
            field = (
                spin(e.level, 1, max_level(self.dialog.config))
                if e.hero
                else spin(e.count)
            )
            field.installEventFilter(self)
            field.valueChanged.connect(lambda value, i=i: self.edit(i, value))
            table.setCellWidget(i, 3 if e.hero else 2, field)
            if e.hero:
                item = QTableWidgetItem("1")
                item.setTextAlignment(Qt.AlignCenter)
                table.setItem(i, 2, item)
            remove = QPushButton()
            remove.setAutoDefault(False)
            remove.setToolTip("Удалить")
            remove.clicked.connect(lambda _, i=i: self.remove(i))
            table.setCellWidget(i, 4, remove)
        if entries:
            table.setCurrentCell(min(len(entries) - 1, max(0, selected)), 1)
        self.paint_icons()
        self.selection()
        self.dialog.update_summary()

    def paint_icons(self):
        for i, u in enumerate(self.units):
            self.table.item(i, 0).setIcon(self.dialog.icons.get(u.icon))
            self.table.cellWidget(i, 4).setIcon(self.dialog.icons.get(path("Cancel")))
            item = self.table.item(i, 1)
            item.setText(u.name)
            item.setForeground(
                QColor(
                    "#91cdff"
                    if u.entry.summoned
                    else "#edbd6e"
                    if u.entry.learn
                    else "#e1e4e9"
                )
            )

    def edit(self, i, value):
        e = self.entries[i]
        self.change(i, replace(e, level=value) if e.hero else replace(e, count=value))

    def change(self, i, e):
        self.units[i] = self.dialog.unit(e)
        self.entries[i] = e
        self.paint_icons()
        self.dialog.update_summary()

    def selection(self, *args):
        i = self.table.currentRow()
        e = self.entries[i] if 0 <= i < len(self.entries) else None
        self.copy.setEnabled(e is not None)
        self.learn.setEnabled(bool(e and e.hero))
        self.summon.setEnabled(e is not None)
        self.learn.setChecked(bool(e and e.learn))
        self.summon.setChecked(bool(e and e.summoned))
        for box, val in (
            (self.price, e.price if e else 0),
            (self.batch, e.batch if e else 1),
        ):
            box.blockSignals(True)
            box.setValue(val)
            box.blockSignals(False)
            box.setEnabled(bool(e and e.summoned))

    def options(self, *args):
        i = self.table.currentRow()
        if i >= 0:
            self.change(
                i,
                replace(
                    self.entries[i],
                    summoned=self.summon.isChecked(),
                    price=self.price.value(),
                    batch=self.batch.value(),
                    learn=self.learn.isChecked(),
                ),
            )
            self.selection()


class BalanceDialog(QDialog):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.icons = editor.icons
        self.root = editor.session.extracted_dir
        self.setWindowIcon(editor.act_balance.icon())
        self.setWindowTitle("Тест баланса — " + editor.session.map_path.name)
        self.resize(1320, 760)
        self.graphics = []
        self.cache = {}
        self.trial = None
        self.defaults = [
            self.icons.assets.game_data("Units/" + name + ".txt")
            for name in ("MiscData", "MiscGame")
        ]
        self.config = rules(editor.db, self.root, self.defaults)
        layout = QVBoxLayout(self)
        from ui.screen_fit import CommandRow
        bar = CommandRow()
        layout.addLayout(bar)
        bar.addWidget(
            self.button("Открыть составы", "Scroll", lambda: self.presets(False))
        )
        bar.addWidget(
            self.button("Сохранить составы", "ChestOfGold", lambda: self.presets(True))
        )
        bar.addWidget(self.label("Дистанция на арене", "Move"))
        self.distance = spin(800, 128, 6000)
        bar.addWidget(self.distance)
        launch = self.button("Создать карту и запустить бой", "RallyPoint", self.launch)
        launch.setToolTip(
            "Отдельная арена. Вы наблюдаете за боем без управления армиями."
        )
        bar.addWidget(launch)
        split = QSplitter()
        from PySide6.QtWidgets import QTabWidget, QSizePolicy
        split.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        pages = QTabWidget()
        layout.addWidget(pages, 1)
        layout.addWidget(split, 1)
        self.panes, self.compact_pages = split, pages
        pages.hide()
        self.sides = [Army(self, i) for i in range(2)]
        middle = QWidget()
        grid = QGridLayout(middle)
        grid.setHorizontalSpacing(8)
        self.cells = {}
        for j in range(2):
            title = QLabel("AB"[j])
            title.setAlignment(Qt.AlignCenter)
            title.setStyleSheet(f"font-weight:bold;color:{COLORS[j]}")
            grid.addWidget(title, 0, 2 * j)
        heading = QLabel("Сводка")
        heading.setAlignment(Qt.AlignCenter)
        grid.addWidget(heading, 0, 1)
        for row, (key, name, icon) in enumerate(METRICS, 1):
            grid.addWidget(self.label(name, icon), row, 1)
            for j in range(2):
                cell = QLabel()
                cell.setAlignment(Qt.AlignCenter)
                cell.setStyleSheet(f"color:{COLORS[j]};font-weight:bold")
                grid.addWidget(cell, row, j * 2)
                self.cells[j, key] = cell
        middle.setStyleSheet("background:#101216")
        middle.setToolTip(
            "Урон и урон/с по первой активной атаке до брони. Здоровье и мана при полном запасе."
        )
        for widget in (self.sides[0], middle, self.sides[1]):
            split.addWidget(widget)
        split.setChildrenCollapsible(False)
        split.setSizes([470, 330, 470])
        self.pane_widgets = (self.sides[0], middle, self.sides[1])
        self.pane_width = max(1060, split.minimumSizeHint().width()+30)
        self.arrange_panes()
        controls = QHBoxLayout()
        layout.addLayout(controls)
        controls.addWidget(self.label("Боёв", "BattleRoar"))
        self.runs = spin(100, 1, 10000)
        controls.addWidget(self.runs)
        self.shuffle = QCheckBox("Менять порядок целей")
        self.graphics.append((self.shuffle, "RallyPoint"))
        self.shuffle.setChecked(True)
        controls.addWidget(self.shuffle)
        controls.addWidget(self.label("Код серии", "TomeOfRetraining"))
        self.seed = spin(1, 0, 999999)
        self.seed.setToolTip(
            "Одинаковое число и одинаковые составы воспроизводят серию."
        )
        controls.addWidget(self.seed)
        self.progress = QProgressBar()
        controls.addWidget(self.progress, 1)
        self.run = self.button("Автотест", "Attack", self.start)
        self.run.setObjectName("compileSave")
        controls.addWidget(self.run)
        self.report = QLabel()
        self.report.setWordWrap(True)
        layout.addWidget(self.report)
        self.icon_timer = QTimer(self, singleShot=True, interval=80)
        self.icon_timer.timeout.connect(self.refresh_icons)
        self.icons.signals.loaded.connect(self.schedule_icons)
        for widget in (self.runs, self.seed, self.shuffle):
            (widget.clicked if widget is self.shuffle else widget.valueChanged).connect(
                self.update_summary
            )
        self.summary_job = None
        self.summary_timer = QTimer(self, singleShot=True, interval=20)
        self.summary_timer.timeout.connect(self.calculate_summary)
        self.refresh_icons()
        self.update_summary()
        self.finished.connect(self.stop)
        self.revision = self.source_revision()
        self.poll = QTimer(self, interval=750)
        self.poll.timeout.connect(self.refresh_source)
        for icon in ("Defend", "BloodLust", "HeroArchMage"):
            self.icons.get(path(icon))

    def arrange_panes(self):
        compact = self.width() < self.pane_width
        if compact == bool(self.compact_pages.count()):
            return
        if compact:
            for pane, caption in zip(self.pane_widgets, ("Фракция A", "Сводка", "Фракция B")):
                self.compact_pages.addTab(pane, caption)
        else:
            for pane in self.pane_widgets:
                self.compact_pages.removeTab(0)
                self.panes.addWidget(pane)
                pane.show()
            self.panes.setSizes([470, 330, 470])
        self.panes.setVisible(not compact)
        self.compact_pages.setVisible(compact)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange_panes()

    def showEvent(self, event):
        super().showEvent(event)
        self.poll.start()

    def hideEvent(self, event):
        self.poll.stop()
        super().hideEvent(event)

    def source_revision(self):
        misc = self.root / "war3mapMisc.txt"
        return (
            id(self.editor.db),
            self.editor.db.revision(),
            misc.stat().st_mtime_ns if misc.exists() else None,
        )

    def refresh_source(self):
        if not self.isEnabled() or not self.editor.db:
            return
        revision = self.source_revision()
        if revision == self.revision:
            return
        self.revision = revision
        if self.icons is not self.editor.icons:
            self.icons = self.editor.icons
            self.icons.signals.loaded.connect(self.schedule_icons)
            self.refresh_icons()
        self.cache.clear()
        self.config = rules(self.editor.db, self.root, self.defaults)
        missing = []
        for side in self.sides:
            entries = []
            for entry in side.entries:
                if not self.editor.db.get_object("unit", entry.oid):
                    missing.append(entry.oid)
                else:
                    entries.append(
                        replace(entry, level=min(entry.level, max_level(self.config)))
                    )
            side.assign(entries, side.table.currentRow())
        if missing:
            self.report.setText("Удалены из карты · " + ", ".join(missing))

    def schedule_icons(self, *args):
        if not self.icon_timer.isActive():
            self.icon_timer.start()

    def refresh_icons(self):
        for widget, icon in self.graphics:
            graphic = self.icons.get(path(icon))
            if isinstance(widget, QLabel):
                widget.setPixmap(graphic.pixmap(21, 21))
            else:
                widget.setIcon(graphic)
        for side in self.sides:
            side.paint_icons()

    def label(self, text, icon):
        w = QWidget()
        row = QHBoxLayout(w)
        row.setContentsMargins(0, 0, 0, 0)
        image = QLabel()
        self.graphics.append((image, icon))
        row.addWidget(image)
        row.addWidget(QLabel(text), 1)
        return w

    def button(self, text, icon, callback):
        button = QPushButton(text)
        button.setAutoDefault(False)
        self.graphics.append((button, icon))
        button.clicked.connect(callback)
        return button

    def unit(self, e):
        key = (e.oid, e.level, e.learn)
        if key not in self.cache:
            self.cache[key] = read_unit(self.editor.db, e, self.config)
            for oid in set(self.cache[key].skills):
                skill = self.editor.db.get_object("ability", oid)
                if skill:
                    self.icons.get(skill.icon_path)
        return replace(self.cache[key], entry=e)

    def tooltip(self, u):
        def img(source):
            buffer = QBuffer()
            buffer.open(QIODevice.WriteOnly)
            self.icons.get(source).pixmap(20, 20).save(buffer, "PNG")
            return (
                '<img src="data:image/png;base64,'
                + bytes(buffer.data().toBase64()).decode()
                + '">'
            )

        lines = [f"{img(u.icon)} <b>{escape(u.name)} ({escape(u.entry.oid)})</b>"]

        def add(icon, name, value):
            lines.append(f"{img(path(icon))} {name}　{escape(str(value))}")

        for key, name, _ in METRICS:
            if key in ("hp", "mana") or (
                not u.entry.summoned and key in ("gold", "wood", "food")
            ):
                add(ART[key], name, getattr(u, key))
        if u.entry.summoned:
            add(ART["cost"], "Призыв", f"{u.entry.price} маны за {u.entry.batch} шт.")
        else:
            add("HumanBuild", "Подготовка", f"{u.seconds} с")
        add("Defend", "Броня", f"{u.armor:g} · {u.defense}")
        if u.attributes:
            add(
                "HeroArchMage",
                "Сила / ловкость / интеллект",
                " / ".join(map(str, u.attributes)),
            )
        for a in u.attacks:
            add(
                "Attack",
                "Урон",
                f"{a.low}–{a.high} ({a.base} + {a.dice}d{a.sides}) · {a.kind}",
            )
            add(
                "BloodLust",
                "Интервал",
                f"{a.period:.2f} с · {(a.low + a.high) / (2 * a.period):.1f} урона/с",
            )
            add("Move", "Дальность", a.reach)
        for oid in dict.fromkeys(u.skills):
            skill = self.editor.db.get_object("ability", oid)
            if skill:
                lines.append(
                    f"{img(skill.icon_path)} {escape(skill.display_name)} · ур. {u.skills.count(oid)}"
                )
        return "<br>".join(lines)

    def update_summary(self, *args):
        self.stop()
        self.summary_job = None
        self.summary_timer.start()
        self.progress.setValue(0)
        self.report.setText(
            "Автотест · Базовые атаки отрядов без движения и способностей. Лимит боя — 5 минут."
        )

    def calculate_summary(self):
        job = self.summary_job = Summary(self.sides)
        job.signals.done.connect(self.show_summary)
        QThreadPool.globalInstance().start(job)

    def show_summary(self, result, error):
        if not self.summary_job or self.sender() is not self.summary_job.signals:
            return
        self.summary_job = None
        if error:
            self.report.setText(escape(str(error)))
            return
        for j, values in enumerate(result):
            for key, _, _ in METRICS:
                v = values[key]
                text = fmt(v)
                if key == "time":
                    text = f"{v // 60}:{v % 60:02d}"
                if key == "low":
                    text += "–" + fmt(values["high"])
                self.cells[j, key].setText(text)

    def stop(self, *args):
        if self.trial:
            self.trial.cancel.set()
        self.trial = None
        self.run.setText("Автотест")

    def snapshot(self):
        self.refresh_source()
        if any(not side.units for side in self.sides):
            QMessageBox.information(
                self, "Тест баланса", "Добавьте объекты обеим фракциям."
            )
            return None
        return tuple(tuple(side.units) for side in self.sides)

    def start(self):
        if self.trial:
            self.update_summary()
            return
        teams = self.snapshot()
        if not teams:
            return
        self.progress.setRange(0, self.runs.value())
        self.progress.setValue(0)
        self.run.setText("Остановить")
        self.report.setText("Расчёт серии…")
        task = self.trial = Trial(
            teams,
            self.config,
            self.runs.value(),
            self.shuffle.isChecked(),
            self.seed.value(),
        )
        task.signals.progress.connect(self.advance)
        task.signals.done.connect(self.complete)
        QThreadPool.globalInstance().start(task)

    def advance(self, n):
        if self.trial and self.sender() is self.trial.signals:
            self.progress.setValue(n)

    def complete(self, result, error):
        if not self.trial or self.sender() is not self.trial.signals:
            return
        self.stop()
        if error:
            self.report.setText(escape(str(error)))
            return
        wins, duration, left = result
        self.progress.setValue(sum(wins))
        self.report.setText(
            "　".join(
                f'<b style="color:{COLORS[i]}">Победы {"AB"[i]} · {wins[i]} ({wins[i] / sum(wins):.1%})</b>'
                for i in range(2)
            )
            + f"　Ничьи · {wins[2]}　Бой ≈ {duration:.1f} с　Осталось здоровья A / B ≈ {fmt(left[0])} / {fmt(left[1])}"
        )

    def launch(self):
        teams = self.snapshot()
        if teams:
            self.editor.launch_balance(teams, self.distance.value())

    def presets(self, save):
        picker = QFileDialog.getSaveFileName if save else QFileDialog.getOpenFileName
        name, _ = picker(self, "Составы армий", "", "Составы (*.json)")
        if not name:
            return
        try:
            if save:
                data = {
                    "teams": [[asdict(e) for e in s.entries] for s in self.sides],
                    "settings": [box.value() for box in self.boxes()],
                    "shuffle": self.shuffle.isChecked(),
                }
                file = QSaveFile(name)
                raw = json.dumps(data, indent=2).encode()
                if (
                    not file.open(QIODevice.WriteOnly)
                    or file.write(raw) != len(raw)
                    or not file.commit()
                ):
                    raise OSError(file.errorString())
            else:
                data = json.loads(Path(name).read_text(encoding="utf8"))
                a, b = data["teams"]
                entries = [[Entry(**e) for e in side] for side in (a, b)]
                for team in entries:
                    for e in team:
                        self.unit(e)
                settings = list(zip(self.boxes(), data["settings"], strict=True))
                if any(
                    type(v) != int or not box.minimum() <= v <= box.maximum()
                    for box, v in settings
                ):
                    raise ValueError("Недопустимые настройки")
                self.shuffle.setChecked(bool(data["shuffle"]))
                for box, value in settings:
                    box.setValue(value)
                for side, team in zip(self.sides, entries):
                    side.assign(team)
        except (KeyError, TypeError, ValueError, OSError) as error:
            QMessageBox.warning(self, "Составы", str(error))

    def boxes(self):
        return [self.runs, self.seed, self.distance, *(s.queues for s in self.sides)]
