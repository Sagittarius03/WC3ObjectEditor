from PySide6.QtCore import Qt, QThreadPool
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from core.voice_examples import EXAMPLES, PHRASE, local_example
from core.voice_reference import UNIT_PROMPTS
from core.voice_studio import EMOTIONS
from ui.voice_reference import ArchiveJob, _game_index


class ExampleDialog(QDialog):
    def __init__(self, studio):
        super().__init__(studio)
        self.root = studio.root
        self.setWindowTitle("Повторить пример Qwen")
        self.setMinimumWidth(465)
        layout = QVBoxLayout(self)
        self.person = QComboBox()

        for key, (name, *_) in EXAMPLES.items():
            self.person.addItem(name, key)
            if UNIT_PROMPTS[key][1] == studio.reference:
                self.person.setCurrentIndex(self.person.count() - 1)
        self.line = QComboBox()
        self.person.currentIndexChanged.connect(self.update_lines)
        layout.addWidget(self.person)
        layout.addWidget(self.line)
        self.info = QLabel()
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        self.update_lines()
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.test = QPushButton("Сравнить WAV")
        self.use = QPushButton("Взять настройки")
        for btn in (self.test, self.use):
            btn.clicked.connect(self.prepare)
            actions.addWidget(btn)

    def update_lines(self):
        _, phrase, mood, *_ = EXAMPLES[self.person.currentData()]
        self.line.clear()
        self.line.addItems(["Нейтрально · " + PHRASE, EMOTIONS[mood] + " · " + phrase])
        self.info.setText(
            "Сравнение запускает синтез без кэша, ролей и словарных замен. «Взять настройки» заменит текущие параметры в форме. Сценарий и сохранённые профили не изменятся."
        )

    def prepare(self):
        self.apply_voice = self.sender() is self.use
        root, sound, alternate = (
            self.root,
            self.person.currentData(),
            bool(self.line.currentIndex()),
        )
        self.info.setText("Проверяю образец в библиотеке и архивах игры…")
        for w in (self.person, self.line, self.test, self.use):
            w.setEnabled(False)
        self.job = ArchiveJob(
            lambda: local_example(root, sound, alternate, lambda: _game_index()[1])
        )
        self.job.result.done.connect(self.completed, Qt.QueuedConnection)
        QThreadPool.globalInstance().start(self.job)

    def completed(self, data, error):
        if not data:
            self.info.setText(error or "Не найден образец.")
            for w in (self.person, self.line, self.test, self.use):
                w.setEnabled(True)
            return
        self.example = data
        self.accept()
