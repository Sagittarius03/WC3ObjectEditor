"""Entry points for cutscenes, campaign chapters and scripted AI waves."""

import hashlib
import json
import wave
from pathlib import Path

from PySide6.QtCore import QIODevice, QSaveFile, Qt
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
    dump_project,
    load_project,
    orders,
    transition,
)
from ui.trigger_icons import icon


def toolbar(layout, *actions):
    row = QHBoxLayout()
    for name, slot in actions:
        symbol = {
            "↑": "up",
            "↓": "down",
            "Добавить карты…": "folder_add",
            "Открыть карту": "map",
            "Открыть проект…": "open",
            "Добавить WAV…": "wave",
            "Открыть монтаж": "scene",
            "Серия…":"loop",
            "Волны ИИ": "action",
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
    row.addStretch()
    layout.addLayout(row)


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
        self.setWindowTitle("Катсцены · монтаж на карте")
        self.setWindowIcon(icon("scene"))
        self.resize(980, 570)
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
        try:
            self.sets = json.loads(studio.settings.value(self.key, "{}", type=str))
            if not isinstance(self.sets, dict):
                self.sets = {}
        except ValueError:
            self.sets = {}
        self.names = QComboBox()
        self.names.addItem("Все дубли студии")
        self.names.addItems(sorted(self.sets))
        self.names.activated.connect(self.restore)
        header = QHBoxLayout()
        header.addWidget(self.names, 1)
        header.addWidget(QLabel("Без озвучки · длина сцены"))
        self.length = QSpinBox()
        self.length.setRange(1, 300)
        self.length.setValue(
            studio.settings.value(self.key + "/duration", 30, type=int)
        )
        self.length.setSuffix(" с")
        header.addWidget(self.length)
        box.addLayout(header)
        box.addWidget(
            QLabel(
                "Для постановки без WAV нажмите «Открыть монтаж». Для немых персонажей добавьте роли."
            )
        )
        toolbar(
            box,
            ("+ Роль", self.new_role),
            ("Добавить WAV…", self.wav),
            ("Сохранить набор…", self.store),
            ("Удалить набор", self.remove),
            ("Открыть монтаж", self.edit),
        )
        self.grid = table(box, ["Роль", "Реплика", "Файл"])
        self.grid.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeToContents
        )
        self.restore(0)

    def restore(self, index):
        studio = self.studio
        self.grid.setRowCount(0)
        used = set()
        if index:
            rows = self.sets[self.names.itemText(index)]
            if isinstance(rows, list):
                for row in rows:
                    if (
                        isinstance(row, list)
                        and len(row) == 3
                        and all(isinstance(v, str) for v in row)
                    ):
                        name, role, text = row
                        self.append(name, {"role": role, "text": text}, True)
                        used.add(name)
        for i in range(studio.takes.count()):
            item = studio.takes.item(i)
            name, data = item.data(Qt.UserRole)
            if name not in used:
                self.append(name, data, not index and item.isSelected())

    def persist(self):
        self.studio.settings.setValue(
            self.key, json.dumps(self.sets, ensure_ascii=False)
        )

    def store(self):
        rows = [
            [
                self.grid.item(i, 2).data(Qt.UserRole)[0],
                self.grid.item(i, 0).text().strip(),
                self.grid.item(i, 1).text(),
            ]
            for i in range(self.grid.rowCount())
            if self.grid.item(i, 0).checkState() == Qt.Checked
        ]
        if not rows:
            QMessageBox.information(self, "Набор", "Отметьте реплики для сохранения.")
            return
        name, ok = QInputDialog.getText(
            self,
            "Набор реплик",
            "Название для этой карты",
            text=self.names.currentText() if self.names.currentIndex() else "",
        )
        name = name.strip()
        if not ok or not name or name == self.names.itemText(0):
            return
        if name in self.sets:
            if (
                QMessageBox.question(
                    self, "Набор", "Заменить сохранённый набор реплик?"
                )
                != QMessageBox.Yes
            ):
                return
        else:
            self.names.addItem(name)
        self.sets[name] = rows
        self.persist()
        self.names.setCurrentText(name)

    def remove(self):
        idx = self.names.currentIndex()
        if (
            idx > 0
            and QMessageBox.question(
                self, "Набор", "Удалить набор? Все файлы останутся на диске."
            )
            == QMessageBox.Yes
        ):
            del self.sets[self.names.currentText()]
            self.persist()
            self.names.removeItem(idx)
            self.names.setCurrentIndex(0)
            self.restore(0)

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
            self.append("", {"role": name.strip(), "text": ""}, True)
            self.grid.scrollToBottom()

    def wav(self):
        names, _ = QFileDialog.getOpenFileNames(self, "Реплики", "", "WAV (*.wav)")
        for name in names:
            self.append(name, {"role": "Рассказчик", "text": Path(name).stem}, True)
        if names:
            self.grid.scrollToBottom()

    def edit(self):
        from ui.voice_binding import SceneDialog
        from ui.voice_dialogue import DialogueDialog

        tasks, paths = [], []
        extras = []
        for i in range(self.grid.rowCount()):
            role = self.grid.item(i, 0)
            if role.checkState() != Qt.Checked:
                continue
            name, data = self.grid.item(i, 2).data(Qt.UserRole)
            title = role.text().strip()
            if not title or title == "@point":
                QMessageBox.warning(self, "Роль", "Укажите имя персонажа.")
                return
            if not name:
                extras.append(title)
                continue
            text = self.grid.item(i, 1).text()
            tasks.append(dict(data, role=title, text=text, original=text))
            paths.append(Path(name))
        if not tasks:
            self.studio.settings.setValue(self.key + "/duration", self.length.value())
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
            dialogue.roles = list(dict.fromkeys([*dialogue.roles, *extras]))
            scene = SceneDialog(dialogue)
        except (OSError, ValueError, EOFError, wave.Error) as exc:
            QMessageBox.warning(self, "Катсцены", str(exc))
            return
        scene.tabs.setCurrentWidget(scene.timeline)
        scene.show3d.setChecked(scene.show3d.isEnabled())
        scene.setWindowState(scene.windowState() | Qt.WindowMaximized)
        scene.exec()
        dialogue.reject()
        dialogue.deleteLater()
        if getattr(self.studio, "goto_trigger", False):
            self.accept()


