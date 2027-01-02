"""Modeless local speech production and take library."""

import hashlib
import json
import re
import shutil
import wave
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PySide6.QtCore import (
    QItemSelectionModel,
    QProcess,
    QProcessEnvironment,
    QSettings,
    Qt,
    QUrl,
    Signal,
)
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPen, QShortcut, QTextCursor
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.pronunciation import validate_rules
from core.voice_pack import additions, export_pack, install_samples, read_pack
from core.voice_studio import (
    CUSTOM_SPEAKERS,
    EFFECTS,
    EMOTIONS,
    QWEN,
    SCRIPTS,
    SPEAKERS,
    Voice,
    dialogue,
    interpreter,
    plan_batch,
    read_profiles,
    studio_root,
)
from core.voice_takes import RATE, batch_name, move_takes, read_pcm, save_edit
from ui.trigger_icons import icon
from ui.voice_library import DictionaryDialog, PackDialog

KEY = Qt.ItemDataRole.UserRole


def history_key(path):
    return path.parent.name, -int(path.stem) if path.stem.isdecimal() else 0


class Waveform(QWidget):
    selection_changed = Signal()
    span = None
    frames = 0
    anchor = None

    def __init__(self, player):
        super().__init__()
        self.player = player
        self.peaks = []
        self.setMinimumHeight(92)
        self.setToolTip(
            "Щелчок — перемотка. Протяните мышью для выделения. Щелчок снимает выделение."
        )
        player.positionChanged.connect(lambda _: self.update())

    def load(self, path):
        data = read_pcm(path).astype(np.float32)
        self.frames = len(data)
        step = max(1, len(data) // 1200)
        self.peaks = (
            np.abs(data[: len(data) // step * step].reshape(-1, step)).max(axis=1)
            / 32768
        )
        self.update()

    def clear(self):
        self.frames = 0
        self.anchor = self.span = None
        self.peaks = []
        self.update()

    def frame_at(self, event):
        return max(
            0,
            min(self.frames, round(self.frames * event.position().x() / self.width())),
        )

    def mousePressEvent(self, event):
        if not self.frames or event.button() != Qt.LeftButton:
            return
        self.player.pause()
        self.anchor = self.frame_at(event)
        self.span = None
        self.player.setPosition(round(self.anchor * 1000 / RATE))
        self.selection_changed.emit()
        self.update()

    def mouseMoveEvent(self, event):
        if self.anchor is None:
            return
        a, b = sorted((self.anchor, self.frame_at(event)))
        self.span = (a, b) if b - a >= self.frames * 2 / self.width() else None
        self.selection_changed.emit()
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.mouseMoveEvent(event)
            self.anchor = None

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#101c26"))
        w, mid = self.width(), self.height() // 2
        if not len(self.peaks):
            p.setPen(QColor("#94afc5"))
            p.drawText(
                self.rect(), Qt.AlignCenter, "Здесь появится волна выбранного дубля"
            )
            return
        cursor = min(
            w, round(w * self.player.position() / max(1, self.player.duration()))
        )
        if self.span:
            a, b = (round(frame * w / self.frames) for frame in self.span)
            p.fillRect(a, 0, b - a, self.height(), QColor("#284d64"))
            p.setPen(QColor("#91e4ff"))
            for edge in (a, b):
                p.drawLine(edge, 0, edge, self.height())
        for color, start, end in (("#8ee8be", 0, cursor), ("#489bce", cursor, w)):
            p.setPen(QPen(QColor(color), 1))
            for x in range(start, end):
                h = max(1, int((mid - 4) * self.peaks[x * len(self.peaks) // w]))
                p.drawLine(x, mid - h, x, mid + h)
        p.setPen(QColor("#ffce72"))
        p.drawLine(cursor, 0, cursor, self.height())


def button(name, label, callback):
    result = QPushButton(icon(name), label)
    result.setAutoDefault(False)
    result.clicked.connect(callback)
    return result


def heading(text):
    label = QLabel(text)
    label.setStyleSheet("font-weight:600; font-size:14px; padding:3px 0")
    return label


class VoiceStudio(QDialog):
    def __init__(
        self,
        parent=None,
        add_to_map=None,
        *,
        root=None,
        session=None,
        apply_assets=None,
    ):
        super().__init__(parent)
        self.root = root or studio_root()
        self.add_to_map = add_to_map
        self.session = session
        self.apply_assets = apply_assets
        self.setWindowTitle("Студия озвучки")
        self.resize(1110, 702)
        self.settings = QSettings("wc3tools", "map_editor")
        self.proc = None
        self.path = None
        self.audition = False
        self.preview_dir = TemporaryDirectory(ignore_cleanup_errors=True)
        try:
            self.common = validate_rules(
                json.loads(self.settings.value("studio/lexicon", "{}", type=str))
            )
        except ValueError:
            self.common = {}
        self.cancelled = False
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        self.player.errorOccurred.connect(
            lambda _, message: self.status.setText(message)
        )
        self.setStyleSheet(
            "QPushButton { padding:5px 9px } QComboBox,QSpinBox { min-height:25px }"
            "QPushButton#render { background:#1766ad; color:white; font-weight:bold }"
            "QPushButton#render:disabled { background:#334759; color:#96aabe }"
        )
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(heading("Студия озвучки"))
        top.addStretch()
        self.engine = QLabel()
        top.addWidget(self.engine)
        self.install = button("import", "Установить движок…", self.setup)
        top.addWidget(self.install)
        layout.addLayout(top)
        split = QSplitter()
        layout.addWidget(split, 1)
        left, center, right = (QWidget() for _ in range(3))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setMinimumWidth(242)
        scroll.setWidget(right)
        for part in (left, center, scroll):
            split.addWidget(part)
        split.setChildrenCollapsible(False)
        split.setStretchFactor(1, 1)
        split.setSizes([213, 565, 290])
        library = QVBoxLayout(left)
        library.addWidget(heading("Персонажи"))
        self.search = QLineEdit(placeholderText="Найти голос…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh_library)
        library.addWidget(self.search)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.currentItemChanged.connect(self.select_profile)
        library.addWidget(self.tree, 1)
        library.addWidget(button("add", "Новый персонаж", self.new_profile))
        library.addWidget(button("favorite", "Избранное", self.toggle_favorite))
        library.addWidget(button("delete", "Удалить профиль", self.remove_profile))

        pack_actions = QHBoxLayout()
        pack_actions.addWidget(button("import", "Импорт", self.import_voices))
        pack_actions.addWidget(button("save", "Экспорт", self.export_voices))
        library.addLayout(pack_actions)
        work = QVBoxLayout(center)
        from ui.screen_fit import CommandRow
        script_tools = CommandRow()
        script_tools.addWidget(heading("Реплики"))
        self.dictionary = button("edit", "Словарь", self.edit_dictionary)
        self.preview = button(
            "play", "Проба строки", lambda: self.generate(audition=True)
        )
        self.preview.setToolTip("Прослушать строку с курсором без добавления в дубли")
        moods = QPushButton("Эмоция строки")
        menu = QMenu(moods)
        for label in ["Из профиля", *EMOTIONS.values()]:
            menu.addAction(
                label, lambda checked=False, name=label: self.set_line_emotion(name)
            )
        moods.setMenu(menu)
        script_tools.addWidget(moods)
        script_tools.addWidget(self.dictionary)
        script_tools.addWidget(self.preview)
        work.addLayout(script_tools)
        self.script = QPlainTextEdit()
        self.script.setPlaceholderText(
            "Каждая строка — отдельный дубль.\n\n[Командир] {Ярость} Держать ворота!\n[Разведчик] Подкрепление уже близко."
        )
        self.script.setPlainText(self.settings.value("studio/draft", "", type=str))
        work.addWidget(self.script, 2)
        from PySide6.QtWidgets import QDoubleSpinBox
        inserts=CommandRow()
        self.pause_seconds=QDoubleSpinBox()
        self.pause_seconds.setRange(0,60)
        self.pause_seconds.setSingleStep(.25)
        self.pause_seconds.setSuffix(" с")
        self.pause_seconds.setValue(1)
        self.pause_seconds.setAccessibleName("Пауза после реплики в секундах")
        inserts.addWidget(self.pause_seconds)
        for label,tip,mark in [
                ("Пауза","Добавить или заменить паузу после текущей строки в диалоге и монтаже",""),
                ("!","Восклицание","!"),("?","Вопрос","?"),("…","Замешательство","…"),
                ("—","Тире в месте ввода"," — ")]:
            insert=QPushButton(label)
            insert.setAutoDefault(False)
            insert.setToolTip(tip)
            insert.setAccessibleName(tip)
            insert.clicked.connect(lambda checked=False,m=mark:self.insert_cue(m))
            inserts.addWidget(insert)
        work.addLayout(inserts)
        tip = QLabel(
            "Без имени в скобках используется выбранный голос. Ударение ставится перед гласной, например «зам+ок»."
        )
        tip.setWordWrap(True)
        work.addWidget(tip)
        self.reuse = QCheckBox("Использовать готовую речь для неизменённых реплик")
        self.reuse.setChecked(True)
        self.reuse.setToolTip(
            "Темп, высота и эффекты применяются заново. Снимите флажок для нового прочтения."
        )
        work.addWidget(self.reuse)
        actions = QHBoxLayout()
        self.render = button("play", "Озвучить реплики", self.generate)
        self.render.setObjectName("render")
        actions.addWidget(self.render, 1)
        self.dialogue_button = button("message", "Диалог…", self.open_dialogue)
        self.dialogue_button.setToolTip(
            "Собрать диалог из сценария и озвучить только недостающие строки"
        )
        actions.addWidget(self.dialogue_button)
        self.cancel = button("close", "Отменить", self.stop_job)
        actions.addWidget(self.cancel)
        work.addLayout(actions)
        self.clip = None
        self.trash = self.root / "take-trash"
        bar = CommandRow()
        bar.addWidget(heading("Дубли"))
        self.assemble = button(
            "message", "Собрать", lambda: self.open_dialogue(selected=True)
        )
        self.assemble.setToolTip("Собрать выбранные дубли в диалог в порядке списка")
        bar.addWidget(self.assemble)
        self.compare = button("play", "Сравнить", self.compare_takes)
        self.compare.setToolTip(
            "Выберите два дубля с Ctrl. Повторное нажатие переключает запись."
        )
        bar.addWidget(self.compare)
        self.remove = button("delete", "Удалить", self.delete_takes)
        self.remove.setToolTip("Переместить выбранные дубли в корзину студии (Delete)")
        bar.addWidget(self.remove)
        self.bin_button = QPushButton("Корзина")
        self.bin_button.setAutoDefault(False)
        trash_menu = QMenu(self.bin_button)
        trash_menu.addAction("Вернуть последнюю группу", self.restore_takes)
        trash_menu.addAction("Очистить корзину…", self.empty_trash)
        self.bin_button.setMenu(trash_menu)
        bar.addWidget(self.bin_button)
        work.addLayout(bar)
        self.takes = QListWidget()
        self.takes.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.takes.currentItemChanged.connect(self.load_take)
        self.takes.setToolTip(
            "Ctrl или Shift — выбрать несколько дублей. Delete — в корзину. Выберите два дубля для сравнения."
        )
        self.takes.itemSelectionChanged.connect(self.take_actions)
        delete = QShortcut(QKeySequence.Delete, self.takes)
        delete.setContext(Qt.WidgetShortcut)
        delete.activated.connect(self.delete_takes)
        self.takes.itemDoubleClicked.connect(
            lambda *_: self.player.play() if self.path else None
        )
        work.addWidget(self.takes, 2)
        self.waveform = Waveform(self.player)
        self.waveform.selection_changed.connect(self.take_actions)
        work.addWidget(self.waveform)
        edits = QHBoxLayout()
        self.selection = QLabel()
        self.selection.setMinimumWidth(100)
        edits.addWidget(self.selection, 1)
        self.trim = button("edit", "Обрезать", lambda: self.edit_take("trim"))
        self.trim.setToolTip("Оставить выделение в новом дубле")
        edits.addWidget(self.trim)
        self.tools_button = QPushButton("Монтаж")
        self.tools_button.setAutoDefault(False)
        menu = QMenu(self.tools_button)
        self.edit_actions = {}
        for op, label in [
            ("cut", "Вырезать выделение"),
            ("copy", "Скопировать фрагмент"),
            ("replace", "Заменить выделение скопированным"),
            ("in", "Плавное нарастание"),
            ("out", "Плавное затухание"),
            ("norm", "Нормализовать до −1 дБ"),
        ]:
            self.edit_actions[op] = menu.addAction(
                label, lambda checked=False, k=op: self.edit_take(k)
            )
        menu.addSeparator()
        self.original = menu.addAction("Перейти к оригиналу", self.select_original)
        self.tools_button.setMenu(menu)
        edits.addWidget(self.tools_button)
        work.addLayout(edits)
        listen = QHBoxLayout()
        self.play = button("play", "Слушать", self.play_pause)
        self.player.playbackStateChanged.connect(self.play_state)
        listen.addWidget(self.play)
        self.clock = QLabel("0.0 / 0.0 с")
        self.player.positionChanged.connect(self.update_clock)
        self.player.durationChanged.connect(self.update_clock)
        listen.addWidget(self.clock)
        listen.addStretch()
        self.export = button("save", "WAV…", self.export_wav)
        self.add = button("map", "В карту", self.insert)
        if not add_to_map:
            self.add.setToolTip("Откройте карту и запустите студию из неё")
        listen.addWidget(self.export)
        listen.addWidget(self.add)
        self.response = button("unit", "Ответ…", self.assign_response)
        self.response.setToolTip("Заменить ответ юнита в открытой карте")
        listen.addWidget(self.response)
        work.addLayout(listen)

        settings = QVBoxLayout(right)
        settings.addWidget(heading("Параметры голоса"))
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        self.name = QLineEdit(placeholderText="Имя персонажа")
        self.folder = QLineEdit()
        self.backend = QComboBox()
        self.backend.addItem("Qwen · по образцу", "clone")
        self.backend.addItem("Silero · CPU", "silero")
        self.backend.addItem("Qwen · 9 голосов", "custom")
        self.backend.addItem("Qwen · по описанию", "design")
        self.speaker = QComboBox()
        self.prompt = QPlainTextEdit()
        self.prompt.setFixedHeight(72)
        self.prompt.setPlaceholderText(
            "Низкий мужской голос, спокойный, с лёгкой хрипотцой"
        )
        self.seed = QSpinBox()
        self.seed.setRange(1, 999999)
        self.seed.setToolTip(
            "Номер варианта для повторной генерации. Тембр на разных фразах может меняться."
        )
        self.variants = QSpinBox()
        self.variants.setRange(1, 4)
        self.variants.setToolTip("Сравнить несколько вариантов на одной реплике")
        self.form = form
        form.addRow("Имя", self.name)
        form.addRow("Папка", self.folder)
        form.addRow("Движок", self.backend)
        form.addRow("Голос", self.speaker)
        self.eco = QCheckBox("Один поток CPU")
        self.eco.setToolTip(
            "Снизить нагрузку на процессор при синтезе Silero. Генерация займёт больше времени."
        )
        self.eco.setChecked(self.settings.value("studio/eco", False, type=bool))
        self.eco.toggled.connect(
            lambda enabled: self.settings.setValue("studio/eco", enabled)
        )
        form.addRow(self.eco)
        self.example_button = button("play", "Повторить пример…", self.repeat_example)
        self.sample_button = button("folder", "Выбрать образец…", self.choose_sample)
        self.sample_info = QLabel()
        self.sample_info.setTextFormat(Qt.PlainText)
        self.sample_info.setWordWrap(True)
        self.sample_listen = button("play", "Слушать образец", self.play_sample)
        self.analysis = button("edit", "Анализ речи…", self.analyze_sample)
        self.sample_player = QMediaPlayer(self)
        self.sample_output = QAudioOutput(self)
        self.sample_player.setAudioOutput(self.sample_output)
        self.transcript = QPlainTextEdit()
        self.transcript.setFixedHeight(72)
        self.transcript.setPlaceholderText("Точные слова на записи, если известны")
        for widget in (
            self.example_button,
            self.sample_button,
            self.sample_info,
            self.sample_listen,
            self.analysis,
            self.transcript,
        ):
            form.addRow(widget)
        self.timbre = QSpinBox()
        self.timbre.setRange(0, 100)
        self.timbre.setSuffix(" %")
        self.timbre.setToolTip(
            "Сила коррекции высоты и частотного баланса по образцу. 0 % отключает коррекцию и автоматическое рычание."
        )
        form.addRow("Подстройка тембра", self.timbre)
        self.growl = QSpinBox()
        self.growl.setRange(-1, 100)
        self.growl.setSuffix(" %")
        self.growl.setSpecialValueText("Авто")
        self.growl.setToolTip(
            "Авто сравнивает ровность голоса с образцом. 0 % отключает рычание. Для грубого голоса попробуйте 50–70 %."
        )
        form.addRow("Рычание", self.growl)
        form.addRow("Описание", self.prompt)
        form.addRow("Вариант", self.seed)
        form.addRow("Дублей", self.variants)
        self.backend.currentIndexChanged.connect(self.change_engine)
        self.emotion = QComboBox()
        for key, label in EMOTIONS.items():
            self.emotion.addItem(label, key)
        self.emotion.setToolTip(
            "В конструкторе голоса эмоцию задаёт модель. В других режимах меняется звучание готовой записи."
        )
        form.addRow("Эмоция", self.emotion)
        self.effect = QComboBox()
        for key, label in EFFECTS.items():
            self.effect.addItem(label, key)
        form.addRow("Эффект", self.effect)
        self.fields = {}
        for field, title, low, high, suffix in [
            ("effect_amount", "Сила эффекта", 0, 100, " %"),
            ("speed", "Темп", 70, 140, " %"),
            ("pitch", "Высота", -6, 6, " полут."),
            ("volume", "Громкость", 1, 150, " %"),
        ]:
            spin = QSpinBox()
            spin.setRange(low, high)
            spin.setSuffix(suffix)
            self.fields[field] = spin
            form.addRow(title, spin)
        self.effect.currentIndexChanged.connect(
            lambda: self.fields["effect_amount"].setEnabled(
                self.effect.currentData() != "clean"
            )
        )
        self.fields["effect_amount"].setEnabled(False)
        settings.addLayout(form)
        settings.addWidget(button("save", "Сохранить профиль", self.save_profile))
        settings.addWidget(button("copy", "Сохранить копию…", self.copy_profile))
        settings.addStretch()
        self.detail = QLabel()
        self.detail.setTextFormat(Qt.PlainText)
        self.detail.setWordWrap(True)
        self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        settings.addWidget(self.detail)
        self.use_variant = button("unit", "Применить вариант", self.apply_variant)
        settings.addWidget(self.use_variant)
        settings.addWidget(button("edit", "Реплику в текст", self.reuse_text))
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.status.setStyleSheet("padding:6px; background:#1c3040; color:#c0ddf1")
        layout.addWidget(self.status)
        self.profiles = read_profiles(
            self.settings.value("studio/voices", "[]", type=str)
        ) or [
            Voice("Командир", "ru_dmitriy", "Гарнизон", True, 94, -2),
            Voice("Разведчик", "ru_zhadyra", "Гарнизон"),
            Voice("Хранитель", "ru_igor", "Духи", False, 87, 0, 100, "ghost"),
        ]
        self.change_engine()
        initial = next((v for v in self.profiles if v.engine == "clone"), None)
        self.show_profile(initial or Voice("", "VoiceClone", engine="clone"))
        self.refresh_library()
        self.set_busy(False)
        self.load_take(None)
        self.status.setText(
            "Выберите образец или сохранённый голос. Для работы без NVIDIA доступен Silero на CPU."
        )
        history = (self.root / "takes").glob("*/*.json")
        for meta in sorted(
            history,
            key=history_key,
        ):
            try:
                self.add_take(meta, json.loads(meta.read_text(encoding="utf8")))
            except (ValueError, OSError, KeyError, TypeError):
                continue
        if self.takes.count():
            self.takes.setCurrentRow(0, QItemSelectionModel.ClearAndSelect)

    def refresh_library(self, *_):
        self.tree.blockSignals(True)
        self.tree.clear()
        query = self.search.text().casefold().strip()
        groups = {}
        for p in sorted(
            self.profiles, key=lambda v: (not v.favorite, v.name.casefold())
        ):
            if (
                query
                not in f"{p.name} {p.folder} {p.speaker} {SPEAKERS.get(p.speaker, '')}".casefold()
            ):
                continue
            for folder in ["★ Избранное", p.folder] if p.favorite else [p.folder]:
                if folder not in groups:
                    groups[folder] = QTreeWidgetItem(self.tree, [folder])
                    groups[folder].setIcon(0, icon("folder"))
                item = QTreeWidgetItem(groups[folder], [p.name])
                item.setIcon(0, icon("unit"))
                item.setData(0, KEY, p.name)
                if p == self.active and not self.tree.currentItem():
                    self.tree.setCurrentItem(item)
        self.tree.expandAll()
        self.tree.blockSignals(False)

    def select_profile(self, item, *_):
        if item and item.data(0, KEY):
            self.show_profile(
                next(v for v in self.profiles if v.name == item.data(0, KEY))
            )

    def change_engine(self, *_):
        engine = self.backend.currentData()
        design = engine == "design"
        self.speaker.clear()
        if engine == "silero":
            for key, name in sorted(SPEAKERS.items(), key=lambda pair: pair[1]):
                self.speaker.addItem(name, key)
        elif engine == "custom":
            for name in CUSTOM_SPEAKERS:
                self.speaker.addItem(name.replace("_", " "), name)
        else:
            self.speaker.addItem(
                "VoiceDesign" if design else "VoiceClone",
                "VoiceDesign" if design else "VoiceClone",
            )
        self.form.setRowVisible(self.speaker, engine in ("silero", "custom"))
        for widget in (
            self.example_button,
            self.sample_button,
            self.sample_info,
            self.sample_listen,
            self.analysis,
            self.timbre,
            self.growl,
        ):
            self.form.setRowVisible(widget, engine == "clone")
        self.form.setRowVisible(
            self.transcript, engine == "clone" and not self.transcript.isReadOnly()
        )
        self.form.setRowVisible(self.eco, engine == "silero")
        self.form.setRowVisible(self.prompt, design)
        for widget in (self.seed, self.variants):
            self.form.setRowVisible(widget, engine in ("design", "clone"))
        self.variants.setValue(1)
        self.set_busy(self.proc is not None)

    def analyze_sample(self):
        from ui.voice_analysis import SpeechAnalysis

        self.player.stop()
        self.sample_player.stop()
        try:
            dialog = SpeechAnalysis(
                self,
                self.root,
                self.reference,
                self.start_frame,
                self.end_frame,
                self.transcript.toPlainText(),
            )
        except (OSError, EOFError, wave.Error, ValueError) as exc:
            self.status.setText(f"Не удалось прочитать образец. {exc}")
            return
        if dialog.exec() == QDialog.Accepted:
            a, b, text = dialog.selection
            if b and not self.end_frame:
                self.timbre.setValue(0)
                self.growl.setValue(0)
            self.set_reference(self.reference, self.reference_name, text, a, b)
            self.status.setText(
                "Проверьте звучание через «Проба строки» и сохраните профиль."
            )
        dialog.deleteLater()

    def set_reference(self, key, label, text, start=0, end=0):
        self.start_frame, self.end_frame = start, end
        self.analysis.setEnabled(bool(key))
        self.analysis.setText(
            f"Анализ речи · {start / 24000:.1f}–{end / 24000:.1f} с"
            if end
            else "Анализ речи…"
        )
        self.reference = key
        self.reference_name = label
        long_sample = False
        if key:
            try:
                with wave.open(str(self.root / "references" / (key + ".wav"))) as src:
                    long_sample = src.getnframes() > 25 * src.getframerate()
            except (OSError, wave.Error, EOFError):
                pass
        long_sample = long_sample and not end
        self.transcript.setReadOnly(long_sample)
        self.form.setRowVisible(
            self.transcript, self.backend.currentData() == "clone" and not long_sample
        )
        self.transcript.setPlainText("" if long_sample else text)
        self.sample_info.setText(
            label if key else "Файл, микрофон, дубль или голоса Warcraft III"
        )
        self.sample_listen.setEnabled(bool(key))

    def repeat_example(self):
        from ui.voice_examples import ExampleDialog

        dialog = ExampleDialog(self)
        if dialog.exec() == QDialog.Accepted:
            voice, text, expected = dialog.example
            if dialog.apply_voice:
                self.tree.setCurrentItem(None)
                self.show_profile(voice)
                self.status.setText(
                    f"Настройки применены. Для пробы введите строку без роли · {text}"
                )
            else:
                self.generate(
                    audition=True, pending=[voice.task(text)], expected=expected
                )
        dialog.deleteLater()

    def choose_sample(self):
        from ui.voice_reference import ReferenceDialog

        self.player.stop()
        self.sample_player.stop()
        take = None
        if self.path and self.takes.currentItem():
            _, data = self.takes.currentItem().data(KEY)
            take = (self.path, "" if data.get("changed_words") else data["text"])
        dialog = ReferenceDialog(self, self.root, take)
        if dialog.exec() == QDialog.Accepted:
            if dialog.unit_recording and not self.name.text().strip():
                self.name.setText(dialog.label.split(" · ")[0])
            text = dialog.transcript.toPlainText().strip()
            end = 0
            if dialog.auto_sound:
                self.seed.setValue(1)
                self.variants.setValue(1)
                self.timbre.setValue(0)
                self.growl.setValue(0)
                self.effect.setCurrentIndex(self.effect.findData("clean"))
                self.emotion.setCurrentIndex(self.emotion.findData("neutral"))
                defaults = Voice("", "VoiceClone")
                for key, field in self.fields.items():
                    field.setValue(getattr(defaults, key))
                if text:
                    with wave.open(
                        str(self.root / "references" / (dialog.key + ".wav"))
                    ) as src:
                        end = src.getnframes()
            self.set_reference(dialog.key, dialog.label, text, 0, end)
            self.status.setText(
                "Образец выбран. Сохраните профиль, чтобы использовать этот голос в следующих диалогах."
            )
        dialog.deleteLater()

    def play_sample(self):
        path = self.root / "references" / (self.reference + ".wav")
        if not path.is_file():
            self.status.setText("Запись не найдена. Выберите образец заново.")
            return
        self.player.stop()
        self.sample_player.setSource(QUrl.fromLocalFile(str(path)))
        self.sample_player.setPosition(0)
        self.sample_player.play()

    def apply_variant(self):
        _, data = self.takes.currentItem().data(KEY)
        if data["engine"] == "clone":
            if not (self.root / "references" / (data["reference"] + ".wav")).is_file():
                self.status.setText(
                    "Запись образца не найдена. Закрепите образец заново."
                )
                return
            self.set_reference(
                data["reference"],
                data.get("reference_name") or "Образец дубля",
                data["prompt"],
                data.get("start_frame", 0),
                data.get("end_frame", 0),
            )
            self.timbre.setValue(data.get("timbre", 80))
            self.growl.setValue(data.get("growl", -1))
        else:
            self.prompt.setPlainText(data["prompt"])
        self.backend.setCurrentIndex(self.backend.findData(data["engine"]))
        self.seed.setValue(data.get("seed") or 1)
        self.variants.setValue(1)
        self.emotion.setCurrentIndex(
            self.emotion.findData(data.get("emotion", "neutral"))
        )
        self.effect.setCurrentIndex(self.effect.findData(data["effect"]))
        for key, field in self.fields.items():
            field.setValue(data.get(key, 100))
        self.status.setText(
            "Вариант применён к текущему персонажу. Сохраните профиль, чтобы закрепить настройки."
        )

    def show_profile(self, v):
        self.active = v
        self.personal = v.lexicon
        self.sample_player.stop()
        self.set_reference(
            v.reference, v.reference_name, v.transcript, v.start_frame, v.end_frame
        )
        self.timbre.setValue(v.timbre)
        self.growl.setValue(v.growl)
        self.name.setText(v.name)
        self.folder.setText(v.folder)
        self.backend.setCurrentIndex(self.backend.findData(v.engine))
        self.prompt.setPlainText(v.prompt)
        self.seed.setValue(v.seed)
        self.variants.setValue(1)
        self.speaker.setCurrentIndex(max(0, self.speaker.findData(v.speaker)))
        self.emotion.setCurrentIndex(self.emotion.findData(v.emotion))
        self.effect.setCurrentIndex(self.effect.findData(v.effect))
        for field, spin in self.fields.items():
            spin.setValue(getattr(v, field))

    def current_voice(self):
        name = self.name.text().strip()
        if not name or "[" in name or "]" in name:
            raise ValueError("Введите имя персонажа без квадратных скобок.")
        clone = self.backend.currentData() == "clone"
        if clone and not self.reference:
            raise ValueError("Выберите образец голоса.")
        if clone and self.end_frame and not self.transcript.toPlainText().strip():
            raise ValueError(
                "Укажите слова фрагмента или выберите весь образец в анализе речи."
            )
        return Voice(
            name,
            self.speaker.currentData(),
            self.folder.text().strip() or "Мои голоса",
            self.active.favorite,
            **{k: v.value() for k, v in self.fields.items()},
            effect=self.effect.currentData(),
            emotion=self.emotion.currentData(),
            timbre=self.timbre.value(),
            growl=self.growl.value(),
            lexicon=self.personal,
            engine=self.backend.currentData(),
            prompt=self.prompt.toPlainText().strip()
            if self.backend.currentData() == "design"
            else "",
            seed=self.seed.value(),
            start_frame=self.start_frame if clone else 0,
            end_frame=self.end_frame if clone else 0,
            reference=self.reference if clone else "",
            reference_name=self.reference_name if clone else "",
            transcript=self.transcript.toPlainText().strip() if clone else "",
        )

    def insert_cue(self,mark):
        cursor=self.script.textCursor()
        line=cursor.block().text()
        if mark==" — ":
            cursor.insertText(mark)
        else:
            cue=re.search(r"\s*\{пауза\s+[^}]*\}\s*$",line,re.I)
            spoken=(line[:cue.start()] if cue else line).rstrip()
            tail=cue[0] if cue else ""
            if mark:
                spoken=spoken.rstrip(".!?…")+mark
            else:
                if not re.sub(r"^\s*(?:\[[^]]+\]\s*)?(?:\{[^}]+\})?\s*","",spoken):
                    self.status.setText("Сначала введите реплику.")
                    return
                seconds=f"{self.pause_seconds.value():g}".replace(".",",")
                tail=" {пауза "+seconds+"}"
            cursor.movePosition(QTextCursor.StartOfBlock)
            cursor.movePosition(QTextCursor.EndOfBlock,QTextCursor.KeepAnchor)
            cursor.insertText(spoken+tail)
            cursor.movePosition(QTextCursor.Left,QTextCursor.MoveAnchor,len(tail))
        self.script.setTextCursor(cursor)
        self.script.setFocus()

    def set_line_emotion(self, label):
        cursor = self.script.textCursor()
        line = cursor.block().text()
        match = re.match(r"^(\s*(?:\[[^]]+\]\s*)?)(?:\{[^}]*\}\s*)?", line)
        prefix = match[1]
        if prefix.endswith("]"):
            prefix += " "
        tag = "{" + label + "} " if label in EMOTIONS.values() else ""
        cursor.movePosition(QTextCursor.StartOfBlock)
        cursor.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
        cursor.insertText(prefix + tag + line[match.end() :])
        self.script.setTextCursor(cursor)
        self.script.setFocus()

    def edit_dictionary(self):
        example = self.script.textCursor().block().text().strip()
        if example.startswith("[") and "]" in example:
            example = example.partition("]")[2].strip()
        example = re.sub(r"^\{[^}]+\}\s*", "", example)
        profile = replace(
            self.active,
            name=self.name.text().strip() or "Новый персонаж",
            engine=self.backend.currentData(),
            lexicon=self.personal,
        )
        dialog = DictionaryDialog(self, self.common, profile, example)
        if dialog.exec() == QDialog.Accepted:
            self.common = dialog.common
            self.personal = dialog.personal
            self.settings.setValue(
                "studio/lexicon", json.dumps(self.common, ensure_ascii=False)
            )
            if self.active in self.profiles:
                index = self.profiles.index(self.active)
                self.active = self.profiles[index] = replace(
                    self.active, lexicon=self.personal
                )
                self.persist()
                self.status.setText(
                    "Словарь сохранён. Нажмите «Проба строки», чтобы проверить произношение."
                )
            else:
                self.status.setText(
                    "Общий словарь сохранён. Сохраните профиль для закрепления личных правил."
                )
        dialog.deleteLater()

    def export_voices(self):
        dialog = PackDialog(self, self.profiles, active=self.active, export=True)
        if dialog.exec() == QDialog.Accepted:
            filename, _ = QFileDialog.getSaveFileName(
                self, "Экспорт голосов", "voices.zip", "Набор голосов (*.zip)"
            )
            if filename:
                try:
                    profiles = dialog.selected()
                    export_pack(
                        Path(filename),
                        self.root,
                        profiles,
                        self.common if dialog.common.isChecked() else {},
                    )
                    self.status.setText(
                        f"Сохранено профилей — {len(profiles)} · {filename}"
                    )
                except (OSError, ValueError, EOFError, wave.Error) as exc:
                    self.status.setText(f"Не удалось сохранить набор. {exc}")
        dialog.deleteLater()

    def import_voices(self):
        filename, _ = QFileDialog.getOpenFileName(
            self, "Импорт голосов", "", "Набор голосов (*.zip)"
        )
        if not filename:
            return
        try:
            profiles, samples = read_pack(Path(filename))
            dialog = PackDialog(self, profiles)
            accepted = dialog.exec() == QDialog.Accepted
            selected = dialog.selected()
            dialog.deleteLater()
            if not accepted:
                return
            extra = additions(self.profiles, selected, self.common)
            install_samples(self.root, selected, samples)
            self.profiles.extend(extra)
            self.search.clear()
            self.persist()
            self.status.setText(
                f"Добавлено голосов — {len(extra)}. Уже в библиотеке — {len(selected) - len(extra)}."
            )
        except (OSError, ValueError) as exc:
            self.status.setText(f"Не удалось импортировать набор. {exc}")

    def new_profile(self):
        self.tree.setCurrentItem(None)
        self.show_profile(Voice("", "VoiceClone", engine="clone"))
        self.name.setFocus()

    def persist(self):
        self.settings.setValue(
            "studio/voices",
            json.dumps([asdict(v) for v in self.profiles], ensure_ascii=False),
        )
        self.refresh_library()

    def save_profile(self, checked=False, *, copy_name=None):
        try:
            voice = self.current_voice()
            if copy_name:
                voice = replace(voice, name=copy_name)
            original = self.active if not copy_name else None
            if any(
                p != original and p.name.casefold() == voice.name.casefold()
                for p in self.profiles
            ):
                raise ValueError("Такое имя уже есть. Выберите другое.")
            if original in self.profiles:
                self.profiles[self.profiles.index(original)] = voice
            else:
                self.profiles.append(voice)
            self.show_profile(voice)
            self.persist()
            self.status.setText(f"Сохранён голос «{voice.name}»")
        except ValueError as exc:
            self.status.setText(str(exc))

    def copy_profile(self):
        name, ok = QInputDialog.getText(self, "Копия профиля", "Имя нового персонажа")
        if ok and name.strip() and not set(name) & set("[]"):
            self.save_profile(copy_name=name.strip())

    def toggle_favorite(self):
        if self.active not in self.profiles:
            self.status.setText("Сначала сохраните профиль.")
            return
        index = self.profiles.index(self.active)
        self.active = self.profiles[index] = replace(
            self.active, favorite=not self.active.favorite
        )
        self.persist()

    def remove_profile(self):
        if self.active not in self.profiles or len(self.profiles) == 1:
            self.status.setText(
                "Выберите сохранённый профиль. В библиотеке должен остаться хотя бы один голос."
            )
            return
        if (
            QMessageBox.question(
                self,
                "Удалить профиль",
                f"Удалить «{self.active.name}»? Записи останутся.",
            )
            == QMessageBox.Yes
        ):
            self.profiles.remove(self.active)
            self.show_profile(self.profiles[0])
            self.persist()

    def set_busy(self, busy):
        self.dialogue_button.setEnabled(not busy)
        self.takes.setEnabled(not busy)
        self.bin_button.setEnabled(not busy and any(self.trash.glob("*/*/*.wav")))
        self.take_actions()
        engine = self.backend.currentData()
        if engine == "silero":
            ready = (
                interpreter(self.root).is_file()
                and (self.root / "v5_cis_base.pt").is_file()
            )
            label = "Silero CIS Base · CPU"
        else:
            spec = QWEN[engine]
            ready = (
                interpreter(self.root, True).is_file()
                and (self.root / spec["folder"] / ".ready").is_file()
            )
            label = f"Qwen {spec['folder']} · NVIDIA · от {spec['free_mib'] // 1024} ГБ свободно"
        self.engine.setText(label + (" · локально" if ready else " · не установлен"))
        self.install.setEnabled(not busy)
        self.install.setText("Переустановить…" if ready else "Установить движок…")
        self.render.setEnabled(ready and not busy)
        self.preview.setEnabled(ready and not busy)
        self.example_button.setEnabled(not busy)
        self.cancel.setEnabled(busy and not self.installing)

    def setup(self):
        engine = self.backend.currentData()
        if engine in QWEN and not shutil.which("nvidia-smi"):
            self.status.setText(
                "Не найдена утилита драйвера NVIDIA. Для работы без CUDA выберите Silero на CPU."
            )
            return
        uv = shutil.which("uv")
        exe = uv or shutil.which("python3.12") or shutil.which("py")
        if not exe:
            self.status.setText(
                "Для установки нужен uv или Python 3.12. После установки перезапустите редактор."
            )
            return
        if (
            QMessageBox.question(
                self,
                "Установка движка",
                (
                    "Загрузить модель Silero CIS Base и PyTorch CPU? Понадобится около 2 ГБ на диске."
                    if engine == "silero"
                    else f"Загрузить Qwen {QWEN[engine]['folder']} и PyTorch CUDA? Нужны видеокарта NVIDIA, актуальный драйвер и около 20 ГБ на диске. Загрузка может занять длительное время."
                )
                + "\nПосле установки синтез работает без сети.\n"
                + str(self.root),
            )
            != QMessageBox.Yes
        ):
            return
        cmd = (
            ["run", "--no-project", "--python", "3.12", "python"]
            if uv
            else ["-3.12"]
            if Path(exe).stem == "py"
            else []
        )
        self.status.setText(
            "Идёт установка движка. Загрузка может занять несколько минут…"
        )
        self.run(
            exe,
            cmd
            + ["-I", "-X", "utf8", str(SCRIPTS / "setup.py"), str(self.root), engine],
            True,
        )

    def script_tasks(self, source):
        # Explicit roles can be rendered while the new character form is empty.
        if not self.name.text().strip() and all(
            line.lstrip().startswith("[")
            for line in source.splitlines()
            if line.strip()
        ):
            default = self.profiles[0]
        else:
            default = self.current_voice()
        return dialogue(source, default, self.profiles, self.common)

    def open_dialogue(self, checked=False, *, selected=False, workspace=False):
        from ui.voice_dialogue import DialogueDialog

        if self.proc:
            self.status.setText("Дождитесь завершения текущей операции студии.")
            return
        self.player.stop()
        self.sample_player.stop()
        paths = []
        try:
            if workspace:
                tasks = []
            elif selected:
                items = sorted(self.takes.selectedItems(), key=self.takes.row)
                if not items:
                    return
                tasks = []
                for item in items:
                    name, data = item.data(KEY)
                    paths.append(Path(name))
                    tasks.append(data)
            else:
                tasks = self.script_tasks(self.script.toPlainText())
            dialog = DialogueDialog(self, tasks, paths, workspace=workspace)
        except (ValueError, OSError, EOFError, wave.Error) as exc:
            self.status.setText(str(exc))
            return
        dialog.exec()
        dialog.deleteLater()
        if getattr(self, "goto_trigger", False):
            self.goto_trigger = False
            self.parent()._open_trigger_editor()

    def generate(self, *, audition=False, pending=None, expected=None):
        self.expected = expected
        try:
            source = self.script.toPlainText()
            if audition:
                source = (
                    self.script.textCursor().block().text().strip()
                    or "Мы готовы отправиться в путь."
                )
            self.tasks = pending or self.script_tasks(source)
            exe, self.tasks = plan_batch(
                self.root,
                self.tasks,
                1 if audition or pending else self.variants.value(),
            )
            for task in self.tasks:
                task["reuse"] = not expected and self.reuse.isChecked()
            self.audition = audition
            self.player.stop()
            self.sample_player.stop()
            if audition:
                self.sample_player.setSource(QUrl())
                self.batch = Path(self.preview_dir.name)
            else:
                self.batch = self.root / "takes" / batch_name()
                self.batch.mkdir(parents=True)
        except (ValueError, OSError) as exc:
            self.status.setText(str(exc))
            return
        self.settings.setValue("studio/draft", self.script.toPlainText())
        self.status.setText(f"Подготовка синтеза · реплик {len(self.tasks)}")
        self.run(
            str(exe),
            [
                "-I",
                "-X",
                "utf8",
                str(SCRIPTS / "worker.py"),
                str(self.root),
                str(self.batch),
            ],
            False,
        )

    installing = False

    def run(self, exe, args, install):
        self.installing = install
        if install:
            self.audition = False
        self.cancelled = False
        self.failures = []
        self.count = self.cached = 0
        self.completed_indices = []
        self.set_busy(True)
        proc = self.proc = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        for key in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV", "LD_LIBRARY_PATH"):
            env.remove(key)
        if not install and self.eco.isChecked():
            env.insert("WC3_VOICE_ECO", "1")
        proc.setProcessEnvironment(env)
        proc.readyReadStandardOutput.connect(self.read_output)
        proc.finished.connect(self.finished_job)
        proc.errorOccurred.connect(self.process_error)
        proc.start(exe, args)
        if not install:
            proc.write(json.dumps(self.tasks).encode())
        proc.closeWriteChannel()

    def process_error(self, error):
        if error == QProcess.FailedToStart:
            self.failures.append(self.proc.errorString())
            self.finished_job(1)

    def read_output(self):
        while self.proc and self.proc.canReadLine():
            raw = bytes(self.proc.readLine())
            if self.installing and raw.startswith(b"STAGE "):
                self.status.setText(raw[6:].decode("utf8", "replace").strip())
            if self.installing or not raw.startswith(b"{"):
                continue
            try:
                msg = json.loads(raw)
                i = msg["index"]
                if "error" in msg:
                    self.failures.append(f"Строка {i + 1}. {msg['error']}")
                    continue
                self.cached += int(msg.get("cached", False))
                data = dict(self.tasks[i], seconds=msg["seconds"])
                if self.audition:
                    self.count += 1
                    continue
                meta = self.batch / f"{i}.json"
                meta.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
                position = sum(index < i for index in self.completed_indices)
                self.completed_indices.append(i)
                self.add_take(meta, data, position)
                self.count += 1
                self.status.setText(f"Готово {self.count} из {len(self.tasks)}")
            except (OSError, IndexError, KeyError, ValueError) as exc:
                self.failures.append(str(exc))

    def finished_job(self, code, *_):
        if self.proc is None:
            return
        self.read_output()
        error = (
            bytes(self.proc.readAllStandardError()).decode("utf8", "replace").strip()
        )
        self.proc.deleteLater()
        self.proc = None
        self.set_busy(False)
        if self.count and not self.audition:
            self.takes.setCurrentRow(0, QItemSelectionModel.ClearAndSelect)
        if self.cancelled:
            message = "Генерация остановлена. Готовые записи сохранены."
        elif code or self.failures:
            detail = self.failures[0] if self.failures else error[-350:]
            message = f"Готово {self.count}. Ошибка. {detail}"
        elif self.audition and self.count:
            self.sample_player.setSource(QUrl.fromLocalFile(str(self.batch / "0.wav")))
            self.sample_player.play()
            message = f"Проба · {self.tasks[0]['role']} · {self.tasks[0]['text']}"
            if self.expected:
                actual = hashlib.sha256((self.batch / "0.wav").read_bytes()).hexdigest()
                result = (
                    "WAV совпал побайтно"
                    if actual == self.expected
                    else "WAV отличается. Образец и настройки совпали, результат может зависеть от GPU и версий библиотек."
                )
                message = f"{self.tasks[0]['role']} · {result}"
        elif self.installing:
            message = "Движок установлен. Можно работать без интернета."
        else:
            message = f"Готово дублей — {self.count}. Использовано готовых записей — {self.cached}."
        self.status.setText(message)

    def stop_job(self):
        if self.proc and not self.installing:
            self.cancelled = True
            self.proc.kill()

    def reject(self):
        if self.proc:
            self.status.setText(
                "Дождитесь установки."
                if self.installing
                else "Дождитесь окончания синтеза или нажмите «Отменить»."
            )
            return
        self.settings.setValue("studio/draft", self.script.toPlainText())
        self.player.stop()
        self.sample_player.stop()
        super().reject()

    def add_take(self, meta, data, position=0):
        path = meta.with_suffix(".wav")
        if not path.is_file():
            return
        variant = (
            f" №{data.get('seed') or 1}"
            if data.get("engine") in ("design", "clone")
            else ""
        )
        if data.get("edit"):
            variant += " · " + data["edit"]
        item = QListWidgetItem(
            icon("message"),
            f"{data['seconds']:.1f} с   ·   {data['role']}{variant}   ·   {data.get('original', data['text'])[:52]}",
        )
        item.setData(KEY, (str(path), data))
        item.setToolTip(data["text"])
        self.takes.insertItem(position, item)

    def load_take(self, item, *_):
        self.player.stop()
        self.path = None
        self.player.setSource(QUrl())
        self.waveform.clear()
        self.clock.setText("0.0 / 0.0 с")
        self.detail.setText("")
        self.use_variant.hide()
        if item:
            name, data = item.data(KEY)
            try:
                self.waveform.load(name)
                self.path = Path(name)
                self.use_variant.setVisible(data.get("engine") in ("design", "clone"))
                self.player.setSource(QUrl.fromLocalFile(name))
                self.detail.setText(
                    f"{data['role']}  ·  {EMOTIONS.get(data.get('emotion', 'neutral'), '')}  ·  {EFFECTS.get(data['effect'], '')}\n"
                    f"{SPEAKERS.get(data['speaker'], data['speaker'])}  ·  {data['speed']} %\n\n{data['text'][:160]}"
                )
            except (OSError, ValueError, wave.Error, EOFError) as exc:
                self.status.setText(f"Не удалось открыть запись. {exc}")
        self.take_actions()
        self.export.setEnabled(bool(self.path))
        self.play.setEnabled(bool(self.path))
        self.add.setEnabled(bool(self.add_to_map and self.path))
        self.response.setEnabled(bool(self.apply_assets and self.path))

    def reuse_text(self):
        if self.takes.currentItem():
            _, data = self.takes.currentItem().data(KEY)
            tail=" {пауза "+f"{data['pause_ms']/1000:g}"+"}" if "pause_ms" in data else ""
            self.script.appendPlainText(data.get("original", data["text"])+tail)

    def play_pause(self):
        self.sample_player.stop()
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
        else:
            if self.waveform.span:
                a, b = self.waveform.span
                if (
                    not round(a * 1000 / RATE)
                    <= self.player.position()
                    < round(b * 1000 / RATE)
                ):
                    self.player.setPosition(round(a * 1000 / RATE))
            self.player.play()

    def play_state(self, state):
        playing = state == QMediaPlayer.PlayingState
        self.play.setText("Пауза" if playing else "Слушать")
        self.play.setIcon(icon("pause" if playing else "play"))

    def update_clock(self, *_):
        if (
            self.waveform.span
            and self.player.playbackState() == QMediaPlayer.PlayingState
        ):
            start, end = self.waveform.span
            if self.player.position() >= round(end * 1000 / RATE):
                self.player.pause()
                self.player.setPosition(round(start * 1000 / RATE))
        self.clock.setText(
            f"{self.player.position() / 1000:.1f} / {self.player.duration() / 1000:.1f} с"
        )

    def export_wav(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Сохранить дубль", "Voice.wav", "Аудио (*.wav)"
        )
        if path:
            try:
                shutil.copyfile(self.path, path)
                self.status.setText(f"Сохранено в {path}")
            except OSError as exc:
                self.status.setText(str(exc))

    def assign_response(self):
        from ui.voice_binding import ResponseDialog

        dialog = ResponseDialog(self)
        dialog.exec()
        dialog.deleteLater()

    def insert(self):
        try:
            target = self.add_to_map(self.path)
            self.status.setText(f"Добавлено в карту · {target} · сохраните карту")
        except (OSError, ValueError, RuntimeError, wave.Error) as exc:
            self.status.setText(str(exc))

    def take_actions(self):
        idle = self.takes.isEnabledTo(self)
        count = len(self.takes.selectedItems())
        self.assemble.setEnabled(idle and count > 0)
        self.remove.setEnabled(idle and count > 0)
        self.remove.setText(f"Удалить ({count})" if count > 1 else "Удалить")
        self.compare.setEnabled(idle and count == 2)
        self.compare.setText("Сравнить A/B" if count == 2 else "Сравнить")
        valid = idle and bool(self.path)
        span = self.waveform.span
        self.trim.setEnabled(valid and bool(span))
        self.tools_button.setEnabled(valid)
        self.selection.setText(
            f"{span[0] / RATE:.2f} – {span[1] / RATE:.2f} с"
            if span
            else "Выделите участок мышью"
            if valid
            else ""
        )
        for op, action in self.edit_actions.items():
            action.setEnabled(
                (op in ("norm", "copy") or bool(span))
                and (op != "replace" or self.clip is not None)
            )
        item = self.takes.currentItem()
        self.original.setEnabled(bool(item and item.data(KEY)[1].get("source")))

    def compare_takes(self):
        items = self.takes.selectedItems()
        if len(items) != 2:
            return
        other = items[1] if items[0] is self.takes.currentItem() else items[0]

        self.takes.setCurrentItem(other, QItemSelectionModel.NoUpdate)
        if self.path:
            self.sample_player.stop()
            self.player.play()
            self.status.setText(
                "Слушаете "
                + ("A" if items[0] is other else "B")
                + " · Нажмите «Сравнить» для переключения."
            )

    def edit_take(self, operation):
        if not self.path:
            return
        try:
            span = self.waveform.span
            if operation == "copy":
                self.clip = read_pcm(self.path)[
                    slice(*span) if span else slice(None)
                ].copy()
                self.status.setText(
                    f"Скопировано {len(self.clip) / RATE:.2f} с. Выделите место замены и откройте «Монтаж»."
                )
                self.take_actions()
                return
            meta, updated = save_edit(
                self.path,
                self.takes.currentItem().data(KEY)[1],
                operation,
                span,
                self.clip,
            )
            self.add_take(meta, updated)
            self.takes.setCurrentRow(0, QItemSelectionModel.ClearAndSelect)
            self.status.setText(
                "Сохранён новый дубль. Для сравнения выделите две записи с Ctrl."
            )
        except (OSError, ValueError, EOFError, wave.Error) as exc:
            self.status.setText(f"Ошибка монтажа. {exc}")

    def select_original(self):
        source = self.takes.currentItem().data(KEY)[1].get("source")
        for i in range(self.takes.count()):
            path = Path(self.takes.item(i).data(KEY)[0])
            if path.relative_to(self.root / "takes").as_posix() == source:
                self.takes.setCurrentRow(i, QItemSelectionModel.ClearAndSelect)
                return
        self.status.setText("Оригинала нет в списке. Проверьте корзину студии.")

    def delete_takes(self):
        items = self.takes.selectedItems()
        if not items or not self.takes.isEnabled():
            return
        row = min(self.takes.row(item) for item in items)
        self.load_take(None)
        try:
            move_takes(
                [Path(item.data(KEY)[0]) for item in items],
                self.root / "takes",
                self.trash / batch_name(),
            )
        except (OSError, ValueError) as exc:
            self.load_take(self.takes.currentItem())
            self.status.setText(f"Не удалось удалить дубли. {exc}")
            return
        self.takes.blockSignals(True)
        try:
            for item in items:
                self.takes.takeItem(self.takes.row(item))
            self.takes.setCurrentRow(
                min(row, self.takes.count() - 1), QItemSelectionModel.ClearAndSelect
            )
        finally:
            self.takes.blockSignals(False)
        self.load_take(self.takes.currentItem())
        self.bin_button.setEnabled(True)
        self.status.setText(
            f"В корзину перемещено дублей — {len(items)}. Вернуть их можно через «Корзина»."
        )

    def restore_takes(self):
        groups = sorted({p.parent.parent for p in self.trash.glob("*/*/*.wav")})
        if not groups:
            return
        batch = groups[-1]
        paths = sorted(batch.glob("*/*.wav"), key=history_key)
        try:
            records = [
                json.loads(p.with_suffix(".json").read_text(encoding="utf8"))
                for p in paths
            ]
            library = self.root / "takes"
            move_takes(paths, batch, library)
            for p, data in zip(paths, records, strict=True):
                self.add_take(library / p.relative_to(batch).with_suffix(".json"), data)
            self.takes.setCurrentRow(0, QItemSelectionModel.ClearAndSelect)
            self.bin_button.setEnabled(len(groups) > 1)
            self.status.setText(f"Восстановлено дублей — {len(paths)}.")
        except (ValueError, TypeError, KeyError, OSError) as exc:
            self.status.setText(f"Не удалось восстановить записи. {exc}")

    def empty_trash(self):
        if (
            QMessageBox.question(
                self,
                "Очистить корзину?",
                "Удалить все дубли из корзины студии без возможности восстановления?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return
        try:
            shutil.rmtree(self.trash)
            self.bin_button.setEnabled(False)
            self.status.setText("Корзина студии пуста.")
        except OSError as exc:
            self.status.setText(f"Не удалось очистить корзину. {exc}")
