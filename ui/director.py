"""Entry points for cutscenes, campaign chapters and scripted AI waves."""

import hashlib
import json
import wave
from copy import deepcopy
from pathlib import Path

from PySide6.QtCore import QIODevice, QSaveFile, QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.director import (
    Campaign,
    Chapter,
    ai_plan,
    dump_project,
    load_project,
    order_body,
    project_version,
    transition,
    wave_error,
)
from core.ai_script import StepError, plan_steps
from ui.ai_script import OrderLog, ScriptPanel
from ui.trigger_icons import icon
from ui.screen_fit import CommandRow
from ui.editor_tools import (
    History,
    RowFilter,
    action,
    confirm_delete,
    finish_edit,
    mark_cell,
    message,
    studio_style,
)


def toolbar(layout, *actions):
    row = CommandRow()
    buttons = {}
    for name, slot in actions:
        symbol = {
            "↑": "up",
            "↓": "down",
            "Добавить карты…": "folder_add",
            "Открыть карту": "map",
            "Открыть проект…": "open",
            "Добавить WAV…": "wave",
            "Открыть монтаж": "scene",
            "Серия…": "loop",
            "Копия…": "copy",
            "Заменить…": "open",
            "Дублировать": "copy",
            "К ИИ": "action",
            "Маршрут на карте…": "move",
            "Применить": "check",
            "Отмена": "close",
            "+ Роль": "unit",
        }.get(name)
        if not symbol:
            symbol = (
                "delete"
                if name.startswith(("Удалить", "Убрать"))
                else "save"
                if name.startswith("Сохранить")
                else "add"
            )
        button = QPushButton(icon(symbol), {"↑": "Выше", "↓": "Ниже"}.get(name, name))
        button.setAutoDefault(False)
        button.clicked.connect(slot)
        row.addWidget(button)
        buttons[name] = button
    layout.addLayout(row)
    return buttons


def table(layout, names):
    grid = QTableWidget(0, len(names))
    grid.setHorizontalHeaderLabels(names)
    grid.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    grid.setSelectionBehavior(QAbstractItemView.SelectRows)
    grid.setSelectionMode(QAbstractItemView.SingleSelection)
    layout.addWidget(grid, 1)
    return grid


def add_row(grid, values):
    row = grid.rowCount()
    grid.insertRow(row)
    for col, text in enumerate(values):
        grid.setItem(row, col, QTableWidgetItem(text))
    return row


