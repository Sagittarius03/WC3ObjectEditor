"""JASS, vJASS and cJASS source editor with external compiler integration."""
from __future__ import annotations

from utils.i18n import tr
from core.trigger_project import FUNCTION, TriggerProject, decode, verify_game_script
from core.mpq import MPQ
from core.regions import read_regions, region_jass_symbols
from core.jass_diagnostics import check_source
from core.release_optimizer import read_import_table
from core.object_db import KIND_LABELS
from ui.object_list_picker import ObjectListPickerDialog
import json
import os
import shutil
import re
import shlex
import subprocess
import tempfile
from bisect import bisect_right
from pathlib import Path

from PySide6.QtCore import Qt, QObject, Signal, QRunnable, QThreadPool, QStringListModel, QProcess, QSettings, QRect, QTimer, QEvent, QRegularExpression
from PySide6.QtGui import QColor, QFont, QTextCharFormat, QSyntaxHighlighter, QTextCursor, QPainter, QKeySequence, QShortcut, QTextFormat, QTextDocument
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QComboBox, QPushButton, QLabel, QFileDialog,
    QPlainTextEdit, QTableWidget, QTableWidgetItem, QSplitter, QMessageBox,
    QTreeWidget, QTreeWidgetItem, QStackedWidget, QWidget, QInputDialog, QCompleter, QLineEdit, QCheckBox, QSpinBox, QFormLayout,
    QDialogButtonBox, QTextEdit, QMenu, QToolButton, QAbstractItemView, QTabBar, QToolTip,
    QSizePolicy,
)

WORKSPACE_STYLE = """
QDialog#triggerWorkspace, #triggerWorkspace QWidget {
    background-color: #141619; color: #e1e4e9;
}
#triggerWorkspace QTreeWidget, #triggerWorkspace QTableWidget,
#triggerWorkspace QHeaderView::section, #triggerWorkspace QMenu {
    background: #101216; color: #c6ccd5; border: 0;
}
#triggerWorkspace QHeaderView::section { padding: 6px 8px; border-bottom: 1px solid #2b3038; }
#triggerWorkspace QTreeWidget::item { min-height: 23px; }
#triggerWorkspace QTreeWidget::item:selected, #triggerWorkspace QTableWidget::item:selected,
#triggerWorkspace QMenu::item:selected { background: #393024; color: #fff2dc; }
#triggerWorkspace QSplitter::handle { background: #2b3038; }
#triggerWorkspace QPushButton, #triggerWorkspace QToolButton,
#triggerWorkspace QComboBox, #triggerWorkspace QLineEdit {
    background: #20242b; border: 1px solid #343a44; border-radius: 4px; padding: 5px 9px;
}
#triggerWorkspace QPushButton:hover, #triggerWorkspace QToolButton:hover,
#triggerWorkspace QComboBox:hover, #triggerWorkspace QLineEdit:focus { border-color: #dca94d; }
#triggerWorkspace QPushButton:disabled, #triggerWorkspace QComboBox:disabled { color: #777d88; }
#triggerWorkspace QPushButton#compileSave { background: #dbab54; color: #18130c; font-weight: bold; }
#triggerWorkspace QPushButton#compileSave:disabled { background: #403a31; color: #aba398; }
#triggerWorkspace QTabBar::tab {
    background: #101216; color: #adb5c1; border: 1px solid #2b3038;
    padding: 7px 12px; min-width: 72px;
}
#triggerWorkspace QTabBar::tab:selected {
    background: #1b1e24; color: #fff0d6; border-top: 2px solid #dca94d;
}
#triggerWorkspace QLabel#sourcePath, #triggerWorkspace QLabel#sourcePosition {
    color: #acb7c8; padding: 4px 8px;
}
#triggerWorkspace QPlainTextEdit {
    background: #17191e; border: 0; selection-background-color: #4b3b28; color: #e8ebf0;
}
#triggerWorkspace QScrollBar:vertical { background: #15171b; width: 12px; }
#triggerWorkspace QScrollBar::handle:vertical { background: #424852; min-height: 24px; }
#triggerWorkspace QScrollBar::add-line:vertical, #triggerWorkspace QScrollBar::sub-line:vertical { height: 0; }
#triggerWorkspace QScrollBar:horizontal { background: #15171b; height: 10px; }
#triggerWorkspace QScrollBar::handle:horizontal { background: #424852; min-width: 24px; }
#triggerWorkspace QScrollBar::add-line:horizontal, #triggerWorkspace QScrollBar::sub-line:horizontal { width: 0; }
#triggerWorkspace QToolButton:checked { color: #f1bf66; border-color: #b08342; }
"""