class Director(QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.resize(940, 640)
        self.file = None
        self.dirty = False
        self.chapters = [Chapter("Отдельная карта")]
        self.campaign = Campaign()
        box = QVBoxLayout(self)
        toolbar(
            box,
            ("Открыть проект…", self.load),
            ("Сохранить", self.save),
            ("Сохранить как…", lambda: self.save(True)),
        )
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
            params.addWidget(QLabel(label), i // 2, 2 * (i % 2))
            params.addWidget(value, i // 2, 2 * (i % 2) + 1)
            self.details[attr] = value
            value.textEdited.connect(lambda text, a=attr: self.set_option(a, text))
        options = QHBoxLayout()
        layout.addLayout(options)
        self.automatic = QCheckBox("Автопереход при победе")
        self.automatic.setChecked(True)
        self.locked = QCheckBox("Открывать главы по порядку")
        for attr, box_ in (("automatic", self.automatic), ("locked", self.locked)):
            options.addWidget(box_)
            box_.clicked.connect(lambda state, a=attr: self.set_option(a, state))
        options.addStretch()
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
            options.addWidget(btn)
        toolbar(
            layout,
            ("Добавить карты…", self.add),
            ("↑", lambda: self.move(-1)),
            ("↓", lambda: self.move(1)),
            ("Убрать главу", self.remove),
            ("Открыть карту", self.open_map),
            ("Волны ИИ", self.ai),
        )
        self.grid = table(layout, ["Глава", "Карта", "Герои"])
        self.grid.cellChanged.connect(self.rename)
        layout.addWidget(
            QLabel(
                "Для автоперехода нужен вызов CustomVictoryBJ. Сборка меняет только копии сохранённых карт."
            )
        )
        ai = QWidget()
        self.tabs.addTab(ai, icon("action"), "ИИ · волны")
        layout = QVBoxLayout(ai)
        self.target = QComboBox()
        layout.addWidget(self.target)
        self.target.currentIndexChanged.connect(self.waves)
        toolbar(
            layout,
            ("Добавить волну", self.new_wave),
            ("Серия…",self.repeat_wave),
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
        self.units.cellChanged.connect(self.update_waves)
        layout.addWidget(
            QLabel(
                "Время от начала триггера. Координаты в единицах карты. Укажите ID существующего юнита."
            )
        )
        self.code = QPlainTextEdit(readOnly=True)
        self.code.setMaximumHeight(150)
        box.addWidget(self.code)
        self.copy = QPushButton("Скопировать действия JASS для триггера")
        self.copy.setIcon(icon("copy"))
        self.copy.clicked.connect(
            lambda: QApplication.clipboard().setText(self.code.toPlainText())
        )
        box.addWidget(self.copy)
        self.grid.currentCellChanged.connect(self.preview)
        self.tabs.currentChanged.connect(self.preview)
        self.rebuild()

    def set_option(self, name, value):
        setattr(self.campaign, name, value)
        self.mark()
        self.preview()

    def story(self):
        from ui.campaign import StoryDialog

        if len(self.chapters) < 3:
            QMessageBox.information(self, "Сюжет", "Сначала добавьте две главы.")
            return
        try:
            dialog = StoryDialog(self, self.chapters[1:], self.campaign)
        except ValueError as exc:
            QMessageBox.warning(self, "Сюжет", str(exc))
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
            QMessageBox.information(self, "Герои", "Сначала добавьте две главы.")
            return
        try:
            dialog = HeroDialog(self, self.chapters[1:])
        except ValueError as exc:
            QMessageBox.warning(self, "Герои", str(exc))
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
            QMessageBox.information(self, "Кампания", "Сначала добавьте карту.")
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
            QMessageBox.warning(
                self,
                "Кампания",
                "Сначала сохраните открытую карту и дождитесь завершения записи.",
            )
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
            QMessageBox.warning(
                self, "Кампания", "Файлы кампании и проекта должны различаться."
            )
            return
        dialog = BuildDialog(self, self.chapters, self.campaign, path)
        dialog.job.start()
        dialog.exec()
        dialog.job.wait()
        if dialog.job.error:
            QMessageBox.warning(self, "Сборка не завершена", dialog.job.error)
        else:
            details = "\n".join(dialog.job.warnings)
            QMessageBox.information(
                self,
                "Кампания собрана",
                f"{path}\nГлав — {len(self.chapters) - 1}\n{details}".strip(),
            )
        dialog.deleteLater()

    def mark(self):
        self.dirty = True
        self.title()

    def title(self):
        self.setWindowTitle(
            "Кампания и ИИ · "
            + (self.file.name if self.file else "Новый проект")
            + (" *" if self.dirty else "")
        )

    def rebuild(self, row=0):
        previous = self.target.currentIndex()
        self.grid.blockSignals(True)
        self.target.blockSignals(True)
        self.grid.setRowCount(0)
        self.target.clear()
        for i, c in enumerate(self.chapters):
            self.target.addItem(f"{i} · {c.title}" if i else c.title)
            if i:
                r = add_row(
                    self.grid, [c.title, str(c.path), ", ".join(c.heroes) or "—"]
                )
                item = self.grid.item(r, 2)
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                cell = self.grid.item(r, 1)
                cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
                cell.setToolTip(str(c.path))
        self.grid.setCurrentCell(min(row, self.grid.rowCount() - 1), 0)
        self.grid.blockSignals(False)
        self.target.setCurrentIndex(max(0, min(previous, len(self.chapters) - 1)))
        self.target.blockSignals(False)
        self.waves()
        self.title()

    def rename(self, row, col):
        if col:
            return
        c = self.chapters[row + 1]
        c.title = self.grid.item(row, 0).text().strip() or c.path.stem
        self.target.setItemText(row + 1, f"{row + 1} · {c.title}")
        self.mark()

    def add(self):
        names, _ = QFileDialog.getOpenFileNames(
            self, "Добавить главы", "", "Карты (*.w3x *.w3m)"
        )
        if names:
            for name in names:
                self.chapters.append(Chapter(Path(name).stem, Path(name)))
            self.mark()
            self.rebuild(len(self.chapters) - 2)

    def move(self, delta):
        i = self.grid.currentRow() + 1
        j = i + delta
        if i and 0 < j < len(self.chapters):
            self.chapters[i], self.chapters[j] = self.chapters[j], self.chapters[i]
            self.mark()
            self.rebuild(j - 1)

    def remove(self):
        i = self.grid.currentRow() + 1
        if (
            i
            and QMessageBox.question(
                self,
                "Убрать главу",
                "Убрать главу вместе с её волнами ИИ из проекта? Файл карты сохранится.",
            )
            == QMessageBox.Yes
        ):
            self.chapters.pop(i)
            self.mark()
            self.rebuild(i - 1)

    def open_map(self):
        i = self.grid.currentRow() + 1
        if not i:
            return
        path = str(self.chapters[i].path)
        if not Path(path).is_file():
            QMessageBox.warning(self, "Глава", "Файл карты не найден.")
            return
        m = self.main
        if m._close_tool_windows() and m._maybe_save(lambda: m._open_path(path)):
            m._open_path(path)

    def ai(self):
        self.target.setCurrentIndex(self.grid.currentRow() + 1)
        self.tabs.setCurrentIndex(1)

    def waves(self):
        self.units.blockSignals(True)
        self.units.setRowCount(0)
        for values in self.chapters[self.target.currentIndex()].waves:
            self.append_wave(values)
        self.units.blockSignals(False)
        self.preview()

    def append_wave(self, values):
        row = add_row(self.units, values)
        cmd = QComboBox()
        for label, name in [
            ("Атака", "attack"),
            ("Идти", "move"),
            ("Патруль", "patrol"),
        ]:
            cmd.addItem(label, name)
        cmd.setCurrentIndex(cmd.findData(values[6]))
        self.units.setCellWidget(row, 6, cmd)
        cmd.currentIndexChanged.connect(self.update_waves)

    def new_wave(self):
        self.units.blockSignals(True)
        self.append_wave(["0", "2", "hfoo", "3", "0", "0", "attack", "512", "0"])
        self.units.blockSignals(False)
        self.units.selectRow(self.units.rowCount() - 1)
        self.update_waves()

    def repeat_wave(self):
        r=self.units.currentRow()
        if r<0:
            QMessageBox.information(self,"Серия","Выберите исходную волну.")
            return
        wave=self.chapters[self.target.currentIndex()].waves[r]
        try:orders([wave])
        except ValueError as exc:
            QMessageBox.warning(self,"Серия",str(exc))
            return
        count,ok=QInputDialog.getInt(self,"Серия волн","Сколько дополнительных волн создать?",3,1,100)
        if not ok:return
        gap,ok=QInputDialog.getInt(self,"Серия волн","Интервал между стартами, мс",30000,1,86400000)
        if not ok:return
        if int(wave[0])+count*gap>86400000:
            QMessageBox.warning(self,"Серия","Последняя волна выходит за пределы суток.")
            return
        self.units.blockSignals(True)
        for i in range(1,count+1):self.append_wave([str(int(wave[0])+i*gap),*wave[1:]])
        self.units.blockSignals(False)
        self.update_waves()
        self.units.scrollToBottom()

    def route(self):
        from ui.voice_blocking import Stage

        row = self.units.currentRow()
        if row < 0:
            QMessageBox.information(self, "Маршрут", "Сначала выберите волну.")
            return
        chapter = self.chapters[self.target.currentIndex()]
        session = self.main.session
        if not session or (
            chapter.path and chapter.path.resolve() != Path(session.map_path).resolve()
        ):
            QMessageBox.information(
                self, "Маршрут", "Сначала откройте карту выбранной главы в редакторе."
            )
            return
        try:
            stage = Stage(session.extracted_dir)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Ландшафт", str(exc))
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
            for col, n in zip((4, 5, 7, 8), values, strict=True):
                self.units.item(row, col).setText(str(n))
        dlg.deleteLater()

    def drop_wave(self):
        if self.units.currentRow() >= 0:
            self.units.removeRow(self.units.currentRow())
            self.update_waves()

    def update_waves(self):
        chapter = self.chapters[self.target.currentIndex()]
        chapter.waves = [
            [
                self.units.cellWidget(r, c).currentData() or ""
                if c == 6
                else self.units.item(r, c).text().strip()
                for c in range(9)
            ]
            for r in range(self.units.rowCount())
        ]
        self.mark()
        self.preview()

    def preview(self):
        try:
            code = (
                orders(self.chapters[self.target.currentIndex()].waves)
                if self.tabs.currentIndex()
                else transition(self.chapters, self.grid.currentRow() + 1)
            )
            self.code.setPlainText(code or "Добавьте волну.")
            self.copy.setEnabled(bool(code))
        except ValueError as exc:
            self.code.setPlainText(str(exc))
            self.copy.setEnabled(False)

    def save(self, choose=False):
        path = self.file
        if choose or not path:
            name, _ = QFileDialog.getSaveFileName(
                self, "Сохранить проект", "campaign.json", "Проект (*.json)"
            )
            if not name:
                return False
            path = Path(name)
        if path.suffix.lower() in (".w3m", ".w3x", ".w3n") or any(
            c.path.resolve() == path.resolve() for c in self.chapters[1:]
        ):
            QMessageBox.warning(
                self, "Проект", "Сохраните проект в отдельный файл JSON."
            )
            return False
        try:
            self.campaign.validate()
        except ValueError as exc:
            QMessageBox.warning(self, "Кампания", str(exc))
            return False
        data = dump_project(self.chapters, path.parent, self.campaign).encode()
        out = QSaveFile(str(path))
        if (
            not out.open(QIODevice.WriteOnly)
            or out.write(data) != len(data)
            or not out.commit()
        ):
            QMessageBox.warning(self, "Проект", out.errorString())
            return False
        self.file = path
        self.dirty = False
        self.title()
        return True

    def confirm(self):
        if not self.dirty:
            return True
        choice = QMessageBox.question(
            self,
            "Проект",
            "Сохранить изменения кампании и ИИ?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
        )
        return choice == QMessageBox.Discard or (
            choice == QMessageBox.Save and self.save()
        )

    def reject(self):
        if self.confirm():
            super().reject()

    def load(self):
        name, _ = QFileDialog.getOpenFileName(
            self, "Открыть проект", "", "Проект (*.json)"
        )
        if not name:
            return
        try:
            chapters, campaign = load_project(Path(name), with_campaign=True)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Проект", str(exc))
            return
        if self.confirm():
            self.chapters = chapters
            self.campaign = campaign
            for attr, edit in self.details.items():
                edit.setText(getattr(campaign, attr))
            self.automatic.setChecked(campaign.automatic)
            self.locked.setChecked(campaign.locked)
            self.file = Path(name)
            self.dirty = False
            self.target.setCurrentIndex(0)
            self.rebuild()
