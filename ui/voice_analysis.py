"""Select and transcribe an in-context prompt without changing the source WAV."""

import json
import wave
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QProcess, QProcessEnvironment, QUrl
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from core.voice_reference import RATE, speech_passages
from core.voice_studio import SCRIPTS, interpreter


class SpeechAnalysis(QDialog):
    def __init__(self, parent, root, key, start, end, text):
        super().__init__(parent)
        self.setWindowTitle("Анализ речи · голос по фрагменту")
        self.resize(590, 390)
        self.root, self.key = root, key
        self.folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.proc = None
        with wave.open(str(root / "references" / (key + ".wav"))) as src:
            if (
                src.getframerate() != RATE
                or src.getnchannels() != 1
                or src.getsampwidth() != 2
                or not 0 < src.getnframes() <= 300 * RATE
            ):
                raise ValueError("Неверный формат образца.")
            self.pcm = src.readframes(src.getnframes())
        self.spans = speech_passages(self.pcm)
        if not self.spans:
            raise ValueError("Нет звука.")
        if (
            end
            and (start, end) not in self.spans
            and 0 <= start < end <= len(self.pcm) // 2
        ):
            self.spans.append((start, end))
        layout = QVBoxLayout(self)
        intro = QLabel(
            "Выберите отрывок, где хорошо слышны голос и манера речи персонажа. Избегайте музыки, нескольких голосов и длинных пауз."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.player = QMediaPlayer(self)
        self.output = QAudioOutput(self)
        self.player.setAudioOutput(self.output)
        row = QHBoxLayout()
        self.combo = QComboBox()
        for i, (a, b) in enumerate(self.spans, 1):
            self.combo.addItem(f"Фрагмент {i}   ·   {a / RATE:.1f} – {b / RATE:.1f} с")
        row.addWidget(self.combo, 1)
        listen = QPushButton("Прослушать")
        listen.clicked.connect(self.listen)
        row.addWidget(listen)
        layout.addLayout(row)
        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText(
            "Введите все слова выбранного отрывка в порядке звучания или распознайте их локально."
        )
        layout.addWidget(self.editor)
        self.recognize = QPushButton("Распознать речь · Whisper")
        self.recognize.clicked.connect(self.recognize_speech)
        layout.addWidget(self.recognize)
        self.status = QLabel(
            "Сверьте текст с записью. Для нового режима подстройка тембра и рычание изначально отключены."
        )
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.drafts = {}
        self.index = self.spans.index((start, end)) if (start, end) in self.spans else 0
        self.combo.setCurrentIndex(self.index)
        if end or len(self.spans) == 1:
            self.editor.setPlainText(text)
        self.combo.currentIndexChanged.connect(self.change_span)
        row = QHBoxLayout()
        self.reset = QPushButton("Весь образец")
        self.reset.clicked.connect(self.full)
        row.addWidget(self.reset)
        row.addStretch()
        self.apply = QPushButton("Использовать фрагмент")
        self.apply.clicked.connect(self.use)
        row.addWidget(self.apply)
        cancel = QPushButton("Отмена")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        layout.addLayout(row)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)

    def change_span(self, index):
        self.player.stop()
        self.drafts[self.index] = self.editor.toPlainText()
        self.index = index
        self.editor.setPlainText(self.drafts.get(index, ""))
        self.status.setText("Проверьте все слова выбранного отрывка.")

    def listen(self):
        if self.player.isPlaying():
            self.player.stop()
            return
        path = Path(self.folder.name) / f"{self.index}.wav"
        a, b = self.spans[self.index]
        if not path.exists():
            try:
                with wave.open(str(path), "wb") as dst:
                    dst.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
                    dst.writeframes(self.pcm[a * 2 : b * 2])
            except OSError as exc:
                self.status.setText(str(exc))
                return
        self.player.setSource(QUrl.fromLocalFile(str(path)))
        self.player.setPosition(0)
        self.player.play()

    def recognize_speech(self):
        exe = interpreter(self.root, True)
        if not exe.is_file():
            self.status.setText("Установите Qwen по образцу или введите текст вручную.")
            return
        self.installing = not (self.root / "whisper-base" / ".ready").exists()
        if (
            self.installing
            and QMessageBox.question(
                self,
                "Распознавание на компьютере",
                "Загрузить Whisper Base (около 300 МБ)? Звук останется на компьютере. Для распознавания используется CPU.",
            )
            != QMessageBox.Yes
        ):
            return
        if (
            self.editor.toPlainText().strip()
            and QMessageBox.question(
                self,
                "Заменить текст?",
                "Заменить текущую расшифровку результатом распознавания?",
            )
            != QMessageBox.Yes
        ):
            return
        self.launch()

    def launch(self):
        for widget in (self.apply, self.combo, self.recognize, self.reset, self.editor):
            widget.setEnabled(False)
        proc = self.proc = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        for key in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV", "LD_LIBRARY_PATH"):
            env.remove(key)
        env.insert("HF_HUB_DISABLE_XET", "1")
        env.insert("HF_HUB_DISABLE_TELEMETRY", "1")
        env.insert("HF_HUB_DOWNLOAD_TIMEOUT", "180")
        proc.setProcessEnvironment(env)
        proc.finished.connect(self.complete)
        proc.errorOccurred.connect(self.error)
        if self.installing:
            self.status.setText("Загружаю Whisper Base…")
            args = [str(SCRIPTS / "setup.py"), str(self.root), "whisper", "download"]
        else:
            self.status.setText("Распознаю русскую речь на CPU…")
            args = [str(SCRIPTS / "worker.py"), str(self.root), "--transcribe"]
        proc.start(str(interpreter(self.root, True)), ["-I", "-X", "utf8", *args])
        if not self.installing:
            a, b = self.spans[self.index]
            proc.write(
                json.dumps(
                    {"reference": self.key, "start_frame": a, "end_frame": b}
                ).encode()
            )
        proc.closeWriteChannel()

    def error(self, error):
        if error == QProcess.FailedToStart:
            self.complete(1)

    def complete(self, code, *_):
        proc = self.proc
        if not proc:
            return
        self.proc = None
        proc.deleteLater()
        if not code and self.installing:
            self.installing = False
            self.launch()
            return
        for widget in (self.apply, self.combo, self.recognize, self.reset, self.editor):
            widget.setEnabled(True)
        try:
            if code:
                raise ValueError(
                    bytes(proc.readAllStandardError()).decode("utf8", "replace")[-240:]
                    or proc.errorString()
                )
            text = json.loads(bytes(proc.readAllStandardOutput()).splitlines()[-1])[
                "text"
            ]
            if not text:
                raise ValueError("Не удалось разобрать речь.")
            self.editor.setPlainText(text)
            self.status.setText(
                "Прослушайте отрывок и исправьте ошибки перед сохранением."
            )
        except (ValueError, IndexError, KeyError) as exc:
            self.status.setText(f"Введите текст вручную. {exc}")

    def full(self):
        self.selection = (0, 0, "")
        self.accept()

    def use(self):
        text = self.editor.toPlainText().strip()
        if not 1 <= len(text) <= 350:
            self.status.setText("Введите от 1 до 350 символов.")
            return
        self.selection = (*self.spans[self.index], text)
        self.accept()

    def done(self, code):
        if self.proc:
            proc, self.proc = self.proc, None
            proc.kill()
            proc.waitForFinished(2000)
        self.player.stop()
        self.player.setSource(QUrl())
        super().done(code)