class _Highlighter(QSyntaxHighlighter):
    LEXICAL = re.compile(r'"(?:[^"\\]|\\.)*(?:"|$)|' r"'[^'\n]{4}'|//.*|/\*")

    def __init__(self, document):
        super().__init__(document)
        self.rules = []
        def rule(pattern, color, bold=False):
            fmt = QTextCharFormat(); fmt.setForeground(QColor(color))
            if bold: fmt.setFontWeight(QFont.Weight.Bold)
            self.rules.append((re.compile(pattern, re.IGNORECASE), fmt))
        rule(r"\b(function|endfunction|takes|returns|nothing|globals|endglobals|local|set|call|if|then|else|elseif|endif|loop|endloop|exitwhen|return|constant|native|type|extends|array|and|or|not|library|endlibrary|scope|endscope|struct|endstruct|method|endmethod|private|public|requires|needs|uses|initializer|implement|interface|module|textmacro|endtextmacro|runtextmacro|runtextmacroonce|define|hook|thistype|static|operator|delegate|stub|default|optional|keyword|inject|debug|//!\s*import)\b", "#76a9ff", True)
        rule(r"\b(boolean|integer|real|string|code|handle|agent|event|player|widget|unit|destructable|item|ability|buff|force|group|trigger|timer|location|region|rect| boolexpr|conditionfunc|filterfunc|sound|effect|quest|dialog|gamecache|hashtable|lightning|image|ubersplat|texttag|trackable|damagetype|weapontype|attacktype|pathingtype)\b", "#69d4c5")
        rule(r"\b(true|false|null)\b", "#d68cff")
        rule(r"\b(PLAYER_NEUTRAL_PASSIVE|PLAYER_NEUTRAL_AGGRESSIVE|bj_[A-Za-z0-9_]+|EVENT_[A-Za-z0-9_]+|UNIT_TYPE_[A-Za-z0-9_]+)\b", "#c792ea")
        rule(r"\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b", "#f0b66b")
        rule(r"\$[0-9a-f]+\b|\b0x[0-9a-f]+\b", "#f0b66b")
        rule(r"\b[A-Za-z_][A-Za-z0-9_]*(?=\s*\()", "#82cfff")
        self.literal_formats = {}
        for kind, color in (("string", "#dda0a0"), ("rawcode", "#f0b66b"),
                            ("comment", "#819681"), ("directive", "#c792ea")):
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(color))
            self.literal_formats[kind] = fmt

    def highlightBlock(self, text):
        ascii_only = text.isascii()

        def paint(start, end, fmt):
            if ascii_only:
                self.setFormat(start, end - start, fmt)
            else:
                self.setFormat(len(text[:start].encode("utf-16-le", "surrogatepass")) // 2,
                               len(text[start:end].encode("utf-16-le", "surrogatepass")) // 2, fmt)

        def code(start, end):
            for pattern, fmt in self.rules:
                for match in pattern.finditer(text, start, end):
                    paint(match.start(), match.end(), fmt)

        self.setCurrentBlockState(0)
        start = 0
        in_comment = self.previousBlockState() == 1
        while start < len(text) or in_comment:
            if in_comment:
                end = text.find("*/", start)
                if end < 0:
                    paint(start, len(text), self.literal_formats["comment"])
                    self.setCurrentBlockState(1)
                    return
                paint(start, end + 2, self.literal_formats["comment"])
                start = end + 2
                in_comment = False
                continue
            match = self.LEXICAL.search(text, start)
            if not match:
                code(start, len(text))
                return
            code(start, match.start())
            token = match[0]
            if token == "/*":
                start = match.end()
                paint(match.start(), start, self.literal_formats["comment"])
                in_comment = True
                continue
            kind = {"'": "rawcode", '"': "string"}.get(token[0], "comment")
            if token.startswith("//!"):
                kind = "directive"
            paint(match.start(), match.end(), self.literal_formats[kind])
            start = match.end()


JASS_KEYWORDS = """
and array boolean call code constant debug else elseif endfunction endglobals endif
endinterface endlibrary endloop endmethod endmodule endscope endstruct endtype
exitwhen extends false function globals handle if implement initializer integer
interface library local loop method module native needs nothing not null or
private public real requires return returns scope set static string struct takes
then this thistype true type uses
"""
SYMBOL = re.compile(
    r"(?m)^[ \t]*(?:(?:private|public|static|constant|stub)\s+)*"
    r"(function|native|method|library|scope|struct|interface|module|type)"
    r"[ \t]+([A-Za-z_]\w*)[^\r\n]*"
)


def _signatures(text):
    return {match[2]: match[0].strip().split("//", 1)[0].rstrip()
            for match in SYMBOL.finditer(text)}


class _LineNumbers(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor

    def paintEvent(self, event):
        editor = self.editor
        painter = QPainter(self)
        painter.fillRect(event.rect(), QColor("#17191e"))
        block = editor.firstVisibleBlock()
        offset = editor.contentOffset()
        while block.isValid():
            top = int(editor.blockBoundingGeometry(block).translated(offset).top())
            if top > event.rect().bottom():
                break
            if block.isVisible():
                painter.setPen(QColor("#f4e5ca" if block == editor.textCursor().block() else "#8791a1"))
                painter.drawText(0, top, self.width() - 5, editor.fontMetrics().height(),
                                 Qt.AlignmentFlag.AlignRight, str(block.blockNumber() + 1))
            block = block.next()


class _SourceOverview(QWidget):
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.setFixedWidth(76)
        self.setToolTip("Обзор кода · нажмите для перехода")
        editor.updateRequest.connect(lambda *_: self.update())
        self.cache_key = None
        self.lines = []

    def paintEvent(self, event):
        editor = self.editor
        document = editor.document()
        count = document.blockCount()
        height = self.height()
        scale = min(2.0, height / max(1, count))
        key = document.revision(), height
        if self.cache_key != key:
            self.lines.clear()
            block = document.firstBlock()
            while block.isValid():
                y = int(block.blockNumber() * scale)
                line = block.text()
                if line.strip():
                    start = min(28, (len(line) - len(line.lstrip())) * 2)
                    declaration = SYMBOL.match(line) is not None
                    if self.lines and self.lines[-1][0] == y:
                        if not declaration:
                            block = block.next()
                            continue
                        self.lines.pop()
                    self.lines.append((y, start, min(62 - start, len(line.strip())), declaration))
                block = block.next()
            self.cache_key = key
        painter = QPainter(self)
        painter.fillRect(event.rect(), QColor("#121418"))
        first = editor.firstVisibleBlock().blockNumber()
        visible = editor.viewport().height() // editor.fontMetrics().lineSpacing()
        painter.fillRect(0, int(first * scale), self.width(), max(5, int(visible * scale)), QColor("#303641"))
        for y, start, length, declaration in self.lines:
            painter.setPen(QColor("#ba9558" if declaration else "#586777"))
            painter.drawLine(start + 6, y, start + 6 + length, y)
        painter.setPen(QColor("#ef777d"))
        for number in editor.problems:
            y = int(number * scale)
            painter.drawLine(self.width() - 5, y, self.width() - 1, y)

    def mousePressEvent(self, event):
        count = self.editor.blockCount()
        scale = min(2.0, self.height() / max(1, count))
        if event.button() == Qt.MouseButton.LeftButton and scale:
            number = min(count - 1, int(event.position().y() / scale))
            self.editor.setTextCursor(QTextCursor(self.editor.document().findBlockByNumber(number)))
            self.editor.centerCursor()
            self.editor.setFocus()


class _SourceEdit(QPlainTextEdit):
    PAIRS = {"(": ")", "[": "]", "{": "}", '"': '"', "'": "'"}

    signatureChanged = Signal(str)
    NON_CODE = re.compile(r'"(?:[^"\\]|\\.)*"|//.*$|"(?:[^"\\]|\\.)*$')

    def __init__(self, symbols, paths=lambda _directive: ()):
        super().__init__()
        self.symbols = symbols
        self.paths = paths
        self.path_completion = False
        self.secondary = []
        self.tab_width = 4
        self.use_spaces = True
        self.auto_complete = True
        self.gutter = _LineNumbers(self)
        self.blockCountChanged.connect(self._update_gutter)
        self.updateRequest.connect(lambda _rect, _dy: self.gutter.update())
        self.cursorPositionChanged.connect(self._cursor_changed)
        self.model = QStringListModel(self)
        self.completer = QCompleter(self.model, self)
        self.completer.setWidget(self)
        self.completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.completer.setMaxVisibleItems(8)
        self.completer.activated[str].connect(self._complete)
        self.completer.highlighted[str].connect(self._hint)
        self.signatures = {}
        self.problems = {}

    def viewportEvent(self, event):
        if event.type() == QEvent.Type.ToolTip:
            line = self.cursorForPosition(event.pos()).blockNumber()
            if messages := self.problems.get(line):
                QToolTip.showText(event.globalPos(), "\n".join(messages), self.viewport())
                return True
            QToolTip.hideText()
        return super().viewportEvent(event)

    def configure(self, width, spaces, automatic):
        self.tab_width, self.use_spaces, self.auto_complete = width, spaces, automatic
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * width)
        self._update_gutter()

    def _update_gutter(self):
        width = self.fontMetrics().horizontalAdvance("9") * len(str(self.blockCount())) + 12
        self.setViewportMargins(width, 0, 0, 0)
        rect = self.contentsRect()
        self.gutter.setGeometry(QRect(rect.left(), rect.top(), width, rect.height()))
        self.gutter.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_gutter()

    def _cursor_changed(self):
        line = QTextEdit.ExtraSelection()
        line.cursor = self.textCursor()
        line.cursor.clearSelection()
        line.format.setBackground(QColor("#22262e"))
        line.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
        self._paint_markers(line)
        self.gutter.update()
        if not self.completer.popup().isVisible():
            self._call_hint()

    def _paint_markers(self, current_line=None):
        if current_line is None:
            selections = self.extraSelections()
            current_line = next((item for item in selections
                                 if item.format.boolProperty(QTextFormat.Property.FullWidthSelection)), None)
        markers = [current_line] if current_line else []
        for cursor in self.secondary:
            marker = QTextEdit.ExtraSelection()
            marker.cursor = QTextCursor(cursor)
            if not marker.cursor.hasSelection():
                if not marker.cursor.atBlockEnd():
                    marker.cursor.movePosition(QTextCursor.MoveOperation.NextCharacter,
                                               QTextCursor.MoveMode.KeepAnchor)
                else:
                    marker.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
            marker.format.setBackground(QColor("#645129"))
            markers.append(marker)
        for number in self.problems:
            block = self.document().findBlockByNumber(number)
            if not block.isValid():
                continue
            marker = QTextEdit.ExtraSelection()
            marker.cursor = QTextCursor(block)
            marker.cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            marker.format.setUnderlineStyle(QTextCharFormat.UnderlineStyle.WaveUnderline)
            marker.format.setUnderlineColor(QColor("#ef777d"))
            markers.append(marker)
        self.setExtraSelections(markers)
        self.viewport().update()

    def _call_hint(self):
        code = self.NON_CODE.sub(lambda match: " " * len(match[0]), self._before_cursor())
        stack = []
        for token in re.finditer(r"([A-Za-z_]\w*)?[ \t]*\(|\)", code):
            if token[0] == ")":
                if stack:
                    stack.pop()
            else:
                stack.append(token[1])
        name = next((name for name in reversed(stack) if name), None)
        if name:
            self._hint(name)
        else:
            self.signatureChanged.emit("")

    def _before_cursor(self):
        cursor = self.textCursor()
        # QTextCursor offsets count UTF-16 code units.
        return cursor.block().text().encode("utf-16-le")[:2 * cursor.positionInBlock()].decode(
            "utf-16-le", errors="ignore")

    def _prefix(self):
        match = re.search(r"[A-Za-z_]\w*$", self._before_cursor())
        return match[0] if match else ""

    def _path_prefix(self, before):
        directive = re.match(r'^\s*//!\s*import\s+"([^"]*)$', before)
        if directive:
            return directive[1], True
        for match in re.finditer(self.NON_CODE, before):
            if match[0].startswith('"') and re.fullmatch(r'"(?:[^"\\]|\\.)*\\?', match[0]):
                return match[0][1:], False
        return None

    def _complete(self, word):
        cursor = self.textCursor()
        if self.path_completion:
            path = self._path_prefix(self._before_cursor())
            if path is None:
                return
            prefix, directive = path
            start = cursor.position() - len(prefix.encode("utf-16-le")) // 2
            # Replace the rest of this string, including any path suffix to the right.
            while not cursor.atBlockEnd() and self.document().characterAt(cursor.position()) != '"':
                cursor.movePosition(QTextCursor.MoveOperation.NextCharacter)
            cursor.setPosition(start, QTextCursor.MoveMode.KeepAnchor)
            cursor.insertText(word if directive else word.replace("\\", "\\\\"))
            self.setTextCursor(cursor)
            return
        start = cursor.position() - len(self._prefix().encode("utf-16-le")) // 2
        end = cursor.position()
        while re.fullmatch(r"\w", self.document().characterAt(end)):
            end += 1
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        cursor.insertText(word)
        self.setTextCursor(cursor)
        self._hint(word)

    def _hint(self, word):
        if self.path_completion:
            self.signatureChanged.emit(word)
            return
        signature = self.signatures.get(word, "")
        self.signatureChanged.emit(" ".join(signature.split()))

    def mousePressEvent(self, event):
        if not self.isReadOnly() and (
                (event.button() == Qt.MouseButton.LeftButton
                 and event.modifiers() == Qt.KeyboardModifier.AltModifier)
                or event.button() == Qt.MouseButton.MiddleButton):
            cursor = self.cursorForPosition(event.position().toPoint())
            if cursor.position() != self.textCursor().position():
                existing = next((item for item in self.secondary
                                 if item.position() == cursor.position()), None)
                if existing is None:
                    self.secondary.append(cursor)
                else:
                    self.secondary.remove(existing)
                self._paint_markers()
            return
        self._clear_cursors()
        super().mousePressEvent(event)

    def _clear_cursors(self):
        if self.secondary:
            self.secondary.clear()
            self._paint_markers()

    def _add_vertical_cursor(self, step):
        positions = [*self.secondary, self.textCursor()]
        edge = (min if step < 0 else max)(positions, key=lambda item: item.position())
        block = self.document().findBlockByNumber(edge.blockNumber() + step)
        if block.isValid():
            cursor = QTextCursor(block)
            cursor.setPosition(block.position() + min(edge.positionInBlock(), block.length() - 1))
            self.secondary.append(cursor)
            self._paint_markers()

    def _select_next_occurrence(self):
        primary = self.textCursor()
        if not primary.hasSelection():
            primary.select(QTextCursor.SelectionType.WordUnderCursor)
            self.setTextCursor(primary)
            return
        term = primary.selectedText()
        occupied = {(cursor.selectionStart(), cursor.selectionEnd())
                    for cursor in [primary, *self.secondary]}
        search = max(end for _, end in occupied)
        flags = QTextDocument.FindFlag.FindCaseSensitively
        for start in (search, 0):
            match = self.document().find(term, start, flags)
            while not match.isNull():
                if not any(match.selectionStart() < end and match.selectionEnd() > begin
                           for begin, end in occupied):
                    self.secondary.append(match)
                    self._paint_markers()
                    return
                match = self.document().find(term, match.selectionEnd(), flags)

    def _edit_cursors(self, action):
        primary = self.textCursor()
        # Live QTextCursors track changes at other positions and retain their selections.
        cursors = [primary, *self.secondary]
        ordered = sorted(cursors, key=lambda item: (item.selectionStart(), -item.selectionEnd()))
        previous_end = -1
        previous_start = -1
        edit = QTextCursor(self.document())
        edit.beginEditBlock()
        try:
            ranges = []
            for cursor in ordered:
                start, end = cursor.selectionStart(), cursor.selectionEnd()
                if start >= previous_end and start != previous_start:
                    ranges.append(cursor)
                    previous_start, previous_end = start, end
            for cursor in reversed(ranges):
                action(cursor)
        finally:
            edit.endEditBlock()
        self.secondary = [cursor for cursor in ranges if cursor is not primary]
        self.setTextCursor(primary)
        self._paint_markers()

    def insertFromMimeData(self, source):
        if self.secondary and source.hasText() and not self.isReadOnly():
            value = source.text().replace("\r\n", "\n").replace("\r", "\n")
            self._edit_cursors(lambda cursor: cursor.insertText(value))
            return
        super().insertFromMimeData(source)

    def _newline(self, cursor):
        before = cursor.block().text().encode("utf-16-le")[:2 * cursor.positionInBlock()].decode(
            "utf-16-le", errors="ignore")
        indent = re.match(r"[ \t]*", before)[0]
        code = self.NON_CODE.sub("", before).strip()
        if re.match(r"(?:(?:private|public|static)\s+)*(?:if|elseif|else|loop|globals|library|scope|struct|module|function|method)\b", code):
            indent += " " * self.tab_width if self.use_spaces else "\t"
        cursor.insertText("\n" + indent)

    def _selected_blocks(self, cursor):
        start, end = cursor.selectionStart(), cursor.selectionEnd()
        block = self.document().findBlock(start)
        yield block
        while block.next().isValid() and block.next().position() < end:
            block = block.next()
            yield block

    def change_lines(self, *, outdent=False, comment=False):
        if self.isReadOnly():
            return
        selection = self.textCursor()
        blocks = {block.blockNumber(): block for cursor in [selection, *self.secondary]
                  for block in self._selected_blocks(cursor)}
        uncomment = comment and all(block.text().lstrip().startswith("//") for block in blocks.values()
                                    if block.text().strip())
        cursor = QTextCursor(self.document())
        cursor.beginEditBlock()
        for number in sorted(blocks, reverse=True):
            block = blocks[number]
            text = block.text()
            prefix = re.match(r"[ \t]*", text)[0]
            cursor.setPosition(block.position())
            if comment:
                if not text.strip():
                    continue
                cursor.setPosition(block.position() + len(prefix))
                if uncomment:
                    size = 3 if text[len(prefix):].startswith("// ") else 2
                    cursor.setPosition(cursor.position() + size, QTextCursor.MoveMode.KeepAnchor)
                    cursor.removeSelectedText()
                else:
                    cursor.insertText("// ")
            elif outdent:
                count = 1 if text.startswith("\t") else min(
                    self.tab_width, len(text) - len(text.lstrip(" ")))
                cursor.setPosition(block.position() + count, QTextCursor.MoveMode.KeepAnchor)
                cursor.removeSelectedText()
            else:
                cursor.insertText(" " * self.tab_width if self.use_spaces else "\t")
        cursor.endEditBlock()
        self.setTextCursor(selection)

    def _type_pair(self, cursor, char):
        closing = self.PAIRS.get(char)
        if cursor.hasSelection() and closing:
            start, end = cursor.selectionStart(), cursor.selectionEnd()
            closing_cursor = QTextCursor(cursor)
            closing_cursor.setPosition(end)
            closing_cursor.insertText(closing)
            cursor.setPosition(start)
            cursor.insertText(char)
            cursor.setPosition(end + 1, QTextCursor.MoveMode.KeepAnchor)
            return
        position = cursor.position()
        following = self.document().characterAt(position)
        if not cursor.hasSelection() and char in self.PAIRS.values() and following == char:
            cursor.movePosition(QTextCursor.MoveOperation.Right)
            return
        cursor.insertText(char)
        if closing and (following.isspace() or following in (")", "]", "}", ",", ";")):
            cursor.insertText(closing)
            cursor.movePosition(QTextCursor.MoveOperation.Left)

    def keyPressEvent(self, event):
        popup = self.completer.popup()
        key = event.key()
        if popup.isVisible():
            if key in (Qt.Key.Key_Enter, Qt.Key.Key_Return, Qt.Key.Key_Tab):
                index = popup.currentIndex()
                if index.isValid():
                    self._complete(index.data())
                    popup.hide()
                    event.accept()
                    return
            if key == Qt.Key.Key_Escape:
                popup.hide()
                self.signatureChanged.emit("")
                event.accept()
                return
        modifiers = event.modifiers()
        ctrl = Qt.KeyboardModifier.ControlModifier
        alt = Qt.KeyboardModifier.AltModifier
        shift = Qt.KeyboardModifier.ShiftModifier
        if not self.isReadOnly():
            if modifiers == ctrl and key in (Qt.Key.Key_BracketLeft, Qt.Key.Key_BracketRight):
                self.change_lines(outdent=key == Qt.Key.Key_BracketLeft)
                return
            char = event.text()
            if not modifiers & (ctrl | alt) and (char in self.PAIRS or char in self.PAIRS.values()):
                popup.hide()
                self._edit_cursors(lambda cursor: self._type_pair(cursor, char))
                if char == "(":
                    self.signatures = self.symbols()
                    self._call_hint()
                return
            if modifiers == (ctrl | alt) and key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                popup.hide()
                self._add_vertical_cursor(-1 if key == Qt.Key.Key_Up else 1)
                return
            if modifiers == ctrl and key == Qt.Key.Key_D:
                popup.hide()
                self._select_next_occurrence()
                return
            if modifiers == (shift | alt) and key == Qt.Key.Key_Down:
                self._duplicate_lines()
                return
            if self.secondary and key == Qt.Key.Key_Escape:
                self._clear_cursors()
                return
        if not self.isReadOnly() and key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab) and modifiers in (
                Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier):
            if key == Qt.Key.Key_Backtab or modifiers == Qt.KeyboardModifier.ShiftModifier:
                self.change_lines(outdent=True)
            elif self.textCursor().hasSelection() or any(c.hasSelection() for c in self.secondary):
                self.change_lines()
            else:
                def indent(cursor):
                    before = cursor.block().text().encode("utf-16-le")[:2 * cursor.positionInBlock()]
                    column = len(before.decode("utf-16-le", errors="ignore").expandtabs(self.tab_width))
                    cursor.insertText(" " * (self.tab_width - column % self.tab_width)
                                      if self.use_spaces else "\t")
                self._edit_cursors(indent)
            return
        if not self.isReadOnly() and key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not modifiers:
            self._edit_cursors(self._newline)
            return
        explicit = key == Qt.Key.Key_Space and modifiers == Qt.KeyboardModifier.ControlModifier
        if self.secondary:
            if not modifiers and key == Qt.Key.Key_Backspace:
                self._edit_cursors(QTextCursor.deletePreviousChar)
                return
            if not modifiers and key == Qt.Key.Key_Delete:
                self._edit_cursors(QTextCursor.deleteChar)
                return
            if event.text().isprintable() and not (modifiers & (ctrl | alt)):
                self._edit_cursors(lambda cursor: cursor.insertText(event.text()))
                return
            if key in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down,
                       Qt.Key.Key_Home, Qt.Key.Key_End) or (modifiers == ctrl and key in
                       (Qt.Key.Key_Z, Qt.Key.Key_Y, Qt.Key.Key_X)):
                self._clear_cursors()
            super().keyPressEvent(event)
            return
        if not explicit:
            super().keyPressEvent(event)
        if self.isReadOnly():
            return
        line = self._before_cursor()
        code = self.NON_CODE.sub(lambda match: " " * len(match[0]), line)
        path = self._path_prefix(line)
        self.path_completion = path is not None
        if path is not None:
            prefix = re.sub(r"[\\/]+", r"\\", path[0]).casefold()
            if not explicit and (not self.auto_complete or not prefix
                                 or not (event.text().isprintable() or key == Qt.Key.Key_Backspace)):
                popup.hide()
                return
            paths = self.paths(path[1])
            matches = [name for name in paths if name.casefold().startswith(prefix)]
            if not matches and "\\" not in prefix:
                matches = [name for name in paths
                           if name.rsplit("\\", 1)[-1].casefold().startswith(prefix)]
            self._show_completions(matches, "")
            return
        if event.text() == "(":
            call = re.search(r"([A-Za-z_]\w*)\($", code)
            if call:
                self.signatures = self.symbols()
                self._call_hint()
        prefix = self._prefix()
        editing = event.text().isidentifier() or event.text().isdigit() or key == Qt.Key.Key_Backspace
        if not explicit and (not self.auto_complete or not editing or len(prefix) < 3
                             or code != line and not code.endswith(prefix)):
            popup.hide()
            return
        self.signatures = self.symbols()
        self._show_completions(sorted(self.signatures, key=str.casefold), prefix)

    def _duplicate_lines(self):
        self._clear_cursors()
        cursor = self.textCursor()
        blocks = list(self._selected_blocks(cursor))
        cursor.setPosition(blocks[-1].position() + blocks[-1].length() - 1)
        cursor.insertText("\n" + "\n".join(block.text() for block in blocks))
        self.setTextCursor(cursor)

    def _show_completions(self, items, prefix):
        popup = self.completer.popup()
        self.model.setStringList(items)
        self.completer.setCompletionPrefix(prefix)
        if not self.completer.completionCount():
            popup.hide()
            return
        popup.setCurrentIndex(self.completer.completionModel().index(0, 0))
        rect = self.cursorRect()
        rect.setWidth(min(max(280, popup.sizeHintForColumn(0) + popup.verticalScrollBar().sizeHint().width()),
                          self.screen().availableGeometry().width() - 24))
        self.completer.complete(rect)
        selected = popup.currentIndex()
        if selected.isValid():
            self._hint(selected.data())


