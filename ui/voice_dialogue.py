"""Dialogue assembly using the existing studio queue and take library."""

import hashlib
import json
import wave
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QPainter
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.voice_dialogue import (
    Line,
    mix_dialogue,
    signature,
    subtitles,
    timeline,
    timestamp,
)
from core.voice_takes import RATE, read_pcm
from core.voice_studio import dialogue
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
from ui.trigger_icons import icon


class Timeline(QWidget):
    def __init__(self, dialog):
        super().__init__()
        self.dialog = dialog
        self.setFixedHeight(66)
        self.setToolTip("Щёлкните по отрезку для выбора строки и перемотки.")

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#111c26"))
        d = self.dialog
        if not d.total:
            return
        scale = self.width() / d.total
        for i, (start, end) in enumerate(timeline(d.lines)):
            x = round(start * scale)
            w = round(end * scale) - x
            if w < 1:
                continue
            p.fillRect(
                x,
                6,
                max(1, w - 1),
                36,
                QColor(
                    ["#265979", "#29665c", "#694c83", "#855533"][
                        d.roles.index(d.lines[i].task["role"]) % 4
                    ]
                ),
            )
            p.setPen(QColor("#ffffff"))
            label = d.lines[i].task["role"]
            if w > 24:
                p.drawText(
                    x + 6, 29, p.fontMetrics().elidedText(label, Qt.ElideRight, w - 10)
                )
            if w > 65:
                p.drawText(x + 3, 59, f"{start / RATE:.2f} с")
        p.setPen(QColor("#ffd471"))
        x = round(d.player.position() / 1000 * RATE * scale)
        p.drawLine(x, 0, x, self.height())

    def mousePressEvent(self, event):
        d = self.dialog
        frame = event.position().x() * d.total / self.width()
        for i, (a, b) in enumerate(timeline(d.lines)):
            if a <= frame < b:
                d.search.reveal(i)
                break
        if d.ready and d.prepare():
            d.player.setPosition(round(frame * 1000 / RATE))


