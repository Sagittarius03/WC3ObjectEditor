"""Dialogue assembly using the existing studio queue and take library."""

import json
import wave
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QPainter
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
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
from core.voice_takes import RATE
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
                d.table.selectRow(i)
                break
        if d.ready and d.prepare():
            d.player.setPosition(round(frame * 1000 / RATE))


class DialogueDialog(QDialog):
    def __init__(self, studio, tasks, selected, *, draft_key=None):
        super().__init__(studio)
        self.studio = studio
        self.setWindowTitle("Монтаж диалога")
        self.resize(990, 550)
        self.temp = TemporaryDirectory(ignore_cleanup_errors=True)
        self.path = Path(self.temp.name) / "preview.wav"
        self.player = QMediaPlayer(self)
        self.output = QAudioOutput(self)
        self.player.setAudioOutput(self.output)
        self.player.positionChanged.connect(self.position)
        self.revision = 0
        self.total = 0
        self.busy = False
        self.draft_key = draft_key or (
            "studio/selection" if selected else "studio/dialogue"
        )
        self.roles = list(dict.fromkeys(t["role"] for t in tasks))
        self.lines = [
            Line(
                t,
                pause=300 if i < len(tasks) - 1 else 0,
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
        self.table = QTableWidget(len(tasks), 6)
        self.table.setHorizontalHeaderLabels(
            ["Персонаж", "Реплика", "Длина", "Пауза, мс", "Субтитры", "Перевод"]
        )
        h = self.table.horizontalHeader()
        for i in (0, 2, 3):
            h.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        for i in (1, 4, 5):
            h.setSectionResizeMode(i, QHeaderView.Stretch)
        self.table.verticalHeader().setDefaultSectionSize(43)
        self.table.setWordWrap(False)
        layout.addWidget(self.table)
        try:
            draft = json.loads(studio.settings.value(self.draft_key, "[]", type=str))
        except ValueError:
            draft = []
        for i, line in enumerate(self.lines):
            if (
                isinstance(draft, list)
                and i < len(draft)
                and isinstance(draft[i], dict)
            ):
                row = draft[i]
                if type(row.get("pause")) is int:
                    line.pause = max(0, min(row["pause"], 60000))
                if row.get("text") == line.subtitle:
                    line.subtitle = str(row.get("subtitle", line.subtitle))
                    line.translation = str(row.get("translation", ""))
            for j, text in enumerate(
                (
                    line.task["role"],
                    line.task.get("original", line.task["text"]),
                    "",
                    None,
                    line.subtitle,
                    line.translation,
                )
            ):
                if j == 3:
                    continue
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                if j < 4:
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(i, j, item)
            pause = QSpinBox()
            pause.setRange(0, 60000)
            pause.setSingleStep(100)
            pause.setValue(line.pause)
            pause.valueChanged.connect(
                lambda value, index=i: self.change_pause(index, value)
            )
            self.table.setCellWidget(i, 3, pause)
        self.table.cellChanged.connect(self.change_text)
        self.track = Timeline(self)
        layout.addWidget(self.track)
        self.caption = QLabel()
        self.caption.setTextFormat(Qt.PlainText)
        self.caption.setAlignment(Qt.AlignCenter)
        self.caption.setWordWrap(True)
        self.caption.setMinimumHeight(38)
        layout.addWidget(self.caption)
        actions = QHBoxLayout()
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
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.poll = QTimer(self)
        self.poll.timeout.connect(self.progress)
        self.refresh()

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
            setattr(
                self.lines[i],
                "subtitle" if j == 4 else "translation",
                self.table.item(i, j).text(),
            )
            self.position(self.player.position())

    def change_pause(self, i, value):
        self.lines[i].pause = value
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
            self.total += line.frames + round(line.pause * RATE / 1000)
        self.ready = not missing
        self.add.setEnabled(self.ready and bool(self.studio.add_to_map))
        self.actors.setEnabled(
            self.ready and bool(getattr(self.studio, "apply_assets", None))
        )
        self.summary.setText(
            f"Реплик — {len(self.lines)}    ·    Готово — {len(self.lines) - missing}    ·    {timestamp(self.total)}"
        )
        for w in (self.play, self.wav, self.srt):
            w.setEnabled(self.ready)
        self.render.setEnabled(not self.ready)
        self.render.setText(
            f"Озвучить недостающие ({missing})" if missing else "Все реплики готовы"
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
        self.studio.generate(pending=list(tasks.values()))
        if self.studio.proc:
            self.busy = True
            self.render.setText("Отменить озвучку")
            self.table.setEnabled(False)
            self.poll.start(200)
        self.progress()

    def progress(self):
        self.status.setText(self.studio.status.text())
        if self.studio.proc is None:
            self.poll.stop()
            self.table.setEnabled(True)
            self.busy = False
            self.bind_existing()
            self.refresh()

    def prepare(self):
        if self.player.source().isEmpty():
            self.path = Path(self.temp.name) / f"{self.revision}.wav"
            try:
                mix_dialogue(self.lines, self.path)
            except (OSError, ValueError, EOFError, wave.Error) as exc:
                self.status.setText(str(exc))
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
        dialog = SceneDialog(self)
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
            self.status.setText(
                f"Добавлено в карту · {target}. Сохраните карту. В триггерах выберите «Действия → Вставить озвучку»."
            )
        except (OSError, EOFError, RuntimeError, ValueError, wave.Error) as exc:
            self.status.setText(str(exc))

    def export(self, srt):
        ext = "srt" if srt else "wav"
        name, _ = QFileDialog.getSaveFileName(
            self, "Сохранить диалог", "Dialogue." + ext, f"{ext.upper()} (*.{ext})"
        )
        if not name:
            return
        try:
            path = Path(name)
            if srt:
                path.write_text(
                    subtitles(self.lines, self.language.currentIndex()),
                    encoding="utf-8-sig",
                )
            else:
                mix_dialogue(self.lines, path)
            self.status.setText(f"Сохранено в {path}")
        except (ValueError, OSError, EOFError, wave.Error) as exc:
            self.status.setText(str(exc))

    def reject(self):
        if self.busy:
            self.status.setText("Сначала отмените озвучку или дождитесь завершения.")
            return
        self.player.stop()
        self.player.setSource(QUrl())
        self.studio.settings.setValue(
            self.draft_key,
            json.dumps(
                [
                    {
                        "text": line.task.get("original", line.task["text"]),
                        "subtitle": line.subtitle,
                        "translation": line.translation,
                        "pause": line.pause,
                    }
                    for line in self.lines
                ],
                ensure_ascii=False,
            ),
        )
        super().reject()