class _CompileSignals(QObject):
    finished = Signal(object, object, object)


class CompilerError(RuntimeError):
    def __init__(self, message, source="", translated=False):
        super().__init__(message)
        self.source = source
        self.translated = translated


class _CompileTask(QRunnable):
    def __init__(self, text, language, compilers, args, scripts, map_root, *, runtime=False):
        super().__init__()
        self.text = text
        self.language = language
        self.compilers, self.args = compilers, args
        self.scripts = scripts
        self.map_root = map_root
        self.runtime = runtime
        self.signals = _CompileSignals()

    def run(self):
        try:
            output = self._run()
            self.signals.finished.emit(output, None, self)
        except Exception as exc:
            self.signals.finished.emit(None, exc, self)

    def _run(self):
        if self.runtime:
            if not (self.map_root / "war3map.j").is_file():
                raise CompilerError("В карте отсутствует war3map.j.")
            if not self.compilers["jass"] or not Path(self.compilers["jass"]).with_name("pjass.exe").is_file():
                raise CompilerError("Не найден pJass рядом с JassHelper.")
            if not all(Path(path).is_file() for path in self.scripts.values()):
                raise CompilerError("Укажите common.j и blizzard.j в настройках.")
            verify_game_script(self.map_root, self.compilers["jass"], self.scripts)
            return None
        for name in ("common", "blizzard"):
            if not Path(self.scripts[name]).is_file():
                raise FileNotFoundError(f"Укажите путь к {name}.j в настройках.")
        with tempfile.TemporaryDirectory(prefix="wc3_compile_") as temp:
            root = Path(temp)
            source = root / ("input.cj" if self.language == "cjass" else "input.j")
            source.write_bytes(self.text.encode("utf-8"))
            if self.language == "cjass":
                translated = root / "translated.j"
                self._run_command("cjass", source, translated, root)
                source = translated
            output = root / "compiled.j"
            self._run_command("jass", source, output, root)
            result = output.read_bytes()
            required = {"main", "config"}
            if not required.issubset(match[1] for match in FUNCTION.finditer(decode(result))):
                raise CompilerError("В результате компиляции отсутствует main или config.")
            return result

    def _run_command(self, kind, source, output, root):
        compiler = Path(self.compilers[kind])
        if kind == "jass" and compiler.stem.lower().startswith("pjass"):
            raise CompilerError("Для сборки выберите clijasshelper.exe. pJass проверяет готовый JASS.")
        if not compiler.is_file():
            raise FileNotFoundError(f"Укажите компилятор {kind} в настройках.")
        work = root / kind
        work.mkdir()
        local = work / compiler.name
        shutil.copy2(compiler, local)
        for item in compiler.parent.iterdir():
            if item.is_file() and (item.suffix.lower() in {".dll", ".conf", ".j"}
                                   or item.name.lower() == "pjass.exe"):
                shutil.copy2(item, work / item.name)
            elif item.is_dir() and item.name.lower() in {"bin", "lib"}:
                shutil.copytree(item, work / item.name)
        # JassHelper resolves imports from its working directory.
        if kind == "jass":
            for path in self.map_root.iterdir():
                if path.name.lower() in {"war3map.j", "war3map.wtg", "war3map.wct"}:
                    continue
                if not (work / path.name).exists() and path.is_file() and path.suffix.lower() in {".j", ".cj"}:
                    shutil.copy2(path, work / path.name)
            for path in self.map_root.rglob("*"):
                if path.parent == self.map_root or not path.is_file() or path.suffix.lower() not in {".j", ".cj"}:
                    continue
                target = work / path.relative_to(self.map_root)
                target.parent.mkdir(parents=True, exist_ok=True)
                if not target.exists():
                    shutil.copy2(path, target)

        values = dict(input=str(source), output=str(output), **self.scripts)
        args = [arg.strip('"').format(**values)
                for arg in shlex.split(self.args[kind], posix=False)]
        try:
            proc = subprocess.run([str(local), *args], capture_output=True, cwd=work, timeout=180,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired as exc:
            raise CompilerError(f"{compiler.name}: превышено время компиляции (180 с).") from exc
        status = proc.returncode & 0xffffffff
        if status >= 0xc0000000:
            details = " · ошибка доступа к памяти" if status == 0xc0000005 else ""
            raise CompilerError(f"{compiler.name}: сбой процесса 0x{status:08X}{details}.")
        log = work / "logs" / "compileerrors.txt"
        error_log = decode(log.read_bytes()).strip() if log.is_file() else ""
        if error_log == "0":
            error_log = ""
        if proc.returncode or error_log or not output.is_file() or not output.stat().st_size:
            stdout = decode(proc.stdout + b"\n" + proc.stderr).strip()
            message = error_log or stdout or f"Код завершения компилятора: {proc.returncode}"
            context = work / "logs" / "currentmapscript.j"
            if error_log:
                message = "\n".join(error_log.splitlines()[1:-1]) or error_log
            diagnostic_source = context if context.is_file() else source
            raise CompilerError(message, decode(diagnostic_source.read_bytes()),
                                diagnostic_source != source or source.suffix != ".j"
                                or self.language == "cjass")


class TriggerEditorDialog(QDialog):
    def __init__(self, path, compiler_paths, compiler_args, script_paths, map_root,
                 parent=None, trigger_data=b"", object_db=None, work_dir=None):
        super().__init__(parent)
        self.project = TriggerProject(Path(map_root), Path(path), trigger_data)
        self.map_root = Path(map_root).resolve()
        self.compiler_paths, self.compiler_args = compiler_paths, compiler_args
        self.script_paths = script_paths
        self.object_db = object_db
        self.object_target = None
        self.work_dir = Path(work_dir) if work_dir else self.map_root.parent
        self.draft_path = self.work_dir / "trigger-draft.json"
        self.draft_error = ""
        self.loaded_draft = None
        self.draft_sources = {}
        if self.draft_path.is_file() and not self.project.error:
            try:
                data = json.loads(self.draft_path.read_text(encoding="utf-8"))
                candidate = TriggerProject(Path(map_root), Path(path), trigger_data)
                self.draft_sources = candidate.restore_draft(data)
                self.project = candidate
                self.loaded_draft = candidate.draft(self.draft_sources)
            except (ValueError, OSError, KeyError, TypeError) as exc:
                self.draft_error = str(exc)
        self.folder_items = {}
        self.vscode_root = None
        self.external = {}
        self.api = {}
        for path in script_paths.values():
            if Path(path).is_file():
                self.api.update(_signatures(decode(Path(path).read_bytes())))
        self.api.update(_signatures(self.project.script))
        self.modified = False
        self._task = None
        self._resource_paths = None
        self._script_import_paths = ()
        self._live_cache = {}
        self._live_rendering = False
        self._live_timer = QTimer(self, interval=350, singleShot=True)
        self._live_timer.timeout.connect(self._check_while_typing)
        self.pool = QThreadPool(self)
        self.editors, self.items = {}, {}
        self.original = {}
        self.preferences = QSettings("wc3tools", "map_editor")
        self.tab_width = max(1, min(16, self.preferences.value("trigger/tab_width", 4, type=int)))
        self.use_spaces = self.preferences.value("trigger/use_spaces", True, type=bool)
        self.auto_complete = self.preferences.value("trigger/auto_complete", True, type=bool)
        self.setWindowTitle("Редактор триггеров")
        self.setObjectName("triggerWorkspace")
        self.setStyleSheet(WORKSPACE_STYLE)
        area = (parent.screen() if parent else self.screen()).availableGeometry()
        self.resize(min(1350, area.width() - 32), min(820, area.height() - 64))

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 6, 8, 3)
        root.setSpacing(5)
        toolbar = QHBoxLayout()
        self.language = QComboBox()
        for name in ("vJASS", "JASS", "cJASS"):
            self.language.addItem(name, name.lower())
        if not self.project.structured:
            self.language.setCurrentIndex(1)
        self.check_button = QPushButton("Проверить исходники")
        self.runtime_button = QPushButton("Проверить игровой JASS")
        self.save_button = QPushButton("Скомпилировать и сохранить")
        self.save_button.setObjectName("compileSave")
        self.close_button = QPushButton(tr("Закрыть"))
        toolbar.addWidget(self.language)
        toolbar.addWidget(self.save_button)
        toolbar.addStretch()
        settings = QPushButton("Настройки редактора…")
        settings.clicked.connect(self._editor_settings)
        toolbar.addWidget(self.close_button)
        root.addLayout(toolbar)

        actions = QHBoxLayout()
        self.folder_button = QPushButton("Новая папка")
        self.file_button = QPushButton("Новый триггер")
        self.import_button = QPushButton("Импорт триггеров из карты…")
        self.trigger_data = trigger_data
        self.vscode_button = QPushButton("Открыть в VS Code")
        self.read_button = QPushButton("Загрузить из VS Code")
        self.object_button = QPushButton("Вставить ID объекта…")
        self.region_button = QPushButton("Вставить область…")
        self.draft_button = QPushButton("Сохранить черновик")
        self.goto_object_button = QPushButton("Перейти к объекту")
        more = QToolButton()
        more.setText("Действия")
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(more)
        for button in (self.check_button, self.runtime_button, settings, self.folder_button,
                       self.file_button, self.import_button, self.object_button, self.region_button, self.draft_button,
                       self.vscode_button, self.read_button, self.goto_object_button):
            button.setParent(self)
            button.hide()
            action = menu.addAction(button.text(), button.click)
            menu.aboutToShow.connect(lambda a=action, b=button: a.setEnabled(b.isEnabled()))
        more.setMenu(menu)
        actions.addWidget(more)
        self.sidebar_button = QToolButton()
        self.sidebar_button.setText("Проводник")
        self.sidebar_button.setCheckable(True)
        self.sidebar_button.setChecked(area.width() >= 900)
        actions.addWidget(self.sidebar_button)
        project_find_button = QToolButton()
        project_find_button.setText("Поиск по файлам")
        project_find_button.clicked.connect(self._show_project_search)
        actions.addWidget(project_find_button)
        live = QToolButton()
        live.setText("Проверка")
        live.setToolTip("Проверять синтаксис при вводе")
        live.setCheckable(True)
        live.setChecked(True)
        self.language.currentIndexChanged.connect(lambda: self._live_timer.start())
        live.toggled.connect(lambda: self._live_timer.start())
        self.live_check = live
        actions.addWidget(live)
        keys = QToolButton()
        keys.setText("Клавиши")
        keys.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        keys_menu = QMenu(keys)
        keys.setMenu(keys_menu)
        for caption in (
                "Автодополнение — Ctrl+Пробел", "Перейти к строке — Ctrl+G",
                "Найти / заменить — Ctrl+F / Ctrl+H", "Закомментировать — Ctrl+/",
                "Отступ / убрать отступ — Ctrl+] / Ctrl+[",
                "Поиск по всем файлам — Ctrl+Shift+F",
                "Добавить курсор — Alt+щелчок, средняя кнопка или Ctrl+Alt+↑ / ↓",
                "Выделить следующее совпадение — Ctrl+D", "Оставить один курсор — Esc",
                "Дублировать строки — Shift+Alt+↓", "Следующая проблема — F8",
                "Сохранить черновик — Ctrl+S"):
            keys_menu.addAction(caption).setEnabled(False)
        actions.addWidget(keys)
        actions.addStretch()
        root.addLayout(actions)

        vertical = QSplitter(Qt.Orientation.Vertical)
        horizontal = QSplitter(Qt.Orientation.Horizontal)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabel("ПРОВОДНИК · ТРИГГЕРЫ")
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        remove = QShortcut(QKeySequence("Delete"), self.tree)
        remove.setContext(Qt.ShortcutContext.WidgetShortcut)
        remove.activated.connect(self._delete_selected)
        self.stack = QStackedWidget()
        sidebar = self.sidebar = QSplitter(Qt.Orientation.Vertical)
        sidebar.addWidget(self.tree)
        self.outline = QTreeWidget()
        self.outline.setHeaderLabels(["СИМВОЛЫ", "Строка"])
        self.outline.setRootIsDecorated(True)
        self.outline.setUniformRowHeights(True)
        self.outline.setColumnWidth(0, 216)
        self.outline.itemActivated.connect(self._go_to_symbol)
        self.outline.itemClicked.connect(self._go_to_symbol)
        symbols_panel = QWidget()
        symbols_layout = QVBoxLayout(symbols_panel)
        symbols_layout.setContentsMargins(0, 0, 0, 0)
        symbols_layout.setSpacing(3)
        self.symbol_filter = QLineEdit()
        self.symbol_filter.setPlaceholderText("Фильтр символов")
        self.symbol_filter.textChanged.connect(self._filter_outline)
        self.symbol_filter.returnPressed.connect(self._activate_filtered_symbol)
        symbols_layout.addWidget(self.symbol_filter)
        symbols_layout.addWidget(self.outline, 1)
        sidebar.addWidget(symbols_panel)
        self.project_search = QWidget()
        search_layout = QVBoxLayout(self.project_search)
        search_layout.setContentsMargins(0, 0, 0, 0)
        search_header = QHBoxLayout()
        self.project_query = QLineEdit()
        self.project_query.setPlaceholderText("Поиск по файлам")
        self.project_query.setClearButtonEnabled(True)
        self.project_case = QCheckBox("Регистр")
        self.project_words = QToolButton()
        self.project_words.setText("Ab")
        self.project_words.setCheckable(True)
        self.project_words.setToolTip("Только целые слова")
        self.project_regex = QToolButton()
        self.project_regex.setText(".*")
        self.project_regex.setCheckable(True)
        self.project_regex.setToolTip("Регулярное выражение")
        close_project_search = QToolButton()
        close_project_search.setText("×")
        close_project_search.setToolTip("Закрыть поиск по файлам")
        close_project_search.clicked.connect(self.project_search.hide)
        search_header.addWidget(self.project_query, 1)
        search_header.addWidget(self.project_case)
        search_header.addWidget(self.project_words)
        search_header.addWidget(self.project_regex)
        search_header.addWidget(close_project_search)
        search_layout.addLayout(search_header)
        self.project_results = QTreeWidget()
        self.project_results.setHeaderLabel("Результаты")
        self.project_results.itemActivated.connect(self._open_project_result)
        self.project_results.itemClicked.connect(self._open_project_result)
        search_layout.addWidget(self.project_results, 1)
        sidebar.addWidget(self.project_search)
        self.project_search.hide()
        self.project_search_timer = QTimer(self, interval=250, singleShot=True)
        self.project_search_timer.timeout.connect(self._search_project)
        self.project_query.textChanged.connect(lambda: self.project_search_timer.start())
        self.project_query.returnPressed.connect(self._search_project)
        for toggle in (self.project_case, self.project_words, self.project_regex):
            toggle.toggled.connect(lambda: self.project_search_timer.start())
        self.symbol_items = []
        sidebar.setSizes([400, 230])
        horizontal.addWidget(sidebar)
        sidebar.setVisible(self.sidebar_button.isChecked())
        self.sidebar_button.toggled.connect(sidebar.setVisible)
        self.outline_timer = QTimer(self, interval=180, singleShot=True)
        self.outline_timer.timeout.connect(self._update_outline)
        self.symbol_lines = []
        code_panel = QWidget()
        code_layout = QVBoxLayout(code_panel)
        code_layout.setContentsMargins(0, 0, 0, 0)
        code_layout.setSpacing(2)
        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setElideMode(Qt.TextElideMode.ElideRight)
        self.tabs.currentChanged.connect(self._select_tab)
        code_layout.addWidget(self.tabs)
        self.source_path = QLabel()
        self.source_path.setObjectName("sourcePath")
        self.source_path.setTextFormat(Qt.TextFormat.PlainText)
        self.source_path.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        code_layout.addWidget(self.source_path)
        self.search_panel = QWidget()
        search = QVBoxLayout(self.search_panel)
        search.setContentsMargins(0, 0, 0, 0)
        find_row = QHBoxLayout()
        search.addLayout(find_row)
        self.replace_row = QWidget()
        replace_row = QHBoxLayout(self.replace_row)
        replace_row.setContentsMargins(0, 0, 0, 0)
        search.addWidget(self.replace_row)
        self.find_text = QLineEdit()
        self.find_text.setPlaceholderText("Найти")
        self.replace_text = QLineEdit()
        self.replace_text.setPlaceholderText("Заменить на")
        self.match_case = QCheckBox("Регистр")
        previous = QPushButton("↑")
        previous.setToolTip("Предыдущее совпадение")
        following = QPushButton("↓")
        following.setToolTip("Следующее совпадение")
        self.replace_button = QPushButton("Заменить")
        self.replace_all_button = QPushButton("Заменить все")
        close_search = QPushButton("×")
        close_search.setToolTip("Закрыть поиск")
        for widget in (self.find_text, previous, following, self.match_case, close_search):
            find_row.addWidget(widget)
        for widget in (self.replace_text, self.replace_button, self.replace_all_button):
            replace_row.addWidget(widget)
        previous.clicked.connect(lambda: self._find(backward=True))
        following.clicked.connect(self._find)
        self.find_text.returnPressed.connect(self._find)
        self.replace_button.clicked.connect(self._replace_one)
        self.replace_all_button.clicked.connect(self._replace_all)
        close_search.clicked.connect(self._hide_search)
        self.search_panel.hide()
        code_layout.addWidget(self.search_panel)
        code_layout.addWidget(self.stack, 1)
        self.signature = QLabel()
        self.signature.setTextFormat(Qt.TextFormat.PlainText)
        self.signature.setFont(QFont("Consolas", 9))
        self.signature.setWordWrap(True)
        self.signature.setMinimumHeight(self.signature.fontMetrics().height() + 4)
        footer = QHBoxLayout()
        footer.addWidget(self.signature, 1)
        self.position = QLabel()
        self.position.setObjectName("sourcePosition")
        self.language.currentIndexChanged.connect(self._update_position)
        code_layout.addLayout(footer)
        vertical.addWidget(code_panel)
        horizontal.addWidget(vertical)
        horizontal.setStretchFactor(1, 1)
        for keys, action in (("Ctrl+F", self._show_search), ("Ctrl+H", lambda: self._show_search(True)),
                             ("F3", self._find), ("Shift+F3", lambda: self._find(backward=True)),
                             ("Ctrl+G", self._go_to_line), ("Ctrl+/", self._toggle_comment),
                             ("Ctrl+S", self.draft_button.click),
                             ("F8", self._next_problem),
                             ("Ctrl+Shift+O", self._focus_outline),
                             ("Ctrl+Shift+F", self._show_project_search),
                             ("Ctrl+Shift+M", self._toggle_problems)):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.activated.connect(action)
        horizontal.setSizes([285, 1065])
        self.diagnostics = QTableWidget(0, 3)
        self.diagnostics.setHorizontalHeaderLabels(["Файл", "Строка", "Сообщение"])
        self.diagnostics.horizontalHeader().setStretchLastSection(True)
        self.diagnostics.setMaximumHeight(300)
        self.diagnostics.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.diagnostics.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.diagnostics.verticalHeader().hide()
        problems_panel = QWidget()
        problems_layout = QVBoxLayout(problems_panel)
        problems_layout.setContentsMargins(0, 0, 0, 0)
        problems_layout.setSpacing(2)
        self.problems_button = QToolButton()
        self.problems_button.setCheckable(True)
        self.problems_button.setText("ПРОБЛЕМЫ  0")
        self.problems_button.toggled.connect(self.diagnostics.setVisible)
        problems_layout.addWidget(self.problems_button, alignment=Qt.AlignmentFlag.AlignLeft)
        problems_layout.addWidget(self.diagnostics)
        vertical.addWidget(problems_panel)
        vertical.setStretchFactor(0, 1)
        vertical.setCollapsible(1, False)
        self.diagnostics.hide()
        self._problems_preference = None
        self.problems_button.clicked.connect(self._remember_problems)
        model = self.diagnostics.model()
        model.rowsInserted.connect(self._update_diagnostics_visibility)
        model.rowsRemoved.connect(self._update_diagnostics_visibility)
        root.addWidget(horizontal, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        status_bar = QHBoxLayout()
        status_bar.addWidget(self.status, 1)
        status_bar.addWidget(self.position)
        root.addLayout(status_bar)

        if self.project.structured and not self.project.error:
            if self.project.HEADER in self.project.source:
                self._add_file("Код карты · MapHeader.j", self.project.HEADER,
                               self.project.source[self.project.HEADER],
                               decode(self.project.comment))
            self.folder_items = {key: QTreeWidgetItem(self.tree, [name])
                       for key, name in self.project.folders.items()
                       if key not in self.project.deleted_folders}
            for index, trigger in enumerate(self.project.triggers):
                if index in self.project.deleted_triggers:
                    continue
                suffix = "" if trigger.enabled else " (отключён)"
                if index in self.project.source:
                    self._add_file(trigger.name + ".j" + suffix, index,
                                   self.project.source[index], trigger.description,
                                   folder=self.folder_items[trigger.category])
                else:
                    kind = "Комментарий" if trigger.comment else "GUI-триггер"
                    generated = self._gui_source(trigger.symbol)
                    self._add_file(f"{trigger.name} ({kind}){suffix}", index, generated,
                                   trigger.description or kind,
                                   folder=self.folder_items[trigger.category], read_only=True)
        self._add_file("war3map.j", self.project.GENERATED,
                       self.draft_sources.get(self.project.GENERATED, self.project.script),
                       "Текущий игровой скрипт" if self.project.structured else "",
                       read_only=self.project.structured)
        self.tree.expandAll()
        self.tree.currentItemChanged.connect(self._select)
        first = next(iter(self.items.values()))
        self.tree.setCurrentItem(first)
        self.folder_button.clicked.connect(self._new_folder)
        self.file_button.clicked.connect(lambda: self._new_file(self.tree.currentItem()))
        self.import_button.clicked.connect(self._import_triggers)
        self.vscode_button.clicked.connect(self._open_vscode)
        self.read_button.clicked.connect(self._read_vscode)
        self.object_button.clicked.connect(self._insert_object)
        self.region_button.clicked.connect(self._insert_region)
        self.draft_button.clicked.connect(self._save_draft)
        self.goto_object_button.clicked.connect(self._goto_object)
        self.check_button.clicked.connect(lambda: self._compile(False))
        self.runtime_button.clicked.connect(lambda: self._compile(False, runtime=True))
        self.save_button.clicked.connect(lambda: self._compile(True))
        self.close_button.clicked.connect(self.reject)
        self.diagnostics.cellDoubleClicked.connect(self._go_to_diagnostic)
        self._set_busy(False)
        self._live_timer.start()
        if self.project.error:
            self.status.setText(f"Исходники триггеров недоступны · {self.project.error}")
        elif self.draft_error:
            self.status.setText(f"Черновик недоступен · {self.draft_error} · {self.draft_path}")
        elif self.loaded_draft:
            self.status.setText("Открыт черновик триггеров")

    def _active_editor(self):
        return next((editor for page, editor in self.editors.values()
                     if page == self.stack.currentWidget()), None)

    def _update_diagnostics_visibility(self, *_args):
        count = self.diagnostics.rowCount()
        self.problems_button.setText(f"ПРОБЛЕМЫ  {count}")
        if self._live_rendering:
            return
        expanded = self._problems_preference
        self.problems_button.setChecked(bool(count) if expanded is None else expanded)

    def _remember_problems(self, expanded):
        self._problems_preference = expanded

    def _toggle_problems(self):
        self.problems_button.click()

    def _clear_diagnostics(self):
        self.diagnostics.setRowCount(0)
        for _, editor in self.editors.values():
            if editor.problems:
                editor.problems.clear()
                editor._paint_markers()
                editor.overview.update()

    def _check_while_typing(self):
        if self._task is not None:
            return
        language = self.language.currentData()
        self._live_rendering = True
        try:
            self._clear_diagnostics()
            if not self.live_check.isChecked():
                return
            remaining = 150
            for index in self.original:
                editor = self.editors[index][1]
                revision = editor.document().revision()
                cached = self._live_cache.get(index)
                if cached is None or cached[:3] != (editor, revision, language):
                    issues = check_source(editor.toPlainText(), language)
                    self._live_cache[index] = (editor, revision, language, issues)
                else:
                    issues = cached[3]
                for line, message in issues[:remaining]:
                    self._diagnostic(message, index, line, repaint=False)
                if editor.problems:
                    editor._paint_markers()
                    editor.overview.update()
                remaining -= len(issues)
                if remaining <= 0:
                    break
        finally:
            self._live_rendering = False
            self._update_diagnostics_visibility()

    def _tab_for(self, index):
        return next((tab for tab in range(self.tabs.count()) if self.tabs.tabData(tab) == index), -1)

    def _select_tab(self, tab):
        if tab >= 0 and (item := self.items.get(self.tabs.tabData(tab))) is not None:
            self.tree.setCurrentItem(item)
            self.editors[self.tabs.tabData(tab)][1].setFocus()

    def _update_position(self):
        editor = self._active_editor()
        if editor is None:
            self.position.clear()
            return
        cursor = editor.textCursor()
        column = len(editor._before_cursor().expandtabs(editor.tab_width)) + 1
        mode = "   ·   Только чтение" if editor.isReadOnly() else ""
        self.position.setText(f"Строка {cursor.blockNumber() + 1}, столбец {column}   ·   {self.language.currentText()}{mode}")
        index = self.tabs.tabData(self.tabs.currentIndex())
        item = self.items.get(index)
        if item is not None:
            symbol = bisect_right(self.symbol_lines, cursor.blockNumber()) - 1
            title = self.symbol_items[symbol].text(0) if symbol >= 0 else ""
            path = [item.text(0), title] if title else [item.text(0)]
            while (item := item.parent()) is not None:
                path.insert(0, item.text(0))
            self.source_path.setText("  ›  ".join(path))

    def _update_outline(self):
        self.outline.clear()
        self.symbol_lines.clear()
        self.symbol_items.clear()
        editor = self._active_editor()
        if editor is None:
            return
        parents = []
        containers = {"library", "scope", "struct", "interface", "module", "globals"}
        block = editor.document().firstBlock()
        while block.isValid():
            if block.previous().userState() != 1:
                code = block.text()
                end = code.strip().split("//", 1)[0].rstrip()
                if parents and end == "end" + parents[-1][0]:
                    parents.pop()
                symbol = SYMBOL.match(code)
                if symbol:
                    kind, name = symbol.groups()
                elif end == "globals":
                    kind, name = "globals", ""
                elif parents and parents[-1][0] == "globals" and (variable := re.match(
                        r"(?:(?:constant|private|public)\s+)*\w+\s+(?:array\s+)?([A-Za-z_]\w*)\b",
                        end)):
                    kind, name = "global", variable[1]
                else:
                    block = block.next()
                    continue
                item = QTreeWidgetItem([(f"{kind} {name}").strip(), str(block.blockNumber() + 1)])
                item.setToolTip(0, code.strip())
                item.setData(0, Qt.ItemDataRole.UserRole, QTextCursor(block))
                if parents:
                    parents[-1][1].addChild(item)
                else:
                    self.outline.addTopLevelItem(item)
                self.symbol_lines.append(block.blockNumber())
                self.symbol_items.append(item)
                if kind in containers:
                    parents.append((kind, item))
            block = block.next()
        self.outline.expandAll()
        self._filter_outline(self.symbol_filter.text())
        self._update_position()

    def _filter_outline(self, query):
        query = query.strip().casefold()
        for item in reversed(self.symbol_items):
            visible = query in item.text(0).casefold() or any(
                not item.child(row).isHidden() for row in range(item.childCount()))
            item.setHidden(not visible)

    def _activate_filtered_symbol(self):
        for item in self.symbol_items:
            if not item.isHidden() and self.symbol_filter.text().strip().casefold() in item.text(0).casefold():
                self.outline.setCurrentItem(item)
                self._go_to_symbol(item, 0)
                break

    def _show_project_search(self):
        self.sidebar_button.setChecked(True)
        self.project_search.show()
        editor = self._active_editor()
        selection = editor.textCursor().selectedText() if editor else ""
        if selection and "\u2029" not in selection:
            self.project_query.setText(selection)
        self.project_query.setFocus()
        self.project_query.selectAll()
        self._search_project()

    def _search_project(self):
        self.project_results.clear()
        query = self.project_query.text()
        if not query:
            self.project_results.setHeaderLabel("Результаты")
            return
        flags = QTextDocument.FindFlag(0)
        if self.project_case.isChecked():
            flags |= QTextDocument.FindFlag.FindCaseSensitively
        if self.project_words.isChecked():
            flags |= QTextDocument.FindFlag.FindWholeWords
        if self.project_regex.isChecked():
            query = QRegularExpression(query)
            if not query.isValid():
                self.project_results.setHeaderLabel(query.errorString())
                return
        count, limit = 0, 500
        for index, (_, editor) in self.editors.items():
            document = editor.document()
            position = 0
            group = None
            while position < document.characterCount() and count < limit:
                found = document.find(query, position, flags)
                if found.isNull():
                    break
                if group is None:
                    group = QTreeWidgetItem(self.project_results, [self.project.filename(index)])
                line = found.blockNumber() + 1
                item = QTreeWidgetItem(group, [f"{line}  {found.block().text().strip()}"])
                item.setData(0, Qt.ItemDataRole.UserRole, (index, found))
                position = max(found.selectionStart() + 1, found.selectionEnd())
                count += 1
            if count >= limit:
                break
        self.project_results.setHeaderLabel(f"Совпадения · {count}{'+' if count == limit else ''}")
        self.project_results.expandAll()

    def _open_project_result(self, item, _column):
        result = item.data(0, Qt.ItemDataRole.UserRole)
        if result is None or self._task:
            return
        index, cursor = result
        if index in self.editors:
            self.tree.setCurrentItem(self.items[index])
            editor = self.editors[index][1]
            if cursor.document() == editor.document():
                editor.setTextCursor(cursor)
                editor.centerCursor()
                editor.setFocus()

    def _focus_outline(self):
        if self._task or not self.outline.topLevelItemCount():
            return
        self.sidebar_button.setChecked(True)
        self.symbol_filter.setFocus()
        self.symbol_filter.selectAll()

    def _go_to_symbol(self, item, _column):
        editor = self._active_editor()
        if editor is None or self._task:
            return
        cursor = item.data(0, Qt.ItemDataRole.UserRole)
        if cursor.document() == editor.document():
            editor.setTextCursor(cursor)
            editor.centerCursor()
            editor.setFocus()

    def _editor_settings(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Настройки редактора")
        form = QFormLayout(dialog)
        width = QSpinBox()
        width.setRange(1, 16)
        width.setValue(self.tab_width)
        spaces = QCheckBox("Вставлять пробелы при Tab")
        spaces.setChecked(self.use_spaces)
        automatic = QCheckBox("Показывать список при вводе")
        automatic.setChecked(self.auto_complete)
        form.addRow("Ширина табуляции", width)
        form.addRow(spaces)
        form.addRow(automatic)
        hint = QLabel("Ctrl+Space — подсказки · Ctrl+/ — комментарий · Ctrl+G — строка")
        form.addRow(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.Accepted:
            return
        self.tab_width, self.use_spaces, self.auto_complete = width.value(), spaces.isChecked(), automatic.isChecked()
        for key, value in (("tab_width", self.tab_width), ("use_spaces", self.use_spaces),
                           ("auto_complete", self.auto_complete)):
            self.preferences.setValue(f"trigger/{key}", value)
        for _, editor in self.editors.values():
            editor.configure(self.tab_width, self.use_spaces, self.auto_complete)

    def _update_search_actions(self):
        editor = self._active_editor()
        editable = editor is not None and not editor.isReadOnly()
        for widget in (self.replace_text, self.replace_button, self.replace_all_button):
            widget.setEnabled(editable)

    def _show_search(self, replace=False):
        if self._task:
            return
        editor = self._active_editor()
        if editor and editor.textCursor().hasSelection():
            text = editor.textCursor().selectedText()
            if "\u2029" not in text:
                self.find_text.setText(text)
        self.replace_row.setVisible(replace)
        self.search_panel.show()
        self._update_search_actions()
        field = self.replace_text if replace and self.replace_text.isEnabled() and self.find_text.text() else self.find_text
        field.setFocus()
        field.selectAll()

    def _hide_search(self):
        self.search_panel.hide()
        editor = self._active_editor()
        if editor:
            editor.setFocus()

    def _find_flags(self, backward=False):
        flags = QTextDocument.FindFlag(0)
        if self.match_case.isChecked():
            flags |= QTextDocument.FindFlag.FindCaseSensitively
        if backward:
            flags |= QTextDocument.FindFlag.FindBackward
        return flags

    def _find(self, *, backward=False):
        editor = self._active_editor()
        text = self.find_text.text()
        if self._task or not editor or not text:
            return False
        flags = self._find_flags(backward)
        if not editor.find(text, flags):
            origin = editor.textCursor()
            editor.moveCursor(QTextCursor.MoveOperation.End if backward else QTextCursor.MoveOperation.Start)
            if not editor.find(text, flags):
                editor.setTextCursor(origin)
                self.status.setText("Совпадений нет")
                return False
        return True

    def _replace_one(self):
        editor = self._active_editor()
        query = self.find_text.text()
        if not editor or editor.isReadOnly() or not query:
            return
        current = editor.textCursor().selectedText()
        same = current == query if self.match_case.isChecked() else current.casefold() == query.casefold()
        if same or self._find():
            cursor = editor.textCursor()
            cursor.insertText(self.replace_text.text())
            editor.setTextCursor(cursor)
            self._find()

    def _replace_all(self):
        editor = self._active_editor()
        query = self.find_text.text()
        if not editor or editor.isReadOnly() or not query:
            return
        document = editor.document()
        cursor = QTextCursor(document)
        count = 0
        cursor.beginEditBlock()
        while not (match := document.find(query, cursor, self._find_flags())).isNull():
            match.insertText(self.replace_text.text())
            cursor.setPosition(match.position())
            count += 1
        cursor.endEditBlock()
        self.status.setText(f"Заменено совпадений: {count}")

    def _go_to_line(self):
        editor = self._active_editor()
        if not editor or self._task:
            return
        line, ok = QInputDialog.getInt(self, "Перейти к строке", "Строка",
                                       editor.textCursor().blockNumber() + 1, 1, editor.blockCount())
        if ok:
            editor.setTextCursor(QTextCursor(editor.document().findBlockByNumber(line - 1)))
            editor.centerCursor()
            editor.setFocus()

    def _toggle_comment(self):
        editor = self._active_editor()
        if editor and not self._task:
            editor.change_lines(comment=True)

    def _tree_menu(self, point):
        item = self.tree.itemAt(point)
        if item is not None:
            self.tree.setCurrentItem(item)
        menu = QMenu(self.tree)
        if self._task is None and self.project.structured and not self.project.error:
            menu.addAction("Добавить категорию…", self._new_folder)
            menu.addAction("Добавить триггер…", lambda: self._new_file(item))
        if self._can_delete(item):
            if not menu.isEmpty():
                menu.addSeparator()
            menu.addAction("Удалить", self._delete_selected, QKeySequence("Delete"))
        if not menu.isEmpty():
            menu.exec(self.tree.viewport().mapToGlobal(point))

    def _can_delete(self, item):
        if item is None or self._task or not self.project.structured or self.project.error:
            return False
        index = item.data(0, Qt.ItemDataRole.UserRole)
        return item in self.folder_items.values() or isinstance(index, int) and index >= 0

    def _delete_selected(self):
        item = self.tree.currentItem()
        if not self._can_delete(item):
            return
        key = next((key for key, folder in self.folder_items.items() if folder == item), None)
        if key is None:
            indices = [item.data(0, Qt.ItemDataRole.UserRole)]
            detail = f"Удалить триггер «{self.project.triggers[indices[0]].name}»?"
        else:
            indices = [index for index, trigger in enumerate(self.project.triggers)
                       if trigger.category == key and index not in self.project.deleted_triggers]
            detail = f"Удалить папку «{self.project.folders[key]}» и её триггеры ({len(indices)})?"
        if QMessageBox.question(self, "Удаление триггеров", detail,
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                                QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            return
        if key is None:
            self.project.remove_source(indices[0])
        else:
            self.project.remove_folder(key)
            del self.folder_items[key]
        self.tree.setCurrentItem(self.items[self.project.GENERATED])
        for index in indices:
            self.original.pop(index, None)
            self.external.pop(index, None)
            self.items.pop(index)
            tab = self._tab_for(index)
            if tab >= 0:
                self.tabs.removeTab(tab)
            page, _ = self.editors.pop(index)
            self.stack.removeWidget(page)
            page.deleteLater()
        parent = item.parent() or self.tree.invisibleRootItem()
        parent.removeChild(item)
        self.diagnostics.setRowCount(0)
        self._set_busy(False)
        self.status.setText("Удаление будет применено при сохранении карты")

    def _save_draft(self):
        if self.draft_error or not self._read_vscode(silent=True):
            return False
        draft = self.project.draft(self._snapshot())
        try:
            with tempfile.TemporaryDirectory(dir=self.work_dir) as temp:
                local = Path(temp) / self.draft_path.name
                local.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
                local.replace(self.draft_path)
        except OSError as exc:
            QMessageBox.warning(self, "Черновик", str(exc))
            return False
        self.loaded_draft = draft
        self.status.setText("Черновик сохранён в рабочей папке карты")
        return True

    def _completion_symbols(self):
        symbols = dict.fromkeys(JASS_KEYWORDS.split(), "")
        symbols.update(self.api)
        for code in self._snapshot().values():
            symbols.update(_signatures(code))
        return symbols

    def _map_resource_paths(self, directive=False):
        if self._resource_paths is None:
            def valid(name):
                name = name.replace("/", "\\")
                parts = name.split("\\")
                return (name and not re.search(r'[\x00-\x1f":]', name)
                        and not {"", ".", ".."}.intersection(parts)
                        and name.casefold() not in {"war3map.db", "(listfile)", "(attributes)", "(signature)"})

            extracted = {}
            for folder, _, filenames in os.walk(self.map_root):
                relative = Path(folder).relative_to(self.map_root)
                for filename in filenames:
                    name = str(relative / filename).replace("/", "\\")
                    if not valid(name):
                        continue
                    extracted.setdefault(name.casefold(), name)
            self._script_import_paths = tuple(extracted[key] for key in sorted(extracted)
                                              if key.endswith((".j", ".cj")))
            # MPQ extraction can flatten names. Preserve the names the game sees.
            try:
                archived = decode((self.map_root / "(listfile)").read_bytes()).splitlines()
            except OSError:
                archived = []
            try:
                _, imports = read_import_table(self.map_root / "war3map.imp")
            except (OSError, ValueError):
                imports = []
            for flags, name in imports:
                name = name.replace("/", "\\")
                if flags in (5, 8) and not name.casefold().startswith("war3mapimported\\"):
                    name = "war3mapImported\\" + name
                archived.append(name)
            canonical = {name.replace("/", "\\").casefold(): name.replace("/", "\\")
                         for name in archived if valid(name)}
            nested_names = {key.rsplit("\\", 1)[-1] for key in canonical if "\\" in key}
            canonical.update((key, name) for key, name in extracted.items()
                             if key not in canonical and key not in nested_names)
            self._resource_paths = tuple(canonical[key] for key in sorted(canonical))
        return self._script_import_paths if directive else self._resource_paths

    def _import_triggers(self):
        path, _ = QFileDialog.getOpenFileName(self, "Карта-источник", str(self.map_root.parent),
                                               "Карты Warcraft III (*.w3x *.w3m)")
        if not path:
            return
        try:
            with tempfile.TemporaryDirectory(prefix="wc3-trigger-import-") as temp:
                archive = MPQ(path)
                for name in ("war3map.wtg", "war3map.wct"):
                    if not archive.extract(name, temp, verbose=False):
                        raise ValueError(f"В карте отсутствует {name}.")
                script = (archive.extract("war3map.j", temp, verbose=False)
                          or archive.extract(r"scripts\war3map.j", temp, verbose=False)
                          or Path(temp) / "war3map.j")
                donor = TriggerProject(Path(temp), script, self.trigger_data)
                if donor.error:
                    raise ValueError(donor.error)
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, "Импорт триггеров", str(exc))
            return

        dialog = QDialog(self)
        dialog.setWindowTitle("Импорт триггеров")
        dialog.resize(570, 510)
        layout = QVBoxLayout(dialog)
        explanation = QLabel("Выберите папки и триггеры. GUI-триггеры импортируются как JASS "
                             "из игрового скрипта. Зависимости от переменных, объектов, "
                             "регионов и ресурсов карты-источника нужно перенести отдельно.")
        explanation.setWordWrap(True)
        layout.addWidget(explanation)
        tree = QTreeWidget()
        tree.setHeaderLabel("Папки и триггеры")
        layout.addWidget(tree, 1)
        folders = {key: QTreeWidgetItem(tree, [name]) for key, name in donor.folders.items()}
        items = []
        for trigger in donor.triggers:
            suffix = " (комментарий)" if trigger.comment else (" (GUI → JASS)" if not trigger.custom else "")
            item = QTreeWidgetItem(folders[trigger.category], [trigger.name + suffix])
            item.setCheckState(0, Qt.CheckState.Checked)
            item.setToolTip(0, trigger.description)
            items.append(item)
        for item in folders.values():
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsAutoTristate)
            item.setCheckState(0, Qt.CheckState.Checked)
        tree.expandAll()
        header = QCheckBox("Добавить общий код и комментарий карты")
        header.setEnabled(donor.HEADER in donor.source and self.project.HEADER in self.project.source)
        layout.addWidget(header)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Импортировать")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if not dialog.exec():
            return
        try:
            indexes = [index for index, item in enumerate(items) if item.checkState(0) == Qt.CheckState.Checked]
            folder_keys = [key for key, item in folders.items() if item.checkState(0) == Qt.CheckState.Checked]
            added = self.project.import_triggers(donor, indexes, folder_keys)
        except ValueError as exc:
            QMessageBox.warning(self, "Импорт триггеров", str(exc))
            return
        for key, name in self.project.folders.items():
            if key not in self.folder_items and key not in self.project.deleted_folders:
                self.folder_items[key] = QTreeWidgetItem(self.tree, [name])
        for index in added:
            trigger = self.project.triggers[index]
            name = trigger.name + (" (комментарий)" if trigger.comment else ".j")
            if not trigger.enabled:
                name += " (отключён)"
            self._add_file(name, index, self.project.source.get(index, ""), trigger.description,
                           folder=self.folder_items[trigger.category], read_only=trigger.comment)
        if header.isChecked():
            editor = self.editors[self.project.HEADER][1]
            comment = "\n".join(f"// {line}" for line in decode(donor.comment).splitlines())
            cursor = QTextCursor(editor.document())
            cursor.movePosition(QTextCursor.MoveOperation.End)
            cursor.insertText("\n\n" + "\n".join(part for part in
                              (comment, donor.source[donor.HEADER]) if part))
        self.tree.expandAll()
        if added:
            self.tree.setCurrentItem(self.items[added[0]])
        self._set_busy(False)
        self._live_timer.start()
        if self.project_search.isVisible():
            self.project_search_timer.start()
        self.status.setText(f"Импортировано триггеров и комментариев: {len(added)}")

    def _new_folder(self):
        name, ok = QInputDialog.getText(self, "Новая папка", "Имя папки")
        if not ok:
            return
        try:
            key = self.project.add_folder(name)
        except ValueError as exc:
            QMessageBox.warning(self, "Новая папка", str(exc))
            return
        item = QTreeWidgetItem(self.tree, [self.project.folders[key]])
        self.folder_items[key] = item
        self.tree.setCurrentItem(item)
        self.status.setText("Папка будет добавлена при сохранении карты")
        return key

    def _new_file(self, current=None):
        category = next((key for key, item in self.folder_items.items()
                         if current is not None and item in (current, current.parent())), None)
        if category is None:
            if not self.folder_items:
                category = self._new_folder()
                if category is None:
                    return
            else:
                folders = {self.project.folders[key]: key for key in self.folder_items}
                folder, ok = QInputDialog.getItem(self, "Новый триггер", "Категория",
                                                  list(folders), editable=False)
                if not ok:
                    return
                category = folders[folder]
        name, ok = QInputDialog.getText(self, "Новый триггер", "Имя файла")
        if not ok:
            return
        try:
            index = self.project.add_source(name, category, self.language.currentData())
        except ValueError as exc:
            QMessageBox.warning(self, "Новый триггер", str(exc))
            return
        parent = self.folder_items[category]
        self._add_file(self.project.triggers[index].name + ".j", index,
                       self.project.source[index], folder=parent)
        parent.setExpanded(True)
        self.tree.setCurrentItem(self.items[index])
        self.editors[index][1].setFocus()
        self.status.setText("Триггер будет добавлен при сохранении карты")

    def _insert_object(self):
        page = self.stack.currentWidget()
        editor = next((editor for widget, editor in self.editors.values() if widget == page), None)
        if editor is None or editor.isReadOnly():
            return
        picker = ObjectListPickerDialog(self.object_db, work_dir=self.map_root,
                                        parent=self, kinds=list(KIND_LABELS), multi=False)
        if picker.exec() != QDialog.Accepted:
            return
        raw = picker.selected()
        if len(raw) == 4 and raw.isascii() and raw.isalnum():
            editor.insertPlainText(f"'{raw}'")
            editor.setFocus()

    def _insert_region(self):
        page = self.stack.currentWidget()
        editor = next((editor for widget, editor in self.editors.values() if widget == page), None)
        if editor is None or editor.isReadOnly():
            return
        region_path = self.map_root / "war3map.w3r"
        try:
            _version, regions = read_regions(region_path.read_bytes() if region_path.is_file() else b"")
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Вставить область", str(exc))
            return
        if not regions:
            QMessageBox.information(self, "Вставить область", "На карте пока нет областей.")
            return
        symbols = region_jass_symbols(regions)
        choices = {f"{region.name} · {symbols[region.region_id]}": symbols[region.region_id]
                   for region in regions}
        choice, ok = QInputDialog.getItem(self, "Вставить область", "Область",
                                          list(choices), editable=False)
        if ok:
            editor.insertPlainText(choices[choice])
            editor.setFocus()

    def _goto_object(self):
        editor = next(editor for page, editor in self.editors.values() if page == self.stack.currentWidget())
        cursor = editor.textCursor()
        line = cursor.block().text()
        literal = next((match[1] for match in re.finditer(r"'([A-Za-z0-9]{4})'", line)
                        if match.start() <= cursor.positionInBlock() <= match.end()), "")
        if not literal:
            literal, ok = QInputDialog.getText(self, "Перейти к объекту", "ID объекта")
            if not ok:
                return
            literal = literal.strip().strip("'")
        candidates = {kind: row for kind in KIND_LABELS if (row := self.object_db.get_object(kind, literal))}
        if not candidates:
            QMessageBox.information(self, "Объект", f"Объект «{literal}» не найден.")
            return
        kind = next(iter(candidates))
        if len(candidates) > 1:
            labels = {f"{KIND_LABELS[key]} · {row.label}": key for key, row in candidates.items()}
            label, ok = QInputDialog.getItem(self, "Перейти к объекту", "Объект",
                                             list(labels), editable=False)
            if not ok:
                return
            kind = labels[label]
        if not self._read_vscode(silent=True):
            return
        if self.project.structure_changed or self._snapshot() != self.original:
            if not self._save_draft():
                QMessageBox.warning(self, "Черновик", "Сначала сохраните текущие изменения.")
                return
        self.object_target = (kind, literal)
        self.accept()

    @staticmethod
    def _vscode_name(name):
        value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).rstrip(". ") or "_"
        if re.fullmatch(r"(?i:con|prn|aux|nul|com[0-9]|lpt[0-9])", value.split(".")[0]):
            value = "_" + value
        return value

    def _open_vscode(self):
        cli = shutil.which("code.exe") or shutil.which("code")
        candidates = [Path(r"D:\Programs\Microsoft VS Code\Code.exe")]
        if cli:
            path = Path(cli)
            candidates.insert(0, path if path.suffix.lower() == ".exe"
                              else path.parent.parent / "Code.exe")
        code = next((path for path in candidates if path.is_file()), None)
        if code is None:
            QMessageBox.warning(self, "VS Code", "Не найден Code.exe.")
            return
        if not self._read_vscode(silent=True):
            return
        try:
            if self.vscode_root is None:
                self.vscode_root = Path(tempfile.mkdtemp(prefix="triggers-", dir=self.work_dir))
            self._export_vscode(self._snapshot())
        except OSError as exc:
            QMessageBox.warning(self, "VS Code", str(exc))
            return
        selection = self.tree.currentItem()
        index = selection.data(0, Qt.ItemDataRole.UserRole) if selection else None
        args = [str(self.vscode_root)]
        if index in self.external:
            args.append(str(self.external[index][0]))
        ok, _pid = QProcess.startDetached(str(code), args, str(self.vscode_root))
        self.read_button.setEnabled(bool(self.external))
        self.status.setText(f"Файлы VS Code · {self.vscode_root}" if ok else "Не удалось открыть VS Code")

    def _export_vscode(self, sources):
        used = {path.relative_to(self.vscode_root).as_posix().casefold()
                for path, _ in self.external.values()}
        folders = {}
        used_folders = set()
        for key, name in self.project.folders.items():
            if key in self.project.deleted_folders:
                continue
            folder = self._vscode_name(name)
            while folder.casefold() in used_folders:
                folder += "_"
            used_folders.add(folder.casefold())
            folders[key] = self.vscode_root / folder
            folders[key].mkdir(exist_ok=True)
        for index, text in sources.items():
            if index in self.external:
                path, base = self.external[index]
                if base == text:
                    continue
            else:
                if index >= 0:
                    trigger = self.project.triggers[index]
                    folder = folders[trigger.category]
                    path = folder / (self._vscode_name(trigger.name) + ".j")
                else:
                    path = self.vscode_root / self.project.filename(index)
                while path.relative_to(self.vscode_root).as_posix().casefold() in used or path.exists():
                    path = path.with_stem(path.stem + "_")
                used.add(path.relative_to(self.vscode_root).as_posix().casefold())
            path.write_bytes(text.encode("utf-8"))
            self.external[index] = (path, text)

    def _read_vscode(self, silent=False):
        updates = []
        errors = []
        for index, (path, base) in self.external.items():
            try:
                disk = path.read_text(encoding="utf-8-sig")
            except (OSError, UnicodeError) as exc:
                errors.append(f"{path.name} · {exc}")
                continue
            if disk == base:
                continue
            editor = self.editors[index][1]
            current = editor.toPlainText()
            if current not in (base, disk):
                errors.append(f"{path.name} изменён в обоих редакторах. Согласуйте текст в двух окнах.")
            else:
                updates.append((index, path, disk, editor, current))
        if errors:
            QMessageBox.warning(self, "Изменения в VS Code", "\n".join(errors))
            return False
        for index, path, disk, editor, current in updates:
            if current != disk:
                cursor = editor.textCursor()
                cursor.select(QTextCursor.SelectionType.Document)
                cursor.insertText(disk)
            self.external[index] = (path, disk)
        if not silent:
            self.status.setText(f"Загружено из VS Code · {len(updates)}")
        return True

    def _gui_source(self, symbol):
        return "\n\n".join(match[0].strip() for match in FUNCTION.finditer(self.project.script)
                           if match[1] == f"InitTrig_{symbol}" or match[1].startswith(f"Trig_{symbol}_"))

    def _add_file(self, name, index, text, description="", folder=None, read_only=False):
        item = QTreeWidgetItem(self.tree if folder is None else folder, [name])
        item.setData(0, Qt.ItemDataRole.UserRole, index)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        if description:
            label = QLabel(description)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            layout.addWidget(label)
        editor = _SourceEdit(self._completion_symbols, self._map_resource_paths)
        editor.setFont(QFont("Consolas", 11))
        editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        editor.setReadOnly(read_only)
        editor.configure(self.tab_width, self.use_spaces, self.auto_complete)
        editor.signatureChanged.connect(self.signature.setText)
        editor.setPlainText(text)
        editor.highlighter = _Highlighter(editor.document())
        editor.highlighter.rehighlight()
        editor.cursorPositionChanged.connect(self._update_position)
        editor.blockCountChanged.connect(self._update_position)
        editor.textChanged.connect(self.outline_timer.start)
        source = QHBoxLayout()
        source.setSpacing(0)
        source.addWidget(editor, 1)
        editor.overview = _SourceOverview(editor)
        source.addWidget(editor.overview)
        layout.addLayout(source, 1)
        self.stack.addWidget(page)
        self.editors[index] = (page, editor)
        self.items[index] = item
        if not read_only:
            self.original[index] = editor.toPlainText()
            editor.textChanged.connect(lambda: self._changed(index, name))

    def _select(self, current, _previous):
        self.signature.clear()
        index = current.data(0, Qt.ItemDataRole.UserRole) if current else None
        if index in self.editors:
            self.stack.setCurrentWidget(self.editors[index][0])
            self.tabs.blockSignals(True)
            tab = self._tab_for(index)
            if tab < 0:
                tab = self.tabs.addTab(current.text(0))
                self.tabs.setTabData(tab, index)
            self.tabs.setCurrentIndex(tab)
            self.tabs.blockSignals(False)
        self.outline_timer.stop()
        self._update_outline()
        self._update_position()
        self._update_search_actions()
        self.object_button.setEnabled(self.object_db is not None and index in self.original
                                      and self._task is None)
        self.region_button.setEnabled(index in self.original and self._task is None)
        self.goto_object_button.setEnabled(self.object_db is not None and index in self.editors
                                           and self._task is None)

    def _snapshot(self):
        return {index: self.editors[index][1].toPlainText() for index in self.original}

    def _changed(self, index, name):
        dirty = self.editors[index][1].toPlainText() != self.original[index]
        self.items[index].setText(0, name + (" *" if dirty else ""))
        tab = self._tab_for(index)
        if tab >= 0:
            self.tabs.setTabText(tab, name + ("  ●" if dirty else ""))
        self._update_position()
        self._live_timer.start()
        if self.project_search.isVisible():
            self.project_search_timer.start()
        self.status.setText("Есть несохранённые изменения" if self._snapshot() != self.original else "")

    def _set_busy(self, busy):
        self.check_button.setEnabled(not busy and not self.project.error)
        self.runtime_button.setEnabled(not busy)
        self.save_button.setEnabled(not busy and not self.project.error)
        self.language.setEnabled(not busy)
        self.close_button.setEnabled(not busy)
        self.stack.setEnabled(not busy)
        self.tabs.setEnabled(not busy)
        self.tree.setEnabled(not busy)
        self.outline.setEnabled(not busy)
        self.search_panel.setEnabled(not busy)
        structured = self.project.structured and not self.project.error
        self.folder_button.setEnabled(not busy and structured)
        self.file_button.setEnabled(not busy and structured)
        self.import_button.setEnabled(not busy and structured)
        self.vscode_button.setEnabled(not busy and bool(self.original))
        self.read_button.setEnabled(not busy and bool(self.external))
        self.draft_button.setEnabled(not busy and (bool(self.original) or self.project.structure_changed)
                                     and not self.draft_error)
        index = next((key for key, (page, _) in self.editors.items()
                      if page == self.stack.currentWidget()), None)
        self.object_button.setEnabled(not busy and self.object_db is not None and index in self.original)
        self.region_button.setEnabled(not busy and index in self.original)
        self.goto_object_button.setEnabled(not busy and self.object_db is not None and index in self.editors)

    def _compile(self, save, *, runtime=False):
        if not runtime and not self._read_vscode(silent=True):
            return
        self._live_timer.stop()
        self._clear_diagnostics()
        self._edits = self._snapshot()
        self._save_on_success = save
        self._spans = []
        try:
            if runtime:
                self._source = self.project.script
            else:
                self._source, self._spans = self.project.assemble(self._edits)
        except (ValueError, OSError) as exc:
            self._diagnostic(str(exc))
            self.status.setText("Не удалось подготовить скрипт карты")
            return
        self._task = _CompileTask(self._source, self.language.currentData(),
                                  self.compiler_paths, self.compiler_args,
                                  self.script_paths, self.map_root, runtime=runtime)
        self._task.signals.finished.connect(self._compile_finished)
        self._set_busy(True)
        self.status.setText("Проверка игрового JASS…" if runtime else "Компиляция исходников…")
        self.pool.start(self._task)

    def _diagnostic(self, message, index=None, line=None, *, repaint=True):
        row = self.diagnostics.rowCount()
        self.diagnostics.insertRow(row)
        name = self.project.filename(index) if index is not None else ""
        file_item = QTableWidgetItem(name)
        file_item.setData(Qt.ItemDataRole.UserRole, index)
        self.diagnostics.setItem(row, 0, file_item)
        self.diagnostics.setItem(row, 1, QTableWidgetItem(str(line) if line else ""))
        message_item = QTableWidgetItem(message)
        message_item.setToolTip(message)
        self.diagnostics.setItem(row, 2, message_item)
        if index in self.editors and line and line > 0:
            editor = self.editors[index][1]
            if line <= editor.blockCount():
                editor.problems.setdefault(line - 1, []).append(message)
                if repaint:
                    editor._paint_markers()
                    editor.overview.update()

    def _location(self, error, line):
        if not getattr(error, "translated", False):
            for start, end, index in self._spans:
                if start <= line < end:
                    return index, line - start + 1
            if not self.project.structured or self.project.error:
                return self.project.GENERATED, line
        stage = getattr(error, "source", "").splitlines()
        if 0 < line <= len(stage):
            snippet = stage[line - 1].strip()
            candidates = [(index, n) for index, code in self._edits.items()
                          for n, text in enumerate(code.splitlines(), 1)
                          if snippet and text.strip() == snippet]
            if len(candidates) == 1:
                return candidates[0]
        return None, line

    def _compile_finished(self, output, error, _task):
        self._task = None
        self._set_busy(False)
        if error is not None:
            for message in str(error).splitlines():
                match = re.search(r"(?:\bline\s+|[.:])(\d+)(?=[:)\s]|$)", message, re.I)
                if match and _task.runtime and "war3map.j" in message:
                    index, line = self.project.GENERATED, int(match[1])
                else:
                    index, line = self._location(error, int(match[1])) if match and not _task.runtime else (None, None)
                self._diagnostic(message, index, line)
            self.diagnostics.resizeColumnToContents(0)
            self.status.setText("Скрипт карты не прошёл проверку")
            return
        if self._save_on_success:
            try:
                self.modified = self.project.write(self._edits, output)
            except (OSError, ValueError) as exc:
                self._diagnostic(str(exc))
                self.status.setText("Не удалось сохранить триггеры")
                return
            if self.loaded_draft is not None:
                try:
                    self.draft_path.unlink(missing_ok=True)
                except OSError as exc:
                    QMessageBox.warning(self, "Черновик", str(exc))
            self.accept()
        else:
            self.status.setText("Игровой JASS прошёл проверку" if _task.runtime
                                else "Исходники карты прошли компиляцию")

    def _go_to_diagnostic(self, row, _column):
        index = self.diagnostics.item(row, 0).data(Qt.ItemDataRole.UserRole)
        line = self.diagnostics.item(row, 1).text()
        if index not in self.editors or not line.isdecimal():
            return
        self.tree.setCurrentItem(self.items[index])
        editor = self.editors[index][1]
        block = editor.document().findBlockByNumber(int(line) - 1)
        if block.isValid():
            cursor = editor.textCursor()
            cursor.setPosition(block.position())
            editor.setTextCursor(cursor)
            editor.centerCursor()
        editor.setFocus()

    def _next_problem(self):
        count = self.diagnostics.rowCount()
        if count:
            row = (self.diagnostics.currentRow() + 1) % count
            self.problems_button.setChecked(True)
            self.diagnostics.selectRow(row)
            self._go_to_diagnostic(row, 0)

    def reject(self):
        if self._task is not None:
            return
        synchronized = self._read_vscode(silent=True)
        edits = self._snapshot()
        if self.loaded_draft is not None:
            changed = self.project.draft(edits) != self.loaded_draft
        else:
            changed = self.project.structure_changed or edits != self.original
        if not synchronized or changed:
            choice = QMessageBox.question(
                self, "Несохранённый код", "Закрыть редактор и отменить изменения?",
                QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel)
            if choice != QMessageBox.StandardButton.Discard:
                return
        super().reject()

    @property
    def is_compiling(self):
        return self._task is not None

    def closeEvent(self, event):
        event.ignore()
        self.reject()
