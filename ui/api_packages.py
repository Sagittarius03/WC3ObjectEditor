"""Selection of local API packages for the open map."""
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QLabel, QListWidget, QListWidgetItem,
                               QMessageBox, QPlainTextEdit, QVBoxLayout)

from core.api_packages import package_key, packages
from utils.i18n import tr


class PackageDialog(QDialog):
    def __init__(self, parent, directory, selected, report):
        super().__init__(parent)
        self.directory = directory
        self.setWindowTitle(tr("Пакеты API для текущей карты"))
        self.resize(650, min(550, int(parent.screen().availableGeometry().height() * .85)))
        layout = QVBoxLayout(self)
        hint = QLabel(tr("Отметьте пакеты для импорта сейчас и при открытии редактора этой карты. "
                         "Импортируются поддерживаемые визуальные триггеры, JASS/vJASS записи WCT "
                         "и файлы .j. Отключение пакета "
                         "не удаляет уже добавленные записи."))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        path = QLabel(str(directory))
        path.setTextFormat(Qt.TextFormat.PlainText)
        path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        path.setWordWrap(True)
        layout.addWidget(path)
        self.files = QListWidget()
        layout.addWidget(self.files, 2)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setPlainText("\n".join([report.summary(), *report.notes]))
        layout.addWidget(self.details, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText(tr("Применить"))
        buttons.addButton(tr("Открыть папку"), QDialogButtonBox.ActionRole).clicked.connect(self.open_directory)
        buttons.addButton(tr("Обновить"), QDialogButtonBox.ActionRole).clicked.connect(
            lambda: self.populate(self.selected()))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.populate(selected)

    def selected(self):
        return [self.files.item(i).text() for i in range(self.files.count())
                if self.files.item(i).checkState() == Qt.CheckState.Checked]

    def populate(self, selected):
        try:
            available = {package_key(path, self.directory) for path in packages(self.directory)}
        except OSError as exc:
            self.details.setPlainText(str(exc))
            return
        self.files.clear()
        for name in sorted(available.union(selected), key=str.casefold):
            item = QListWidgetItem(name, self.files)
            item.setCheckState(Qt.CheckState.Checked if name in selected else Qt.CheckState.Unchecked)
            if name not in available:
                item.setToolTip(tr("Файл не найден. Снимите отметку для отключения."))
                item.setForeground(self.palette().placeholderText())
        if not self.files.count():
            self.details.setPlainText(tr("Поместите карты .w3x или файлы JASS .j в папку APIs и нажмите «Обновить»."))

    def open_directory(self):
        try:
            self.directory.mkdir(exist_ok=True)
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.directory))):
                raise OSError(tr("Не удалось открыть папку."))
        except OSError as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