class Cast(QDialog):
    def __init__(self, studio):
        super().__init__(studio)
        self.studio = studio
        studio_style(self)
        self.setWindowTitle("Катсцены · монтаж на карте")
        self.setWindowIcon(icon("scene"))
        self.resize(1040, 640)
        box = QVBoxLayout(self)
        box.addWidget(
            QLabel(
                "Отметьте дубли или добавьте WAV · моно, 16 бит, 22 050 Гц, до 5 минут. Роль и текст можно изменить двойным щелчком."
            )
        )
        map_id = hashlib.sha256(
            str(studio.session.map_path.resolve()).encode()
        ).hexdigest()
        self.key = "studio/cast/" + map_id
        self.active = 0
        self.bad_sets = False
        try:
            self.sets = json.loads(studio.settings.value(self.key, "{}", type=str))
            if not isinstance(self.sets, dict) or any(
                not isinstance(rows, list)
                or any(
                    not isinstance(row, list)
                    or len(row) != 3
                    or not all(isinstance(v, str) for v in row)
                    for row in rows
                )
                for rows in self.sets.values()
            ):
                raise ValueError
        except ValueError:
            self.sets = {}
            self.bad_sets = True
        for label in self.findChildren(QLabel):
            label.setWordWrap(True)
        self.packaged = {}
        self.package_error = ""
        root = getattr(studio.session, "extracted_dir", None)
        if root and (root / "Voice/Scenes.json").is_file():
            try:
                from core.scene_map import read_montages
                self.packaged = read_montages(root / "Voice")
            except (ValueError, OSError) as exc:
                self.package_error = str(exc)
        self.names = QComboBox()
        self.names.setAccessibleName("Набор реплик этой карты")
        self.names.addItem("Все дубли студии")
        self.names.addItems(sorted(self.sets))
        self.names.activated.connect(self.switch)
        header = QHBoxLayout()
        header.addWidget(self.names, 1)
        header.addWidget(QLabel("Без озвучки · длина сцены"))
        self.length = QSpinBox()
        self.length.setRange(1, 300)
        self.length.setAccessibleName("Длительность сцены без звука в секундах")
        self.length.setValue(
            studio.settings.value(self.key + "/duration", 30, type=int)
        )
        self.length.setSuffix(" с")
        header.addWidget(self.length)
        box.addLayout(header)
        if self.packaged:
            row = QHBoxLayout()
            row.addWidget(QLabel("Сцены из карты"))
            self.episodes = QComboBox()
            self.episodes.addItems(list(self.packaged))
            row.addWidget(self.episodes, 1)
            row.addWidget(action(self, "Открыть сцену", "scene", self.open_packaged))
            box.addLayout(row)
        if self.package_error:
            box.addWidget(QLabel("Не удалось прочитать сцены карты · "+self.package_error))
        hint = QLabel("Для постановки без WAV нажмите «Открыть монтаж». Для немых персонажей добавьте роли.")
        hint.setWordWrap(True)
        box.addWidget(hint)
        self.actions = toolbar(
            box,
            ("Новый набор", self.new_set),
            ("+ Роль", self.new_role),
            ("Добавить WAV…", self.wav),
            ("Сохранить набор…", self.store),
            ("Удалить набор", self.remove),
            ("Открыть монтаж", self.edit),
        )
        self.actions["Сохранить набор…"].setShortcut("Ctrl+S")
        row = QHBoxLayout()
        box.addLayout(row)
        self.row_actions = []
        for label, symbol, slot in [
            ("Выше", "up", lambda: self.move(-1)),
            ("Ниже", "down", lambda: self.move(1)),
            ("Дублировать", "copy", self.duplicate),
            ("Убрать строку", "delete", self.drop),
        ]:
            button = action(self, label, symbol, slot)
            row.addWidget(button)
            self.row_actions.append(button)
        row.addStretch()
        self.history = History(self, self.apply_snapshot)
        row.addWidget(self.history)
        self.grid = table(box, ["Роль", "Реплика", "Файл"])
        self.search = RowFilter(
            self.grid, "Поиск по роли, реплике и файлу", "Можно начать сцену без WAV"
        )
        box.insertWidget(box.indexOf(self.grid), self.search)
        self.status = QLabel()
        box.addWidget(self.status)
        self.search.filtered.connect(self.controls)
        self.grid.currentCellChanged.connect(self.controls)
        self.grid.cellChanged.connect(self.changed)
        self.length.valueChanged.connect(self.changed)
        self.restore(0)

    def duration_key(self, name):
        return self.key + "/duration/" + hashlib.sha256(name.encode()).hexdigest()

    def controls(self):
        row = self.grid.currentRow()
        move = row >= 0 and not self.search.edit.text().strip()
        self.row_actions[0].setEnabled(move and row > 0)
        self.row_actions[1].setEnabled(move and row + 1 < self.grid.rowCount())
        for button in self.row_actions[2:]:
            button.setEnabled(row >= 0)
        self.actions["Удалить набор"].setEnabled(self.active > 0)
        self.actions["Сохранить набор…"].setEnabled(not self.bad_sets)

    def snapshot(self):
        return self.length.value(), [
            (
                self.grid.item(r, 2).data(Qt.UserRole),
                self.grid.item(r, 0).text(),
                self.grid.item(r, 1).text(),
                self.grid.item(r, 0).checkState() == Qt.Checked,
            )
            for r in range(self.grid.rowCount())
        ]

    def apply_snapshot(self, state):
        duration, rows = state
        row = self.grid.currentRow()
        with QSignalBlocker(self.grid), QSignalBlocker(self.length):
            self.length.setValue(duration)
            self.grid.setRowCount(0)
            for (path, data), role, text, checked in rows:
                self.append(path, data, checked)
                last = self.grid.rowCount() - 1
                self.grid.item(last, 0).setText(role)
                self.grid.item(last, 1).setText(text)
            self.grid.setCurrentCell(min(row, len(rows) - 1), 0)
        self.changed()

    def changed(self):
        state = self.snapshot()
        self.history.record(state)
        self.dirty = state != self.saved
        self.setWindowTitle("Катсцены · монтаж на карте" + (" *" if self.dirty else ""))
        self.search.apply()
        checked = sum(row[-1] for row in state[1])
        self.length.setEnabled(not any(row[-1] and row[0][0] for row in state[1]))
        message(
            self.status,
            f"Отмечено строк · {checked}. "
            + (
                "Есть изменения. В набор войдут только отмеченные строки."
                if self.dirty
                else "Наборы хранятся локально для этой карты."
            ),
        )
        self.validate_roles()
        if self.bad_sets:
            message(
                self.status,
                "Не удалось прочитать сохранённые наборы. Запись отключена, чтобы сохранить исходные данные.",
                error=True,
            )

    def validate_roles(self):
        first = None
        for row in range(self.grid.rowCount()):
            item = self.grid.item(row, 0)
            invalid = item.checkState() == Qt.Checked and item.text().strip() in (
                "",
                "@point",
            )
            if invalid or item.toolTip():
                mark_cell(
                    item, "Введите имя роли. @point зарезервировано." if invalid else ""
                )
            if invalid and first is None:
                first = row
        if first is not None:
            message(
                self.status,
                f"Строка {first + 1}. Введите имя роли. @point зарезервировано.",
                error=True,
            )
        return first

    def confirm(self):
        finish_edit(self.grid)
        if not self.dirty:
            return True
        choice = QMessageBox.question(
            self,
            "Набор реплик",
            "Сохранить отмеченные строки и длительность сцены?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        return choice == QMessageBox.Discard or (
            choice == QMessageBox.Save and self.store()
        )

    def reject(self):
        if self.confirm():
            super().reject()

    def switch(self, index):
        self.names.setCurrentIndex(self.active)
        if (index != self.active or self.blank) and self.confirm():
            self.restore(index)

    def new_set(self):
        if self.confirm():
            self.restore(0, blank=True)

    def restore(self, index, *, blank=False):
        self.blank = blank
        self.active = index
        self.names.setCurrentIndex(index)
        self.search.edit.clear()
        key = (
            self.duration_key(self.names.currentText())
            if index
            else self.key + "/duration"
        )
        with QSignalBlocker(self.grid), QSignalBlocker(self.length):
            default = self.studio.settings.value(self.key + "/duration", 30, type=int)
            self.length.setValue(self.studio.settings.value(key, default, type=int))
            self.populate(index, blank)
        self.saved = self.snapshot()
        self.history.reset(self.saved)
        self.changed()

    def populate(self, index, blank):
        studio = self.studio
        self.grid.setRowCount(0)
        used = set()
        if index:
            for name, role, text in self.sets[self.names.itemText(index)]:
                self.append(name, {"role": role, "text": text}, True)
                used.add(name)
        for i in range(studio.takes.count()):
            item = studio.takes.item(i)
            name, data = item.data(Qt.UserRole)
            if name not in used:
                self.append(name, data, not blank and not index and item.isSelected())

    def persist(self, sets):
        settings = self.studio.settings
        settings.setValue(self.key, json.dumps(sets, ensure_ascii=False))
        settings.sync()
        if settings.status() != settings.Status.NoError:
            message(self.status, "Не удалось записать набор в настройки.", error=True)
            return False
        self.sets = sets
        return True

    def store(self):
        finish_edit(self.grid)
        invalid = self.validate_roles()
        if invalid is not None:
            self.search.reveal(invalid)
            return False
        if self.bad_sets:
            return False
        rows = [
            [
                self.grid.item(i, 2).data(Qt.UserRole)[0],
                self.grid.item(i, 0).text().strip(),
                self.grid.item(i, 1).text(),
            ]
            for i in range(self.grid.rowCount())
            if self.grid.item(i, 0).checkState() == Qt.Checked
        ]
        name, ok = QInputDialog.getText(
            self,
            "Набор реплик",
            "Название для этой карты",
            text=self.names.currentText() if self.names.currentIndex() else "",
        )
        name = name.strip()
        if not ok:
            return False
        if not name or name == self.names.itemText(0):
            message(
                self.status,
                "Введите название набора, отличное от «Все дубли студии».",
                error=True,
            )
            return False
        if name in self.sets:
            if (
                QMessageBox.question(
                    self, "Набор", "Заменить сохранённый набор реплик?"
                )
                != QMessageBox.Yes
            ):
                return
        self.studio.settings.setValue(self.duration_key(name), self.length.value())
        if not self.persist({**self.sets, name: rows}):
            return False
        if self.names.findText(name) < 0:
            self.names.addItem(name)
        self.names.setCurrentText(name)
        self.active = self.names.currentIndex()
        self.blank = False
        self.saved = self.snapshot()
        self.changed()
        message(self.status, f"Сохранён набор «{name}» · строк {len(rows)}")
        return True

    def remove(self):
        idx = self.active
        if not idx or not self.confirm():
            return
        if confirm_delete(
            self,
            f"Удалить набор «{self.names.itemText(idx)}»? Все файлы останутся на диске.",
        ):
            name = self.names.itemText(idx)
            if not self.persist({k: v for k, v in self.sets.items() if k != name}):
                return
            self.studio.settings.remove(self.duration_key(name))
            self.names.removeItem(idx)
            self.names.setCurrentIndex(0)
            self.restore(0)

    def move(self, delta):
        r = self.grid.currentRow()
        dest = r + delta
        if r < 0 or not 0 <= dest < self.grid.rowCount():
            return
        with QSignalBlocker(self.grid):
            for col in range(3):
                a, b = self.grid.takeItem(r, col), self.grid.takeItem(dest, col)
                self.grid.setItem(dest, col, a)
                self.grid.setItem(r, col, b)
        self.grid.setCurrentCell(dest, 0)
        self.changed()

    def duplicate(self):
        r = self.grid.currentRow()
        if r < 0:
            return
        with QSignalBlocker(self.grid):
            self.grid.insertRow(r + 1)
            for col in range(3):
                self.grid.setItem(r + 1, col, self.grid.item(r, col).clone())
            self.grid.item(r + 1, 0).setCheckState(Qt.Checked)
        self.search.reveal(r + 1)
        self.changed()

    def drop(self):
        r = self.grid.currentRow()
        if r >= 0 and confirm_delete(
            self, "Убрать строку из набора? Дубль останется в библиотеке."
        ):
            self.grid.removeRow(r)
            self.changed()

    def append(self, name, data, active):
        row = add_row(
            self.grid,
            [
                data["role"],
                data.get("original", data["text"]),
                Path(name).name or "Без звука",
            ],
        )
        self.grid.item(row, 0).setCheckState(Qt.Checked if active else Qt.Unchecked)
        item = self.grid.item(row, 2)
        item.setToolTip(name)
        item.setFlags(item.flags() & ~Qt.ItemIsEditable)
        item.setData(Qt.UserRole, (name, data))

    def new_role(self):
        name, ok = QInputDialog.getText(self, "Новый актёр", "Роль на сцене")
        if ok and name.strip():
            with QSignalBlocker(self.grid):
                self.append("", {"role": name.strip(), "text": ""}, True)
            self.search.reveal(self.grid.rowCount() - 1)
            self.changed()

    def wav(self):
        names, _ = QFileDialog.getOpenFileNames(self, "Реплики", "", "WAV (*.wav)")
        if names:
            with QSignalBlocker(self.grid):
                for name in names:
                    self.append(
                        name, {"role": "Рассказчик", "text": Path(name).stem}, True
                    )
            self.search.reveal(self.grid.rowCount() - 1)
            self.changed()

    def open_packaged(self):
        name = self.episodes.currentText()
        self.edit(package=self.packaged[name])

    def edit(self, checked=False, *, package=None):
        from ui.voice_binding import SceneDialog
        from ui.voice_dialogue import DialogueDialog

        tasks, paths = [], []
        extras = []
        if package:
            tasks, paths, initial = package
        for i in range(0 if package else self.grid.rowCount()):
            role = self.grid.item(i, 0)
            if role.checkState() != Qt.Checked:
                continue
            name, data = self.grid.item(i, 2).data(Qt.UserRole)
            title = role.text().strip()
            if not title or title == "@point":
                self.search.reveal(i)
                self.validate_roles()
                return
            if not name:
                extras.append(title)
                continue
            if not Path(name).is_file():
                self.search.reveal(i, 2)
                mark_cell(self.grid.item(i, 2), "Файл не найден · " + name)
                message(
                    self.status, f"Строка {i + 1}. Не найден WAV · {name}", error=True
                )
                return
            text = self.grid.item(i, 1).text()
            tasks.append(dict(data, role=title, text=text, original=text))
            paths.append(Path(name))
        if not tasks:
            if not self.active:
                self.studio.settings.setValue(
                    self.key + "/duration", self.length.value()
                )
            tasks = [
                {
                    "role": extras[0] if extras else "Актёр 1",
                    "text": "",
                    "silent": True,
                    "duration": self.length.value(),
                }
            ]
            paths = [None]
        try:
            signature = json.dumps(
                [
                    (str(p), t["role"], t["text"])
                    for p, t in zip(paths, tasks, strict=True)
                ]
            )
            draft = (
                self.key + "/dialogue/" + hashlib.sha256(signature.encode()).hexdigest()
            )
            dialogue = DialogueDialog(self.studio, tasks, paths, draft_key=draft)
            if package:
                dialogue.scope_scene("map/" + self.episodes.currentText())
                dialogue.initial_montage = initial
            elif self.active:
                dialogue.scope_scene(self.names.currentText())
            dialogue.roles = list(dict.fromkeys([*dialogue.roles, *extras]))
            scene = SceneDialog(dialogue)
        except (OSError, ValueError, EOFError, wave.Error) as exc:
            message(self.status, f"Не удалось открыть монтаж · {exc}", error=True)
            return
        scene.tabs.setCurrentWidget(scene.timeline)
        scene.show3d.setChecked(scene.show3d.isEnabled())
        scene.setWindowState(scene.windowState() | Qt.WindowMaximized)
        scene.exec()
        dialogue.reject()
        dialogue.deleteLater()
        if getattr(self.studio, "goto_trigger", False):
            if self.confirm():
                self.accept()
            else:
                self.studio.goto_trigger = False