class DialogueDialog(QDialog):
    def __init__(self, studio, tasks, selected, *, draft_key=None, workspace=False):
        super().__init__(studio)
        studio_style(self)
        self.studio = studio
        self.scene_only = draft_key is not None
        self.workspace = workspace
        self.document = ""
        self.has_timing = False
        self.pending_draft = False
        self.setWindowTitle("Монтаж диалога")
        self.resize(1060, 685)
        self.temp = TemporaryDirectory(ignore_cleanup_errors=True)
        self.path = Path(self.temp.name) / "preview.wav"
        self.player = QMediaPlayer(self)
        self.output = QAudioOutput(self)
        self.player.setAudioOutput(self.output)
        self.player.positionChanged.connect(self.position)
        self.player.errorOccurred.connect(
            lambda _, text: message(self.status, text, error=True)
        )
        self.revision = 0
        self.total = 0
        self.busy = False
        self.draft_key = draft_key or (
            "studio/selection" if selected else "studio/dialogue"
        )
        source = json.dumps([tasks, list(map(str, selected or ()))], sort_keys=True)
        self.assembly_key = "studio/arrangements/" + (
            "working" if workspace else hashlib.sha256(source.encode()).hexdigest()
        )
        self.roles = list(dict.fromkeys(t["role"] for t in tasks))
        self.lines = [
            Line(
                t,
                pause=t.get("pause_ms",300 if i < len(tasks) - 1 else 0),
                subtitle=t.get("original", t["text"]),
            )
            for i, t in enumerate(tasks)
        ]
        if selected:
            for line, path in zip(self.lines, selected, strict=True):
                if path is None and line.task.get("silent"):
                    path = Path(self.temp.name) / "scene-clock.wav"
                    with wave.open(str(path), "wb") as audio:
                        audio.setparams((1, 2, RATE, 0, "NONE", ""))
                        for _ in range(line.task["duration"]):
                            audio.writeframesraw(bytes(2 * RATE))
                line.bind(path)
        else:
            self.bind_existing()
        layout = QVBoxLayout(self)
        self.tools = QWidget()
        from ui.screen_fit import CommandRow
        bar = CommandRow(self.tools)
        bar.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.tools)
        if workspace:
            bar.addWidget(action(self, "Новый", "add", self.new_dialogue, "Ctrl+N"))
            bar.addWidget(
                action(self, "Открыть…", "open", self.open_document, "Ctrl+O")
            )
        elif not self.scene_only:
            self.source_lines = deepcopy(self.lines)
            bar.addWidget(
                action(self, "Вернуть исходные строки", "rewind", self.reset_source)
            )
        bar.addWidget(action(self, "Сохранить", "save", self.save_document, "Ctrl+S"))
        bar.addWidget(
            action(self, "Сохранить как…", "copy", lambda: self.save_document(True))
        )
        if workspace:
            self.remove_document = action(
                self, "Удалить диалог", "delete", self.delete_document
            )
            bar.addWidget(self.remove_document)
        self.history = History(self, self.restore)
        bar.addWidget(self.history)
        top = QHBoxLayout()
        self.summary = QLabel()
        top.addWidget(self.summary, 1)
        self.render = QPushButton(icon("wave"), "Озвучить недостающие")
        self.render.clicked.connect(self.generate)
        top.addWidget(self.render)
        self.actors = QPushButton(icon("scene"), "Открыть монтаж")
        self.actors.clicked.connect(self.open_scene)
        self.actors.setToolTip("Назначить юнитов и подготовить сцену для триггера")
        top.addWidget(self.actors)
        layout.addLayout(top)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Персонаж", "Реплика", "Длина", "Пауза, мс", "Субтитры", "Перевод"]
        )
        h = self.table.horizontalHeader()
        h.setMaximumSectionSize(285)
        for i in (0, 2, 3):
            h.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        for i in (1, 4, 5):
            h.setSectionResizeMode(i, QHeaderView.Stretch)
        self.table.verticalHeader().setDefaultSectionSize(43)
        self.table.setWordWrap(False)
        self.search = RowFilter(
            self.table,
            "Поиск по роли, тексту, субтитрам и переводу",
            "Добавьте реплику",
        )
        layout.addWidget(self.search)
        self.line_tools = QWidget()
        row = CommandRow(self.line_tools)
        row.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.line_tools)
        self.buttons = []
        for label, symbol, slot in [
            ("Реплика…", "add", lambda: self.edit_line(False)),
            ("Изменить…", "message", lambda: self.edit_line(True)),
            ("Дублировать", "copy", self.duplicate),
            ("Выше", "up", lambda: self.move(-1)),
            ("Ниже", "down", lambda: self.move(1)),
            ("Убрать", "delete", self.drop),
            ("Сменить WAV…", "wave", self.replace_take),
        ]:
            button = action(self, label, symbol, slot)
            row.addWidget(button)
            self.buttons.append(button)
        self.search.filtered.connect(self.controls)
        self.table.currentCellChanged.connect(self.controls)
        layout.addWidget(self.table, 1)
        self.table.cellChanged.connect(self.change_text)
        self.track = Timeline(self)
        layout.addWidget(self.track)
        self.caption = QLabel()
        self.caption.setTextFormat(Qt.PlainText)
        self.caption.setAlignment(Qt.AlignCenter)
        self.caption.setWordWrap(True)
        self.caption.setMinimumHeight(38)
        layout.addWidget(self.caption)
        actions = CommandRow()
        self.play = QPushButton(icon("play"), "Слушать")
        self.play.clicked.connect(self.listen)
        self.player.playbackStateChanged.connect(
            lambda state: self.play.setText(
                "Пауза" if state == QMediaPlayer.PlayingState else "Слушать"
            )
        )
        self.language = QComboBox()
        self.language.addItems(["Субтитры", "Перевод"])
        self.language.currentIndexChanged.connect(
            lambda: self.position(self.player.position())
        )
        self.add = QPushButton(icon("import"), "В карту…")
        self.add.clicked.connect(self.insert)
        self.add.setToolTip(
            "Импортировать диалог одним WAV вместе с паузами"
            if studio.add_to_map
            else "Сначала откройте карту"
        )
        self.wav = QPushButton(icon("save"), "Сохранить WAV…")
        self.srt = QPushButton(icon("report"), "Сохранить SRT…")
        self.wav.clicked.connect(lambda: self.export(False))
        self.srt.clicked.connect(lambda: self.export(True))
        for w in (self.play, self.language, self.wav, self.srt):
            actions.addWidget(w)
        actions.addWidget(self.add)
        layout.addLayout(actions)
        self.status = QLabel(
            "Пауза задаётся после реплики. Субтитры и перевод можно редактировать двойным щелчком."
        )
        message(self.status, self.status.text())
        layout.addWidget(self.status)
        self.poll = QTimer(self)
        self.poll.timeout.connect(self.progress)
        self.read_draft()
        self.reset_history()
        if self.pending_draft:
            self.saved = None
        self.populate(0)

    def scope_scene(self, name):
        # Older sets shared a key by role and text. Seed a named draft from
        # that montage once, then let identical casts evolve independently.
        self.scene_id = hashlib.sha256(name.encode()).hexdigest()
        self.draft_key += "/" + self.scene_id
        if self.studio.settings.contains(self.draft_key):
            self.read_draft()
            self.reset_history()
            self.populate(0)

    def controls(self):
        i = self.table.currentRow()
        selected = i >= 0 and not self.table.isRowHidden(i)
        move = selected and not self.search.edit.text().strip()
        for button in self.buttons[1:]:
            button.setEnabled(selected)
        self.buttons[0].setEnabled(len(self.lines) < 100)
        self.buttons[2].setEnabled(selected and len(self.lines) < 100)
        self.buttons[3].setEnabled(move and i > 0)
        self.buttons[4].setEnabled(move and i + 1 < len(self.lines))

    def populate(self, row):
        self.roles = list(dict.fromkeys(line.task["role"] for line in self.lines))
        with QSignalBlocker(self.table):
            self.table.setRowCount(0)
            self.table.setRowCount(len(self.lines))
            for i, line in enumerate(self.lines):
                task = line.task
                values = [
                    task["role"],
                    task.get("original", task["text"]),
                    "",
                    None,
                    line.subtitle,
                    line.translation,
                ]
                for col, text in enumerate(values):
                    if col == 3:
                        continue
                    item = QTableWidgetItem(text)
                    item.setToolTip(text)
                    if col < 4:
                        item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                    self.table.setItem(i, col, item)
                pause = QSpinBox()
                pause.setAccessibleName(f"Пауза после реплики {i + 1}, мс")
                pause.setRange(0, 60000)
                pause.setSingleStep(100)
                pause.setKeyboardTracking(False)
                pause.setValue(line.pause)
                pause.valueChanged.connect(
                    lambda value, index=i: self.change_pause(index, value)
                )
                self.table.setCellWidget(i, 3, pause)
            self.table.setCurrentCell(min(row, len(self.lines) - 1), 0)
        self.search.apply()
        self.refresh()
        self.update_title()

    def reset_history(self):
        self.saved = deepcopy(self.lines)
        self.history.reset(self.saved)

    def update_title(self):
        self.dirty = self.lines != self.saved
        title = self.document or (
            "Новый диалог" if self.workspace else "Монтаж диалога"
        )
        self.setWindowTitle(title + (" *" if self.dirty else ""))
        if self.workspace:
            self.remove_document.setEnabled(bool(self.document))

    def restore(self, lines):
        self.has_timing = True
        self.lines = deepcopy(lines)
        self.populate(self.table.currentRow())

    def record(self):
        self.history.record(deepcopy(self.lines))
        self.update_title()

    def restructure(self, row):
        self.has_timing = True
        self.search.edit.clear()
        self.record()
        self.populate(row)
        self.table.setFocus()
        message(
            self.status,
            "Изменён монтаж диалога. Исходные дубли и сценарий студии сохранены.",
        )

    def reset_source(self):
        self.lines = deepcopy(self.source_lines)
        self.bind_existing()
        self.restructure(0)
        message(
            self.status,
            "Восстановлены исходные строки студии. Действие можно отменить.",
        )

    def move(self, delta):
        i = self.table.currentRow()
        j = i + delta
        if i >= 0 and 0 <= j < len(self.lines):
            self.lines[i], self.lines[j] = self.lines[j], self.lines[i]
            self.restructure(j)

    def duplicate(self):
        row = self.table.currentRow()
        if row >= 0 and len(self.lines) < 100:
            self.lines.insert(row + 1, deepcopy(self.lines[row]))
            self.restructure(row + 1)

    def replace_take(self):
        finish_edit(self.table)
        i = self.table.currentRow()
        if self.scene_only or i < 0 or self.table.isRowHidden(i):
            return
        old = self.lines[i]
        name, _ = QFileDialog.getOpenFileName(
            self, "Выберите дубль · моно 22 050 Гц, 16 бит",
            str(old.path.parent) if old.path else "", "Звук WAV (*.wav)",
        )
        if not name:
            return
        new = deepcopy(old)
        try:
            # Validate all samples before replacing the working copy, including truncated WAVs.
            new.frames = len(read_pcm(name))
            new.path = Path(name)
        except (ValueError, OSError, wave.Error, EOFError) as exc:
            message(self.status, f"Не удалось открыть дубль · {exc or 'повреждённый WAV'}", error=True)
            return
        delta = round((new.frames - old.frames) * 1000 / RATE)
        if old.path and delta and i + 1 < len(self.lines):
            pause = old.pause - delta
            options = [f"Оставить паузу · следующие реплики сдвинутся на {delta:+d} мс"]
            if 0 <= pause <= 60000:
                options.insert(0, f"Сохранить время следующих реплик · пауза {pause} мс")
            note = "Новый дубль не помещается в прежний интервал. " if pause < 0 else ""
            choice, ok = QInputDialog.getItem(
                self, "Длительность дубля изменилась",
                f"{note}Выберите монтаж диалога. Ключи и закреплённые клипы сцены останутся на месте.",
                options, 0, False,
            )
            if not ok:
                return
            if len(options) == 2 and choice == options[0]:
                new.pause = pause
        self.lines[i] = new
        self.has_timing = True
        self.record()
        with QSignalBlocker(self.table.cellWidget(i, 3)):
            self.table.cellWidget(i, 3).setValue(new.pause)
        self.refresh()
        self.search.apply()
        self.table.setFocus()
        message(self.status, f"Реплика {i+1} · {new.path.name} · {new.frames/RATE:.3f} с. Действие можно отменить.")

    def drop(self):
        row = self.table.currentRow()
        if row >= 0 and confirm_delete(
            self, f"Убрать реплику {row + 1}? Исходный дубль сохранится."
        ):
            self.lines.pop(row)
            self.restructure(row)

    def edit_line(self, editing):
        index = self.table.currentRow()
        old = self.lines[index] if editing and index >= 0 else None
        profiles = self.studio.profiles
        dlg = QDialog(self)
        dlg.setWindowTitle("Изменить реплику" if old else "Добавить реплику")
        dlg.resize(510, 175)
        box = QVBoxLayout(dlg)
        role = QComboBox()
        role.setAccessibleName("Голос из студии")
        role.addItems([profile.name for profile in profiles])
        text = QLineEdit()
        text.setAccessibleName("Текст реплики")
        text.setPlaceholderText("Текст реплики · до 350 символов")
        if old:
            role.setCurrentIndex(role.findText(old.task["role"]))
            text.setText(old.task.get("original", old.task["text"]))
        box.addWidget(role)
        box.addWidget(text)
        from PySide6.QtWidgets import QDoubleSpinBox
        controls=QHBoxLayout()
        controls.addWidget(QLabel("После реплики"))
        gap=QDoubleSpinBox()
        gap.setRange(0,60)
        gap.setDecimals(3)
        gap.setSingleStep(.25)
        gap.setSuffix(" с")
        gap.setAccessibleName("Пауза после реплики, секунды")
        gap.setValue(old.pause/1000 if old else .3)
        controls.addWidget(gap)
        for char,tip in [("!","Восклицание"),("?","Вопрос"),("…","Замешательство")]:
            b=QPushButton(char)
            b.setAutoDefault(False)
            b.setToolTip(tip)
            b.clicked.connect(lambda _,mark=char:text.setText(text.text().rstrip(".!?… ")+mark))
            controls.addWidget(b)
        box.addLayout(controls)
        note = QLabel()
        message(
            note,
            "Выберите профиль студии. При изменении текста или роли потребуется подходящий дубль.",
        )
        box.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.rejected.connect(dlg.reject)
        box.addWidget(buttons)

        def apply():
            if role.currentIndex() < 0:
                message(note, "Выберите доступный профиль голоса.", error=True)
                role.setFocus()
                return
            try:
                voice = profiles[role.currentIndex()]
                (task,) = dialogue(text.text(), voice, profiles, self.studio.common)
            except ValueError as exc:
                message(note, str(exc), error=True)
                text.setFocus()
                return
            if (
                old
                and task["role"] == old.task["role"]
                and text.text().strip() == old.task.get("original", old.task["text"])
            ):
                self.table.cellWidget(index,3).setValue(round(gap.value()*1000))
                dlg.accept()
                return
            line = Line(task, pause=task.get("pause_ms",round(gap.value()*1000)), subtitle=task.get("original", task["text"]))
            if old:
                self.lines[index] = line
            else:
                self.lines.append(line)
            self.bind_existing()
            self.restructure(index if old else len(self.lines) - 1)
            dlg.accept()

        buttons.accepted.connect(apply)
        text.setFocus()
        dlg.exec()
        dlg.deleteLater()

    def rows(self):
        return [
            {
                "task": line.task,
                "path": str(line.path) if line.path and not self.scene_only else "",
                "role": line.task["role"],
                "text": line.task.get("original", line.task["text"]),
                "subtitle": line.subtitle,
                "translation": line.translation,
                "pause": line.pause,
            }
            for line in self.lines
        ]

    def decode(self, rows):
        if not isinstance(rows, list):
            raise ValueError("Некорректный список реплик.")
        lines = []
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("task"), dict):
                raise ValueError("Некорректная запись реплики.")
            task = row["task"]
            if (
                not all(isinstance(task.get(k), str) for k in ("text", "role"))
                or not isinstance(task.get("original", ""), str)
                or not all(
                    isinstance(row.get(k), str)
                    for k in ("path", "subtitle", "translation")
                )
                or type(row.get("pause")) is not int
                or not 0 <= row["pause"] <= 60000
            ):
                raise ValueError("Проверьте текст, роль и паузу в черновике.")
            line = Line(
                task,
                pause=row["pause"],
                subtitle=row["subtitle"],
                translation=row["translation"],
            )
            if row["path"]:
                try:
                    line.bind(Path(row["path"]))
                except (ValueError, OSError, wave.Error, EOFError):
                    message(
                        self.status,
                        "Некоторые дубли недоступны. Проверьте строки без длительности.",
                        error=True,
                    )
            lines.append(line)
        return lines

    def read_draft(self):
        settings = self.studio.settings
        try:
            if not self.scene_only and settings.contains(self.assembly_key):
                saved = json.loads(settings.value(self.assembly_key, "", type=str))
                if not isinstance(saved, dict) or not isinstance(
                    saved.get("name", ""), str
                ):
                    raise ValueError("Не удалось прочитать черновик.")
                self.lines = self.decode(saved.get("rows"))
                self.has_timing = True
                self.pending_draft = saved.get("dirty") is True
                name = saved.get("name", "")
                library = self.library() if name else {}
                # A named version might have changed in another studio entry point.
                if library is not None and library.get(name) == saved["rows"]:
                    self.document = name
                elif name:
                    self.pending_draft = True
                    message(
                        self.status,
                        "Восстановлен отдельный черновик. Именованная версия отличается.",
                    )
                self.bind_existing()
                return
            if self.workspace:
                return
            draft = json.loads(settings.value(self.draft_key, "[]", type=str))
            if isinstance(draft, list):
                for line, row in zip(self.lines, draft):
                    if (
                        isinstance(row, dict)
                        and row.get("text") == line.subtitle
                        and row.get("role", line.task["role"]) == line.task["role"]
                    ):
                        if type(row.get("pause")) is int:
                            self.has_timing = True
                            line.pause = max(0, min(row["pause"], 60000))
                        line.subtitle = str(row.get("subtitle", line.subtitle))
                        line.translation = str(row.get("translation", ""))
        except ValueError as exc:
            message(self.status, f"Ошибка черновика · {exc}", error=True)

    def write(self, key, data):
        settings = self.studio.settings
        settings.setValue(key, json.dumps(data, ensure_ascii=False))
        settings.sync()
        if settings.status() != settings.Status.NoError:
            message(
                self.status, "Не удалось сохранить изменения в настройках.", error=True
            )
            return False
        return True

    def library(self):
        try:
            data = json.loads(
                self.studio.settings.value("studio/dialogue-library", "{}", type=str)
            )
            if isinstance(data, dict):
                return data
        except ValueError:
            pass
        message(
            self.status,
            "Не удалось прочитать библиотеку диалогов. Исходные записи сохранены.",
            error=True,
        )
        return None

    def save_document(self, choose=False):
        finish_edit(self.table)
        library = self.library()
        if library is None:
            return False
        name = self.document
        if not name or choose:
            name, ok = QInputDialog.getText(
                self, "Сохранить диалог", "Название", text=name
            )
            if not ok:
                return False
            name = name.strip()
            if not name:
                message(self.status, "Укажите название диалога.", error=True)
                return False
            if (
                name in library
                and QMessageBox.question(
                    self,
                    "Диалоги",
                    f"Заменить диалог «{name}»?",
                    QMessageBox.Yes | QMessageBox.Cancel,
                    QMessageBox.Cancel,
                )
                != QMessageBox.Yes
            ):
                return False
        library[name] = self.rows()
        if not self.write("studio/dialogue-library", library):
            return False
        self.document = name
        self.saved = deepcopy(self.lines)
        self.update_title()
        message(
            self.status,
            f"Диалог «{name}» сохранён локально. Файлы WAV остаются по исходным путям.",
        )
        return True

    def confirm(self):
        finish_edit(self.table)
        if not self.dirty:
            return True
        choice = QMessageBox.question(
            self,
            "Диалог",
            "Сохранить изменения перед переключением?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        return choice == QMessageBox.Discard or (
            choice == QMessageBox.Save and self.save_document()
        )

    def switch_document(self, name, lines):
        self.has_timing = True
        self.document = name
        self.lines = lines
        self.search.edit.clear()
        self.bind_existing()
        self.reset_history()
        self.populate(0)

    def new_dialogue(self):
        if self.confirm():
            self.switch_document("", [])
            message(self.status, "Выберите «Реплика…», чтобы добавить первую строку.")

    def open_document(self):
        library = self.library()
        if library is None:
            return
        if not library:
            message(
                self.status,
                "В библиотеке пока нет диалогов. Добавьте реплики и нажмите «Сохранить».",
            )
            return
        name, ok = QInputDialog.getItem(
            self, "Диалоги", "Открыть диалог", sorted(library), 0, False
        )
        if not ok or not self.confirm():
            return
        try:
            self.switch_document(name, self.decode(self.library()[name]))
        except (KeyError, ValueError, TypeError) as exc:
            message(self.status, f"Не удалось открыть диалог · {exc}", error=True)

    def delete_document(self):
        name = self.document
        if not name or not confirm_delete(
            self, f"Удалить «{name}» вместе с правками? Файлы дублей сохранятся."
        ):
            return
        library = self.library()
        if library is not None:
            library.pop(name, None)
            if self.write("studio/dialogue-library", library):
                self.switch_document("", [])
                message(self.status, f"Диалог «{name}» удалён.")

    def bind_existing(self):
        available = {}
        for i in range(self.studio.takes.count()):
            name, data = self.studio.takes.item(i).data(Qt.UserRole)
            if not data.get("edit"):
                available.setdefault(signature(data), Path(name))
        for line in self.lines:
            path = available.get(signature(line.task))
            if path and not line.path:
                try:
                    line.bind(path)
                except (OSError, ValueError, wave.Error, EOFError):
                    continue

    def change_text(self, i, j):
        if j in (4, 5):
            item = self.table.item(i, j)
            setattr(
                self.lines[i],
                "subtitle" if j == 4 else "translation",
                item.text(),
            )
            mark_cell(item, tip=item.text())
            self.record()
            self.search.apply()
            self.position(self.player.position())

    def change_pause(self, i, value):
        self.has_timing = True
        self.lines[i].pause = value
        self.record()
        self.refresh()

    def refresh(self):
        self.player.stop()
        self.player.setSource(QUrl())
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass  # Windows may still be releasing the old preview.
        self.revision += 1
        self.total = 0
        missing = 0
        for i, line in enumerate(self.lines):
            if not line.path:
                missing += 1
            self.table.item(i, 2).setText(
                f"{line.frames / RATE:.2f} с" if line.path else "—"
            )
            self.table.item(i, 2).setToolTip(str(line.path) if line.path else "Выберите WAV или озвучьте реплику")
            self.total += line.frames + round(line.pause * RATE / 1000)
        self.ready = bool(self.lines) and not missing
        self.add.setEnabled(self.ready and bool(self.studio.add_to_map))
        self.actors.setEnabled(
            self.ready and bool(getattr(self.studio, "apply_assets", None))
        )
        self.summary.setText(
            f"Реплик — {len(self.lines)}    ·    Готово — {len(self.lines) - missing}    ·    {timestamp(self.total)}"
        )
        for w in (self.play, self.wav, self.srt):
            w.setEnabled(self.ready)
        self.render.setEnabled(bool(missing))
        self.render.setText(
            f"Озвучить недостающие ({missing})"
            if missing
            else "Все реплики готовы"
            if self.lines
            else "Нет реплик"
        )
        self.track.update()
        self.position(0)

    def generate(self):
        if self.busy:
            self.studio.stop_job()
            return
        tasks = {
            signature(line.task): line.task for line in self.lines if not line.path
        }
        if not tasks:
            return
        for i, line in enumerate(self.lines):
            if not line.path and not line.task.get("engine"):
                self.search.reveal(i)
                message(
                    self.status,
                    f"Строка {i + 1}. Выберите профиль через «Изменить…» для повторной озвучки.",
                    error=True,
                )
                return
        self.studio.generate(pending=deepcopy(list(tasks.values())))
        if self.studio.proc:
            self.busy = True
            self.render.setText("Отменить озвучку")
            self.table.setEnabled(False)
            self.tools.setEnabled(False)
            self.line_tools.setEnabled(False)
            self.poll.start(200)
        self.progress()

    def progress(self):
        message(self.status, self.studio.status.text())
        if self.studio.proc is None:
            self.poll.stop()
            self.table.setEnabled(True)
            self.tools.setEnabled(True)
            self.line_tools.setEnabled(True)
            self.busy = False
            self.bind_existing()
            self.record()
            self.refresh()

    def prepare(self):
        if self.player.source().isEmpty():
            self.path = Path(self.temp.name) / f"{self.revision}.wav"
            try:
                mix_dialogue(self.lines, self.path)
            except (OSError, ValueError, EOFError, wave.Error) as exc:
                message(self.status, str(exc), error=True)
                return False
            self.player.setSource(QUrl.fromLocalFile(str(self.path)))
        return True

    def listen(self):
        if self.player.isPlaying():
            self.player.pause()
        elif self.prepare():
            self.player.play()

    def position(self, ms):
        self.track.update()
        self.caption.clear()
        for line, (a, b) in zip(self.lines, timeline(self.lines), strict=True):
            if a <= ms * RATE / 1000 < b:
                text = (
                    line.translation if self.language.currentIndex() else line.subtitle
                )
                self.caption.setText(f"{line.task['role']} · {text}")
                break

    def open_scene(self):
        from ui.voice_binding import SceneDialog

        self.player.stop()
        try:
            dialog = SceneDialog(self)
        except (ValueError, OSError, EOFError, wave.Error) as exc:
            message(self.status, str(exc), error=True)
            return
        dialog.show3d.setChecked(dialog.show3d.isEnabled())
        dialog.setWindowState(dialog.windowState() | Qt.WindowMaximized)
        dialog.exec()
        dialog.deleteLater()
        if getattr(self.studio, "goto_trigger", False):
            self.reject()

    def insert(self):
        name, ok = QInputDialog.getText(
            self,
            "Диалог в карту",
            "Имя файла без расширения · латиница, цифры, дефис и подчёркивание",
            text="Scene01",
        )
        if not ok or not self.prepare():
            return
        try:
            target = self.studio.add_to_map(self.path, dialogue_name=name.strip())
            message(
                self.status,
                f"Добавлено в карту · {target}. Сохраните карту. В триггерах выберите «Действия → Вставить озвучку».",
            )
        except (OSError, EOFError, RuntimeError, ValueError, wave.Error) as exc:
            message(self.status, str(exc), error=True)

    def export(self, srt):
        ext = "srt" if srt else "wav"
        if srt:
            col = 5 if self.language.currentIndex() else 4
            for i in range(len(self.lines)):
                item = self.table.item(i, col)
                if not item.text().strip():
                    self.search.reveal(i, col)
                    mark_cell(item, "Введите текст для экспорта.")
                    message(
                        self.status,
                        f"Строка {i + 1}. Заполните поле «{self.language.currentText()}».",
                        error=True,
                    )
                    return
        name, _ = QFileDialog.getSaveFileName(
            self, "Сохранить диалог", "Dialogue." + ext, f"{ext.upper()} (*.{ext})"
        )
        if not name:
            return
        try:
            path = Path(name)
            if any(
                line.path and Path(line.path).resolve() == path.resolve()
                for line in self.lines
            ):
                message(
                    self.status,
                    "Для экспорта выберите отдельный файл. Исходный дубль используется в диалоге.",
                    error=True,
                )
                return
            if srt:
                path.write_text(
                    subtitles(self.lines, self.language.currentIndex()),
                    encoding="utf-8-sig",
                )
            else:
                mix_dialogue(self.lines, path)
            message(self.status, f"Сохранено в {path}")
        except (ValueError, OSError, EOFError, wave.Error) as exc:
            message(self.status, str(exc), error=True)

    def reject(self):
        finish_edit(self.table)
        if self.busy:
            self.status.setText("Сначала отмените озвучку или дождитесь завершения.")
            return
        self.player.stop()
        self.player.setSource(QUrl())
        if self.scene_only:
            if not self.write(self.draft_key, self.rows()):
                return
        elif not self.write(
            self.assembly_key,
            {"name": self.document, "rows": self.rows(), "dirty": self.dirty},
        ):
            return
        super().reject()
