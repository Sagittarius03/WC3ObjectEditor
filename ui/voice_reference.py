"""Select and audition a private speech sample before attaching it to a role."""

from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, QUrl, Signal
from PySide6.QtMultimedia import (
    QAudioDecoder,
    QAudioFormat,
    QAudioInput,
    QAudioOutput,
    QMediaCaptureSession,
    QMediaDevices,
    QMediaFormat,
    QMediaPlayer,
    QMediaRecorder,
)
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from core.unit_voices import race_label, unit_catalogue
from core.voice_reference import (
    MAX_SECONDS,
    MAX_UNIT_SECONDS,
    RATE,
    auto_sample,
    extract_clips,
    game_pcm,
    prepare_sample,
    recommended_indices,
    store_sample,
)
from ui.object_list_picker import _ObjectTreeItem
from ui.trigger_icons import icon
from utils.i18n import language
from utils.settings import AppSettings


def _game_index():
    return "index", unit_catalogue(AppSettings().discovered_game_mpqs(), language())


class Result(QObject):
    done = Signal(object, str)


class ArchiveJob(QRunnable):
    def __init__(self, work):
        super().__init__()
        self.work = work
        self.result = Result()

    def run(self):
        try:
            data = self.work()
        except Exception as exc:  # noqa: BLE001 - MPQ readers expose different errors
            self.result.done.emit(None, str(exc))
        else:
            self.result.done.emit(data, "")


