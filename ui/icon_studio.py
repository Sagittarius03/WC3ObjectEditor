"""Interactive crop, frame preview and transactional import."""

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from PySide6.QtCore import Qt, QTimer, QSettings
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QFormLayout,
    QLabel,
    QGridLayout,
    QDialogButtonBox,
    QWidget,
    QComboBox,
    QSpinBox,
    QCheckBox,
    QPushButton,
    QLineEdit,
    QFileDialog,
    QMessageBox,
)
from ui.icon_languages import LANGUAGES, TRANSLATIONS
from core.icon_frames import KINDS, STYLES, FORMATS, variants, sources, basename, read_image
from core.map_file_import import import_assets, ImportCancelled
from utils.blp import decode_blp
from PIL.ImageQt import ImageQt
from PIL import Image
from io import BytesIO


class Canvas(QLabel):
    def mousePressEvent(self, event):
        self.origin = event.position()

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            delta = event.position() - self.origin
            self.origin = event.position()
            self.window().pan(delta.x() / self.width(), delta.y() / self.height())


class IconStudio(QDialog):
    def __init__(self, owner, parent):
        super().__init__(parent)
        self.owner = owner
        self.resize(680, 720)
        self.setWindowTitle("Загрузка и создание иконок")
        self.setAcceptDrops(True)
        self.paths = []
        self.offset = (0, 0)
        self.custom = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(90)
        self.timer.timeout.connect(self.preview)
        layout = QVBoxLayout(self)

        def row(*widgets):
            line = QHBoxLayout()
            for widget in widgets:
                line.addWidget(widget)
            return line

        def button(text, action):
            b = QPushButton(text)
            b.setAutoDefault(False)
            b.clicked.connect(action)
            return b

        def combo(items):
            c = QComboBox()
            c.addItems(items)
            c.currentIndexChanged.connect(self.schedule)
            return c

        def spin(low, high, value):
            s = QSpinBox()
            s.setRange(low, high)
            s.setValue(value)
            s.valueChanged.connect(self.schedule)
            return s

        def check(text, on=False):
            c = QCheckBox(text)
            c.setChecked(on)
            c.toggled.connect(self.schedule)
            return c

        self.language = QComboBox()
        self.language.addItems(LANGUAGES)
        layout.addLayout(
            row(
                self.language,
                button("Файлы…", self.choose),
                button("Папка…", self.folder),
                button("Своя рамка…", self.frame),
                button("Сброс рамки", self.reset_frame),
            )
        )
        self.status = QLabel("Перетащите файлы или папку. К объекту будет привязана первая иконка.")
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(40)
        layout.addWidget(self.status)
        self.art = Canvas("Перетащите изображение")
        self.art.setFixedSize(240, 240)
        self.art.setAlignment(Qt.AlignCenter)
        self.art.setStyleSheet("background:#181b20")
        gallery = QWidget()
        grid = QGridLayout(gallery)
        grid.setContentsMargins(0, 0, 0, 0)
        self.results = []
        for i in range(10):
            label = QLabel()
            label.setFixedSize(76, 76)
            label.setAlignment(Qt.AlignCenter)
            label.hide()
            self.results.append(label)
            grid.addWidget(label, i // 4, i % 4)
        layout.addLayout(row(self.art, gallery))
        form = QFormLayout()
        layout.addLayout(form)
        self.name = QLineEdit()
        self.name.textChanged.connect(self.schedule)
        form.addRow("Имя", self.name)
        self.style = combo(list(STYLES))
        self.format = combo(FORMATS)
        form.addRow("Стиль и формат", row(self.style, self.format))
        self.kinds = [check(k, k == "BTN") for k in KINDS]
        form.addRow("Рамки", row(*self.kinds))
        self.size = combo(["64", "128", "256", "Оригинал", "Свой"])
        self.w, self.h = spin(1, 4096, 128), spin(1, 4096, 128)
        form.addRow("Размер", row(self.size, self.w, self.h))
        self.zoom = spin(5, 800, 100)
        self.fit = combo(["Заполнить", "Вписать"])
        form.addRow("Масштаб, %", row(self.zoom, self.fit, button("По центру", self.center)))
        align = []
        for text, x, y in [("←", -1, 0), ("→", 1, 0), ("↑", 0, -1), ("↓", 0, 1)]:
            align.append(button(text, lambda _, a=x, b=y: self.align(a, b)))
        form.addRow("Выравнивание", row(*align))
        self.quality = spin(1, 100, 90)
        self.crop = spin(0, 1024, 0)
        self.mips = check("Mipmaps", True)
        form.addRow("Качество BLP", row(self.quality, self.mips, QLabel("Обрезать, px"), self.crop))
        self.alpha, self.border, self.glow = (
            check("Альфа", True),
            check("Чёрный край"),
            check("Свечение"),
        )
        self.ready = check("Готовый BTN.blp без изменений", True)
        self.zoom.valueChanged.connect(lambda *_: self.ready.setChecked(False))
        self.fit.currentIndexChanged.connect(lambda *_: self.ready.setChecked(False))
        layout.addLayout(row(self.alpha, self.border, self.glow, self.ready))
        layout.addLayout(
            row(
                button("Добавить в карту и выбрать", self.install),
                button("Экспорт…", self.export),
                button("Отмена", self.reject),
            )
        )
        self.settings = QSettings("wc3tools", "map_editor")
        default = 1 if self.settings.value("ui_language") == "en" else 0
        self.language.setCurrentIndex(self.settings.value("icon_language", default, type=int))
        self.labels = [
            (w, w.text())
            for cls in (QLabel, QPushButton, QCheckBox)
            for w in self.findChildren(cls)
            if w.text() in TRANSLATIONS
        ]
        self.language.currentIndexChanged.connect(self.translate)
        self.translate()

    def label(self, text):
        return TRANSLATIONS[text][self.language.currentIndex()]

    def translate(self, *_):
        self.settings.setValue("icon_language", self.language.currentIndex())
        self.setWindowTitle(self.label("Загрузка и создание иконок"))
        for widget, text in self.labels:
            if self.paths and widget in (self.art, self.status):
                continue
            widget.setText(self.label(text))
        for combo, index, text in (
            (self.size, 3, "Оригинал"),
            (self.size, 4, "Свой"),
            (self.fit, 0, "Заполнить"),
            (self.fit, 1, "Вписать"),
        ):
            combo.setItemText(index, self.label(text))
        self.schedule()

    def choose(self):
        self.load(QFileDialog.getOpenFileNames(self, self.label("Изображения"))[0])

    def folder(self):
        path = QFileDialog.getExistingDirectory(self, self.label("Папка изображений"))
        if path:
            self.load([path])

    def frame(self):
        path = QFileDialog.getOpenFileName(self, self.label("Рамка с прозрачностью"))[0]
        if path:
            self.custom = Path(path)
            self.ready.setChecked(False)
            self.schedule()

    def reset_frame(self):
        self.custom = None
        self.schedule()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.load([u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()])

    def load(self, paths):
        if not paths:
            return
        self.paths = sources(map(Path, paths))
        if not self.paths:
            self.art.clear()
            for item in self.results:
                item.hide()
            self.status.setText(self.label("Поддерживаемых изображений нет"))
            return
        path = self.paths[0]
        self.ready.setChecked(path.suffix.lower() == ".blp" and path.stem.upper().startswith("BTN"))
        self.name.setText(basename(path))
        self.center()

    def center(self):
        self.zoom.setValue(100)
        self.offset = (0, 0)
        self.schedule()

    def align(self, x, y):
        self.ready.setChecked(False)
        if not self.paths:
            return
        try:
            im = read_image(self.paths[0])
            w, h = self.dimensions() or im.size
            factor = (
                (min if self.fit.currentIndex() else max)(w / im.width, h / im.height)
                * self.zoom.value()
                / 100
            )
            self.offset = (
                x * (1 - im.width * factor / w) / 2 if x else self.offset[0],
                y * (1 - im.height * factor / h) / 2 if y else self.offset[1],
            )
            self.schedule()
        except Exception as exc:
            self.status.setText(str(exc))

    def pan(self, dx, dy):
        self.ready.setChecked(False)
        self.offset = (self.offset[0] + dx, self.offset[1] + dy)
        self.schedule()

    def dimensions(self):
        i = self.size.currentIndex()
        if i == 3:
            return None
        return (self.w.value(), self.h.value()) if i == 4 else (64 << i,) * 2

    def generate(self, idx, profile=None):
        path = self.paths[idx]
        kinds = [c.text() for c in self.kinds if c.isChecked()]
        if not kinds:
            raise ValueError(self.label("Выберите рамку"))
        style, size, fmt = profile or (
            self.style.currentText(),
            self.dimensions(),
            self.format.currentText(),
        )
        return variants(
            path,
            basename(path) if idx else self.name.text(),
            kinds,
            style,
            size,
            fmt,
            zoom=self.zoom.value() / 100,
            fit=bool(self.fit.currentIndex()),
            offset=self.offset,
            alpha=self.alpha.isChecked(),
            glow=self.glow.isChecked(),
            border=self.border.isChecked(),
            custom=self.custom,
            quality=self.quality.value(),
            mipmaps=self.mips.isChecked(),
            crop=self.crop.value(),
            ready=self.ready.isChecked() and profile is None,
        )

    def schedule(self, *_):
        for widget in (self.w, self.h):
            widget.setEnabled(self.size.currentIndex() == 4)
        self.timer.start()

    def preview(self):
        if not self.paths:
            return
        for label in self.results:
            label.hide()
        try:
            names = []
            for i, (path, data) in enumerate(self.generate(0)):
                names.append(path.stem)
                if path.suffix == ".blp":
                    d = decode_blp(data)
                    image = Image.frombytes("RGBA", (d.width, d.height), d.rgba)
                else:
                    image = Image.open(BytesIO(data)).convert("RGBA")
                pixmap = QPixmap.fromImage(ImageQt(image))
                if not i:
                    self.art.setPixmap(
                        pixmap.scaled(self.art.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
                    )
                target = self.results[i]
                target.setToolTip(str(path))
                target.setPixmap(
                    pixmap.scaled(target.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
                )
                target.show()
            self.status.setText(
                self.label("Файлов")
                + f": {len(self.paths)} · {self.paths[0].name}  →  {names[0]} · "
                + str(len(names))
            )
        except Exception as exc:
            self.status.setText(str(exc))

    def write(self, folder, profile=None):
        if not self.paths:
            raise ValueError(self.label("Выберите изображения"))
        names = {}
        for idx in range(len(self.paths)):
            for path, data in self.generate(idx, profile):
                if str(path).casefold() in names:
                    raise ValueError(self.label("Повторное имя") + f": {path}")
                names[str(path).casefold()] = path
                dst = folder / path
                dst.parent.mkdir(parents=True, exist_ok=True)
                with dst.open("xb") as stream:
                    stream.write(data)
        return next(iter(names.values()))

    def export(self):
        from itertools import product

        dialog = QDialog(self)
        dialog.setWindowTitle(self.label("Экспорт"))
        layout = QFormLayout(dialog)

        def options(label, items, selected):
            line = QHBoxLayout()
            checks = []
            for i, text in enumerate(items):
                box = QCheckBox(text)
                box.setChecked(i == selected)
                line.addWidget(box)
                checks.append(box)
            layout.addRow(self.label(label), line)
            return checks

        styles = options("Стиль", STYLES, self.style.currentIndex())
        sizes = options("Размер", [self.size.itemText(i) for i in range(5)], self.size.currentIndex())
        formats = options("Формат", FORMATS, self.format.currentIndex())
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addRow(buttons)
        if not dialog.exec():
            return
        profiles = [
            (s.text(), size, f.text())
            for s, (c, size), f in product(
                styles,
                list(
                    zip(
                        sizes, [(64, 64), (128, 128), (256, 256), None, (self.w.value(), self.h.value())]
                    )
                ),
                formats,
            )
            if s.isChecked() and c.isChecked() and f.isChecked()
        ]
        if not profiles:
            return
        path = QFileDialog.getExistingDirectory(self, self.label("Папка экспорта"))
        if path:
            try:
                for profile in dict.fromkeys(profiles):
                    style, size, fmt = profile
                    directory = Path(path)
                    if len(profiles) > 1:
                        directory = directory / style / ("%dx%d" % size if size else "original")
                    self.write(directory, profile)
                self.status.setText(self.label("Экспорт завершён"))
            except Exception as exc:
                QMessageBox.warning(self, self.label("Экспорт"), str(exc))

    def install(self):
        owner = self.owner
        root = Path(owner.session.extracted_dir).resolve()

        def conflict(src, dst, allowed):
            if (
                allowed
                and QMessageBox.question(self, self.label("Заменить иконку?"), str(dst))
                == QMessageBox.Yes
            ):
                return "replace"
            raise ImportCancelled()

        try:
            with TemporaryDirectory() as tmp:
                first = self.write(Path(tmp))
                changes = import_assets(
                    root, root, [Path(tmp) / "ReplaceableTextures"], Event(), lambda *_: None, conflict
                )
            owner.session.register_imports(changes.added)
            owner._dirty = True
            owner._update_title()
            if owner.icons:
                owner.icons.assets.invalidate_map_files()
                for name in changes.added:
                    key = owner.icons._normalize_icon_path(name).lower()
                    owner.icons._cache.pop(key, None)
                    owner.icons._reported_icon_errors.discard(key)
            self.selected = next(
                n for n in changes.added if n.replace("\\", "/").lower() == first.as_posix().lower()
            )
            self.accept()
        except ImportCancelled:
            return
        except Exception as exc:
            QMessageBox.warning(self, self.label("Импорт иконок"), str(exc))
