"""Choose a map voice, placement and volume in the trigger editor."""

import re

from PySide6.QtCore import QUrl
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.voice_map import sound_action


class VoiceActionDialog(QDialog):
    def __init__(self, parent, root, voices, script, cjass=False):
        super().__init__(parent)
        self.root = root
        self.cjass = cjass
        self.setWindowTitle("Вставить озвучку")
        self.resize(655, 430)
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)
        row = QHBoxLayout()
        self.clip = QComboBox()
        for name, ms in voices:
            self.clip.addItem(f"{name}  ·  {ms / 1000:.2f} с", (name, ms))
        row.addWidget(self.clip, 1)
        play = QPushButton("Слушать")
        play.clicked.connect(self.listen)
        row.addWidget(play)
        form.addRow("Файл карты", row)
        self.mode = QComboBox()
        self.mode.addItem("Для всех игроков · 2D", "global")
        self.mode.addItem("Юнит события · 3D", "event")
        self.mode.addItem("Точка на карте · 3D", "point")
        units = sorted(
            set(re.findall(r"(?m)^\s*unit\s+(gg_unit_[A-Za-z0-9_]+)\b", script))
        )
        if units:
            self.mode.addItem("Размещённый юнит · 3D", "unit")
        form.addRow("Источник", self.mode)
        self.unit = QComboBox()
        self.unit.addItems(units)
        form.addRow("Юнит", self.unit)
        self.coords = QWidget()
        row = QHBoxLayout(self.coords)
        row.setContentsMargins(0, 0, 0, 0)
        self.spins = []
        for axis in "XYZ":
            box = QSpinBox()
            box.setPrefix(axis + "  ")
            box.setRange(-100000, 100000)
            row.addWidget(box)
            self.spins.append(box)
        form.addRow("Координаты", self.coords)
        self.volume = QSpinBox()
        self.volume.setSuffix(" %")
        self.volume.setRange(0, 100)
        self.volume.setValue(100)
        form.addRow("Громкость", self.volume)
        self.form = form
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setLineWrapMode(QPlainTextEdit.NoWrap)
        layout.addWidget(self.preview)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        actions = QHBoxLayout()
        actions.addStretch()
        for label, callback in [
            ("Вставить в код", self.accept),
            ("Отмена", self.reject),
        ]:
            btn = QPushButton(label)
            btn.clicked.connect(callback)
            actions.addWidget(btn)
        layout.addLayout(actions)
        for widget in (self.unit, self.mode, self.clip):
            widget.currentIndexChanged.connect(self.update_code)
        for spin in (*self.spins, self.volume):
            spin.valueChanged.connect(self.update_code)
        self.clip.currentIndexChanged.connect(self.player.stop)
        self.update_code()

    def update_code(self, *_):
        mode = self.mode.currentData()
        self.form.setRowVisible(self.unit, mode == "unit")
        self.form.setRowVisible(self.coords, mode == "point")
        unit = (
            "GetTriggerUnit()"
            if mode == "event"
            else self.unit.currentText()
            if mode == "unit"
            else None
        )
        point = tuple(s.value() for s in self.spins) if mode == "point" else None
        self.audio.setVolume(self.volume.value() / 100)
        self.code = sound_action(
            *self.clip.currentData(),
            unit=unit,
            point=point,
            volume=self.volume.value(),
            cjass=self.cjass,
        )
        self.preview.setPlainText(self.code)
        self.hint.setText(
            "Выберите событие с юнитом. Вставляйте код внутрь функции действий после локальных переменных."
            if mode == "event"
            else "Вставляйте код внутрь функции действий после локальных переменных."
        )

    def listen(self):
        if self.player.isPlaying():
            self.player.stop()
            return
        name, _ = self.clip.currentData()
        self.player.setSource(
            QUrl.fromLocalFile(str(self.root.joinpath(*name.split("\\"))))
        )
        self.player.setPosition(0)
        self.player.play()

    def done(self, code):
        self.player.stop()
        self.player.setSource(QUrl())
        super().done(code)