class UnitTreeMixin:
    def build_tree(self, parent, left):
        self.icons = getattr(parent, "game_icons", None)
        self.units = {}
        self.groups = {}
        self.lang = language()
        title = QLabel("Warcraft III  ·  Юниты")
        title.setStyleSheet("font-weight:600;font-size:15px")
        left.addWidget(title)
        self.search = QLineEdit(placeholderText="Имя персонажа или код юнита…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter)
        left.addWidget(self.search)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Персонаж", "Реплик"])
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tree.setIconSize(QSize(27, 27))
        self.tree.setUniformRowHeights(True)
        self.tree.setStyleSheet("QTreeWidget::item {min-height:31px; padding:1px 3px}")
        self.tree.currentItemChanged.connect(self.select_unit)
        if self.icons:
            self.icons.signals.loaded.connect(self.redraw_icons)
        left.addWidget(self.tree, 1)

    def redraw_icons(self, *_):
        self.tree.viewport().update()

    def filter(self, text):
        query = text.strip().casefold()
        for folder in self.groups.values():
            visible = 0
            for i in range(folder.childCount()):
                item = folder.child(i)
                hide = query not in item.toolTip(0).casefold()
                item.setHidden(hide)
                visible += int(not hide)
                if hide and self.tree.currentItem() is item:
                    self.tree.setCurrentItem(None)
            folder.setHidden(not visible)
            if query:
                folder.setExpanded(bool(visible))

    def populate(self, data):
        self.tree.clear()
        self.units = {u.rawcode: u for u in data}
        self.groups = {}
        for u in data:
            if u.race not in self.groups:
                folder = QTreeWidgetItem(self.tree, [race_label(u.race, self.lang)])
                folder.setIcon(0, icon("folder"))
                self.groups[u.race] = folder
            folder = self.groups[u.race]
            cols = [u.label, str(len(u.clips))]
            if self.icons and u.art:
                item = _ObjectTreeItem(folder, cols, u.art, self.icons)
            else:
                item = QTreeWidgetItem(folder, cols)
                item.setIcon(0, icon("unit"))
            item.setData(0, Qt.UserRole, u.rawcode)
            item.setTextAlignment(1, Qt.AlignCenter)
            item.setToolTip(
                0, f"{u.label} · {u.rawcode} · {u.sound} · {folder.text(0)}"
            )
        if self.groups:
            next(iter(self.groups.values())).setExpanded(True)
        self.filter(self.search.text())
        self.index_status.setText(
            f"Юнитов с репликами — {len(data)}"
            if data
            else "Укажите папку игры с классическими MPQ в настройках."
        )


class ReferenceDialog(UnitTreeMixin, QDialog):
    def __init__(self, parent, root, take=None):
        super().__init__(parent)
        self.setWindowTitle("Образец голоса")
        self.resize(880, 630)
        self.root = root
        self.take = take
        self.temp = TemporaryDirectory(ignore_cleanup_errors=True)
        self.folder = Path(self.temp.name)
        self.auto_sound = ""
        self.payload = None
        self.busy = False
        self.decoder = None
        self.recording = False
        self.recorder = None
        self.player = QMediaPlayer(self)
        self.output = QAudioOutput(self)
        self.player.setAudioOutput(self.output)
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        layout.addLayout(row, 1)
        left = QVBoxLayout()
        right = QVBoxLayout()
        row.addLayout(left, 1)
        row.addLayout(right, 1)
        self.actions = []

        def add(box, text, callback):
            btn = QPushButton(text)
            btn.setAutoDefault(False)
            btn.clicked.connect(callback)
            self.actions.append(btn)
            box.addWidget(btn)
            return btn

        self.build_tree(parent, left)
        self.tree.itemDoubleClicked.connect(self.choose_game)
        self.group = QComboBox()
        self.group.setToolTip(
            "Автоподбор выбирает близкие по звучанию записи и применяет рекомендуемые настройки Qwen. Ручные группы сохраняют ваши настройки."
        )
        self.group.currentIndexChanged.connect(self.group_changed)
        left.addWidget(self.group)
        self.custom = add(left, "Выбрать отдельные реплики", self.toggle_lines)
        self.custom.setCheckable(True)
        self.lines = QListWidget()
        self.lines.setMaximumHeight(144)
        self.lines.hide()
        left.addWidget(self.lines)
        self.use_unit = add(left, "Взять все реплики", self.choose_game)
        self.use_unit.setStyleSheet(
            "QPushButton:enabled {background:#1766ad;color:white;font-weight:bold}"
        )
        self.index_status = QLabel("Читаю список юнитов…")
        self.index_status.setWordWrap(True)
        left.addWidget(self.index_status)
        right.addWidget(QLabel("Другие источники"))
        add(right, "Открыть аудиофайл…", self.choose_file)
        self.take_button = add(right, "Взять текущий дубль", self.choose_take)
        self.mic = add(right, "Записать с микрофона", self.microphone)
        self.info = QLabel(
            "Лучше всего подходят 3–10 секунд чистой речи одного персонажа без музыки и эффектов."
        )
        self.info.setWordWrap(True)
        self.info.setMinimumHeight(3 * self.info.fontMetrics().lineSpacing())
        self.info.setTextFormat(Qt.PlainText)
        right.addWidget(self.info)
        self.play = add(right, "Прослушать образец", self.listen)
        self.transcript = QPlainTextEdit()
        self.transcript.setPlaceholderText(
            "Точный текст записи улучшает сходство. Если слова неизвестны, оставьте поле пустым."
        )
        right.addWidget(self.transcript, 1)
        self.status = QLabel("Образец хранится на этом компьютере отдельно от карты.")
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        buttons.addStretch()
        self.apply = add(buttons, "Закрепить образец", self.confirm)
        cancel = QPushButton("Отмена")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.long_sample = False
        self.update_actions()
        self.run_job(_game_index)

    def update_actions(self):
        for btn in self.actions:
            btn.setEnabled(not self.busy)
        self.mic.setEnabled(self.recording or not self.busy)
        self.take_button.setEnabled(not self.busy and bool(self.take))
        self.play.setEnabled(not self.busy and bool(self.payload))
        self.apply.setEnabled(self.play.isEnabled())
        self.use_unit.setEnabled(not self.busy and bool(self.lines.count()))
        self.custom.setEnabled(not self.busy and bool(self.lines.count()))
        self.group.setEnabled(not self.busy and self.group.count() > 1)
        self.search.setEnabled(not self.busy)
        self.tree.setEnabled(not self.busy)
        self.lines.setEnabled(not self.busy)
        self.transcript.setReadOnly(self.busy or self.long_sample)

    def working(self, text):
        self.player.stop()
        self.busy = True
        self.update_actions()
        self.status.setText(text)

    def finish(self, text):
        self.busy = False
        self.status.setText(text)
        self.update_actions()

    def run_job(self, work):
        job = ArchiveJob(work)
        job.result.done.connect(self.completed, Qt.QueuedConnection)
        if work is _game_index:
            self.index_job = job
        else:
            self.job = job
        QThreadPool.globalInstance().start(job)

    def group_changed(self, *_):
        selected = set(self.group.currentData() or [])
        for i in range(self.lines.count()):
            self.lines.item(i).setCheckState(
                Qt.Checked if i in selected else Qt.Unchecked
            )
        self.toggle_lines()

    def toggle_lines(self):
        self.lines.setVisible(self.custom.isChecked())
        self.use_unit.setText(
            "Взять отмеченные реплики"
            if self.custom.isChecked()
            else "Подобрать голос"
            if self.group.currentIndex() <= 0
            else "Взять все реплики"
            if self.group.currentIndex() == 1
            else "Взять группу реплик"
        )

    def select_unit(self, item, *_):
        self.lines.clear()
        unit = self.units.get(item.data(0, Qt.UserRole)) if item else None
        if unit:
            for _, name, _ in unit.clips:
                line = QListWidgetItem(name.split(chr(92))[-1], self.lines)
                line.setCheckState(Qt.Checked)
        self.group.blockSignals(True)
        self.group.clear()
        if unit:
            self.group.addItem("Автоподбор · рекомендуется", recommended_indices(unit))
            self.group.addItem(
                f"Все реплики · {len(unit.clips)}", list(range(len(unit.clips)))
            )
            for label, actions in (
                ("Обычные ответы", {"what", "yes", "ready", "move"}),
                ("Боевые команды", {"yesattack", "warcry", "attack"}),
                ("Особые фразы", {"pissed"}),
            ):
                indices = [
                    i
                    for i, (act, _, _) in enumerate(unit.clips)
                    if act.casefold() in actions
                ]
                if indices:
                    self.group.addItem(f"{label} · {len(indices)}", indices)
        self.group.blockSignals(False)
        self.group_changed()
        self.update_actions()

    def completed(self, result, error):
        if error or result is None:
            if self.sender() is self.index_job.result:
                self.index_status.setText(error or "Не удалось открыть архив.")
            else:
                self.finish(error or "Не удалось прочитать реплики.")
            return
        kind, data = result
        if kind == "index":
            self.populate(data)
        else:
            self.decode(data, kind, unit=True, auto_sound=self.request_sound)

    def choose_game(self, *_):
        item = self.tree.currentItem()
        unit = self.units.get(item.data(0, Qt.UserRole)) if item else None
        if self.busy or not unit:
            return
        indices = self.group.currentData()
        if self.custom.isChecked():
            indices = [
                i
                for i in range(self.lines.count())
                if self.lines.item(i).checkState() == Qt.Checked
            ]
        self.request_sound = (
            unit.sound
            if self.group.currentIndex() == 0 and not self.custom.isChecked()
            else ""
        )
        rows = [unit.clips[i] for i in indices]
        group = (
            ""
            if self.custom.isChecked() or self.group.currentIndex() == 1
            else " · " + self.group.currentText().split(" · ")[0]
        )
        if not rows:
            self.status.setText("Отметьте хотя бы одну реплику.")
            return
        self.working(f"Подготовка реплик · {unit.label} · {len(rows)}")
        temp = self.temp

        def read():
            directory = Path(temp.name) / uuid4().hex
            return f"{unit.label}{group} · реплик {len(rows)}", extract_clips(
                rows, directory
            )

        self.run_job(read)

    def choose_file(self):
        name, _ = QFileDialog.getOpenFileName(
            self, "Открыть образец", "", "Аудио (*.wav *.mp3 *.flac *.ogg *.m4a)"
        )
        if name:
            self.decode([Path(name)], Path(name).name)

    def choose_take(self):
        path, text = self.take
        self.decode([path], "Дубль · " + text[:36], text.replace("+", ""))

    def microphone(self):
        if self.recording:
            self.recorder.stop()
            return
        if QMediaDevices.defaultAudioInput().isNull():
            self.status.setText("Нет доступного микрофона.")
            return
        if not self.recorder:
            self.session = QMediaCaptureSession(self)
            self.audio = QAudioInput(self)
            self.session.setAudioInput(self.audio)
            self.recorder = QMediaRecorder(self)
            self.session.setRecorder(self.recorder)
            self.recorder.setMediaFormat(QMediaFormat(QMediaFormat.Wave))
            self.recorder.durationChanged.connect(self.duration)
            self.recorder.recorderStateChanged.connect(self.record_state)
            self.recorder.errorOccurred.connect(self.record_error)
        self.micfile = self.folder / (uuid4().hex + ".wav")
        self.recorder.setOutputLocation(QUrl.fromLocalFile(str(self.micfile)))
        self.recording = True
        self.mic.setText("Остановить запись")
        self.working("Идёт запись…")
        self.recorder.record()

    def duration(self, ms):
        if self.recording:
            self.status.setText(f"Запись · {ms / 1000:.1f} с")
            if ms >= 24000:
                self.recorder.stop()

    def record_error(self, _, message):
        self.recording = False
        self.mic.setText("Записать с микрофона")
        self.finish(message)

    def record_state(self, state):
        if self.recording and state == QMediaRecorder.StoppedState:
            self.recording = False
            self.mic.setText("Записать с микрофона")
            self.decode([self.micfile], "Микрофон")

    def decode(self, paths, name, text="", *, unit=False, auto_sound=""):
        self.auto_sound = auto_sound
        self.unit_recording = unit
        self.long_sample = False
        self.working("Подготовка образца…")
        self.payload = None
        self.info.setText("Подготовка образца…")
        self.transcript.clear()
        self.queue = list(paths)
        self.pending_name = name
        self.pending_text = text
        self.clip_count = len(self.queue)
        self.parts = []
        self.next_clip()

    def next_clip(self):
        if self.auto_sound:
            try:
                while self.queue:
                    pcm = game_pcm(self.queue[0])
                    if pcm is None:
                        break
                    self.parts.append(pcm)
                    self.queue.pop(0)
                    if sum(map(len, self.parts)) > MAX_UNIT_SECONDS * RATE * 2:
                        raise ValueError("Образец длиннее пяти минут.")
            except (ValueError, OSError) as exc:
                self.finish(str(exc))
                return
        if not self.queue:
            try:
                if self.auto_sound:
                    payload, seconds, hint, self.pending_text = auto_sample(
                        self.parts, self.auto_sound
                    )
                    self.pending_name = self.pending_name.split(" · реплик")[0]
                else:
                    payload, seconds, hint = prepare_sample(
                        self.parts, unit=self.unit_recording
                    )
                path = self.folder / (uuid4().hex + ".wav")
                path.write_bytes(payload)
            except (ValueError, OSError) as exc:
                self.finish(str(exc))
                return
            self.payload = payload
            self.label = self.pending_name
            self.player.setSource(QUrl.fromLocalFile(str(path)))
            self.info.setText(f"{self.label} · {seconds:.1f} с\n{hint}".rstrip())
            self.long_sample = seconds > MAX_SECONDS
            self.transcript.setPlaceholderText(
                "Для длинной записи тембр собирается из всех фрагментов. Расшифровка не требуется."
                if self.long_sample
                else "Точный текст записи улучшает сходство. Если слова неизвестны, оставьте поле пустым."
            )
            self.transcript.setPlainText(self.pending_text)
            self.finish(
                "Профиль найден. При закреплении будут применены вариант 1, нейтральная подача и чистый звук без подстройки тембра."
                if self.auto_sound and self.pending_text
                else "Подобраны близкие по тембру реплики. Можно закрепить образец без расшифровки."
                if self.auto_sound
                else "Проверьте звучание и закрепите образец."
                if self.long_sample
                else "Проверьте запись и укажите произнесённый текст, если он известен."
            )
            return
        if self.unit_recording:
            self.status.setText(
                f"{self.pending_name} · Подготовка {len(self.parts) + 1} из {self.clip_count}"
            )
        self.parts.append(bytearray())
        self.decoder = QAudioDecoder(self)
        fmt = QAudioFormat()
        fmt.setSampleRate(RATE)
        fmt.setChannelCount(1)
        fmt.setSampleFormat(QAudioFormat.Int16)
        self.decoder.setAudioFormat(fmt)
        self.decoder.setSource(QUrl.fromLocalFile(str(self.queue.pop(0))))
        self.decoder.bufferReady.connect(self.buffer)
        self.decoder.finished.connect(self.decoded)
        self.decoder.error.connect(self.decode_error)
        self.decoder.start()

    def buffer(self):
        chunk = self.decoder.read()
        fmt = chunk.format()
        if (fmt.sampleRate(), fmt.channelCount(), fmt.sampleFormat()) != (
            RATE,
            1,
            QAudioFormat.Int16,
        ):
            self.decode_error(message="Не удалось преобразовать запись в моно 24 кГц.")
            return
        self.parts[-1].extend(bytes(chunk.data()))
        limit = MAX_UNIT_SECONDS if self.unit_recording else MAX_SECONDS
        if sum(map(len, self.parts)) > RATE * 2 * limit:
            self.decode_error(message=f"Выберите запись до {limit} секунд.")

    def decode_error(self, *_, message=""):
        decoder = self.decoder
        self.decoder = None
        decoder.stop()
        decoder.deleteLater()
        self.finish(message or decoder.errorString() or "Не удалось прочитать запись.")

    def decoded(self):
        self.decoder.deleteLater()
        self.decoder = None
        self.next_clip()

    def listen(self):
        self.player.setPosition(0)
        self.player.play()

    def confirm(self):
        if not self.payload:
            return
        try:
            self.key = store_sample(self.root, self.payload)
        except OSError as exc:
            self.status.setText(str(exc))
            return
        self.accept()

    def done(self, code):
        self.player.stop()
        self.player.setSource(QUrl())
        if self.recording:
            self.recording = False
            self.recorder.stop()
        if self.decoder is not None:
            self.decoder.stop()
        super().done(code)
