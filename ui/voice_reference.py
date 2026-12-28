"""Select and audition a private speech sample before attaching it to a role."""

from functools import lru_cache
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from uuid import uuid4

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QUrl, Signal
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
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from core.voice_reference import (
    MAX_SECONDS,
    RATE,
    extract_clips,
    game_clips,
    prepare_sample,
    store_sample,
)
from utils.settings import AppSettings


@lru_cache(maxsize=1)
def _catalogue(files):
    return game_clips([name for name, _ in files])


def _game_index():
    files = AppSettings().discovered_game_mpqs()
    return "index", _catalogue(
        tuple((name, Path(name).stat().st_mtime_ns) for name in files)
    )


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


class ReferenceDialog(QDialog):
    def __init__(self, parent, root, take=None):
        super().__init__(parent)
        self.setWindowTitle("Образец голоса")
        self.resize(810, 510)
        self.root = root
        self.take = take
        self.temp = TemporaryDirectory(ignore_cleanup_errors=True)
        self.folder = Path(self.temp.name)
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

        self.scan = add(left, "Найти голоса Warcraft III", self.catalogue)
        self.search = QLineEdit(placeholderText="Юнит или реплика, например Footman")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter)
        left.addWidget(self.search)
        self.lines = QListWidget()
        self.lines.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.lines.itemDoubleClicked.connect(self.choose_game)
        left.addWidget(self.lines, 1)
        tip = QLabel(
            "Выберите до шести фраз одного юнита с Ctrl или Shift. Порядок фраз — сверху вниз."
        )
        tip.setWordWrap(True)
        left.addWidget(tip)
        add(left, "Взять выбранные реплики", self.choose_game)
        add(right, "Открыть аудиофайл…", self.choose_file)
        self.take_button = add(right, "Взять текущий дубль", self.choose_take)
        self.mic = add(right, "Записать с микрофона", self.microphone)
        self.info = QLabel(
            "Лучше всего подходят 3–10 секунд чистой речи одного персонажа без музыки и эффектов."
        )
        self.info.setWordWrap(True)
        self.info.setTextFormat(Qt.PlainText)
        right.addWidget(self.info)
        self.play = add(right, "Прослушать образец", self.listen)
        self.transcript = QPlainTextEdit()
        self.transcript.setPlaceholderText(
            "Точный текст записи улучшает сходство. Если слова неизвестны, оставьте поле пустым."
        )
        right.addWidget(self.transcript, 1)
        self.consent = QCheckBox("У меня есть разрешение на использование голоса")
        self.consent.toggled.connect(self.update_actions)
        right.addWidget(self.consent)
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
        self.update_actions()

    def update_actions(self):
        for btn in self.actions:
            btn.setEnabled(not self.busy)
        self.mic.setEnabled(self.recording or not self.busy)
        self.take_button.setEnabled(not self.busy and bool(self.take))
        self.play.setEnabled(not self.busy and bool(self.payload))
        self.apply.setEnabled(self.play.isEnabled() and self.consent.isChecked())
        self.transcript.setReadOnly(self.busy)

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
        self.job = job
        QThreadPool.globalInstance().start(job)

    def catalogue(self):
        self.working("Ищу реплики в локальных MPQ…")
        self.run_job(_game_index)

    def filter(self, text):
        for i in range(self.lines.count()):
            item = self.lines.item(i)
            hidden = text.strip().casefold() not in item.toolTip().casefold()
            if hidden:
                item.setSelected(False)
            item.setHidden(hidden)

    def completed(self, result, error):
        if error or result is None:
            self.finish(error or "Не удалось открыть архив.")
            return
        kind, data = result
        if kind == "index":
            self.lines.clear()
            for unit, name, path in data:
                item = QListWidgetItem(unit + "  ·  " + PureWindowsPath(name).name)
                item.setToolTip(name)
                item.setData(Qt.UserRole, (unit, name, str(path)))
                self.lines.addItem(item)
            self.filter(self.search.text())
            self.finish(
                f"Найдено реплик — {len(data)}."
                if data
                else "Проверьте папку игры в настройках. Нужны классические MPQ Warcraft III."
            )
        else:
            self.decode(data, kind)

    def choose_game(self, *_):
        if self.busy:
            return
        rows = [
            i.data(Qt.UserRole)
            for i in sorted(self.lines.selectedItems(), key=self.lines.row)
        ]
        if (
            not 1 <= len(rows) <= 6
            or len({PureWindowsPath(r[1]).parent for r in rows}) != 1
        ):
            self.status.setText("Выберите от одной до шести реплик одного юнита.")
            return
        self.working("Читаю реплики…")
        temp = self.temp

        def read():
            directory = Path(temp.name) / uuid4().hex
            return "Warcraft III · " + rows[0][0], extract_clips(rows, directory)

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

    def decode(self, paths, name, text=""):
        self.working("Подготовка образца…")
        self.payload = None
        self.info.setText("Подготовка образца…")
        self.transcript.clear()
        self.consent.setChecked(False)
        self.queue = list(paths)
        self.pending_name = name
        self.pending_text = text
        self.parts = []
        self.next_clip()

    def next_clip(self):
        if not self.queue:
            try:
                payload, seconds, hint = prepare_sample(self.parts)
                path = self.folder / (uuid4().hex + ".wav")
                path.write_bytes(payload)
            except (ValueError, OSError) as exc:
                self.finish(str(exc))
                return
            self.payload = payload
            self.label = self.pending_name
            self.player.setSource(QUrl.fromLocalFile(str(path)))
            self.consent.setChecked(False)
            self.info.setText(f"{self.label} · {seconds:.1f} с\n{hint}")
            self.transcript.setPlainText(self.pending_text)
            self.finish(
                "Проверьте запись и укажите произнесённый текст, если он известен."
            )
            return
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
        if sum(map(len, self.parts)) > RATE * 2 * MAX_SECONDS:
            self.decode_error(message="Выберите запись до 25 секунд.")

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
        if not self.payload or not self.consent.isChecked():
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
