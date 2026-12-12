"""Inline formatting shared by the loading screen editor and renderers."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QTextCharFormat, QTextCursor, QTextOption
from PySide6.QtWidgets import QTextEdit


def _format(flags):
    result = QTextCharFormat()
    result.setFontWeight(QFont.Bold if flags & 1 else QFont.Normal)
    result.setFontItalic(bool(flags & 2))
    result.setFontUnderline(bool(flags & 4))
    result.setFontStrikeOut(bool(flags & 8))
    return result


def _flags(fmt):
    return (int(fmt.fontWeight() >= QFont.Bold) | (int(fmt.fontItalic()) << 1)
            | (int(fmt.fontUnderline()) << 2) | (int(fmt.fontStrikeOut()) << 3))


def text_ranges(document):
    result = []
    block = document.begin()
    while block.isValid():
        fragment_iter = block.begin()
        while not fragment_iter.atEnd():
            fragment = fragment_iter.fragment()
            flags = _flags(fragment.charFormat())
            if flags:
                result.append([fragment.position(), fragment.length(), flags])
            fragment_iter += 1
        block = block.next()
    return result


def populate_text(document, text, style):
    option = document.defaultTextOption()
    option.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
    option.setAlignment({
        "center": Qt.AlignHCenter, "right": Qt.AlignRight,
    }.get(style.get("align"), Qt.AlignLeft))
    document.setDefaultTextOption(option)
    document.setPlainText(text)
    if style.get("range_text") != document.toPlainText():
        return
    limit = document.characterCount() - 1
    cursor = QTextCursor(document)
    for item in style.get("ranges") or ():
        if not isinstance(item, (tuple, list)) or len(item) != 3 or not all(type(n) is int for n in item):
            continue
        start, length, flags = item
        if 0 <= start < start + length <= limit and 0 < flags < 16:
            cursor.setPosition(start)
            cursor.setPosition(start + length, QTextCursor.KeepAnchor)
            cursor.mergeCharFormat(_format(flags))


class LoadingTextEdit(QTextEdit):
    def __init__(self):
        super().__init__()
        self.setAcceptRichText(False)
        self.setUndoRedoEnabled(False)

    def style_flags(self):
        cursor = self.textCursor()
        if cursor.hasSelection():
            cursor.setPosition(cursor.selectionStart())
            cursor.movePosition(QTextCursor.NextCharacter, QTextCursor.KeepAnchor)
        return _flags(cursor.charFormat())

    def toggle_style(self, flag):
        cursor = self.textCursor()
        if self.isReadOnly() and not cursor.hasSelection():
            return
        active = not bool(self.style_flags() & flag)
        fmt = QTextCharFormat()
        if flag == 1:
            fmt.setFontWeight(QFont.Bold if active else QFont.Normal)
        elif flag == 2:
            fmt.setFontItalic(active)
        elif flag == 4:
            fmt.setFontUnderline(active)
        elif flag == 8:
            fmt.setFontStrikeOut(active)
        if cursor.hasSelection():
            cursor.mergeCharFormat(fmt)
            self.setTextCursor(cursor)
        else:
            self.mergeCurrentCharFormat(fmt)