class Director(QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.main = main
        studio_style(self)
        self.resize(1040, 735)
        self.file = None
        self.dirty = False
        self.chapters = [Chapter("Отдельная карта")]
        self.campaign = Campaign()
        box = QVBoxLayout(self)
        top = CommandRow()
        box.addLayout(top)
        for name, symbol, slot, key in [
            ("Новый", "add", self.new_project, "Ctrl+N"),
            ("Проект / W3N…", "open", self.load, "Ctrl+O"),
            ("Сохранить", "save", self.save, "Ctrl+S"),
            ("Сохранить как…", "save", lambda: self.save(True), "Ctrl+Shift+S"),
        ]:
            top.addWidget(action(self, name, symbol, slot, key))
        self.history = History(self, self.restore_project)
        top.addWidget(self.history)
        self.tabs = QTabWidget()
        box.addWidget(self.tabs)
        campaign = QWidget()
        self.setWindowIcon(icon("game"))
        self.tabs.addTab(campaign, icon("game"), "Кампания")
        layout = QVBoxLayout(campaign)
        params = QGridLayout()
        layout.addLayout(params)
        self.details = {}
        for i, (attr, label) in enumerate(
            [
                ("title", "Кампания"),
                ("author", "Автор"),
                ("description", "Описание"),
                ("difficulty", "Сложность"),
            ]
        ):
            value = QLineEdit(getattr(self.campaign, attr))
            caption = QLabel(label)
            caption.setBuddy(value)
            value.setAccessibleName(label)
            params.addWidget(caption, i // 2, 2 * (i % 2))
            params.addWidget(value, i // 2, 2 * (i % 2) + 1)
            self.details[attr] = value
            value.textEdited.connect(lambda text, a=attr: self.set_option(a, text))
            value.editingFinished.connect(self.record)
        self.title_note = QLabel()
        layout.addWidget(self.title_note)
        options = CommandRow()
        layout.addLayout(options)
        self.automatic = QCheckBox("Автопереход при победе")
        self.automatic.setChecked(True)
        self.locked = QCheckBox("Открывать главы по порядку")
        self.compact = QCheckBox("Убрать дубли при сборке")
        self.compact.setToolTip("Перенести одинаковые модели, текстуры и звуки из копий глав в кампанию. Оригиналы не изменяются.")
        for attr, box_ in (("automatic", self.automatic), ("locked", self.locked), ("compact", self.compact)):
            options.addWidget(box_)
            box_.clicked.connect(lambda state, a=attr: self.set_option(a, state))
        script=QPushButton("Диалоги ИИ…")
        script.setToolTip("Сценарий по главам, контекст и предложения Qwen. Скопируйте готовую сцену в студию озвучки.")
        script.clicked.connect(self.dialogue_book)
        options.addWidget(script)
        self.assets_button=QPushButton("Ресурсы…")
        self.assets_button.setToolTip("Общие модели, текстуры и звуки кампании · экспорт в SLK")
        self.assets_button.clicked.connect(self.library)
        options.addWidget(self.assets_button)
        self.campaign_actions = []
        for title, slot in [
            ("Сюжет…", self.story),
            ("Перенос героев…", self.heroes),
            ("Собрать W3N…", self.build),
        ]:
            btn = QPushButton(
                icon(
                    "unit"
                    if title.startswith("Перенос")
                    else "branch"
                    if title.startswith("Сюжет")
                    else "pack"
                ),
                title,
            )
            btn.clicked.connect(slot)
            btn.setAutoDefault(False)
            self.campaign_actions.append(btn)
            options.addWidget(btn)
        self.chapter_actions = toolbar(
            layout,
            ("Добавить карты…", self.add),
            ("Копия…", self.duplicate_chapter),
            ("Заменить…", self.replace_map),
            ("↑", lambda: self.move(-1)),
            ("↓", lambda: self.move(1)),
            ("Убрать главу", self.remove),
            ("Открыть карту", self.open_map),
            ("К ИИ", self.ai),
        )
        self.grid = table(layout, ["Глава", "Карта", "Герои", "Запуск ИИ"])
        self.grid.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.grid.cellDoubleClicked.connect(lambda row,col:self.open_map() if col==1 else None)
        self.grid.setTextElideMode(Qt.ElideMiddle)
        self.chapter_filter = RowFilter(
            self.grid, "Поиск по главам, картам и героям", "Добавьте карту W3X или W3M"
        )
        self.route_preview = action(self, "Пробный путь…", "branch", self.preview_route)
        self.chapter_filter.layout().addWidget(self.route_preview)
        layout.insertWidget(layout.indexOf(self.grid), self.chapter_filter)
        self.chapter_filter.filtered.connect(self.chapter_state)
        self.grid.currentCellChanged.connect(self.chapter_state)
        self.grid.cellChanged.connect(self.rename)
        self.project_help=QLabel()
        self.project_help.setWordWrap(True)
        layout.addWidget(self.project_help)
        ai = QWidget()
        self.tabs.addTab(ai, icon("action"), "ИИ · волны и отряды")
        layout = QVBoxLayout(ai)
        self.target = QComboBox()
        self.target.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.target.setMinimumContentsLength(12)
        self.target.setAccessibleName("Карта для волн и отрядов ИИ")
        heading = QHBoxLayout()
        heading.addWidget(self.target, 1)
        self.auto_ai = QCheckBox("Запуск ИИ в W3N через")
        self.delay = QSpinBox()
        self.delay.setRange(0, 86400000)
        self.delay.setSuffix(" мс")
        self.delay.setSingleStep(500)
        self.delay.setKeyboardTracking(False)
        self.delay.setAccessibleName("Задержка запуска ИИ от начала главы")
        self.auto_ai.setToolTip("Один запуск при старте главы. Отключите, если эти приказы уже запускает катсцена или триггер.")
        heading.addWidget(self.auto_ai)
        heading.addWidget(self.delay)
        self.auto_ai.clicked.connect(self.launch_changed)
        self.delay.valueChanged.connect(self.launch_changed)
        layout.addLayout(heading)
        self.target.currentIndexChanged.connect(self.waves)
        self.ai_tabs = QTabWidget()
        layout.addWidget(self.ai_tabs, 1)
        wave_page = QWidget()
        self.ai_tabs.addTab(wave_page, icon("timer"), "Волны")
        self.script_panel = ScriptPanel(self)
        self.ai_tabs.addTab(self.script_panel, icon("unit"), "Сценарий отрядов")
        self.order_log = OrderLog(navigate=self.open_order)
        self.ai_tabs.addTab(self.order_log, icon("play"), "Пробный прогон")
        self.ai_tabs.currentChanged.connect(self.preview)
        layout = QVBoxLayout(wave_page)
        self.wave_actions = toolbar(
            layout,
            ("Добавить волну", self.new_wave),
            ("Дублировать", self.duplicate_wave),
            ("Серия…", self.repeat_wave),
            ("Маршрут на карте…", self.route),
            ("Убрать волну", self.drop_wave),
        )
        self.units = table(
            layout,
            [
                "Старт, мс",
                "Игрок",
                "ID",
                "Кол-во",
                "X",
                "Y",
                "Приказ",
                "Цель X",
                "Цель Y",
            ],
        )
        self.wave_filter = RowFilter(
            self.units,
            "Поиск по ID, игроку, приказу и координатам",
            "Добавьте первую волну",
        )
        layout.insertWidget(layout.indexOf(self.units), self.wave_filter)
        self.units.currentCellChanged.connect(self.wave_state)
        self.wave_filter.filtered.connect(self.wave_state)
        self.units.cellChanged.connect(self.update_waves)
        self.wave_note = QLabel()
        layout.addWidget(self.wave_note)
        layout.addWidget(
            QLabel(
                "Время от начала триггера. Координаты в единицах карты. Укажите ID существующего юнита."
            )
        )
        self.code = QPlainTextEdit(readOnly=True)
        self.code.setMaximumHeight(150)
        self.toggle_code = QCheckBox("Показывать JASS")
        self.toggle_code.setChecked(self.screen().availableGeometry().height() >= 900)
        self.toggle_code.toggled.connect(self.code.setVisible)
        self.code.setVisible(self.toggle_code.isChecked())
        box.addWidget(self.code)
        self.copy = QPushButton("Скопировать действия JASS для триггера")
        self.copy.setIcon(icon("copy"))
        self.copy.clicked.connect(self.copy_code)
        code_tools = QHBoxLayout()
        code_tools.addWidget(self.toggle_code)
        code_tools.addWidget(self.copy, 1)
        box.addLayout(code_tools)
        self.copy.setAutoDefault(False)
        self.status = QLabel()
        box.addWidget(self.status)
        self.grid.currentCellChanged.connect(self.preview)
        self.tabs.currentChanged.connect(self.preview)
        for label in self.findChildren(QLabel):
            if label.text().startswith(("Для автоперехода", "Время от начала")):
                label.setWordWrap(True)
        self.start_project(self.chapters, self.campaign, None)

    def snapshot(self):
        return deepcopy((self.chapters, self.campaign))

    def record(self):
        self.history.record(self.snapshot())

    def restore_project(self, state):
        row = self.grid.currentRow()
        self.chapters, self.campaign = deepcopy(state)
        for attr, edit in self.details.items():
            edit.setText(getattr(self.campaign, attr))
        self.assets_button.setVisible(bool(self.campaign.shared or self.campaign.container))
        self.project_help.setText(
            "Открыта копия W3N. Дважды нажмите путь карты для редактирования. Порядок глав и игровые переходы сохраняются."
            if self.campaign.container else "Дважды нажмите путь карты для редактирования. Для автоперехода нужен вызов CustomVictoryBJ.")
        for field in self.details.values():
            if isinstance(field,QLineEdit):field.setCursorPosition(0)
        self.automatic.setEnabled(not self.campaign.container)
        self.locked.setEnabled(not self.campaign.container)
        self.automatic.setChecked(self.campaign.automatic)
        self.locked.setChecked(self.campaign.locked)
        self.compact.setChecked(self.campaign.compact)
        self.dirty = state != self.saved
        self.rebuild(row)
        message(
            self.status,
            "Есть несохранённые изменения · Ctrl+S" if self.dirty else "Изменений нет",
        )

    def start_project(self, chapters, campaign, path):
        self.file = path
        self.saved = deepcopy((chapters, campaign))
        self.history.reset(self.saved)
        self.chapter_filter.edit.clear()
        self.wave_filter.edit.clear()
        self.script_panel.search.edit.clear()
        self.order_log.search.edit.clear()
        with QSignalBlocker(self.target):
            self.target.clear()
        self.restore_project(self.saved)
        message(
            self.status,
            f"Открыт проект · {path}"
            if path
            else "Новый проект · сохраните главы и приказы ИИ в JSON",
        )

    def new_project(self):
        if self.confirm():
            self.start_project([Chapter("Отдельная карта")], Campaign(), None)

    def validate_title(self):
        edit = self.details["title"]
        size = len(self.campaign.title.encode())
        invalid = not self.campaign.title.strip() or size > 108
        if edit.property("invalid") != invalid:
            edit.setProperty("invalid", invalid)
            edit.style().polish(edit)
        self.title_note.setVisible(invalid)
        if invalid:
            message(
                self.title_note,
                f"Введите название кампании · {size} из 108 байт UTF-8",
                error=True,
            )
        return not invalid

    def chapter_state(self):
        self.route_preview.setEnabled(len(self.chapters) >= 2 and not self.campaign.container)
        r = self.grid.currentRow()
        selected = r >= 0 and not self.grid.isRowHidden(r)
        for key, button in self.chapter_actions.items():
            if key != "Добавить карты…":
                button.setEnabled(selected)
        moving = selected and not self.chapter_filter.edit.text().strip()
        self.chapter_actions["↑"].setEnabled(moving and r > 0)
        self.chapter_actions["↓"].setEnabled(moving and r + 1 < self.grid.rowCount())
        for i, button in enumerate(self.campaign_actions):
            button.setEnabled(len(self.chapters) >= (2 if i == 2 else 3) and (i==2 or not self.campaign.container))
        for label in ("Добавить карты…","Копия…","↑","↓","Убрать главу"):
            self.chapter_actions[label].setVisible(not self.campaign.container)

    def set_option(self, name, value):
        setattr(self.campaign, name, value)
        self.mark(record=isinstance(value, bool))
        self.validate_title()
        self.preview()

    def preview_route(self):
        from ui.campaign import RouteDialog

        finish_edit(self.grid)
        dialog = RouteDialog(self, self.chapters[1:], self.campaign.automatic)
        if dialog.exec() and dialog.grid.currentRow() >= 0:
            self.chapter_filter.reveal(dialog.grid.currentRow())
        dialog.deleteLater()

    def library(self):
        from core.campaign_assets import catalogue,slk_index
        from PySide6.QtWidgets import QTreeWidget,QTreeWidgetItem
        try:
            rows=catalogue(self.campaign.shared or self.campaign.container)
        except (ValueError,OSError,KeyError) as exc:
            message(self.status,str(exc),error=True)
            return
        if not rows:
            message(self.status,"Общих моделей, звуков и текстур в списке архива нет.")
            return
        dlg=QDialog(self)
        dlg.setWindowTitle("Общие ресурсы кампании")
        dlg.resize(770,520)
        box=QVBoxLayout(dlg)
        query=QLineEdit()
        query.setPlaceholderText("Имя, путь или формат файла…")
        query.setClearButtonEnabled(True)
        box.addWidget(query)
        tree=QTreeWidget()
        tree.setHeaderLabels(["Путь в кампании","Тип","КиБ"])
        tree.setRootIsDecorated(False)
        tree.setUniformRowHeights(True)
        tree.header().setStretchLastSection(False)
        tree.header().setSectionResizeMode(0,QHeaderView.Stretch)
        for name,kind,size in rows:
            item=QTreeWidgetItem(tree,[name,kind,f"{size/1024:.1f}"])
            item.setToolTip(0,name)
        box.addWidget(tree,1)
        label=QLabel()
        box.addWidget(label)
        def filter_rows(text):
            visible=total=0
            term=text.casefold()
            for i,(name,kind,size) in enumerate(rows):
                hide=term not in name.casefold()
                tree.topLevelItem(i).setHidden(hide)
                if not hide:
                    visible+=1
                    total+=size
            label.setText(f"Показано {visible} из {len(rows)} · без сжатия {total/1048576:.1f} МБ · двойной щелчок копирует путь")
        def export():
            dest,_=QFileDialog.getSaveFileName(dlg,"Каталог общих ресурсов","Resources.slk","Таблица (*.slk)")
            if not dest:return
            target=QSaveFile(dest)
            data=slk_index([row for i,row in enumerate(rows) if not tree.topLevelItem(i).isHidden()])
            if not target.open(QIODevice.WriteOnly) or target.write(data)!=len(data) or not target.commit():
                label.setText(target.errorString())
            else:label.setText("Сохранено · "+dest)
        query.textChanged.connect(filter_rows)
        tree.itemDoubleClicked.connect(lambda item,col:QApplication.clipboard().setText(item.text(0)))
        save=QPushButton("Сохранить показанные строки в SLK…")
        save.clicked.connect(export)
        save.setAutoDefault(False)
        box.addWidget(save)
        filter_rows("")
        dlg.exec()
        dlg.deleteLater()

    def dialogue_book(self):
        import json
        from ui.story_editor import StoryDesk
        from workshop.screenplay import draft
        if len(self.chapters)<2:
            message(self.status,"Откройте кампанию или добавьте карты.")
            return
        if not self.file:
            self.save()
            if not self.file:return
        path=self.file.with_suffix(".story.json")
        try:
            entries=self.chapters[1:]
            if path.is_file():
                book=json.loads(path.read_text(encoding="utf-8-sig"))
                if len(book)!=len(entries) or [row["title"] for row in book]!=[ch.title for ch in entries]:
                    raise ValueError("Порядок глав изменился. Сохраните проект под новым именем, чтобы создать новый сценарий.")
            else:
                book=draft(entries)
            desk=StoryDesk(self,path,book)
            desk.chapter.setCurrentIndex(max(0,self.grid.currentRow()))
            desk.exec()
            desk.deleteLater()
        except (ValueError,KeyError,IndexError,TypeError,OSError) as exc:
            message(self.status,str(exc),error=True)

    def story(self):
        from ui.campaign import StoryDialog

        if len(self.chapters) < 3:
            message(self.status, "Сначала добавьте две главы.")
            return
        try:
            dialog = StoryDialog(self, self.chapters[1:], self.campaign)
        except ValueError as exc:
            message(self.status, str(exc), error=True)
            return
        if dialog.exec():
            self.automatic.setChecked(True)
            self.campaign.automatic = True
            self.mark()
            self.rebuild(self.grid.currentRow())
        dialog.deleteLater()

    def heroes(self):
        from ui.campaign import HeroDialog

        if len(self.chapters) < 3:
            message(self.status, "Сначала добавьте две главы.")
            return
        try:
            dialog = HeroDialog(self, self.chapters[1:])
        except ValueError as exc:
            message(self.status, str(exc), error=True)
            return
        if dialog.exec():
            if any(c.heroes for c in self.chapters):
                self.campaign.automatic = True
                self.automatic.setChecked(True)
            self.mark()
            self.rebuild(self.grid.currentRow())
        dialog.deleteLater()

    def build(self):
        from ui.campaign import BuildDialog

        if len(self.chapters) < 2:
            message(self.status, "Сначала добавьте карту.")
            return
        session = getattr(self.main, "session", None)
        if (
            session
            and any(
                c.path.resolve() == Path(session.map_path).resolve()
                for c in self.chapters[1:]
            )
            and (self.main._dirty or self.main._save_task)
        ):
            message(
                self.status,
                "Сначала сохраните открытую карту и дождитесь завершения записи.",
                error=True,
            )
            return
        for i, chapter in enumerate(self.chapters[1:], 1):
            if chapter.ai_start_ms is not None and not (chapter.steps or chapter.waves):
                self.target.setCurrentIndex(i)
                self.tabs.setCurrentIndex(1)
                message(self.status, "Добавьте команды или волны, либо отключите запуск ИИ.", error=True)
                return
        if (self.dirty or not self.file) and not self.save():
            return
        name, _ = QFileDialog.getSaveFileName(
            self,
            "Собрать кампанию",
            str(self.file.with_suffix(".w3n")),
            "Кампания Warcraft III (*.w3n)",
        )
        if not name:
            return
        path = Path(name)
        if path.suffix.lower() != ".w3n":
            path = Path(name + ".w3n")
            if (
                path.exists()
                and QMessageBox.question(self, "Сборка", "Заменить существующий W3N?")
                != QMessageBox.Yes
            ):
                return
        if path.resolve() == self.file.resolve():
            message(
                self.status, "Файлы кампании и проекта должны различаться.", error=True
            )
            return
        dialog = BuildDialog(self, self.chapters, self.campaign, path)
        dialog.job.start()
        dialog.exec()
        dialog.job.wait()
        if dialog.job.error:
            message(
                self.status, f"Сборка не завершена · {dialog.job.error}", error=True
            )
        else:
            details = "\n".join(dialog.job.warnings)
            QMessageBox.information(
                self,
                "Кампания собрана",
                f"{path}\nГлав — {len(self.chapters) - 1}\n{details}".strip(),
            )
        dialog.deleteLater()

    def mark(self, *, record=True):
        if record:
            self.record()
        self.dirty = (self.chapters, self.campaign) != self.saved
        message(
            self.status,
            "Есть несохранённые изменения · Ctrl+S" if self.dirty else "Изменений нет",
        )
        self.title()

    def title(self):
        refresh=getattr(self.main,"_sync_campaign",None)
        if refresh:refresh()
        self.setWindowTitle(
            "Кампания и ИИ · "
            + (self.file.name if self.file else "Новый проект")
            + (" *" if self.dirty else "")
        )

    def rebuild(self, row=0):
        previous = self.target.currentData()
        self.grid.blockSignals(True)
        self.target.blockSignals(True)
        self.grid.setRowCount(0)
        self.target.clear()
        positions = {c.path.name: i for i, c in enumerate(self.chapters) if i}
        for i, c in enumerate(self.chapters):
            self.target.addItem(f"{i} · {c.title}" if i else c.title, str(c.path))
            if i:
                r = add_row(
                    self.grid, [c.title, c.member or str(c.path), ", ".join(c.heroes) or "—", "В карте" if c.member else self.launch_label(c)]
                )
                launch = self.grid.item(r, 3)
                launch.setFlags(launch.flags() & ~Qt.ItemIsEditable)
                launch.setToolTip("Сохраняется исходный скрипт карты." if c.member else "Выберите «К ИИ», чтобы настроить запуск при сборке кампании.")
                item = self.grid.item(r, 2)
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                cell = self.grid.item(r, 1)
                cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
                cell.setToolTip(str(c.path))
                if not c.path.is_file():
                    mark_cell(cell, "Карта не найдена. Выберите «Заменить…».")
                if c.condition and (
                    i == len(self.chapters) - 1
                    or c.destination != "@end"
                    and positions.get(c.destination, 0) <= i + 1
                ):
                    mark_cell(
                        self.grid.item(r, 0),
                        "Проверьте развилку в «Сюжет…» после изменения порядка глав.",
                    )
        self.grid.setCurrentCell(min(row, self.grid.rowCount() - 1), 0)
        self.grid.blockSignals(False)
        self.target.setCurrentIndex(max(0, self.target.findData(previous)))
        self.target.blockSignals(False)
        self.validate_title()
        self.chapter_filter.apply()
        self.waves()
        self.title()

    def rename(self, row, col):
        if col:
            return
        c = self.chapters[row + 1]
        c.title = self.grid.item(row, 0).text().strip() or c.path.stem
        with QSignalBlocker(self.grid):
            self.grid.item(row, 0).setText(c.title)
        self.target.setItemText(row + 1, f"{row + 1} · {c.title}")
        self.mark()
        self.chapter_filter.apply()

    def valid_map(self, path, exclude=None):
        if not path.is_file() or path.suffix.lower() not in (".w3x", ".w3m"):
            message(
                self.status,
                f"Выберите доступную карту W3X или W3M · {path}",
                error=True,
            )
            return False
        if any(
            c is not exclude and c.path.name.casefold() == path.name.casefold()
            for c in self.chapters[1:]
        ):
            message(
                self.status,
                f"Карта {path.name} уже есть. Имена файлов глав должны различаться.",
                error=True,
            )
            return False
        return True

    def duplicate_chapter(self):
        self.choose_map(copy=True)

    def replace_map(self):
        self.choose_map(copy=False)

    def choose_map(self, *, copy):
        i = self.grid.currentRow() + 1
        if not i:
            return
        chapter = self.chapters[i]
        name, _ = QFileDialog.getOpenFileName(
            self,
            "Другая карта для копии главы" if copy else "Заменить карту главы",
            str(chapter.path.parent),
            "Карты (*.w3x *.w3m)",
        )
        if not name or not self.valid_map(Path(name), None if copy else chapter):
            return
        if copy:
            clone = deepcopy(chapter)
            clone.title += " · копия"
            self.chapters.insert(i + 1, clone)
            chapter = clone
            i += 1
        else:
            for other in self.chapters[1:]:
                if other.destination == chapter.path.name:
                    other.destination = Path(name).name
            if self.target.currentIndex() == i:
                self.target.setItemData(i, str(Path(name)))
        chapter.path = Path(name)
        self.chapter_filter.edit.clear()
        self.mark()
        self.rebuild(i - 1)
        message(
            self.status,
            "Проверьте привязки героев, сюжет и волны на новой карте. Файлы карт не изменены.",
        )

    def add(self):
        names, _ = QFileDialog.getOpenFileNames(
            self, "Добавить главы", "", "Карты (*.w3x *.w3m)"
        )
        before = len(self.chapters)
        for name in names:
            if self.valid_map(Path(name)):
                self.chapters.append(Chapter(Path(name).stem, Path(name)))
        if len(self.chapters) > before:
            skipped = len(names) - (len(self.chapters) - before)
            self.chapter_filter.edit.clear()
            self.mark()
            self.rebuild(len(self.chapters) - 2)
            if skipped:
                message(
                    self.status,
                    f"Пропущено карт · {skipped}. Проверьте имена файлов и доступность карт.",
                    error=True,
                )

    def move(self, delta):
        i = self.grid.currentRow() + 1
        j = i + delta
        if i and 0 < j < len(self.chapters):
            self.chapters[i], self.chapters[j] = self.chapters[j], self.chapters[i]
            self.mark()
            self.rebuild(j - 1)

    def remove(self):
        i = self.grid.currentRow() + 1
        if not i:
            return
        chapter = self.chapters[i]
        linked = [c for c in self.chapters[1:] if c.destination == chapter.path.name]
        if confirm_delete(
            self,
            f"Убрать «{chapter.title}», её волны, отряды и входящие развилки ({len(linked)})? Файл карты сохранится.",
        ):
            for c in linked:
                c.condition = c.destination = ""
            self.chapters.pop(i)
            self.mark()
            self.rebuild(i - 1)

    def open_map(self):
        i = self.grid.currentRow() + 1
        if not i:
            return
        path = str(self.chapters[i].path)
        if not Path(path).is_file():
            message(
                self.status, "Файл карты не найден. Выберите «Заменить…».", error=True
            )
            return
        self.main._switch_chapter(i-1)

    def ai(self):
        self.target.setCurrentIndex(self.grid.currentRow() + 1)
        self.tabs.setCurrentIndex(1)

    def open_order(self, kind, row):
        if kind == "step":
            self.ai_tabs.setCurrentWidget(self.script_panel)
            self.script_panel.search.reveal(row, 1)
        else:
            self.ai_tabs.setCurrentIndex(0)
            self.wave_filter.reveal(row)

    @staticmethod
    def launch_label(chapter):
        return "Вручную" if chapter.ai_start_ms is None else f"{chapter.ai_start_ms/1000:g} с"

    def launch_changed(self):
        i = self.target.currentIndex()
        if i <= 0:
            return
        chapter = self.chapters[i]
        self.delay.setEnabled(self.auto_ai.isChecked())
        chapter.ai_start_ms = self.delay.value() if self.auto_ai.isChecked() else None
        with QSignalBlocker(self.grid):
            self.grid.item(i-1, 3).setText(self.launch_label(chapter))
        self.mark()
        self.preview()

    def waves(self):
        chapter = self.chapters[self.target.currentIndex()]
        self.auto_ai.setEnabled(chapter.path is not None and not self.campaign.container)
        self.auto_ai.setChecked(chapter.ai_start_ms is not None)
        self.delay.setEnabled(self.auto_ai.isChecked())
        with QSignalBlocker(self.delay):
            self.delay.setValue(chapter.ai_start_ms if chapter.ai_start_ms is not None else 1000)
        self.script_panel.bind(chapter)
        self.units.blockSignals(True)
        self.units.setRowCount(0)
        for values in self.chapters[self.target.currentIndex()].waves:
            self.append_wave(values)
        self.units.blockSignals(False)
        self.wave_filter.apply()
        self.validate_waves()
        self.preview()

    def wave_state(self):
        row = self.units.currentRow()
        for key, button in self.wave_actions.items():
            if key != "Добавить волну":
                button.setEnabled(row >= 0 and not self.units.isRowHidden(row))

    def validate_waves(self):
        chapter = self.chapters[self.target.currentIndex()]
        first = ""
        with QSignalBlocker(self.units):
            for r, values in enumerate(chapter.waves):
                error = wave_error(values)
                for col in range(9):
                    item = self.units.item(r, col)
                    if error and error[0] == col:
                        mark_cell(item, error[1])
                        first = first or f"Волна {r + 1}. {error[1]}"
                    elif item.toolTip():
                        mark_cell(item)
        self.wave_note.setVisible(bool(first))
        if first:
            message(self.wave_note, first, error=True)

    def append_wave(self, values):
        row = add_row(self.units, values)
        cmd = QComboBox()
        cmd.setAccessibleName(f"Приказ волны {row + 1}")
        for label, name in [
            ("Атака", "attack"),
            ("Идти", "move"),
            ("Патруль", "patrol"),
        ]:
            cmd.addItem(label, name)
        if cmd.findData(values[6]) < 0:
            cmd.addItem("Неизвестно · " + values[6], values[6])
        cmd.setCurrentIndex(cmd.findData(values[6]))
        self.units.setCellWidget(row, 6, cmd)
        cmd.currentIndexChanged.connect(self.update_waves)

    def new_wave(self):
        self.add_waves([["0", "2", "hfoo", "3", "0", "0", "attack", "512", "0"]])

    def duplicate_wave(self):
        r = self.units.currentRow()
        if r >= 0:
            self.add_waves([self.chapters[self.target.currentIndex()].waves[r].copy()])

    def add_waves(self, rows):
        with QSignalBlocker(self.units):
            for values in rows:
                self.append_wave(values)
        self.wave_filter.reveal(self.units.rowCount() - 1)
        self.update_waves()

    def repeat_wave(self):
        r = self.units.currentRow()
        if r < 0:
            return
        wave = self.chapters[self.target.currentIndex()].waves[r]
        error = wave_error(wave)
        if error:
            self.wave_filter.reveal(r, error[0])
            return
        count, ok = QInputDialog.getInt(
            self, "Серия волн", "Дополнительных волн", 3, 1, 100
        )
        if not ok:
            return
        gap, ok = QInputDialog.getInt(
            self, "Серия волн", "Интервал между стартами, мс", 30000, 1, 86400000
        )
        if not ok:
            return
        if int(wave[0]) + count * gap > 86400000:
            message(
                self.status, "Последняя волна выходит за пределы суток.", error=True
            )
            return
        self.add_waves(
            [[str(int(wave[0]) + i * gap), *wave[1:]] for i in range(1, count + 1)]
        )

    def route(self):
        from ui.voice_blocking import Stage

        row = self.units.currentRow()
        if row < 0:
            message(self.status, "Сначала выберите волну.")
            return
        chapter = self.chapters[self.target.currentIndex()]
        session = self.main.session
        if not session or (
            chapter.path and chapter.path.resolve() != Path(session.map_path).resolve()
        ):
            message(
                self.status,
                "Сначала откройте карту выбранной главы в редакторе.",
                error=True,
            )
            return
        try:
            stage = Stage(session.extracted_dir)
        except (ValueError, OSError) as exc:
            message(self.status, str(exc), error=True)
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Маршрут волны · выберите точки щелчком")
        layout = QVBoxLayout(dlg)
        mode = QComboBox()
        mode.addItems(["Появление отряда", "Цель приказа"])
        layout.addWidget(mode)
        layout.addWidget(stage)
        coords = QLabel()
        layout.addWidget(coords)
        values = []
        for col in (4, 5, 7, 8):
            try:
                values.append(int(self.units.item(row, col).text()))
            except ValueError:
                values.append(0)

        def show_route():
            x, y, a, b = values
            stage.origin = (x, y)
            stage.route = [(0, ("move", a, b))]
            stage.focus = 0
            coords.setText(f"Появление ({x}, {y})     →     Цель ({a}, {b})")
            stage.update()

        def pick(x, y):
            i = mode.currentIndex() * 2
            values[i : i + 2] = [round(x), round(y)]
            mode.setCurrentIndex(1)
            show_route()

        stage.picked.connect(pick)
        show_route()
        toolbar(layout, ("Применить", dlg.accept), ("Отмена", dlg.reject))
        dlg.resize(620, 590)
        if dlg.exec():
            with QSignalBlocker(self.units):
                for col, n in zip((4, 5, 7, 8), values, strict=True):
                    self.units.item(row, col).setText(str(n))
            self.update_waves()
        dlg.deleteLater()

    def drop_wave(self):
        row = self.units.currentRow()
        if row >= 0 and confirm_delete(
            self, f"Удалить волну {row + 1} из выбранной карты?"
        ):
            with QSignalBlocker(self.units):
                self.units.removeRow(row)
            self.update_waves()

    def update_waves(self):
        chapter = self.chapters[self.target.currentIndex()]
        chapter.waves = [
            [
                self.units.cellWidget(r, c).currentData()
                if c == 6
                else self.units.item(r, c).text().strip()
                for c in range(9)
            ]
            for r in range(self.units.rowCount())
        ]
        self.mark()
        self.validate_waves()
        self.wave_filter.apply()
        self.preview()

    def copy_code(self):
        QApplication.clipboard().setText(self.code.toPlainText())
        message(
            self.status,
            "JASS скопирован · вставьте в начале функции действий после local, до первого вызова.",
        )

    def preview(self):
        imported=bool(self.campaign.container and not self.tabs.currentIndex())
        self.code.setVisible(not imported and self.toggle_code.isChecked())
        self.toggle_code.setVisible(not imported)
        self.copy.setVisible(not imported)
        if imported:
            self.code.clear()
            self.copy.setEnabled(False)
            return
        try:
            if self.tabs.currentIndex():
                chapter = self.chapters[self.target.currentIndex()]
                plan = ai_plan(chapter.waves, chapter.steps, self.script_panel.triggers)
                if self.ai_tabs.currentWidget() is self.order_log:
                    self.order_log.show_plan(plan)
                code = "\n".join([*plan.declarations, order_body(plan)])
            else:
                code = transition(self.chapters, self.grid.currentRow() + 1)
            text = code or "Добавьте волну или команду отряда."
            if self.code.toPlainText() != text:
                self.code.setPlainText(text)
            self.copy.setEnabled(bool(code))
        except ValueError as exc:
            if self.tabs.currentIndex():
                self.order_log.error(str(exc))
            self.code.setPlainText(str(exc))
            self.copy.setEnabled(False)

    def save(self, choose=False):
        finish_edit(self.units if self.tabs.currentIndex() else self.grid)
        if not self.validate_title():
            self.tabs.setCurrentIndex(0)
            self.details["title"].setFocus()
            return False
        for index, chapter in enumerate(self.chapters):
            try:
                plan_steps(chapter.steps)
            except StepError as exc:
                self.tabs.setCurrentIndex(1)
                self.target.setCurrentIndex(index)
                self.ai_tabs.setCurrentWidget(self.script_panel)
                self.script_panel.search.reveal(exc.row, 1)
                message(self.status, f"«{chapter.title}» · {exc}", error=True)
                return False
            for row, values in enumerate(chapter.waves):
                error = wave_error(values)
                if error:
                    self.tabs.setCurrentIndex(1)
                    self.target.setCurrentIndex(index)
                    self.ai_tabs.setCurrentIndex(0)
                    self.wave_filter.reveal(row, error[0])
                    message(
                        self.status,
                        f"Проект не сохранён · {chapter.title}, волна {row + 1}. {error[1]}",
                        error=True,
                    )
                    return False
        path = self.file
        version = project_version(self.chapters)
        upgrade = path and version > project_version(self.saved[0])
        if choose or not path or upgrade:
            name, _ = QFileDialog.getSaveFileName(
                self, f"Сохранить проект · JSON v{version}" if upgrade else "Сохранить проект",
                str(path.with_stem(path.stem + f"-v{version}")) if upgrade else "campaign.json", "Проект (*.json)"
            )
            if not name:
                return False
            path = Path(name)
        if path.suffix.lower() in (".w3m", ".w3x", ".w3n") or any(
            c.path.resolve() == path.resolve() for c in self.chapters[1:]
        ):
            message(self.status, "Сохраните проект в отдельный файл JSON.", error=True)
            return False
        try:
            self.campaign.validate()
        except ValueError as exc:
            message(self.status, str(exc), error=True)
            return False
        data = dump_project(self.chapters, path.parent, self.campaign).encode()
        out = QSaveFile(str(path))
        if (
            not out.open(QIODevice.WriteOnly)
            or out.write(data) != len(data)
            or not out.commit()
        ):
            message(self.status, out.errorString(), error=True)
            return False
        self.file = path
        self.record()
        self.saved = self.snapshot()
        self.dirty = False
        self.title()
        message(self.status, f"Проект сохранён · {path}")
        return True

    def confirm(self):
        finish_edit(self.units if self.tabs.currentIndex() else self.grid)
        if not self.dirty:
            return True
        choice = QMessageBox.question(
            self,
            "Проект",
            "Сохранить изменения кампании и ИИ?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        return choice == QMessageBox.Discard or (
            choice == QMessageBox.Save and self.save()
        )

    def reject(self):
        if self.confirm():
            super().reject()

    def load(self):
        name, _ = QFileDialog.getOpenFileName(
            self, "Открыть проект или кампанию", "", "Кампания или проект (*.w3n *.json)"
        )
        if not name:
            return
        if Path(name).suffix.lower()==".w3n":
            self.import_w3n(Path(name))
            return
        try:
            chapters, campaign = load_project(Path(name), with_campaign=True)
        except (OSError, ValueError) as exc:
            message(self.status, str(exc), error=True)
            return
        if self.confirm():
            if self.file == Path(name) and not self.dirty:
                # Saving during confirmation may have replaced the file we just parsed.
                try:
                    chapters, campaign = load_project(self.file, with_campaign=True)
                except (OSError, ValueError) as exc:
                    message(self.status, str(exc), error=True)
                    return
            self.start_project(chapters, campaign, Path(name))

    def import_w3n(self, source):
        from core.campaign_archive import import_campaign
        from PySide6.QtWidgets import QApplication
        if not self.confirm():
            return
        folder=QFileDialog.getExistingDirectory(self,"Где создать рабочую копию кампании?",str(source.parent))
        if not folder:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            project=import_campaign(source,folder)
            chapters,campaign=load_project(project,with_campaign=True)
            self.start_project(chapters,campaign,project)
            message(self.status, f"Открыто глав · {len(chapters)-1}. Сохранены исходные переходы и ресурсы. Меняйте карты и названия без перестановки глав.")
        except Exception as exc:
            message(self.status,str(exc),error=True)
        finally:
            QApplication.restoreOverrideCursor()
