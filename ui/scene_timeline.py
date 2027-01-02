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
    QComboBox,QCheckBox,
    QDialog, QDialogButtonBox, QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.scene_timeline import Key, mix_scene, montage, scene_length, spans
from core.voice_map import map_voices
from core.voice_takes import read_pcm
from ui.trigger_icons import icon

KINDS = {
    "camera": "Камера на актёра",
    "preset": "Камера карты",
    "frame": "Ракурс",
    "trigger": "Триггер",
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
COLORS = ["#65c4ff", "#60d7ad", "#ffbe60", "#cc9ffa", "#ff8a91"]
LEFT, TOP, H = 145, 32, 36


def clock(ms):
    return f"{ms // 60000:02}:{ms // 1000 % 60:02}.{ms % 1000:03}"


class Tracks(QAbstractScrollArea):
    def __init__(self, editor):
        super().__init__()
        self.ed = editor
        self.scale = 0.12
        self.drag = None
        self.clip_drag = None
        self.peaks = {}
        self.hits = []
        self.setMinimumHeight(228)
        self.setToolTip(
            "Перетащите ромб для сдвига ключа. Shift привязывает к границам клипов. Двойной щелчок по дорожке добавляет ключ."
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
                H * (5 + len(self.ed.dialogue.roles)) + TOP - self.viewport().height(),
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
        rows = [
            "Камера",
            "Движение",
            "Анимация",
            "Звук карты",
            "Триггеры",
            *e.dialogue.roles,
        ]

        def y(i):
            return TOP + i * H - offset

        for i, label in enumerate(rows):
            p.fillRect(0, y(i), w, H - 1, QColor("#1b242f" if i % 2 else "#171f29"))
            color = QColor(COLORS[i] if i < 5 else "#9fbbdb")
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
        markers = [[] for _ in range(5)]
        for i, (a, b, _) in enumerate(e.times):
            if self.clip_drag and self.clip_drag[0] == i:
                b += self.clip_drag[2] - a
                a = self.clip_drag[2]
            line = e.dialogue.lines[i]
            role = line.task["role"]
            row = e.dialogue.roles.index(role) + 5
            rect = QRect(
                self.x(a) + 1, y(row) + 3, max(3, self.x(b) - self.x(a) - 2), H - 6
            )
            p.fillRect(rect, QColor("#296484" if i == e.index else "#29445f"))
            if not line.task.get("silent"):
                self.waveform(p, rect, line.path)
            p.setPen(QColor("#e4effb"))
            p.drawText(
                rect.adjusted(6, 0, -3, -13),
                Qt.AlignVCenter,
                p.fontMetrics().elidedText(
                    f"{i + 1}  {line.subtitle or role}",
                    Qt.ElideRight,
                    max(0, rect.width() - 10),
                ),
            )
            self.hits.append((rect, "line", i))
            for track in e.linked(i, role):
                markers[track].append(self.x(a))
                p.fillRect(self.x(a), y(track) + 8, 5, 20, QColor(COLORS[track]))
        p.setRenderHint(QPainter.Antialiasing)
        rows = {
            "camera": 0,
            "move": 1,
            "place": 1,
            "animation": 2,
            "sound": 3,
            "preset": 0,
            "frame": 0,
            "trigger": 4,
        }
        for k in e.keys:
            markers[rows[k.kind]].append(self.x(k.time))
        for points in markers:
            points.sort()
        for i, k in enumerate(e.keys):
            row = rows[k.kind]
            x = self.x(e.time.value() if self.drag == i else k.time)
            cy = y(row) + H // 2
            if k.kind in ("camera", "preset", "frame", "sound"):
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
            if k.kind == "frame":
                label = f"{k.x}, {k.y}"
            if k.kind in ("trigger", "preset"):
                label = k.value.removeprefix("gg_trg_")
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
                    self.clip_drag = (i, pos.x(), self.ed.times[i][0])
                    break
        self.ed.seek(self.at(pos.x()))

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            if self.clip_drag:
                i, x, _ = self.clip_drag
                start = max(
                    0,
                    min(
                        86400000,
                        self.ed.times[i][0]
                        + round((event.position().x() - x) / self.scale),
                    ),
                )
                if self.ed.snap.isChecked() or event.modifiers() & Qt.ShiftModifier:
                    start = self.snap_time(start, exclude=i)
                self.clip_drag = (i, x, start)
                self.viewport().update()
            else:
                t = self.at(event.position().x())
                if self.ed.snap.isChecked() or event.modifiers() & Qt.ShiftModifier:
                    t = self.snap_time(t)
                self.ed.seek(t)

    def snap_time(self, t, exclude=None):
        limit = min(self.ed.limit, 86400000) if exclude is None else 86400000
        points = (p for i, span in enumerate(self.ed.times) if i != exclude
                  for p in span if p <= limit)
        nearest = min(points, key=lambda p: abs(t - p), default=t)
        return nearest if abs(nearest - t) * self.scale <= 8 else t

    def mouseReleaseEvent(self, event):
        if self.clip_drag:
            i, x, t = self.clip_drag
            self.clip_drag = None
            if abs(event.position().x() - x) > 3:
                self.ed.pin(t)
        if self.drag is not None:
            i = self.drag
            self.drag = None
            self.ed.edit(i, replace(self.ed.keys[i], time=self.ed.time.value()))

    def mouseDoubleClickEvent(self, event):
        row = int((event.position().y() - TOP + self.verticalScrollBar().value()) // H)
        if (
            event.position().x() >= LEFT
            and event.position().y() >= TOP
            and 0 <= row < 5
        ):
            self.ed.kind.setCurrentIndex(
                self.ed.kind.findData(
                    ("camera", "move", "animation", "sound", "trigger")[row]
                )
            )
            self.ed.add_key()


class SceneTimeline(QWidget):
    def __init__(self, scene):
        super().__init__()
        self.scene = scene
        self.dialogue = d = scene.dialogue
        self.player = QMediaPlayer(self)
        self.output = QAudioOutput(self)
        self.player.setAudioOutput(self.output)
        self.mix_path = None
        self.order = list(range(len(d.lines)))
        self.sources = [("role", 0, 0)] * len(d.lines)
        self.starts = [None] * len(d.lines)
        self.root = d.studio.session.extracted_dir
        from core.scene_map import resources

        self.cameras, self.triggers, self.warning = resources(self.root)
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
            keys = {
                "▶ Слушать": "play",
                "В начало": "rewind",
                "Отменить": "undo",
                "Повторить": "redo",
                "+ Ключ": "add",
                "Изменить": "edit",
                "Удалить": "delete",
                "На карте…": "map",
                "Источник…": "wave",
            }
            b = QPushButton(name)
            if name in keys:
                b.setIcon(icon(keys[name]))
            if name == "▶ Слушать":
                b.setText("Пуск")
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
        self.picker.setAccessibleName("Ключи по времени")
        self.key_menu = QMenu(self)
        key_button = QPushButton("Ключи")
        key_button.setAutoDefault(False)
        key_button.setMenu(self.key_menu)
        tools.addWidget(key_button)
        self.previous_key = self.key_menu.addAction("Предыдущий ключ", lambda: self.navigate(-1))
        self.next_key = self.key_menu.addAction("Следующий ключ", lambda: self.navigate(1))
        self.copy_key = self.key_menu.addAction("Копировать к курсору", self.copy_to_cursor)
        self.copy_range_action = self.key_menu.addAction("Копировать фрагмент…", self.copy_range)
        self.shift_keys = self.key_menu.addAction("Сдвинуть от курсора до конца…", self.shift_from_cursor)
        for command, shortcut in [(self.previous_key, "Alt+Left"), (self.next_key, "Alt+Right"),
                                  (self.copy_key, "Ctrl+D")]:
            command.setShortcut(shortcut)
            command.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            self.addAction(command)
        self.key_menu.addSeparator()
        self.snap = self.key_menu.addAction("Привязка к границам клипов")
        self.snap.setCheckable(True)
        self.back = button(
            tools, "Отменить", lambda: self.restore(self.undo, self.redo)
        )
        self.forward = button(
            tools, "Повторить", lambda: self.restore(self.redo, self.undo)
        )
        self.tracks = Tracks(self)
        if scene.screen().availableGeometry().height() < 760:
            self.tracks.setMinimumHeight(150)
        button(tools, "−", lambda: self.tracks.zoom(0.7))
        button(tools, "+", lambda: self.tracks.zoom(1.4))
        layout.addWidget(self.tracks, 1)
        from ui.screen_fit import CommandRow
        edit = CommandRow()
        layout.addLayout(edit)
        self.kind = QComboBox()
        for k, v in KINDS.items():
            self.kind.addItem(
                icon(
                    {
                        "camera": "camera",
                        "preset": "map",
                        "frame": "camera",
                        "trigger": "event",
                        "move": "move",
                        "place": "pin",
                        "animation": "unit",
                        "sound": "wave",
                    }[k]
                ),
                v,
                k,
            )
        self.role = QComboBox()
        self.role.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.role.setMinimumContentsLength(10)
        self.role.addItems(d.roles)
        self.source = QComboBox()
        self.source.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.source.setMinimumContentsLength(10)
        self.source.addItem("Общий · 2D", "")
        self.source.addItem("Точка · 3D", "@point")
        for name in d.roles:
            self.source.addItem(name, name)
        self.source.currentIndexChanged.connect(self.source_fields)
        edit.addWidget(self.source)
        self.value = QComboBox()
        self.value.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.value.setMinimumWidth(145)
        self.x, self.y, self.duration = QSpinBox(), QSpinBox(), QSpinBox()
        for field, prefix in ((self.x, "X "), (self.y, "Y ")):
            field.setRange(-100000, 100000)
            field.setPrefix(prefix)
        self.distance, self.pitch, self.rotation = QSpinBox(), QSpinBox(), QSpinBox()
        for spin, title, low, high, initial in (
            (self.distance, "Дистанция", 0, 8000, 820),
            (self.pitch, "Наклон", 10, 85, 35),
            (self.rotation, "Поворот", 0, 360, 90),
        ):
            spin.setToolTip(title)
            spin.setRange(low, high)
            spin.setValue(initial)
            if spin is self.distance:
                spin.setSpecialValueText("Авто")
                spin.setSingleStep(100)
            else:
                spin.setSuffix("°")
        self.smooth=QCheckBox("Плавно")
        self.smooth.setToolTip("Мягкий разгон и торможение камеры. Для мгновенной смены задайте 0 мс.")
        self.duration.setRange(0, 60000)
        self.duration.setValue(500)
        self.duration.setSuffix(" мс")
        self.duration.setToolTip("Длительность перехода камеры")
        for w in (
            self.kind,
            self.role,
            self.value,
            self.x,
            self.y,
            self.duration,self.smooth,
            self.distance,
            self.pitch,
            self.rotation,
        ):
            edit.addWidget(w)
        self.map_button = button(edit, "На карте…", self.map_point)
        key_tools = QWidget()
        key_actions = QHBoxLayout(key_tools)
        key_actions.setContentsMargins(0, 0, 0, 0)
        key_actions.setSpacing(5)
        edit.addWidget(key_tools)
        self.add = button(key_actions, "+ Ключ", self.add_key)
        self.apply = button(
            key_actions, "Изменить", lambda: self.edit(self.selected, self.make_key())
        )
        self.delete = button(key_actions, "Удалить", lambda: self.edit(self.selected, None))
        bottom = row()
        self.line = QComboBox()
        self.line.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        for i, l in enumerate(d.lines):
            self.line.addItem(f"{i + 1} · {l.task['role']} · {l.subtitle}")
        bottom.addWidget(self.line, 1)
        self.origin = button(bottom, "Источник…", self.choose_source)
        self.earlier = button(bottom, "← Раньше", lambda: self.shift(-1))
        self.later = button(bottom, "Позже →", lambda: self.shift(1))
        bottom.addWidget(QLabel("Начало"))
        self.start = QSpinBox()
        self.start.setRange(-1, 86400000)
        self.start.setSpecialValueText("Авто")
        self.start.setSuffix(" мс")
        self.start.setSingleStep(100)
        self.start.setKeyboardTracking(False)
        self.start.valueChanged.connect(self.pin)
        bottom.addWidget(self.start)
        button(bottom, "Авто", lambda: self.pin(-1))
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
        self.line.currentIndexChanged.connect(
            lambda rank: self.select_line(self.order[rank])
        )
        self.pause.valueChanged.connect(self.change_pause)
        self.kind.currentIndexChanged.connect(self.fields)
        self.value.activated.connect(self.buttons)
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
        self.role.setVisible(kind not in ("sound", "preset", "trigger", "frame"))
        self.value.setVisible(kind in ("animation", "sound", "preset", "trigger"))
        self.value.clear()
        if kind == "preset":
            for name in self.cameras:
                self.value.addItem(icon("camera"), name, name)
        if kind == "trigger":
            for name in self.triggers:
                self.value.addItem(icon("event"), name[7:], name)
        if kind == "animation":
            for key, name in GESTURES.items():
                self.value.addItem(name, key)
        if kind == "sound":
            for name in self.sounds:
                self.value.addItem(name.split(chr(92))[-1], name)
        for field in (self.duration, self.distance, self.pitch, self.rotation):
            field.setVisible(kind in ("camera", "frame"))
        self.duration.setVisible(kind in ("preset", "camera", "frame"))
        self.smooth.setVisible(kind in ("preset","camera","frame"))
        self.source.setVisible(kind == "sound")
        self.source_fields()
        self.hint.setText(
            {
                "trigger": "Игровой триггер с проверкой условий. В предпросмотре код не запускается."
                if self.triggers
                else "В скрипте карты нет триггеров gg_trg_*.",
                "frame": "Поверните вид и нажмите «Снять ракурс» над картой. Точку можно выбрать на схеме.",
                "preset": "Камера карты · выберите ракурс и длительность перехода."
                if self.cameras
                else self.warning or "Камер карты пока нет.",
                "camera": "Камера · время перехода, дистанция, наклон, поворот. При «Авто» меняется только цель.",
                "sound": "Выберите WAV, ранее добавленный в карту из студии.",
                "animation": "Ключи заменяют жест роли. Добавьте «Сбросить», чтобы завершить анимацию.",
                "move": "Приказ идти к координатам карты. Следующий приказ может прервать движение.",
                "place": "Юнит переместится в указанную точку в момент ключа.",
            }[kind]
        )
        self.buttons()

    def source_fields(self):
        show = self.kind.currentData() in ("move", "place") or (
            self.kind.currentData() == "sound" and self.source.currentData() == "@point"
        )
        self.map_button.setVisible(
            (show or self.kind.currentData() == "frame")
            and self.scene.movement is not None
        )
        for field in (self.x, self.y):
            field.setVisible(show)

    def choose_source(self):
        from ui.voice_blocking import Stage

        self.stop()
        mode, x, y = self.sources[self.index]
        dlg = QDialog(self)
        dlg.setWindowTitle(
            "Источник звука · " + self.dialogue.lines[self.index].task["role"]
        )
        box = QVBoxLayout(dlg)
        combo = QComboBox()
        for title, kind in [
            ("Как у роли", "role"),
            ("За кадром · 2D", "global"),
            ("Точка на карте · 3D", "point"),
        ]:
            combo.addItem(title, kind)
        combo.setCurrentIndex(combo.findData(mode))
        box.addWidget(combo)
        panel = QWidget()
        coords = QVBoxLayout(panel)
        row = QHBoxLayout()
        coords.addLayout(row)
        sx, sy = QSpinBox(), QSpinBox()
        for w, label, value in ((sx, "X ", x), (sy, "Y ", y)):
            w.setRange(-100000, 100000)
            w.setPrefix(label)
            w.setValue(value)
            row.addWidget(w)
        if self.scene.movement:
            stage = Stage(self.root)
            coords.addWidget(stage)
            stage.picked.connect(
                lambda a, b: (sx.setValue(round(a)), sy.setValue(round(b)))
            )

            def update():
                stage.route = [(0, ("place", sx.value(), sy.value()))]
                stage.focus = 0
                stage.update()

            sx.valueChanged.connect(update)
            sy.valueChanged.connect(update)
            update()
        box.addWidget(panel)
        combo.currentIndexChanged.connect(
            lambda: panel.setVisible(combo.currentData() == "point")
        )
        panel.setVisible(mode == "point")
        apply = QPushButton("Применить")
        apply.clicked.connect(dlg.accept)
        box.addWidget(apply)
        dlg.resize(510, 490 if mode == "point" else 110)
        if dlg.exec():
            self.remember()
            self.sources[self.index] = (combo.currentData(), sx.value(), sy.value())
            self.sync()
        dlg.deleteLater()

    def pin(self, value):
        pin = value if value >= 0 else None
        if self.starts[self.index] == pin:
            return
        self.remember()
        self.starts[self.index] = pin
        self.sync()
        self.seek(self.times[self.index][0])

    def shift(self, delta):
        self.remember()
        i = self.order.index(self.index)
        j = i + delta
        other = self.order[j]
        self.order[i], self.order[j] = other, self.index
        self.starts[self.index], self.starts[other] = (
            self.starts[other],
            self.starts[self.index],
        )
        self.sync()
        self.select_line(self.index)

    def list_keys(self):
        self.picker.clear()
        self.picker.addItem("Выбрать ключ…")
        for i, key in sorted(enumerate(self.keys), key=lambda pair: pair[1].time):
            detail = key.role or key.value or f"({key.x}, {key.y})"
            self.picker.addItem(f"{clock(key.time)} · {KINDS[key.kind]} · {detail}", i)

    def pick_key(self, index):
        if index:
            self.select(self.picker.itemData(index))
        else:
            self.selected = None
            self.buttons()

    def navigate(self, direction):
        if not self.keys:
            return
        self.stop()
        # Use the same stable ordering as the combo, including simultaneous keys.
        indices = [self.picker.itemData(i) for i in range(1, self.picker.count())]
        if direction < 0:
            indices.reverse()
        t = self.time.value()
        if self.selected is not None and self.keys[self.selected].time == t:
            i = (indices.index(self.selected) + 1) % len(indices)
            self.select(indices[i])
        else:
            self.select(next((i for i in indices if (self.keys[i].time - t) * direction > 0), indices[0]))

    @staticmethod
    def channel(key):
        if key.kind in ("camera", "frame", "preset"):
            return key.time, "camera"
        if key.kind in ("move", "place"):
            return key.time, "move", key.role
        if key.kind == "animation":
            return key.time, key.kind, key.role
        return key.time, key.kind, key.role, key.value

    def copy_to_cursor(self):
        if self.selected is None:
            return
        self.stop()
        t = self.time.value()
        if t > 86400000:
            self.hint.setText("Поставьте курсор в пределах первых суток.")
            return
        key = replace(self.keys[self.selected], time=t)
        if any(self.channel(key) == self.channel(other) for other in self.keys):
            self.hint.setText("Здесь уже есть такой ключ. Переместите курсор на свободную отметку.")
            return
        self.edit(None, key)
        self.select(self.selected)

    def copy_range(self):
        self.stop()
        dlg = QDialog(self)
        dlg.setWindowTitle("Копирование фрагмента катсцены")
        box = QVBoxLayout(dlg)
        text = QLabel("Копируются ключи всех дорожек, включая обе границы. Реплики остаются на месте.")
        text.setWordWrap(True)
        box.addWidget(text)
        form = QFormLayout()
        box.addLayout(form)

        def field(title, value):
            spin = QSpinBox()
            spin.setRange(0, min(self.limit, 86400000))
            spin.setSuffix(" мс")
            spin.setSingleStep(100)
            spin.setValue(value)
            form.addRow(title, spin)
            return spin

        start = field("От", self.keys[self.selected].time if self.selected is not None else 0)
        stop = field("До", max(start.value(), self.time.value()))
        dest = field("Вставить с", self.time.value())
        status = QLabel()
        status.setWordWrap(True)
        box.addWidget(status)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        ok = buttons.button(QDialogButtonBox.Ok)
        ok.setText("Вставить")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        box.addWidget(buttons)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)

        def update():
            try:
                copies = self.range_keys(start.value(), stop.value(), dest.value())
                status.setText(f"Новых ключей — {len(copies)}. Последний на {clock(max(k.time for k in copies))}.")
                ok.setEnabled(True)
            except ValueError as exc:
                ok.setEnabled(False)
                status.setText(str(exc))

        for spin in (start, stop, dest):
            spin.valueChanged.connect(update)
        update()
        if dlg.exec():
            self.insert_range(start.value(), stop.value(), dest.value())
        dlg.deleteLater()

    def range_keys(self, start, stop, dest):
        if not 0 <= start <= stop or dest < 0:
            raise ValueError("Проверьте границы фрагмента.")
        copies = []
        occupied = {self.channel(k) for k in self.keys}
        for key in self.keys:
            if start <= key.time <= stop:
                t = key.time - start + dest
                if t > min(self.limit, 86400000):
                    raise ValueError("Ключ выйдет за конец сцены. Увеличьте паузу или выберите более раннее начало.")
                duplicate = replace(key, time=t)
                if self.channel(duplicate) in occupied:
                    raise ValueError(f"На отметке {clock(t)} дорожка уже занята.")
                occupied.add(self.channel(duplicate))
                copies.append(duplicate)
        if not copies:
            raise ValueError("В этом фрагменте нет ключей.")
        return sorted(copies, key=lambda k: k.time)

    def insert_range(self, start, stop, dest):
        copies = self.range_keys(start, stop, dest)
        self.stop()
        self.remember()
        self.selected = len(self.keys)
        self.keys.extend(copies)
        self.sync()
        self.select(self.selected)


    def shift_from_cursor(self):
        self.stop()
        start = self.time.value()
        times = [k.time for k in self.keys if k.time >= start]
        if not times:
            self.hint.setText("За курсором нет ключей. Переместите курсор влево.")
            return
        delta, ok = QInputDialog.getInt(
            self, "Сдвиг ключей", f"Ключей от {clock(start)} до конца · {len(times)}\n"
            "Сдвиг в мс (минус — раньше). Реплики останутся на месте.",
            0, -min(times), 86400000 - max(times), 100,
        )
        if not ok or not delta:
            return
        keys = [replace(k, time=k.time + delta) if k.time >= start else k for k in self.keys]
        fixed = {self.channel(k) for k in self.keys if k.time < start}
        if any(self.channel(new) in fixed for old, new in zip(self.keys, keys) if old.time >= start):
            self.hint.setText("Сдвиг наложит ключ на занятое место. Выберите другой интервал.")
            return
        end = scene_length(self.times, keys, self.sounds)
        if any(k.time >= end for k in keys):
            self.hint.setText("Ключ выйдет за конец сцены. Увеличьте паузу после последней реплики.")
            return
        self.remember()
        self.keys = keys
        self.sync()
        self.seek(max(0, start + delta))

    def buttons(self):
        self.picker.setCurrentIndex(
            self.picker.findData(self.selected) if self.selected is not None else 0
        )
        valid = (
            self.kind.currentData() not in ("sound", "preset", "trigger")
            or self.value.currentIndex() >= 0
        )
        self.apply.setEnabled(self.selected is not None and valid)
        self.delete.setEnabled(self.selected is not None)
        self.copy_key.setEnabled(self.selected is not None)
        for command in (self.previous_key, self.next_key, self.shift_keys, self.copy_range_action):
            command.setEnabled(bool(self.keys))
        mode, x, y = self.sources[self.index]
        self.origin.setText(
            {"role": "От роли…", "global": "За кадром…", "point": "Точка…"}[mode]
        )
        self.origin.setToolTip(
            f"Источник реплики · X {x}, Y {y}"
            if mode == "point"
            else "Выбрать источник реплики"
        )
        self.earlier.setEnabled(self.order[0] != self.index)
        self.later.setEnabled(self.order[-1] != self.index)
        self.start.blockSignals(True)
        self.start.setValue(
            -1 if self.starts[self.index] is None else self.starts[self.index]
        )
        self.start.blockSignals(False)
        self.add.setEnabled(valid)
        self.back.setEnabled(bool(self.undo))
        self.forward.setEnabled(bool(self.redo))
        self.tracks.viewport().update()

    def select_line(self, i):
        self.index = i
        self.line.blockSignals(True)
        self.line.setCurrentIndex(self.order.index(i))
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
        if k.kind == "sound":
            self.source.setCurrentIndex(max(0, self.source.findData(k.role)))
        elif k.role:
            self.role.setCurrentText(k.role)
        self.value.setCurrentIndex(self.value.findData(k.value))
        self.duration.setValue(k.duration)
        self.smooth.setChecked(k.smooth)
        self.distance.setValue(k.distance)
        self.pitch.setValue(k.pitch)
        self.rotation.setValue(k.rotation)
        self.x.setValue(k.x)
        self.y.setValue(k.y)
        self.seek(k.time)
        self.buttons()

    def make_key(self):
        kind = self.kind.currentData()
        return Key(
            self.time.value(),
            kind,
            ""
            if kind in ("preset", "trigger", "frame")
            else self.role.currentText()
            if kind != "sound"
            else self.source.currentData(),
            self.value.currentData() or "",
            self.x.value(),
            self.y.value(),
            self.duration.value(),
            self.distance.value() if kind in ("camera", "frame") else 0,
            self.pitch.value(),
            self.rotation.value(),
            self.smooth.isChecked() and kind in ("camera","frame","preset"),
        )

    def add_key(self):
        if self.add.isEnabled():
            self.edit(None, self.make_key())

    def snapshot(self):
        return (
            self.keys.copy(),
            [l.pause for l in self.dialogue.lines],
            self.order.copy(),
            self.starts.copy(),
            self.sources.copy(),
            self.selected, self.index, self.time.value(),
        )

    def remember(self):
        self.undo.append(self.snapshot())
        self.undo = self.undo[-100:]
        self.redo.clear()

    def restore(self, source, dest):
        self.stop()
        dest.append(self.snapshot())
        self.keys, pauses, self.order, self.starts, self.sources, selected, self.index, cursor = source.pop()
        self.selected = None
        for i, pause in enumerate(pauses):
            self.dialogue.table.cellWidget(i, 3).setValue(pause)
        self.sync()
        self.select_line(self.index)
        if selected is not None:
            self.select(selected)
        self.seek(cursor)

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
        self.player.setSource(QUrl())
        self.times = montage(self.dialogue.lines, self.order, self.starts)
        for rank, i in enumerate(self.order):
            line = self.dialogue.lines[i]
            self.line.setItemText(
                rank,
                f"{rank + 1} · {clock(self.times[i][0])} · {line.task['role']} · {line.subtitle}",
            )
        self.limit = max(
            scene_length(self.times, self.keys, self.sounds) - 1,
            max((k.time for k in self.keys), default=0),
        )
        self.time.setMaximum(self.limit)
        self.length.setText("/ " + clock(self.limit + 1))
        for i, (start, _, _) in enumerate(self.times):
            self.scene.cues.item(i, 0).setText(clock(start))
            if self.scene.movement:
                combo = self.scene.movement.line
                combo.setItemText(
                    i,
                    f"{i + 1} · {clock(start)} · "
                    + combo.itemText(i).split(" · ", 2)[-1],
                )
        self.line.blockSignals(True)
        self.line.setCurrentIndex(self.order.index(self.index))
        self.line.blockSignals(False)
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
        if self.scene.preview3d:
            self.scene.preview3d.seek(t)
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
            if self.player.source().isEmpty():
                from pathlib import Path
                from uuid import uuid4

                path = Path(self.dialogue.temp.name) / (uuid4().hex + ".wav")
                try:
                    mix_scene(self.dialogue.lines, self.times, self.limit + 1, path)
                    if self.mix_path:
                        try:
                            self.mix_path.unlink(missing_ok=True)
                        except OSError:
                            pass  # Windows may still hold the previous file.
                except (OSError, ValueError, wave.Error, EOFError) as exc:
                    self.hint.setText(str(exc))
                    return
                self.mix_path = path
                self.player.setSource(QUrl.fromLocalFile(str(path)))
            if not self.player.source().isEmpty():
                self.pending = t if t < self.limit else 0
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
        self.play.setIcon(icon("pause" if active else "play"))
        self.play.setText("Пауза" if active else "Пуск")
        if not active:
            for player, _ in self.extra.values():
                player.stop()
                player.deleteLater()
            self.extra.clear()
