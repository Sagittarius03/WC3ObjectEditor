"""Scrollable timeline and key inspector for the dialogue scene."""

import wave
from bisect import bisect_right
from dataclasses import replace

import numpy as np
from PySide6.QtCore import QPoint, QRect, Qt, QUrl
from PySide6.QtGui import QColor, QPainter, QPen, QPolygon
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.scene_timeline import Key, spans
from core.voice_map import map_voices
from core.voice_takes import read_pcm

KINDS = {
    "camera": "Камера",
    "move": "Идти",
    "place": "Поставить",
    "animation": "Анимация",
    "sound": "Звук карты",
}
GESTURES = {
    "talk": "Говорит",
    "stand": "Стоит",
    "walk": "Идёт",
    "attack": "Атакует",
    "spell": "Заклинание",
    "stand ready": "Готовность",
    "stand victory": "Победа",
    "reset": "Сбросить",
}
COLORS = ["#65c4ff", "#60d7ad", "#ffbe60", "#cc9ffa"]
LEFT, TOP, H = 145, 32, 36


def clock(ms):
    return f"{ms // 60000:02}:{ms // 1000 % 60:02}.{ms % 1000:03}"


class Tracks(QAbstractScrollArea):
    def __init__(self, editor):
        super().__init__()
        self.ed = editor
        self.scale = 0.12
        self.drag = None
        self.peaks = {}
        self.hits = []
        self.setMinimumHeight(228)
        self.setToolTip(
            "Щелчок — курсор. Перетащите ромб, чтобы сдвинуть ключ. Двойной щелчок по дорожке — новый ключ."
        )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.ranges()

    def ranges(self):
        width = max(1, self.viewport().width() - LEFT)
        bar = self.horizontalScrollBar()
        bar.setPageStep(width)
        bar.setRange(0, max(0, int(self.ed.limit * self.scale) + 32 - width))
        v = self.verticalScrollBar()
        v.setPageStep(self.viewport().height() - TOP)
        v.setRange(
            0,
            max(
                0,
                H * (4 + len(self.ed.dialogue.roles)) + TOP - self.viewport().height(),
            ),
        )
        self.viewport().update()

    def x(self, t):
        return LEFT + round(t * self.scale) - self.horizontalScrollBar().value()

    def at(self, x):
        return max(
            0,
            min(
                self.ed.limit,
                round((x - LEFT + self.horizontalScrollBar().value()) / self.scale),
            ),
        )

    def zoom(self, factor):
        x = self.x(self.ed.time.value())
        self.scale = max(0.005, min(0.8, self.scale * factor))
        self.ranges()
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() + self.x(self.ed.time.value()) - x)

    def waveform(self, p, rect, path):
        if rect.width() < 30 or rect.right() < LEFT or rect.left() > self.width():
            return
        if path not in self.peaks:
            try:
                pcm = read_pcm(path)
                step = max(1, len(pcm) // 1200)
                self.peaks[path] = np.maximum.reduceat(
                    np.abs(pcm.astype(np.int32)), np.arange(0, len(pcm), step)
                )
            except (OSError, ValueError, EOFError, wave.Error):
                self.peaks[path] = []
        peaks = self.peaks[path]
        if not len(peaks):
            return
        p.setPen(QColor("#88c5d3"))
        for x in range(
            max(LEFT, rect.left()), min(self.viewport().width(), rect.right()), 2
        ):
            idx = (x - rect.left()) * len(peaks) // rect.width()
            amp = min(6, int(peaks[idx]) // 4800)
            p.drawLine(x, rect.bottom() - 7 - amp, x, rect.bottom() - 7 + amp)

    def paintEvent(self, event):
        e = self.ed
        w, h = self.viewport().width(), self.viewport().height()
        p = QPainter(self.viewport())
        p.fillRect(self.viewport().rect(), QColor("#111820"))
        offset = self.verticalScrollBar().value()
        rows = ["Камера", "Движение", "Анимация", "Звук карты", *e.dialogue.roles]

        def y(i):
            return TOP + i * H - offset

        for i, label in enumerate(rows):
            p.fillRect(0, y(i), w, H - 1, QColor("#1b242f" if i % 2 else "#171f29"))
            color = QColor(COLORS[i] if i < 4 else "#9fbbdb")
            p.fillRect(6, y(i) + 9, 3, 18, color)
            p.setPen(color)
            p.drawText(
                QRect(16, y(i), LEFT - 18, H),
                Qt.AlignVCenter,
                p.fontMetrics().elidedText(label, Qt.ElideRight, LEFT - 20),
            )
        p.fillRect(0, 0, w, TOP, QColor("#0c121b"))
        p.setPen(QColor("#f5ce82"))
        p.drawText(14, 21, clock(e.time.value()))
        p.setClipRect(LEFT, 0, w - LEFT, h)
        step = next(
            n
            for n in (100, 200, 500, 1000, 2000, 5000, 10000, 20000)
            if n * self.scale >= 72
        )
        for ms in range(self.at(LEFT) // step * step, self.at(w) + 1, step):
            x = self.x(ms)
            p.setPen(QColor("#314051"))
            p.drawLine(x, TOP - 6, x, h)
            p.setPen(QColor("#abc0d5"))
            p.drawText(x + 4, 19, clock(ms)[:-2])
        p.setClipRect(LEFT, TOP, w - LEFT, h - TOP)
        self.hits = []
        markers = [[] for _ in range(4)]
        for i, (a, b, _) in enumerate(e.times):
            line = e.dialogue.lines[i]
            role = line.task["role"]
            row = e.dialogue.roles.index(role) + 4
            rect = QRect(
                self.x(a) + 1, y(row) + 3, max(3, self.x(b) - self.x(a) - 2), H - 6
            )
            p.fillRect(rect, QColor("#296484" if i == e.index else "#29445f"))
            self.waveform(p, rect, line.path)
            p.setPen(QColor("#e4effb"))
            p.drawText(
                rect.adjusted(6, 0, -3, -13),
                Qt.AlignVCenter,
                p.fontMetrics().elidedText(
                    f"{i + 1}  {line.subtitle}",
                    Qt.ElideRight,
                    max(0, rect.width() - 10),
                ),
            )
            self.hits.append((rect, "line", i))
            for track in e.linked(i, role):
                markers[track].append(self.x(a))
                p.fillRect(self.x(a), y(track) + 8, 5, 20, QColor(COLORS[track]))
        p.setRenderHint(QPainter.Antialiasing)
        rows = {"camera": 0, "move": 1, "place": 1, "animation": 2, "sound": 3}
        for k in e.keys:
            markers[rows[k.kind]].append(self.x(k.time))
        for points in markers:
            points.sort()
        for i, k in enumerate(e.keys):
            row = rows[k.kind]
            x = self.x(e.time.value() if self.drag == i else k.time)
            cy = y(row) + H // 2
            if k.kind in ("camera", "sound"):
                duration = k.duration if row == 0 else e.sounds.get(k.value, 0)
                p.fillRect(
                    x, cy - 11, round(duration * self.scale), 22, QColor("#344051")
                )
            p.setPen(QColor("#ffffff" if i == e.selected else "#141b26"))
            p.setBrush(QColor(COLORS[row]))
            p.drawPolygon(
                QPolygon(
                    [
                        QPoint(x, cy - 8),
                        QPoint(x + 8, cy),
                        QPoint(x, cy + 8),
                        QPoint(x - 8, cy),
                    ]
                )
            )
            p.setPen(QColor(COLORS[row]))
            label = k.role if row != 3 else k.value.split(chr(92))[-1]
            if row == 2:
                label += " · " + GESTURES.get(k.value, "")
            j = bisect_right(markers[row], x)
            room = markers[row][j] - x - 21 if j < len(markers[row]) else 160
            if room > 10:
                p.drawText(
                    x + 11,
                    cy + 5,
                    p.fontMetrics().elidedText(label, Qt.ElideRight, min(160, room)),
                )
            self.hits.append((QRect(x - 9, cy - 10, 19, 20), "key", i))
        x = self.x(e.time.value())
        p.setPen(QPen(QColor("#f9ce70"), 1))
        p.drawLine(x, TOP, x, h)
        p.end()

    def mousePressEvent(self, event):
        pos = event.position().toPoint()
        if pos.x() < LEFT or event.button() != Qt.LeftButton:
            return
        self.ed.stop()
        if pos.y() >= TOP:
            for rect, kind, i in reversed(self.hits):
                if rect.contains(pos):
                    if kind == "key":
                        self.ed.select(i)
                        self.drag = i
                        return
                    self.ed.select_line(i)
                    break
        self.ed.seek(self.at(pos.x()))

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            self.ed.seek(self.at(event.position().x()))

    def mouseReleaseEvent(self, event):
        if self.drag is not None:
            i = self.drag
            self.drag = None
            self.ed.edit(i, replace(self.ed.keys[i], time=self.ed.time.value()))

    def mouseDoubleClickEvent(self, event):
        row = int((event.position().y() - TOP + self.verticalScrollBar().value()) // H)
        if (
            event.position().x() >= LEFT
            and event.position().y() >= TOP
            and 0 <= row < 4
        ):
            self.ed.kind.setCurrentIndex(
                self.ed.kind.findData(("camera", "move", "animation", "sound")[row])
            )
            self.ed.add_key()


class SceneTimeline(QWidget):
    def __init__(self, scene):
        super().__init__()
        self.scene = scene
        self.dialogue = d = scene.dialogue
        self.player = d.player
        self.root = d.studio.session.extracted_dir
        self.sounds = dict(map_voices(self.root))
        self.extra = {}
        self.times = list(spans(d.lines))
        self.keys = []
        self.selected = None
        self.index = 0
        self.undo = []
        self.redo = []
        self.limit = self.times[-1][2] - 1
        layout = QVBoxLayout(self)

        def row():
            box = QHBoxLayout()
            layout.addLayout(box)
            return box

        def button(box, name, callback):
            b = QPushButton(name)
            b.setAutoDefault(False)
            b.clicked.connect(callback)
            box.addWidget(b)
            return b

        tools = row()
        self.play = button(tools, "▶ Слушать", self.listen)
        button(tools, "В начало", lambda: self.seek(0))
        self.time = QSpinBox()
        self.time.setRange(0, self.limit)
        self.time.setSingleStep(100)
        self.time.setSuffix(" мс")
        self.time.setKeyboardTracking(False)
        tools.addWidget(self.time)
        self.length = QLabel("/ " + clock(self.limit + 1))
        tools.addWidget(self.length)
        self.picker = QComboBox()
        self.picker.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.picker.activated.connect(self.pick_key)
        tools.addWidget(self.picker, 1)
        self.back = button(
            tools, "Отменить", lambda: self.restore(self.undo, self.redo)
        )
        self.forward = button(
            tools, "Повторить", lambda: self.restore(self.redo, self.undo)
        )
        self.tracks = Tracks(self)
        button(tools, "−", lambda: self.tracks.zoom(0.7))
        button(tools, "+", lambda: self.tracks.zoom(1.4))
        layout.addWidget(self.tracks, 1)
        edit = row()
        self.kind = QComboBox()
        for k, v in KINDS.items():
            self.kind.addItem(v, k)
        self.role = QComboBox()
        self.role.addItems(d.roles)
        self.value = QComboBox()
        self.value.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.value.setMinimumWidth(145)
        self.x, self.y, self.duration = QSpinBox(), QSpinBox(), QSpinBox()
        for field, prefix in ((self.x, "X "), (self.y, "Y ")):
            field.setRange(-100000, 100000)
            field.setPrefix(prefix)
        self.duration.setRange(0, 60000)
        self.duration.setValue(500)
        self.duration.setSuffix(" мс")
        self.duration.setToolTip("Длительность перехода камеры")
        for w in (self.kind, self.role, self.value, self.x, self.y, self.duration):
            edit.addWidget(w)
        self.map_button = button(edit, "На карте…", self.map_point)
        edit.addStretch()
        self.add = button(edit, "+ Ключ", self.add_key)
        self.apply = button(
            edit, "Изменить", lambda: self.edit(self.selected, self.make_key())
        )
        self.delete = button(edit, "Удалить", lambda: self.edit(self.selected, None))
        bottom = row()
        self.line = QComboBox()
        self.line.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        for i, l in enumerate(d.lines):
            self.line.addItem(f"{i + 1} · {l.task['role']} · {l.subtitle}")
        bottom.addWidget(self.line, 1)
        bottom.addWidget(QLabel("Пауза после"))
        self.pause = QSpinBox()
        self.pause.setRange(0, 60000)
        self.pause.setSingleStep(100)
        self.pause.setSuffix(" мс")
        self.pause.setKeyboardTracking(False)
        bottom.addWidget(self.pause)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        self.time.valueChanged.connect(self.seek)
        self.line.currentIndexChanged.connect(self.select_line)
        self.pause.valueChanged.connect(self.change_pause)
        self.kind.currentIndexChanged.connect(self.fields)
        self.pending = None
        self.player.mediaStatusChanged.connect(self.loaded)
        self.player.positionChanged.connect(self.position)
        self.player.playingChanged.connect(self.playing)
        self.list_keys()
        self.select_line(0)
        self.fields()
        self.buttons()

    def linked(self, index, role):
        s = self.scene
        if s.camera.isChecked() and s.rows[role][0].currentData():
            yield 0
        if s.movement and any(i == index for i, _ in s.movement.moves):
            yield 1
        if s.looks[index][0].currentData() or (
            s.rows[role][1].currentData()
            and not any(k.kind == "animation" and k.role == role for k in self.keys)
        ):
            yield 2

    def map_point(self):
        from ui.voice_blocking import Stage

        self.stop()
        role = self.role.currentText()
        dialog = QDialog(self)
        dialog.setWindowTitle(f"{role} · {clock(self.time.value())}")
        layout = QVBoxLayout(dialog)
        layout.addWidget(
            QLabel("Щёлкните на схеме для выбора точки. Колесо меняет масштаб.")
        )
        stage = Stage(self.root)
        stage.origin = stage.positions.get(self.scene.rows[role][0].currentData())
        points = [
            (self.times[i][0], point)
            for (i, r), point in self.scene.movement.moves.items()
            if r == role
        ]
        points.extend(
            (k.time, (k.kind, k.x, k.y))
            for i, k in enumerate(self.keys)
            if k.role == role and k.kind in ("move", "place") and i != self.selected
        )
        current = (
            self.time.value(),
            (self.kind.currentData(), self.x.value(), self.y.value()),
        )
        points.append(current)
        points.sort(key=lambda p: p[0])
        stage.route = [(i, point) for i, (_, point) in enumerate(points)]
        stage.focus = next(i for i, p in enumerate(points) if p is current)
        layout.addWidget(stage)

        def pick(x, y):
            self.x.setValue(round(x))
            self.y.setValue(round(y))
            dialog.accept()

        stage.picked.connect(pick)
        dialog.resize(620, 565)
        dialog.exec()
        dialog.deleteLater()

    def fields(self):
        kind = self.kind.currentData()
        self.role.setVisible(kind != "sound")
        self.value.setVisible(kind in ("animation", "sound"))
        self.value.clear()
        if kind == "animation":
            for key, name in GESTURES.items():
                self.value.addItem(name, key)
        if kind == "sound":
            for name in self.sounds:
                self.value.addItem(name.split(chr(92))[-1], name)
        self.duration.setVisible(kind == "camera")
        self.map_button.setVisible(
            kind in ("move", "place") and self.scene.movement is not None
        )
        for field in (self.x, self.y):
            field.setVisible(kind in ("move", "place"))
        self.hint.setText(
            {
                "camera": "Камера переходит к актёру за указанное время.",
                "sound": "Выберите WAV, ранее добавленный в карту из студии.",
                "animation": "Ключи заменяют жест роли. Добавьте «Сбросить», чтобы завершить анимацию.",
                "move": "Приказ идти к координатам карты. Следующий приказ может прервать движение.",
                "place": "Юнит переместится в указанную точку в момент ключа.",
            }[kind]
        )
        self.buttons()

    def list_keys(self):
        self.picker.clear()
        self.picker.addItem("Выбрать ключ…")
        for i, key in sorted(enumerate(self.keys), key=lambda pair: pair[1].time):
            self.picker.addItem(
                f"{clock(key.time)} · {KINDS[key.kind]} · {key.role or key.value}", i
            )

    def pick_key(self, index):
        if index:
            self.select(self.picker.itemData(index))
        else:
            self.selected = None
            self.buttons()

    def buttons(self):
        self.picker.setCurrentIndex(
            self.picker.findData(self.selected) if self.selected is not None else 0
        )
        valid = self.kind.currentData() != "sound" or bool(self.sounds)
        self.apply.setEnabled(self.selected is not None and valid)
        self.delete.setEnabled(self.selected is not None)
        self.add.setEnabled(valid)
        self.back.setEnabled(bool(self.undo))
        self.forward.setEnabled(bool(self.redo))
        self.tracks.viewport().update()

    def select_line(self, i):
        self.index = i
        self.line.blockSignals(True)
        self.line.setCurrentIndex(i)
        self.line.blockSignals(False)
        self.pause.blockSignals(True)
        self.pause.setValue(self.dialogue.lines[i].pause)
        self.pause.blockSignals(False)
        self.role.setCurrentText(self.dialogue.lines[i].task["role"])
        self.selected = None
        self.seek(self.times[i][0])
        self.buttons()

    def select(self, i):
        k = self.keys[i]
        self.selected = i
        self.kind.setCurrentIndex(self.kind.findData(k.kind))
        if k.role:
            self.role.setCurrentText(k.role)
        self.value.setCurrentIndex(max(0, self.value.findData(k.value)))
        self.duration.setValue(k.duration)
        self.x.setValue(k.x)
        self.y.setValue(k.y)
        self.seek(k.time)
        self.buttons()

    def make_key(self):
        kind = self.kind.currentData()
        return Key(
            self.time.value(),
            kind,
            self.role.currentText() if kind != "sound" else "",
            self.value.currentData() or "",
            self.x.value(),
            self.y.value(),
            self.duration.value(),
        )

    def add_key(self):
        if self.add.isEnabled():
            self.edit(None, self.make_key())

    def snapshot(self):
        return (self.keys.copy(), [l.pause for l in self.dialogue.lines])

    def remember(self):
        self.undo.append(self.snapshot())
        self.undo = self.undo[-100:]
        self.redo.clear()

    def restore(self, source, dest):
        self.stop()
        dest.append(self.snapshot())
        self.keys, pauses = source.pop()
        self.selected = None
        for i, pause in enumerate(pauses):
            self.dialogue.table.cellWidget(i, 3).setValue(pause)
        self.sync()
        self.select_line(self.index)

    def edit(self, i, key):
        if i is not None and self.keys[i] == key:
            return
        self.stop()
        self.remember()
        if key is None:
            self.keys.pop(i)
            self.selected = None
        elif i is None:
            self.keys.append(key)
            self.selected = len(self.keys) - 1
        else:
            self.keys[i] = key
        self.sync()

    def change_pause(self, value):
        self.remember()
        self.dialogue.table.cellWidget(self.index, 3).setValue(value)
        self.sync()

    def sync(self):
        self.stop()
        self.times = list(spans(self.dialogue.lines))
        self.limit = max(
            self.times[-1][2] - 1, max((k.time for k in self.keys), default=0)
        )
        self.time.setMaximum(self.limit)
        self.length.setText("/ " + clock(self.times[-1][2]))
        for i, (start, _, _) in enumerate(self.times):
            self.scene.cues.item(i, 0).setText(clock(start))
            if self.scene.movement:
                combo = self.scene.movement.line
                combo.setItemText(
                    i,
                    f"{i + 1} · {clock(start)} · "
                    + combo.itemText(i).split(" · ", 2)[-1],
                )
        self.list_keys()
        self.tracks.ranges()
        self.buttons()
        self.scene.refresh()

    def seek(self, t):
        if self.pending is not None or self.player.isPlaying():
            self.stop()
        self.position(t)
        if (
            self.tracks.drag is None
            and not LEFT <= self.tracks.x(t) < self.tracks.viewport().width()
        ):
            self.tracks.horizontalScrollBar().setValue(
                round(t * self.tracks.scale) - 50
            )

    def position(self, t):
        self.time.blockSignals(True)
        self.time.setValue(t)
        self.time.blockSignals(False)
        if self.player.isPlaying():
            if self.tracks.x(t) > self.tracks.viewport().width() - 12:
                self.tracks.horizontalScrollBar().setValue(
                    round(t * self.tracks.scale) - 20
                )
            for i, (player, _) in list(self.extra.items()):
                if t >= self.keys[i].time + self.sounds[self.keys[i].value]:
                    player.stop()
                    player.deleteLater()
                    del self.extra[i]
            for i, k in enumerate(self.keys):
                if k.kind != "sound" or k.value not in self.sounds:
                    continue
                if k.time <= t < k.time + self.sounds[k.value] and i not in self.extra:
                    player = QMediaPlayer(self)
                    output = QAudioOutput(player)
                    player.setAudioOutput(output)
                    self.extra[i] = (player, output)
                    player.mediaStatusChanged.connect(self.loaded_extra)
                    player.setSource(
                        QUrl.fromLocalFile(
                            str(self.root.joinpath(*k.value.split(chr(92))))
                        )
                    )

        self.tracks.viewport().update()

    def loaded_extra(self, status):
        if status != QMediaPlayer.LoadedMedia:
            return
        player = self.sender()
        for i, (item, _) in self.extra.items():
            if item is player and self.player.isPlaying():
                offset = self.player.position() - self.keys[i].time
                if 0 <= offset < self.sounds[self.keys[i].value]:
                    player.setPosition(offset)
                    player.play()
                break

    def loaded(self, status):
        if self.pending is None or status == QMediaPlayer.LoadingMedia:
            return
        t = self.pending
        self.pending = None
        if status in (QMediaPlayer.InvalidMedia, QMediaPlayer.NoMedia):
            self.playing(False)
            self.hint.setText("Не удалось загрузить WAV для прослушивания.")
            return
        self.player.setPosition(t)
        self.player.play()
        self.tracks.viewport().update()

    def listen(self):
        if self.pending is not None or self.player.isPlaying():
            self.stop()
        else:
            t = self.time.value()
            if self.dialogue.prepare():
                self.pending = t if t < self.times[-1][2] - 1 else 0
                self.play.setText("Отменить")
                self.loaded(self.player.mediaStatus())
            else:
                self.hint.setText(self.dialogue.status.text())

    def stop(self):
        self.pending = None
        if self.player.isPlaying():
            self.player.pause()
        self.playing(False)

    def playing(self, active):
        self.play.setText("Ⅱ Пауза" if active else "▶ Слушать")
        if not active:
            for player, _ in self.extra.values():
                player.stop()
                player.deleteLater()
            self.extra.clear()
