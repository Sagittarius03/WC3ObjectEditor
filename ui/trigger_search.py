"""Search controls and quick file navigation for the trigger workspace."""
import re
from bisect import bisect_left
from fnmatch import fnmatchcase

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QKeySequence, QShortcut, QColor, QTextLayout
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QStyle,
    QStyledItemDelegate, QStyleOptionViewItem, QToolButton, QVBoxLayout, QWidget,
)

from utils.i18n import tr


def matches_path(path, include, exclude):
    path = path.casefold()
    name = path.rsplit("/", 1)[-1]

    def accepts(patterns, default):
        masks = [part.strip().replace("\\", "/").casefold() for part in patterns.split(",") if part.strip()]
        return any(fnmatchcase(path, mask) or fnmatchcase(name, mask)
                   or fnmatchcase(path, "**/" + mask) or
                   (mask.startswith("**/") and fnmatchcase(path, mask[3:]))
                   for mask in masks) if masks else default

    return accepts(include, True) and not accepts(exclude, False)


def button(text, tip, *, toggle=False):
    control = QToolButton()
    control.setText(text)
    control.setToolTip(tip)
    control.setAccessibleName(tip)
    control.setCheckable(toggle)
    control.setFixedSize(25, 25)
    return control


class QueryField(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("queryField")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(1, 1, 2, 1)
        layout.setSpacing(1)
        self.input = QLineEdit()
        self.input.setPlaceholderText(tr("Найти"))
        self.input.setMinimumWidth(85)
        self.case = button("Aa", tr("Учитывать регистр"), toggle=True)
        self.words = button("ab", tr("Только целые слова"), toggle=True)
        font = self.words.font()
        font.setUnderline(True)
        self.words.setFont(font)
        self.regex = button(".*", tr("Регулярное выражение"), toggle=True)
        layout.addWidget(self.input, 1)
        for option in (self.case, self.words, self.regex):
            layout.addWidget(option)


class ResultDelegate(QStyledItemDelegate):
    """Draw the matched span using Qt's UTF-16 offsets, without parsing source as HTML."""
    def paint(self, painter, option, index):
        span = index.data(Qt.ItemDataRole.UserRole + 1)
        if not span:
            return super().paint(painter, option, index)
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text, opt.text = opt.text, ""
        style = opt.widget.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        layout = QTextLayout(text, opt.font)
        mark = QTextLayout.FormatRange()
        mark.start, mark.length = span
        mark.format.setBackground(QColor("#784c25"))
        mark.format.setForeground(QColor("#ffffff"))
        layout.setFormats([mark])
        layout.beginLayout()
        line = layout.createLine()
        layout.endLayout()
        painter.save()
        painter.setClipRect(opt.rect)
        painter.setPen(QColor("#d4d4d4"))
        line.draw(painter, QPointF(opt.rect.topLeft()) + QPointF(
            4, (opt.rect.height() - line.height()) / 2))
        painter.restore()


class QuickOpen(QDialog):
    def __init__(self, parent, files):
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName("quickOpen")
        self.files = files
        self.query = QLineEdit()
        self.query.setPlaceholderText(tr("Открыть файл по имени или пути"))
        self.results = QListWidget()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.addWidget(self.query)
        layout.addWidget(self.results)
        self.resize(min(560, parent.width()), min(340, parent.height()))
        self.query.textChanged.connect(self.refresh)
        self.query.returnPressed.connect(self.choose)
        self.results.itemClicked.connect(self.choose)
        self.results.itemActivated.connect(self.choose)
        for key, step in (("Up", -1), ("Down", 1)):
            shortcut = QShortcut(QKeySequence(key), self.query)
            shortcut.activated.connect(lambda delta=step: self.move_row(delta))
        self.refresh("")

    def move_row(self, delta):
        if self.results.count():
            self.results.setCurrentRow((self.results.currentRow() + delta) % self.results.count())

    def refresh(self, text):
        self.results.clear()
        query = text.strip().casefold().replace("\\", "/")
        ranked = []
        for index, path in self.files:
            key = path.casefold()
            chars = iter(key)
            if all(char in chars for char in query):
                name = key.rsplit("/", 1)[-1]
                ranked.append(((not name.startswith(query), query not in name, query not in key, key), index, path))
        for _, index, path in sorted(ranked):
            item = QListWidgetItem(path, self.results)
            item.setData(Qt.ItemDataRole.UserRole, index)
        self.results.setCurrentRow(0)

    def choose(self):
        if self.results.currentItem():
            self.accept()


def compile_query(query, case, words, regex):
    source = query if regex else re.escape(query)
    if words:
        source = r"(?<!\w)(?:" + source + r")(?!\w)"
    return re.compile(source, re.MULTILINE | (0 if case else re.IGNORECASE))


def substitute(match, value, regex):
    if not regex:
        return value

    def group(token):
        key = token[1]
        if key == "$":
            return "$"
        return r"\g<" + ("0" if key == "&" else key) + ">"

    return match.expand(re.sub(r"\$(\$|&|\d+)", group, value))


def spans(pattern, text):
    # Python indexes code points, QTextCursor uses UTF-16 code units.
    astral = [i for i, char in enumerate(text) if ord(char) > 0xffff]
    for match in pattern.finditer(text):
        start, end = match.span()
        yield start + bisect_left(astral, start), end + bisect_left(astral, end), match
