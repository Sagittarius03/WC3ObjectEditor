"""JASS, vJASS and cJASS source editor with external compiler integration."""
from __future__ import annotations

from utils.i18n import tr
from ui.trigger_icons import icon, tool_icon
from core.trigger_project import FUNCTION, TriggerProject, decode, verify_game_script
from core.mpq import MPQ, open_mpyq_archive
from core.mpq_writer import write_mpq
from core.regions import read_regions, region_jass_symbols
from core.jass_diagnostics import check_source, check_types, symbols
from core import memhack_api
from core.api_archive_merger import ApiArchiveMerger
from core.api_inventory import audit
from core.api_packages import ImportReport, import_packages, package_directory, selection_key
from ui.api_packages import PackageDialog
from zipfile import is_zipfile
from core.compiler_runtime import compiler_temp, command_for, executable
from core.jass_cleanup import analyse
from core.trigger_codegen import BlockError
from ui.trigger_blocks import BlockPanel, VariablesDialog
from copy import deepcopy
from core.release_optimizer import read_import_table
from core.object_db import KIND_LABELS
from ui.object_list_picker import ObjectListPickerDialog
import json
import html
import difflib
import os
import shutil
import re
import shlex
import subprocess
import tempfile
from bisect import bisect_right
from pathlib import Path

from PySide6.QtCore import Qt, QObject, Signal, QRunnable, QThreadPool, QProcess, QSettings, QPoint, QRect, QTimer, QEvent
from PySide6.QtGui import QColor, QFont, QIcon, QTextCharFormat, QSyntaxHighlighter, QTextCursor, QPainter, QKeySequence, QShortcut, QTextFormat, QTextDocument, QStandardItemModel, QStandardItem
from PySide6.QtWidgets import (
    QApplication, QDialog, QVBoxLayout, QHBoxLayout, QComboBox, QPushButton, QLabel, QFileDialog,
    QPlainTextEdit, QTableWidget, QTableWidgetItem, QSplitter, QMessageBox,
    QTreeWidget, QTreeWidgetItem, QStackedWidget, QWidget, QInputDialog, QCompleter, QLineEdit, QCheckBox, QSpinBox, QFormLayout,
    QDialogButtonBox, QTextEdit, QMenu, QToolButton, QAbstractItemView, QTabBar, QToolTip,
    QSizePolicy, QTabWidget, QScrollArea, QStyledItemDelegate, QStyle, QStyleOptionViewItem,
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
#triggerWorkspace QToolButton:checked { background: #493b28; border-color: #dca94d; color: #fff0d6; }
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


class _CompletionDelegate(QStyledItemDelegate):
    """Two-line completion rows with a symbol type and call signature."""

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        size.setHeight(38)
        return size

    def paint(self, painter, option, index):
        styled = QStyleOptionViewItem(option)
        self.initStyleOption(styled, index)
        name = index.data(Qt.ItemDataRole.DisplayRole) or ""
        detail = index.data(Qt.ItemDataRole.UserRole + 1) or ""
        symbol_icon = index.data(Qt.ItemDataRole.DecorationRole)
        widget = styled.widget
        style = widget.style() if widget else QApplication.style()
        styled.text = ""
        styled.icon = QIcon()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, styled, painter, widget)
        rect = styled.rect
        if symbol_icon:
            symbol_icon.paint(painter, QRect(rect.left() + 7, rect.top() + 10, 16, 16))
        painter.save()
        left = rect.left() + 30
        selected = bool(styled.state & QStyle.StateFlag.State_Selected)
        painter.setPen(QColor("#f3f5f8" if selected else "#dce2eb"))
        painter.setFont(styled.font)
        painter.drawText(left, rect.top() + 16, name)
        small = QFont(styled.font)
        small.setPointSize(max(7, small.pointSize() - 1))
        painter.setFont(small)
        painter.setPen(QColor("#c4cedb" if selected else "#929eae"))
        painter.drawText(left, rect.top() + 33,
                         painter.fontMetrics().elidedText(detail, Qt.TextElideMode.ElideRight,
                                                         max(0, rect.right() - left - 8)))
        painter.restore()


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


def _build_completion_symbols(sources, api_types, global_types):
    entries = {name: "keyword\t" for name in JASS_KEYWORDS.split()}
    sources = list(sources)
    function_types, variable_types = dict(api_types), dict(global_types)
    signatures = {}
    for code in sources:
        funcs, variables = symbols(code)
        function_types.update(funcs)
        variable_types.update(variables)
        signatures.update(_signatures(code))
    for name, signature in signatures.items():
        if name in function_types:
            entries[name] = "function\t" + signature
    for name, typ in variable_types.items():
        entries[name] = "variable\t" + typ
    type_names = {"nothing", "boolean", "integer", "real", "string", "code", "handle", "agent",
                  "event", "player", "widget", "unit", "destructable", "item", "ability", "buff",
                  "force", "group", "trigger", "timer", "location", "region", "rect", "boolexpr",
                  "conditionfunc", "filterfunc", "sound", "effect", "quest", "dialog", "gamecache",
                  "hashtable", "lightning", "image", "ubersplat", "texttag", "trackable", "damagetype",
                  "weapontype", "attacktype", "pathingtype"}
    all_text = "\n".join(sources)
    for code in sources:
        type_names.update(re.findall(r"(?m)^\s*type\s+(\w+)\s+extends\s+\w+", code, re.I))
        for typ, name in re.findall(r"(?m)^\s*local\s+(\w+)\s+(?:array\s+)?(\w+)\b", code, re.I):
            entries[name] = "variable\t" + typ
        for name in re.findall(r"(?mi)^\s*constant\s+(?!native\b)\w+(?:\s+array)?\s+(\w+)\b", code):
            entries[name] = "constant\t"
    for name in type_names:
        entries.setdefault(name, "type\t")
    for name in re.findall(r"\b(?:bj_|udg_|EVENT_|PLAYER_|UNIT_TYPE_)[A-Za-z_0-9]+\b", all_text):
        entries.setdefault(name, "constant\t")
    return entries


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
                painter.drawText(0, top, self.width() - 17, editor.fontMetrics().height(),
                                 Qt.AlignmentFlag.AlignRight, str(block.blockNumber() + 1))
                if block.blockNumber() in editor.fold_ranges:
                    painter.setPen(QColor("#dca94d" if block.blockNumber() in editor.collapsed else "#728093"))
                    x, y = self.width() - 11, top + 4
                    if block.blockNumber() in editor.collapsed:
                        painter.drawLine(x, y, x + 6, y + 4)
                        painter.drawLine(x + 6, y + 4, x, y + 8)
                        painter.drawLine(x, y + 8, x, y)
                    else:
                        painter.drawLine(x, y, x + 7, y)
                        painter.drawLine(x + 7, y, x + 3, y + 6)
                        painter.drawLine(x + 3, y + 6, x, y)
            block = block.next()

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        block = self.editor.cursorForPosition(QPoint(0, int(event.position().y()))).block()
        if block.isValid() and block.blockNumber() in self.editor.fold_ranges:
            self.editor.toggle_fold(block.blockNumber())
        else:
            self.editor.setTextCursor(QTextCursor(block))
            self.editor.setFocus()


class _SourceOverview(QWidget):
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.setFixedWidth(76)
        self.setToolTip(tr("Обзор кода · нажмите для перехода"))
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

    def __init__(self, symbols, paths=lambda _directive: (), completion_model=None):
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
        self.completion_model = (completion_model if completion_model is not None
                                 else QStandardItemModel(self))
        self.path_model = QStandardItemModel(self)
        self.completer = QCompleter(self.completion_model, self)
        self.completer.setWidget(self)
        self.completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.completer.setModelSorting(QCompleter.ModelSorting.CaseInsensitivelySortedModel)
        self.completer.setMaxVisibleItems(8)
        self.completer.popup().setItemDelegate(_CompletionDelegate(self.completer.popup()))
        self.completer.activated[str].connect(self._complete)
        self.completer.highlighted[str].connect(self._hint)
        self.signatures = {}
        self.problems = {}
        self.search_selections = []
        self.fold_ranges = {}
        self.collapsed = set()
        self.fold_timer = QTimer(self, interval=250, singleShot=True)
        self.fold_timer.timeout.connect(self._clear_folds)
        self.textChanged.connect(self.fold_timer.start)
        for key, slot in (("Ctrl+Shift+[", self._fold_cursor), ("Ctrl+Shift+]", self._unfold_all)):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(slot)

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
        width = self.fontMetrics().horizontalAdvance("9") * len(str(self.blockCount())) + 26
        self.setViewportMargins(width, 0, 0, 0)
        rect = self.contentsRect()
        self.gutter.setGeometry(QRect(rect.left(), rect.top(), width, rect.height()))
        self.gutter.update()

    def _fold_ranges(self):
        pairs = {"function": "endfunction", "method": "endmethod", "if": "endif",
                 "loop": "endloop", "globals": "endglobals", "library": "endlibrary",
                 "library_once": "endlibrary", "scope": "endscope", "struct": "endstruct",
                 "interface": "endinterface", "module": "endmodule", "textmacro": "endtextmacro"}
        closers = {value: {key for key, close in pairs.items() if close == value}
                   for value in pairs.values()}
        stack, ranges = [], {}
        block = self.document().firstBlock()
        while block.isValid():
            code = block.text().split("//", 1)[0].strip()
            match = re.match(r"([A-Za-z_][A-Za-z_0-9]*)\b", code)
            if match:
                word = match[1].lower()
                if word in closers:
                    openers = closers[word]
                    pos = next((i for i in range(len(stack) - 1, -1, -1) if stack[i][1] in openers), None)
                    if pos is not None:
                        start, _ = stack[pos]
                        if block.blockNumber() > start + 1:
                            ranges[start] = block.blockNumber()
                        del stack[pos:]
                elif word in pairs and (word != "if" or re.search(r"\bthen\b", code, re.I)):
                    stack.append((block.blockNumber(), word))
            block = block.next()
        return ranges

    def _apply_folds(self):
        document = self.document()
        block = document.firstBlock()
        while block.isValid():
            block.setVisible(True)
            block.setLineCount(1)
            block = block.next()
        for start in self.collapsed:
            end = self.fold_ranges.get(start)
            if end is None:
                continue
            for number in range(start + 1, end + 1):
                block = document.findBlockByNumber(number)
                if block.isValid():
                    block.setVisible(False)
                    block.setLineCount(0)
        document.markContentsDirty(0, document.characterCount())
        self.gutter.update()
        self.viewport().update()

    def toggle_fold(self, line):
        self.fold_ranges = self._fold_ranges()
        if line not in self.fold_ranges:
            return
        if line in self.collapsed:
            self.collapsed.remove(line)
        else:
            self.collapsed.add(line)
        self._apply_folds()

    def _fold_cursor(self):
        line = self.textCursor().blockNumber()
        self.fold_ranges = self._fold_ranges()
        if line in self.fold_ranges:
            self.collapsed.add(line)
            self._apply_folds()

    def _unfold_all(self):
        self.collapsed.clear()
        self._apply_folds()

    def _clear_folds(self):
        had_folds = bool(self.collapsed)
        self.collapsed.clear()
        if had_folds:
            self._apply_folds()
        else:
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
        markers.extend(self.search_selections)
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
            warning = all(m.startswith("⚠") for m in self.problems[number])
            marker.format.setUnderlineColor(QColor("#edc27e" if warning else "#ef777d"))
            markers.append(marker)
        self.setExtraSelections(markers)
        self.viewport().update()

    def _call_hint(self):
        cursor = self.textCursor()
        before = QTextCursor(cursor)
        before.setPosition(max(0, cursor.position() - 8192))
        before.setPosition(cursor.position(), QTextCursor.MoveMode.KeepAnchor)
        code = before.selectedText().replace("\u2029", "\n")
        code = self.NON_CODE.sub(lambda match: " " * len(match[0]), code)
        code = re.sub(r"/\*.*?(?:\*/|$)",
                      lambda match: "".join("\n" if char == "\n" else " " for char in match[0]),
                      code, flags=re.S)
        stack = []
        candidate, candidate_end = "", -1
        for token in re.finditer(r"[A-Za-z_]\w*|[(),]", code):
            value = token[0]
            if value == "(":
                name = candidate if candidate and not code[candidate_end:token.start()].strip() else None
                stack.append([name, 0])
                candidate = ""
            elif value == ",":
                if stack:
                    stack[-1][1] += 1
                candidate = ""
            elif value == ")":
                if stack:
                    stack.pop()
                candidate = ""
            else:
                candidate, candidate_end = value, token.end()
        active = next((frame for frame in reversed(stack) if frame[0]), None)
        if active:
            self._hint(active[0], active[1])
        else:
            self.signatureChanged.emit("")
            QToolTip.hideText()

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

    @staticmethod
    def _signature_parts(signature):
        match = re.search(r"\btakes\s+(.*?)\s+returns\s+(\w+)\b", signature, re.I)
        if not match:
            return [], ""
        params = []
        for part in match[1].split(","):
            words = part.split()
            if len(words) >= 2 and words[0].lower() != "nothing":
                params.append(f"{words[-1]}: {' '.join(words[:-1])}")
        return params, match[2]

    @staticmethod
    def _format_signature(signature, active_parameter=None):
        params, result = _SourceEdit._signature_parts(signature)
        if not result:
            return signature.strip()
        if active_parameter is not None and active_parameter < len(params):
            params[active_parameter] = "▶ " + params[active_parameter]
        elif active_parameter is not None and params:
            params.append("▶ …")
        return f"({', '.join(params) if params else tr('без параметров')}) → {result}"

    @staticmethod
    def _format_signature_html(name, signature, active_parameter):
        params, result = _SourceEdit._signature_parts(signature)
        if not result:
            return html.escape(signature.strip())
        rendered = []
        for number, parameter in enumerate(params):
            escaped = html.escape(parameter)
            if number == active_parameter:
                escaped = ("<span style='color:#ffd36e; background-color:#514125; "
                           "font-weight:700; padding:1px 4px'>" + escaped + "</span>")
            rendered.append(escaped)
        arguments = ", ".join(rendered) if rendered else html.escape(tr("без параметров"))
        return (f"<span style='color:#e8edf4'><b>ƒ {html.escape(name)}</b> "
                f"({arguments}) → {html.escape(result)}</span>")

    def _hint(self, word, active_parameter=None):
        if self.path_completion:
            self.signatureChanged.emit(html.escape(word))
            return
        entry = self.signatures.get(word, "")
        if "\t" in entry:
            kind, detail = entry.split("\t", 1)
        else:
            kind, detail = "keyword", entry
        if kind == "function":
            if active_parameter is not None:
                message = self._format_signature_html(word, detail, active_parameter)
                self.signatureChanged.emit(message)
            else:
                message = f"ƒ  {word} {self._format_signature(detail)}"
                self.signatureChanged.emit(html.escape(message))
            if active_parameter is not None and self.hasFocus():
                rect = self.cursorRect()
                QToolTip.showText(self.viewport().mapToGlobal(rect.bottomLeft()), message,
                                  self, QRect(), 30000)
        elif detail:
            self.signatureChanged.emit(html.escape(f"{word}  {detail}"))
        else:
            self.signatureChanged.emit("")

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
            if modifiers == ctrl and key in (Qt.Key.Key_C, Qt.Key.Key_X):
                cursors = sorted([self.textCursor(), *self.secondary], key=lambda cursor: cursor.selectionStart())
                selected = [cursor.selectedText().replace("\u2029", "\n")
                            for cursor in cursors if cursor.hasSelection()]
                if selected:
                    QApplication.clipboard().setText("\n".join(selected))
                    if key == Qt.Key.Key_X:
                        self._edit_cursors(lambda cursor: cursor.removeSelectedText())
                    return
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
            self._show_completions("", path_items=matches)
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
        self._show_completions(prefix)

    def _duplicate_lines(self):
        self._clear_cursors()
        cursor = self.textCursor()
        blocks = list(self._selected_blocks(cursor))
        cursor.setPosition(blocks[-1].position() + blocks[-1].length() - 1)
        cursor.insertText("\n" + "\n".join(block.text() for block in blocks))
        self.setTextCursor(cursor)

    def _show_completions(self, prefix, *, path_items=None):
        popup = self.completer.popup()
        if path_items is not None:
            self.path_model.clear()
            for name in path_items:
                self.path_model.appendRow(QStandardItem(icon("folder" if "\\" not in name else "jass"), name))
            if self.completer.model() is not self.path_model:
                self.completer.setModel(self.path_model)
        else:
            if self.completer.model() is not self.completion_model:
                self.completer.setModel(self.completion_model)
            self.signatures = self.symbols()
        self.completer.setCompletionPrefix(prefix)
        if not self.completer.completionCount():
            popup.hide()
            return
        popup.setCurrentIndex(self.completer.completionModel().index(0, 0))
        rect = self.cursorRect()
        rect.setWidth(min(480, max(280, self.screen().availableGeometry().width() - 24)))
        self.completer.complete(rect)
        selected = popup.currentIndex()
        if selected.isValid():
            self._hint(selected.data())


class _CompileSignals(QObject):
    finished = Signal(object, object, object)


class _ProjectSearchSignals(QObject):
    finished = Signal(int, object, object)


def _search_pattern(query, *, match_case=False, whole_words=False, regex=False):
    pattern = query if regex else re.escape(query)
    if whole_words:
        pattern = r"(?<!\w)(?:" + pattern + r")(?!\w)"
    flags = re.MULTILINE if regex else 0
    if not match_case:
        flags |= re.IGNORECASE
    return re.compile(pattern, flags)


def _replacement_template(text):
    """Accept VS Code style capture references in Python regular expressions."""
    def convert(match):
        group = match[1]
        if group == "$":
            return "$"
        if group == "&":
            group = "0"
        elif group.startswith("<") and group.endswith(">"):
            group = group[1:-1]
        return r"\g<" + group + ">"

    return re.sub(r"\$(\$|&|\d+|<[^>]+>)", convert, text)


def _replace_text(match, replacement, regex):
    return match.expand(_replacement_template(replacement)) if regex else replacement


class _ProjectSearchTask(QRunnable):
    def __init__(self, generation, sources, query, *, match_case, whole_words, regex):
        super().__init__()
        self.generation, self.sources, self.query = generation, sources, query
        self.match_case, self.whole_words, self.regex = match_case, whole_words, regex
        self.signals = _ProjectSearchSignals()

    def run(self):
        try:
            compiled = _search_pattern(self.query, match_case=self.match_case,
                                       whole_words=self.whole_words, regex=self.regex)
            results = []
            for index, text in self.sources:
                line_starts = [0]
                line_starts.extend(position + 1 for position, char in enumerate(text) if char == "\n")
                astral = [position for position, char in enumerate(text) if ord(char) > 0xFFFF]
                for match in compiled.finditer(text):
                    start, end = match.span()
                    line = bisect_right(line_starts, start)
                    line_start = line_starts[line - 1]
                    line_end = line_starts[line] - 1 if line < len(line_starts) else len(text)
                    # Python indexes Unicode code points; Qt text cursors use UTF-16 units.
                    qt_start = start + bisect_right(astral, start - 1)
                    qt_end = end + bisect_right(astral, end - 1)
                    results.append((index, qt_start, qt_end, line, text[line_start:line_end].strip()))
                    if len(results) >= 500:
                        break
                if len(results) >= 500:
                    break
            self.signals.finished.emit(self.generation, results, None)
        except re.error as exc:
            self.signals.finished.emit(self.generation, [], str(exc))


class _CompletionSignals(QObject):
    finished = Signal(int, object)


class _CompletionTask(QRunnable):
    def __init__(self, generation, sources, api_types, global_types):
        super().__init__()
        self.generation = generation
        self.sources, self.api_types, self.global_types = sources, api_types, global_types
        self.signals = _CompletionSignals()

    def run(self):
        entries = _build_completion_symbols(self.sources, self.api_types, self.global_types)
        self.signals.finished.emit(self.generation, entries)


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
        self.check_only = False
        self.memhack = memhack_api.LinkPlan()
        self.signals = _CompileSignals()
        self.spans = []
        self.edits = {}
        self.origins = []

    def run(self):
        try:
            output = self._run()
            self.signals.finished.emit(output, None, self)
        except Exception as exc:
            self.signals.finished.emit(None, exc, self)

    def _run(self):
        if self.runtime:
            if not (self.map_root / "war3map.j").is_file():
                raise CompilerError(tr("В карте отсутствует war3map.j."))
            if not self.compilers["jass"] or not Path(self.compilers["jass"]).with_name("pjass.exe").is_file():
                raise CompilerError(tr("Не найден pJass рядом с JassHelper."))
            if not all(Path(path).is_file() for path in self.scripts.values()):
                raise CompilerError(tr("Укажите common.j и blizzard.j в настройках."))
            verify_game_script(self.map_root, self.compilers["jass"], self.scripts)
            return None
        for name in ("common", "blizzard"):
            if not Path(self.scripts[name]).is_file():
                raise FileNotFoundError(tr("Укажите путь к {name}.j в настройках.", name=name))
        with compiler_temp("wc3_compile_") as temp:
            root = Path(temp)
            source = root / ("input.cj" if self.language == "cjass" else "input.j")
            source.write_bytes(self.text.encode("utf-8"))
            if self.language == "cjass":
                translated = root / "translated.j"
                self._run_command("cjass", source, translated, root)
                source = translated
            code = decode(source.read_bytes()) if self.language == "cjass" else self.text
            common_bytes = Path(self.scripts["common"]).read_bytes()
            provided = set(re.findall(r"\bnative\s+(\w+)", decode(common_bytes)))
            self.memhack = memhack_api.plan(code, provided)
            if self.memhack.error:
                if not self.check_only or self.memhack.has_runtime:
                    raise CompilerError(self.memhack.error)
                common_bytes += ("\n" + self.memhack.check_declarations() + "\n").encode("utf-8")
            elif self.memhack.additions:
                with source.open("ab") as stream:
                    stream.write(("\n" + self.memhack.source()).encode("utf-8"))
            if self.memhack.error:
                common = root / "common-extended.j"
                common.write_bytes(common_bytes)
                self.scripts = {**self.scripts, "common": str(common)}
            output = root / "compiled.j"
            self._run_command("jass", source, output, root)
            result = output.read_bytes()
            required = {"main", "config"}
            if not required.issubset(match[1] for match in FUNCTION.finditer(decode(result))):
                raise CompilerError(tr("В результате компиляции отсутствует main или config."))
            return None if self.memhack.error else result

    def _prepare_compiler(self, kind, work):
        compiler = Path(self.compilers[kind])
        if kind == "jass" and compiler.stem.lower().startswith("pjass"):
            raise CompilerError(tr("Для сборки выберите clijasshelper.exe. pJass проверяет готовый JASS."))
        if not compiler.is_file():
            raise FileNotFoundError(tr("Укажите компилятор {kind} в настройках.", kind=kind))
        work.mkdir()
        local = work / compiler.name
        shutil.copy2(compiler, local)
        for item in compiler.parent.iterdir():
            if compiler.stem.lower() == "adichelper" and item.suffix.lower() == ".j" and (
                    item.name.lower() not in {"cj_null.j", "bj_null.j"}):
                continue
            if item.is_file() and (item.suffix.lower() in {".dll", ".conf", ".j"}
                                   or item.name.lower() == "pjass.exe"):
                shutil.copy2(item, work / item.name)
            elif item.is_dir() and item.name.lower() in {"bin", "lib"}:
                shutil.copytree(item, work / item.name)
        for binary in work.rglob("*"):
            if binary.is_file() and binary.suffix.lower() == ".exe":
                executable(binary)
        return executable(local)

    def _adic_command(self, local, source, root):
        # JNGP's AdicHelper operates on an MPQ in place. Give it only the
        # temporary script, never the open map or the user's JNGP directory.
        helper = self._prepare_compiler("jass", root / "jasshelper")
        (root / "scripts").mkdir()
        for key in ("common", "blizzard"):
            shutil.copy2(self.scripts[key], root / "scripts" / (key + ".j"))
        for directory in ("logs", "backups"):
            (local.parent / directory).mkdir()
        # AdicHelper consumes the rest of an LF-only map after //! nocjass.
        code = memhack_api.protect_vjass(source.read_text(encoding="utf-8"))
        source.write_bytes(code.replace("\n", "\r\n").encode("utf-8"))
        archive = write_mpq([("war3map.j", source)], root / "input.w3x", hash_table_size=64)
        # This legacy parser expects literal quotes after '=' on the Windows command line.
        command = f'"{local}" /tmcrpre="{helper}" /mappars="{archive}"'
        if os.name == "posix":
            command = command_for(local, [f"/tmcrpre={helper}", f"/mappars={archive}"])
        return command, archive

    def _run_command(self, kind, source, output, root):
        adic = kind == "cjass" and Path(self.compilers[kind]).stem.lower() == "adichelper"
        work = root / ("AdicHelper" if adic else kind)
        compiler = self._prepare_compiler(kind, work)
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

        if adic:
            command, archive = self._adic_command(compiler, source, root)
        else:
            values = dict(input=str(source), output=str(output), **self.scripts)
            args = [arg.strip('"').format(**values)
                    for arg in shlex.split(self.args[kind], posix=False)]
            # Preserve unused exports and the host map's compatibility directives.
            if kind == "jass" and self.memhack.has_runtime and "--nooptimize" not in args:
                args.insert(0, "--nooptimize")
            command = command_for(compiler, args)
        try:
            proc = subprocess.run(command, capture_output=True, cwd=root if adic else work, timeout=180,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as exc:
            raise CompilerError(tr("Не удалось запустить {name}. Проверьте права, формат файла и Wine. {error}",
                                   name=compiler.name, error=exc)) from exc
        except subprocess.TimeoutExpired as exc:
            raise CompilerError(tr("{compiler}: превышено время компиляции (180 с).", compiler=compiler.name)) from exc
        status = proc.returncode & 0xffffffff
        if status >= 0xc0000000:
            details = tr(" · ошибка доступа к памяти") if status == 0xc0000005 else ""
            raise CompilerError(tr("{compiler}: сбой процесса 0x{status:08X}{details}.", compiler=compiler.name, status=status, details=details))
        if adic and not status:
            with open_mpyq_archive(archive) as mpq:
                translated = mpq.read_file("war3map.j")
            if not translated or not (work / "parsed_war3map.j").is_file():
                raise CompilerError(tr("AdicHelper не создал переведённый скрипт карты."))
            output.write_bytes(translated)
        log = work / "logs" / "compileerrors.txt"
        error_log = decode(log.read_bytes()).strip() if log.is_file() else ""
        if error_log == "0":
            error_log = ""
        if proc.returncode or error_log or not output.is_file() or not output.stat().st_size:
            stdout = decode(proc.stdout + b"\n" + proc.stderr).strip()
            message = error_log or stdout or tr("Код завершения компилятора: {code}", code=proc.returncode)
            context = work / "logs" / "currentmapscript.j"
            if error_log:
                message = "\n".join(error_log.splitlines()[1:-1]) or error_log
            diagnostic_source = context if context.is_file() else source
            raise CompilerError(message, decode(diagnostic_source.read_bytes()),
                                diagnostic_source != source or source.suffix != ".j"
                                or self.language == "cjass")


def _folder_item(tree, name):
    item = QTreeWidgetItem(tree, [name])
    item.setIcon(0, icon("folder"))
    return item


class TriggerTree(QTreeWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.header().setStretchLastSection(False)
        self.header().setSectionResizeMode(self.header().ResizeMode.ResizeToContents)

    def dropEvent(self, event):
        # Move existing items ourselves, keeping editor and tab references valid.
        event.ignore()
        src = self.currentItem()
        dst = self.itemAt(event.position().toPoint())
        if event.source() != self or not src or not src.parent() or not dst or dst == src:
            return
        parent = dst.parent() or dst
        if parent not in self.host.folder_items.values():
            return
        row = parent.childCount()
        if dst.parent():
            row = parent.indexOfChild(dst) + int(event.position().y() > self.visualItemRect(dst).center().y())
        if parent == src.parent() and parent.indexOfChild(src) < row:
            row -= 1
        self.host._move_item(src, parent, row)


class TriggerEditorDialog(QDialog):
    save_finished = Signal(bool)

    def __init__(self, path, compiler_paths, compiler_args, script_paths, map_root,
                 parent=None, trigger_data=b"", object_db=None, work_dir=None, catalogue=None,
                 save_handler=None):
        super().__init__(parent)
        self.project = TriggerProject(Path(map_root), Path(path), trigger_data, catalogue=catalogue,
                                      work_dir=Path(work_dir) if work_dir else None)
        self.map_root = Path(map_root).resolve()
        self.compiler_paths, self.compiler_args = compiler_paths, compiler_args
        self.script_paths = script_paths
        self.object_db = object_db
        self.save_handler = save_handler
        self.object_target = None
        self.work_dir = Path(work_dir) if work_dir else self.map_root.parent
        self.draft_path = self.work_dir / "trigger-draft.json"
        self.draft_error = ""
        self.loaded_draft = None
        self.draft_sources = {}
        if self.draft_path.is_file() and not self.project.error:
            try:
                data = json.loads(self.draft_path.read_text(encoding="utf-8"))
                candidate = TriggerProject(Path(map_root), Path(path), trigger_data, catalogue=catalogue,
                                      work_dir=Path(work_dir) if work_dir else None)
                self.draft_sources = candidate.restore_draft(data)
                self.project = candidate
                self.loaded_draft = candidate.draft(self.draft_sources)
            except (ValueError, OSError, KeyError, TypeError) as exc:
                self.draft_error = str(exc)
        self.preferences = QSettings("wc3tools", "map_editor")
        self.archive_status = ""
        self.api_groups = ()
        self.api_previews = []
        self.missing_branch = None
        self._missing_rows = ()
        self.packages_dir = package_directory()
        self.packages_key = selection_key(self.work_dir)
        self.enabled_packages = self.preferences.value(self.packages_key, [], type=list)
        self.package_report = ImportReport()
        self.packages_added = False
        if self.project.structured and not self.project.error and not self.draft_error:
            self._stage_api(trigger_data)
            if self.enabled_packages:
                self._import_packages(trigger_data, self.project.source)
                self.archive_status = self.package_report.summary()
        self.folder_items = {}
        self.vscode_root = None
        self.external = {}
        self.api = {name: entry.signature for name, entry in memhack_api.catalogue().items()}
        self.api_types, self.global_types = symbols(self.project.script)
        source_functions, source_variables = symbols("\n".join(self.project.source.values()))
        self.api_types.update(source_functions)
        self.global_types.update(source_variables)
        self.api_types = {**symbols("\n".join(self.api.values()))[0], **self.api_types}
        self.block_pages = {}
        self.block_errors = {}
        self.block_clipboard = None
        self._background = None
        self._generation = 0
        self._auto_timer = QTimer(self, interval=1050, singleShot=True)
        self._auto_timer.timeout.connect(self._auto_check)
        self._closing = False
        self.last_report = ""
        self._search_editor = None
        self._last_local_match = None
        self._origins = []
        for path in script_paths.values():
            if Path(path).is_file():
                text = decode(Path(path).read_bytes())
                self.api.update(_signatures(text))
                funcs, variables = symbols(text)
                self.api_types.update(funcs)
                self.global_types.update(variables)
        self.api.update(_signatures(self.project.script))
        self.modified = False
        self._saved_without_compile = False
        self._task = None
        self._resource_paths = None
        self._script_import_paths = ()
        self._live_cache = {}
        self._live_rendering = False
        self._live_timer = QTimer(self, interval=350, singleShot=True)
        self._live_timer.timeout.connect(self._check_while_typing)
        self.pool = QThreadPool(self)
        self.completion_model = QStandardItemModel(self)
        self._completion_cache = {name: "keyword\t" for name in JASS_KEYWORDS.split()}
        self._completion_generation = 0
        self._completion_model_generation = 0
        self._completion_model_rows = []
        self._completion_model_index = 0
        self._completion_source_cache = {}
        self._completion_pending_indexes = set()
        self._completion_timer = QTimer(self, interval=450, singleShot=True)
        self._completion_timer.timeout.connect(self._start_completion_update)
        for name in sorted(self._completion_cache, key=str.casefold):
            row = QStandardItem(icon("jass"), name)
            row.setData("", Qt.ItemDataRole.UserRole + 1)
            self.completion_model.appendRow(row)
        self.editors, self.items = {}, {}
        self.original = {}
        self._dirty_editors = set()
        self._new_files = set()
        self.tab_width = max(1, min(16, self.preferences.value("trigger/tab_width", 4, type=int)))
        self.use_spaces = self.preferences.value("trigger/use_spaces", True, type=bool)
        self.auto_complete = self.preferences.value("trigger/auto_complete", True, type=bool)
        self.setWindowTitle(tr("Редактор триггеров"))
        self.setWindowIcon(icon("visual"))
        self.setObjectName("triggerWorkspace")
        self.setStyleSheet(WORKSPACE_STYLE)
        area = (parent.screen() if parent else self.screen()).availableGeometry()
        self.resize(min(1350, area.width() - 32), min(820, area.height() - 64))

        root = QVBoxLayout(self)
        root.setSizeConstraint(root.SizeConstraint.SetNoConstraint)
        root.setContentsMargins(8, 6, 8, 3)
        root.setSpacing(5)
        toolbar = QHBoxLayout()
        self.language = QComboBox()
        for name in ("vJASS", "JASS", "cJASS"):
            self.language.addItem(name, name.lower())
        if not self.project.structured:
            self.language.setCurrentIndex(1)
        else:
            preferred_language = self.preferences.value("trigger/language", "vjass", type=str)
            self.language.setCurrentIndex(max(0, self.language.findData(preferred_language)))
        self.check_button = QPushButton(icon("check"), tr("Проверить исходники"))
        self.runtime_button = QPushButton(icon("check"), tr("Проверить игровой JASS"))
        self.save_button = QPushButton(icon("compile"), tr("Скомпилировать и сохранить"))
        self.save_button.setObjectName("compileSave")
        for button in (self.check_button, self.runtime_button, self.save_button):
            button.setAutoDefault(False)
            button.setDefault(False)
        # Горячая клавиша Ctrl+Enter для компиляции + сохранения
        save_shortcut = QShortcut(QKeySequence("Ctrl+Enter"), self)
        save_shortcut.activated.connect(self.save_button.click)
        self.ignore_errors = QCheckBox(tr("Сохранять при ошибках"))
        self.ignore_errors.setToolTip(tr("При ошибке компиляции сохранить триггеры и оставить прежний игровой war3map.j."))
        self.ignore_errors.setChecked(True)
        toolbar.addWidget(self.ignore_errors)
        self.close_button = QPushButton(icon("close"), tr("Закрыть"))
        toolbar.addWidget(self.language)
        toolbar.addWidget(self.save_button)
        toolbar.addStretch()
        settings = QPushButton(icon("settings"), tr("Настройки редактора…"))
        settings.clicked.connect(self._editor_settings)
        toolbar.addWidget(self.close_button)
        root.addLayout(toolbar)

        actions = QHBoxLayout()
        self.folder_button = QPushButton(icon("folder_add"), tr("Новая папка"))
        self.file_button = QPushButton(icon("jass"), tr("Новый триггер"))
        self.import_button = QPushButton(icon("import"), tr("Импорт триггеров из карты…"))
        self.trigger_data = trigger_data
        self.vscode_button = QPushButton(icon("open"), tr("Открыть в VS Code"))
        self.read_button = QPushButton(icon("import"), tr("Загрузить из VS Code"))
        self.object_button = QPushButton(icon("game"), tr("Вставить ID объекта…"))
        self.region_button = QPushButton(icon("map"), tr("Вставить область…"))
        self.draft_button = QPushButton(icon("save"), tr("Сохранить черновик"))
        self.goto_object_button = QPushButton(icon("search"), tr("Перейти к объекту"))
        more = QToolButton()
        tool_icon(more, "settings")
        more.setText(tr("Действия"))
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(more)
        for button in (self.check_button, self.runtime_button, settings, self.folder_button,
                       self.file_button, self.import_button, self.object_button, self.region_button, self.draft_button,
                       self.vscode_button, self.read_button, self.goto_object_button):
            button.setParent(self)
            button.hide()
            action = menu.addAction(button.icon(), button.text(), button.click)
            menu.aboutToShow.connect(lambda a=action, b=button: a.setEnabled(b.isEnabled()))
        more.setMenu(menu)
        actions.addWidget(more)
        self.gui_button = QPushButton(icon("blocks"), tr("+ Блочный триггер"))
        self.gui_button.clicked.connect(lambda: self._new_file(self.tree.currentItem(), gui=True))
        actions.addWidget(self.gui_button)
        self.variables_button = QPushButton(icon("variable"), tr("Переменные"))
        self.variables_button.clicked.connect(self._variables)
        actions.addWidget(self.variables_button)
        self.cleanup = QComboBox()
        self.cleanup.setToolTip(tr("Очистка временных ресурсов при сборке"))
        for label, value in ((tr("Очистка · безопасная"), "safe"), (tr("Только анализ"), "report"), (tr("Без очистки"), "off")):
            self.cleanup.addItem(icon({"safe": "cleanup", "report": "report", "off": "pause"}[value]), label, value)
        self.cleanup.setCurrentIndex(max(0, self.cleanup.findData(self.preferences.value("trigger/cleanup", "safe"))))
        self.cleanup.currentIndexChanged.connect(self._mode_changed)
        toolbar.insertWidget(1, self.cleanup)
        menu.addAction(icon("cleanup"), tr("Предпросмотр очистки…"), self._preview_cleanup)
        menu.addAction(icon("report"), tr("Отчёт об очистке…"), self._report_cleanup)
        menu.addAction(icon("folder"), tr("Указать папку NewGen…"), self._newgen_folder)
        self.package_action = menu.addAction(icon("folder"), tr("Пакеты API…"), self._manage_packages)
        menu.addAction(icon("check"), tr("Состояние MemHack v1.7…"), self._memhack_status)
        self.sidebar_button = QToolButton()
        tool_icon(self.sidebar_button, "folder")
        self.sidebar_button.setText(tr("Проводник"))
        self.sidebar_button.setCheckable(True)
        self.sidebar_button.setChecked(area.width() >= 900)
        actions.addWidget(self.sidebar_button)
        project_find_button = QToolButton()
        tool_icon(project_find_button, "search")
        project_find_button.setText(tr("Поиск по файлам"))
        project_find_button.clicked.connect(self._show_project_search)
        actions.addWidget(project_find_button)
        live = QToolButton()
        tool_icon(live, "check")
        live.setText(tr("Проверка"))
        live.setToolTip(tr("Проверять синтаксис при вводе"))
        live.setCheckable(True)
        live.setChecked(True)
        self.language.currentIndexChanged.connect(self._reschedule)
        self.language.currentIndexChanged.connect(
            lambda: self.preferences.setValue("trigger/language", self.language.currentData()))
        live.toggled.connect(self._reschedule)
        self.live_check = live
        actions.addWidget(live)
        keys = QToolButton()
        tool_icon(keys, "keyboard")
        keys.setText(tr("Клавиши"))
        keys.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        keys_menu = QMenu(keys)
        keys.setMenu(keys_menu)
        for caption in (
                tr("Автодополнение — Ctrl+Пробел"), tr("Перейти к строке — Ctrl+G"),
                tr("Найти / заменить — Ctrl+F / Ctrl+H"), tr("Закомментировать — Ctrl+/"),
                tr("Отступ / убрать отступ — Ctrl+] / Ctrl+["),
                tr("Поиск / замена по всем файлам — Ctrl+Shift+F / Ctrl+Shift+H"),
                tr("Добавить курсор — Alt+щелчок, средняя кнопка или Ctrl+Alt+↑ / ↓"),
                tr("Выделить следующее совпадение — Ctrl+D"), tr("Оставить один курсор — Esc"),
                tr("Дублировать строки — Shift+Alt+↓"), tr("Следующая проблема — F8"),
                tr("Свернуть блок кода — стрелка в нумерации строк или Ctrl+Shift+[; развернуть всё — Ctrl+Shift+]"),
                tr("Свернуть или развернуть дерево файлов — Ctrl+K"),
                tr("Переименовать выбранный триггер — F2"),
                tr("Сохранить черновик — Ctrl+S")):
            keys_menu.addAction(caption).setEnabled(False)
        actions.addWidget(keys)
        actions.addStretch()
        root.addLayout(actions)

        vertical = QSplitter(Qt.Orientation.Vertical)
        horizontal = QSplitter(Qt.Orientation.Horizontal)
        self.tree = TriggerTree(self)
        self.tree.itemActivated.connect(self._preview_api_source)
        self._live_timer.timeout.connect(self._refresh_missing)
        self.tree.setHeaderLabel(tr("ПРОВОДНИК · ТРИГГЕРЫ"))
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        remove = QShortcut(QKeySequence("Delete"), self.tree)
        remove.setContext(Qt.ShortcutContext.WidgetShortcut)
        remove.activated.connect(self._delete_selected)
        self.stack = QStackedWidget()
        self.empty_page = QLabel(tr("Выберите файл в дереве триггеров"))
        self.empty_page.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.stack.addWidget(self.empty_page)
        sidebar = self.sidebar = QSplitter(Qt.Orientation.Vertical)
        explorer = QWidget()
        layout = QVBoxLayout(explorer)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.tree, 1)
        self.collapse_button = QPushButton(tr("Свернуть всё"))
        self.collapse_button.setToolTip(tr("Свернуть или развернуть все файлы и папки"))
        self._tree_expanded = True
        self.collapse_button.clicked.connect(self._toggle_tree_expansion)
        layout.addWidget(self.collapse_button)
        self.move_buttons = QWidget()
        buttons = QHBoxLayout(self.move_buttons)
        buttons.setContentsMargins(0, 0, 0, 0)
        for step, title in ((-1, tr("Вверх")), (1, tr("Вниз"))):
            button = QPushButton(title)
            button.clicked.connect(lambda _, delta=step: self._step_item(delta))
            buttons.addWidget(button)
        layout.addWidget(self.move_buttons)
        sidebar.addWidget(explorer)
        self.outline = QTreeWidget()
        self.outline.setHeaderLabels([tr("СИМВОЛЫ"), tr("Строка")])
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
        self.symbol_filter.setPlaceholderText(tr("Фильтр символов"))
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
        self.project_query.setPlaceholderText(tr("Поиск по файлам"))
        self.project_query.setClearButtonEnabled(True)
        self.project_case = QToolButton()
        self.project_case.setText("Aa")
        self.project_case.setCheckable(True)
        self.project_case.setToolTip(tr("Учитывать регистр"))
        self.project_words = QToolButton()
        self.project_words.setText("Ab")
        self.project_words.setCheckable(True)
        self.project_words.setToolTip(tr("Только целые слова"))
        self.project_regex = QToolButton()
        self.project_regex.setText(".*")
        self.project_regex.setCheckable(True)
        self.project_regex.setToolTip(tr("Регулярное выражение"))
        self.project_previous = QToolButton()
        self.project_previous.setText("↑")
        self.project_previous.setToolTip(tr("Предыдущее совпадение"))
        self.project_next = QToolButton()
        self.project_next.setText("↓")
        self.project_next.setToolTip(tr("Следующее совпадение"))
        close_project_search = QToolButton()
        close_project_search.setText("×")
        close_project_search.setToolTip(tr("Закрыть поиск по файлам"))
        close_project_search.clicked.connect(self.project_search.hide)
        search_header.addWidget(self.project_query, 1)
        search_header.addWidget(self.project_previous)
        search_header.addWidget(self.project_next)
        search_header.addWidget(self.project_case)
        search_header.addWidget(self.project_words)
        search_header.addWidget(self.project_regex)
        search_header.addWidget(close_project_search)
        search_layout.addLayout(search_header)
        project_replace_row = QHBoxLayout()
        project_replace_row.setContentsMargins(0, 0, 0, 0)
        self.project_replace_text = QLineEdit()
        self.project_replace_text.setPlaceholderText(tr("Заменить на"))
        self.project_replace_text.setClearButtonEnabled(True)
        self.project_replace_one = QPushButton(tr("Заменить"))
        self.project_replace_one.setAutoDefault(False)
        self.project_replace_one.setToolTip(tr("Заменить выбранное совпадение"))
        self.project_replace_all = QPushButton(tr("Все"))
        self.project_replace_all.setAutoDefault(False)
        self.project_replace_all.setToolTip(tr("Заменить все совпадения во всех редактируемых файлах"))
        project_replace_row.addWidget(self.project_replace_text, 1)
        project_replace_row.addWidget(self.project_replace_one)
        project_replace_row.addWidget(self.project_replace_all)
        search_layout.addLayout(project_replace_row)
        self.project_results = QTreeWidget()
        self.project_results.setHeaderLabel(tr("Результаты"))
        self.project_results.itemActivated.connect(self._open_project_result)
        self.project_results.itemClicked.connect(self._open_project_result)
        search_layout.addWidget(self.project_results, 1)
        sidebar.addWidget(self.project_search)
        sidebar.insertWidget(1, self.project_search)
        self.project_search.hide()
        self.project_search_timer = QTimer(self, interval=250, singleShot=True)
        self.project_search_timer.timeout.connect(self._search_project)
        self._project_search_generation = 0
        self._project_navigation_pending = False
        self._project_search_running = False
        self._last_project_search_options = None
        self.project_query.textChanged.connect(lambda: self.project_search_timer.start())
        self.project_query.returnPressed.connect(self._next_project_result)
        self.project_replace_text.returnPressed.connect(self._replace_project_one)
        self.project_previous.clicked.connect(lambda: self._next_project_result(backward=True))
        self.project_next.clicked.connect(self._next_project_result)
        self.project_replace_one.clicked.connect(self._replace_project_one)
        self.project_replace_all.clicked.connect(self._replace_project_all)
        for toggle in (self.project_case, self.project_words, self.project_regex):
            toggle.toggled.connect(lambda: self.project_search_timer.start())
        self.symbol_items = []
        sidebar.setSizes([400, 230, 180])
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
        self.tabs.setTabsClosable(True)
        self.tabs.tabCloseRequested.connect(self._close_tab)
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
        self.find_text.setPlaceholderText(tr("Найти"))
        self.find_text.setClearButtonEnabled(True)
        self.replace_text = QLineEdit()
        self.replace_text.setPlaceholderText(tr("Заменить на"))
        self.replace_text.setClearButtonEnabled(True)
        self.match_case = QToolButton()
        self.match_case.setText("Aa")
        self.match_case.setCheckable(True)
        self.match_case.setToolTip(tr("Учитывать регистр"))
        self.match_words = QToolButton()
        self.match_words.setText("Ab")
        self.match_words.setCheckable(True)
        self.match_words.setToolTip(tr("Только целые слова"))
        self.search_regex = QToolButton()
        self.search_regex.setText(".*")
        self.search_regex.setCheckable(True)
        self.search_regex.setToolTip(tr("Регулярное выражение"))
        previous = QToolButton()
        previous.setText("↑")
        previous.setToolTip(tr("Предыдущее совпадение"))
        following = QToolButton()
        following.setText("↓")
        following.setToolTip(tr("Следующее совпадение"))
        self.replace_button = QPushButton(tr("Заменить"))
        self.replace_all_button = QPushButton(tr("Заменить все"))
        self.replace_button.setAutoDefault(False)
        self.replace_all_button.setAutoDefault(False)
        self.find_count = QLabel("0 из 0")
        close_search = QToolButton()
        close_search.setText("×")
        close_search.setToolTip(tr("Закрыть поиск"))
        for widget in (self.find_text, self.match_case, self.match_words, self.search_regex,
                       self.find_count, previous, following, close_search):
            find_row.addWidget(widget)
        for widget in (self.replace_text, self.replace_button, self.replace_all_button):
            replace_row.addWidget(widget)
        previous.clicked.connect(lambda: self._find(backward=True))
        following.clicked.connect(self._find)
        self.find_text.returnPressed.connect(self._find)
        self.replace_text.returnPressed.connect(self._replace_one)
        self.replace_button.clicked.connect(self._replace_one)
        self.replace_all_button.clicked.connect(self._replace_all)
        close_search.clicked.connect(self._hide_search)
        self.find_text.textChanged.connect(self._update_search_highlights)
        for toggle in (self.match_case, self.match_words, self.search_regex):
            toggle.toggled.connect(self._update_search_highlights)
        self.search_panel.hide()
        code_layout.addWidget(self.search_panel)
        code_layout.addWidget(self.stack, 1)
        self.signature = QLabel()
        self.signature.setTextFormat(Qt.TextFormat.RichText)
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
                             ("Shift+F3", lambda: self._f3_action(backward=True)),
                             ("Ctrl+G", self._go_to_line), ("Ctrl+/", self._toggle_comment),
                             ("Ctrl+S", self.draft_button.click),
                             ("Ctrl+W", lambda: self._close_tab(self.tabs.currentIndex())),
                             ("F8", self._next_problem),
                             ("Ctrl+Shift+O", self._focus_outline),
                             ("Ctrl+Shift+F", self._show_project_search),
                             ("Ctrl+Shift+H", lambda: self._show_project_search(replace=True)),
                             ("Ctrl+Shift+M", self._toggle_problems),
                             ("Ctrl+K", self._toggle_tree_expansion),
                             ("F2", self._rename_selected)):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.activated.connect(action)
        for parent, keys, action in (
                (self.search_panel, "Escape", self._hide_search),
                (self.project_search, "Escape", self.project_search.hide)):
            shortcut = QShortcut(QKeySequence(keys), parent)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(action)
        # Горячие клавиши для запуска триггера: F3 (запуск), Ctrl+Space (запустить), Ctrl+F4 (остановить)
        for keys, action in (("F3", self._f3_action), ("Ctrl+Space", self._run_selected),
                             ("Ctrl+F4", self._stop_selected)):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.activated.connect(action)
        horizontal.setSizes([285, 1065])
        self.diagnostics = QTableWidget(0, 3)
        self.diagnostics.setHorizontalHeaderLabels([tr("Файл"), tr("Строка"), tr("Сообщение")])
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
        tool_icon(self.problems_button, "check")
        self.problems_button.setCheckable(True)
        self.problems_button.setText(tr("ПРОБЛЕМЫ  0"))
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
                self._add_file(tr("Код карты · MapHeader.j"), self.project.HEADER,
                               self.project.source[self.project.HEADER],
                               decode(self.project.comment))
            self.folder_items = {key: _folder_item(self.tree, name)
                       for key, name in self.project.folders.items()
                       if key not in self.project.deleted_folders}
            for index in self.project.order:
                trigger = self.project.triggers[index]
                if index in self.project.deleted_triggers:
                    continue
                suffix = "" if trigger.enabled else tr(" (отключён)")
                if index in self.project.source:
                    self._add_file(trigger.name + ".j" + suffix, index,
                                   self.project.source[index], trigger.description,
                                   folder=self.folder_items[trigger.category])
                else:
                    if index in self.project.blocks:
                        self._add_blocks(index)
                        continue
                    kind = tr("Комментарий") if trigger.comment else tr("GUI-триггер")
                    generated = self._gui_source(trigger.symbol)
                    self._add_file(f"{trigger.name} ({kind}){suffix}", index, generated,
                                   trigger.description or kind,
                                   folder=self.folder_items[trigger.category], read_only=True)
        self._add_file("war3map.j", self.project.GENERATED,
                       self.draft_sources.get(self.project.GENERATED, self.project.script),
                       tr("Текущий игровой скрипт") if self.project.structured else "",
                       read_only=self.project.structured)
        self._refresh_missing()
        self.tree.expandAll()
        QTimer.singleShot(0, self._fit_screen)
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
        self.diagnostics.cellClicked.connect(self._go_to_diagnostic)
        # Enter in a search field must run its search action, never an implicit
        # QDialog default button such as Compile and Save.
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
            button.setDefault(False)
        self._set_busy(False)
        self._completion_timer.start()
        self._live_timer.start()
        if self.project.error:
            self.status.setText(tr("Исходники триггеров недоступны · {error}", error=self.project.error))
        elif self.draft_error:
            self.status.setText(tr("Черновик недоступен · {error} · {path}", error=self.draft_error, path=self.draft_path))
        elif self.archive_status:
            self.status.setText(self.archive_status)
        elif self.loaded_draft:
            self.status.setText(tr("Открыт черновик триггеров"))

    def _import_packages(self, trigger_data, edits):
        try:
            self.package_report = import_packages(self.project, self.packages_dir, self.enabled_packages,
                                                  trigger_data, edits)
        except (OSError, ValueError) as exc:
            self.package_report = ImportReport(notes=[str(exc)])
        self.packages_added |= bool(self.package_report.added)

    def _manage_packages(self):
        dialog = PackageDialog(self, self.packages_dir, self.enabled_packages, self.package_report)
        if not dialog.exec():
            return
        self.enabled_packages = dialog.selected()
        self.preferences.setValue(self.packages_key, self.enabled_packages)
        self._import_packages(self.trigger_data, self._snapshot())
        for index in self.package_report.added:
            trigger = self.project.triggers[index]
            key = trigger.category
            if key not in self.folder_items:
                self.folder_items[key] = _folder_item(self.tree, self.project.folders[key])
            if index in self.project.blocks:
                self._add_blocks(index)
            else:
                self._add_file(trigger.name + ".j", index, self.project.source[index],
                               trigger.description, folder=self.folder_items[key])
            self.folder_items[key].setExpanded(True)
        if self.package_report.added:
            self.tree.setCurrentItem(self.items[self.package_report.added[0]])
            self._reschedule()
            self._set_busy(False)
            QTimer.singleShot(0, self._fit_screen)
        self.status.setText(self.package_report.summary())
        if self.package_report.notes:
            self._view_text(tr("Пакеты API · отчёт об импорте"),
                            "\n".join([self.package_report.summary(), *self.package_report.notes]))

    def _refresh_missing(self):
        if not self.api_groups:
            return
        report = audit(self.map_root, project=self.project, edits=self._snapshot(), groups=self.api_groups)
        self._show_missing(report)

    def _show_missing(self, report):
        self.api_groups = report.groups
        rows = report.missing_groups()
        if rows == self._missing_rows:
            return
        self._missing_rows = rows
        if self.missing_branch is not None:
            self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(self.missing_branch))
            self.missing_branch = None
        if not rows:
            return
        title = tr("TriggerAPI · просмотр ({count})", count=len(rows))
        branch = self.missing_branch = _folder_item(self.tree, title)
        branch.setFlags(Qt.ItemFlag.ItemIsEnabled)
        hint = tr("Откройте двойным щелчком или Enter. Исходники для просмотра не входят в сборку.")
        branch.setToolTip(0, hint)
        for source_id, label, names in rows:
            child = QTreeWidgetItem(branch, [label + " · " + ", ".join(names)])
            child.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            child.setData(0, Qt.ItemDataRole.UserRole + 1, source_id)
            child.setIcon(0, icon("vjass"))
            child.setToolTip(0, hint + "\n" + "\n".join(names))
        branch.setExpanded(True)

    def _preview_api_source(self, item, column=0):
        if self.missing_branch is None or item.parent() != self.missing_branch:
            return
        source_id = item.data(0, Qt.ItemDataRole.UserRole + 1)
        title = tr("TriggerAPI · {name} · только чтение", name=self.api_groups[source_id][0])
        self._view_text(title, self.api_previews[source_id], jass=True)

    def _stage_api(self, trigger_data):
        archive = ApiArchiveMerger()
        if not is_zipfile(archive.path):
            report = audit(self.map_root, trigger_data, archive=archive, project=self.project,
                           edits=self.project.source, previews=self.api_previews)
            self.api_groups = report.groups
            if report.error:
                self.api_previews.clear()
            self.archive_status = report.summary
            if report.missing_groups():
                self.archive_status += tr(" · недостающие библиотеки доступны для просмотра")
            return
        detected = False
        if self.preferences.value("trigger/api_conditional", True, type=bool):
            try:
                code = "\n".join([self.project.script, *self.project.source.values()])
                detected = bool(memhack_api.plan(code).calls)
            except (OSError, ValueError, RuntimeError):
                detected = False
        # A negative/unavailable check uses the same unconditional ZIP merge.
        try:
            count = archive.merge(self.project, trigger_data,
                        update=self.preferences.value("trigger/api_update", False, type=bool))
            if count:
                mode = tr("API обнаружен") if detected else tr("Безусловный импорт API")
                self.archive_status = tr("{mode} · добавлено или обновлено: {count}", mode=mode, count=count)
        except (OSError, ValueError, RuntimeError, RecursionError) as exc:
            self.archive_status = tr("Импорт API пропущен · {error}", error=exc)

    def _fit_screen(self):
        area = self.screen().availableGeometry()
        self.setMaximumHeight(int(area.height() * .88))
        self.resize(min(self.width(), area.width() - 24), min(self.height(), self.maximumHeight()))
        frame = self.frameGeometry()
        frame.moveCenter(area.center())
        self.move(frame.topLeft())

    def _step_item(self, step):
        item = self.tree.currentItem()
        if item and item.parent():
            parent = item.parent()
            row = parent.indexOfChild(item) + step
            if 0 <= row < parent.childCount():
                self._move_item(item, parent, row)

    def _move_item(self, item, parent, row):
        old = item.parent()
        if old not in self.folder_items.values() or parent not in self.folder_items.values():
            return
        if old == parent and row == old.indexOfChild(item):
            return
        index = item.data(0, Qt.ItemDataRole.UserRole)
        category = next(k for k, folder in self.folder_items.items() if folder == parent)
        self.project.move(index, category, row)
        old.takeChild(old.indexOfChild(item))
        parent.insertChild(row, item)
        parent.setExpanded(True)
        self.tree.setCurrentItem(item)
        self._reschedule()
        self._set_busy(False)
        self.status.setText(tr("Порядок триггеров изменён"))

    def _active_editor(self):
        return next((editor for page, editor in self.editors.values()
                     if page == self.stack.currentWidget()), None)

    def _update_diagnostics_visibility(self, *_args):
        count = self.diagnostics.rowCount()
        self.problems_button.setIcon(icon("warning" if count else "check"))
        self.problems_button.setText(tr("ПРОБЛЕМЫ  {count}", count=count))
        if self._live_rendering:
            return
        expanded = self._problems_preference
        self.problems_button.setChecked(bool(count) if expanded is None else expanded)

    def _remember_problems(self, expanded):
        self._problems_preference = expanded

    def _toggle_problems(self):
        self.problems_button.click()

    def _toggle_tree_expansion(self):
        self._tree_expanded = not self._tree_expanded
        if self._tree_expanded:
            self.tree.expandAll()
            self.collapse_button.setText(tr("Свернуть всё"))
        else:
            self.tree.collapseAll()
            self.collapse_button.setText(tr("Развернуть всё"))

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
            self._generation += 1
            remaining = 150
            functions, variables = dict(self.api_types), dict(self.global_types)
            snapshot = self._snapshot()
            for code in snapshot.values():
                defs, names = symbols(code)
                functions.update(defs)
                variables.update(names)
            variables.update(("udg_" + v.name, self.project.catalogue.base(v.type)) for v in self.project.variables)
            for index, exc in self.block_errors.items():
                self._block_diagnostic(index, exc.block, str(exc))
            for index in [*self.original, *self.block_pages]:
                if index in self.block_errors:
                    continue
                editor = self.editors[index][1]
                revision = editor.document().revision()
                cached = self._live_cache.get(index)
                key = editor, revision, language, self.cleanup.currentData()
                code = editor.toPlainText()
                if cached is None or cached[0] != key:
                    issues = check_source(code, language)
                    if self.cleanup.currentData() != "off" and language != "cjass":
                        report = analyse(code, self.cleanup.currentData())
                        issues.extend((line, "⚠ " + msg) for line, msg in report.warnings)
                    self._live_cache[index] = key, issues
                else:
                    issues = cached[1]
                if index in self.original and language != "cjass":
                    typed = check_types(code, functions, variables, strict=language == "jass")
                    issues = [*issues, *typed]
                for line, message in issues[:remaining]:
                    self._diagnostic(message, index, line, repaint=False)
                if editor.problems:
                    editor._paint_markers()
                    editor.overview.update()
                remaining -= len(issues)
                if remaining <= 0:
                    break
            self._auto_timer.start()
        finally:
            self._live_rendering = False
            self._update_diagnostics_visibility()

    def _tab_for(self, index):
        return next((tab for tab in range(self.tabs.count()) if self.tabs.tabData(tab) == index), -1)

    def _select_tab(self, tab):
        if tab >= 0 and (item := self.items.get(self.tabs.tabData(tab))) is not None:
            self.tree.setCurrentItem(item)
            self.editors[self.tabs.tabData(tab)][1].setFocus()

    def _close_tab(self, tab):
        # Pages own the buffers and undo stacks, even when their tabs are closed.
        if self._task is not None or not 0 <= tab < self.tabs.count():
            return
        active = tab == self.tabs.currentIndex()
        previous = self.tabs.blockSignals(True)
        self.tabs.removeTab(tab)
        self.tabs.blockSignals(previous)
        if not active:
            return
        if self.tabs.count():
            self._select_tab(self.tabs.currentIndex())
        else:
            self.stack.setCurrentWidget(self.empty_page)
            self.tree.clearSelection()
            self.tree.setCurrentItem(None)
            self.source_path.clear()
            self._select(None, None)

    def _update_position(self):
        editor = self._active_editor()
        if editor is None:
            self.position.clear()
            return
        cursor = editor.textCursor()
        column = len(editor._before_cursor().expandtabs(editor.tab_width)) + 1
        mode = tr("   ·   Только чтение") if editor.isReadOnly() else ""
        self.position.setText(tr("Строка {line}, столбец {column}   ·   {language}{mode}", line=cursor.blockNumber() + 1, column=column, language=self.language.currentText(), mode=mode))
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
                item.setIcon(0, icon("variable" if kind in ("global", "globals") else "function"))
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

    def _show_project_search(self, replace=False):
        if self._task:
            return
        if self.search_panel.isVisible():
            self._hide_search()
        self.sidebar_button.setChecked(True)
        self.project_search.show()
        editor = self._active_editor()
        selection = editor.textCursor().selectedText() if editor else ""
        if selection and "\u2029" not in selection:
            self.project_query.setText(selection)
        field = self.project_replace_text if replace and self.project_query.text() else self.project_query
        field.setFocus()
        field.selectAll()
        self._search_project()

    def _search_project(self):
        if self._task:
            return
        self.project_results.clear()
        query = self.project_query.text()
        options = (query, self.project_case.isChecked(), self.project_words.isChecked(),
                   self.project_regex.isChecked())
        self._last_project_search_options = options
        self._project_search_generation += 1
        if not query:
            self._project_search_running = False
            self._project_navigation_pending = False
            self.project_results.setHeaderLabel(tr("Результаты"))
            return
        self._project_search_running = True
        task = _ProjectSearchTask(
            self._project_search_generation,
            [(index, editor.toPlainText()) for index, (_, editor) in self.editors.items()],
            query, match_case=self.project_case.isChecked(),
            whole_words=self.project_words.isChecked(), regex=self.project_regex.isChecked())
        task.signals.finished.connect(self._project_search_finished)
        self.pool.start(task)

    def _project_search_finished(self, generation, results, error):
        if generation != self._project_search_generation or not self.project_search.isVisible():
            return
        self._project_search_running = False
        self.project_results.clear()
        if error:
            self.project_results.setHeaderLabel(error)
            self._project_navigation_pending = False
            return
        groups = {}
        for index, start, end, line, snippet in results:
            group = groups.get(index)
            if group is None:
                group = groups[index] = QTreeWidgetItem(self.project_results, [self.project.filename(index)])
            item = QTreeWidgetItem(group, [f"{line}  {snippet}"])
            item.setData(0, Qt.ItemDataRole.UserRole, (index, start, end))
        count = len(results)
        self.project_results.setHeaderLabel(tr("Совпадения · {count}{suffix}", count=count,
                                                suffix="+" if count == 500 else ""))
        self.project_results.expandAll()
        if self._project_navigation_pending:
            self._project_navigation_pending = False
            self._next_project_result()

    def _open_project_result(self, item, _column, *, focus=True):
        result = item.data(0, Qt.ItemDataRole.UserRole)
        if result is None or self._task:
            return
        index, start, end = result
        if index in self.editors:
            self.tree.setCurrentItem(self.items[index])
            editor = self.editors[index][1]
            cursor = QTextCursor(editor.document())
            cursor.setPosition(min(start, editor.document().characterCount() - 1))
            cursor.setPosition(min(end, editor.document().characterCount() - 1), QTextCursor.MoveMode.KeepAnchor)
            editor.setTextCursor(cursor)
            editor.centerCursor()
            if focus:
                editor.setFocus()

    def _next_project_result(self, *, backward=False):
        if self._task or not self.project_query.text():
            return
        options = (self.project_query.text(), self.project_case.isChecked(),
                   self.project_words.isChecked(), self.project_regex.isChecked())
        if (self._project_search_running
                or self._last_project_search_options != options):
            self._project_navigation_pending = True
            if not self._project_search_running:
                self._search_project()
            return
        results = [self.project_results.topLevelItem(group).child(row)
                   for group in range(self.project_results.topLevelItemCount())
                   for row in range(self.project_results.topLevelItem(group).childCount())]
        if not results:
            return
        current = self.project_results.currentItem()
        try:
            position = results.index(current)
        except ValueError:
            position = 0 if backward else -1
        target = results[(position - 1 if backward else position + 1) % len(results)]
        self.project_results.setCurrentItem(target)
        self.project_results.scrollToItem(target)
        self._open_project_result(target, 0, focus=False)

    def _project_pattern(self):
        query = self.project_query.text()
        if not query:
            return None
        try:
            return _search_pattern(query, match_case=self.project_case.isChecked(),
                                   whole_words=self.project_words.isChecked(),
                                   regex=self.project_regex.isChecked())
        except re.error as exc:
            self.status.setText(tr("Ошибка регулярного выражения: {error}", error=exc))
            return None

    def _replace_project_one(self):
        if self._task:
            return
        pattern = self._project_pattern()
        if pattern is None:
            return
        item = self.project_results.currentItem()
        if item is None or item.data(0, Qt.ItemDataRole.UserRole) is None:
            item = next((self.project_results.topLevelItem(group).child(row)
                         for group in range(self.project_results.topLevelItemCount())
                         for row in range(self.project_results.topLevelItem(group).childCount())), None)
        result = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        if result is None:
            self.status.setText(tr("Сначала найдите совпадение"))
            return
        index, start, end = result
        self.project_results.setCurrentItem(item)
        self._open_project_result(item, 0, focus=False)
        editor = self.editors.get(index, (None, None))[1]
        if editor is None or editor.isReadOnly():
            self.status.setText(tr("Этот файл доступен только для чтения"))
            return
        text = editor.toPlainText()
        positions = self._qt_positions(text)
        py_start = self._python_position(positions, start)
        py_end = self._python_position(positions, end)
        match = next((candidate for candidate in pattern.finditer(text)
                      if candidate.start() == py_start and candidate.end() == py_end), None)
        if match is None:
            self.status.setText(tr("Совпадение устарело · обновляю поиск"))
            self._search_project()
            return
        cursor = QTextCursor(editor.document())
        cursor.setPosition(positions[match.start()])
        cursor.setPosition(positions[match.end()], QTextCursor.MoveMode.KeepAnchor)
        try:
            cursor.insertText(_replace_text(match, self.project_replace_text.text(),
                                            self.project_regex.isChecked()))
        except (re.error, IndexError) as exc:
            self.status.setText(tr("Ошибка замены: {error}", error=exc))
            return
        editor.setTextCursor(cursor)
        editor.centerCursor()
        self.project_search_timer.start()

    def _replace_project_all(self):
        if self._task:
            return
        pattern = self._project_pattern()
        if pattern is None:
            return
        replacement = self.project_replace_text.text()
        count = 0
        changes = []
        try:
            for index, (_, editor) in self.editors.items():
                if editor.isReadOnly():
                    continue
                text = editor.toPlainText()
                matches = list(pattern.finditer(text))
                if not matches:
                    continue
                replacements = [(match, _replace_text(match, replacement,
                                                       self.project_regex.isChecked()))
                                for match in matches]
                changes.append((editor, text, replacements))
        except (re.error, IndexError) as exc:
            self.status.setText(tr("Ошибка замены: {error}", error=exc))
            return
        for editor, text, replacements in changes:
            positions = self._qt_positions(text)
            cursor = QTextCursor(editor.document())
            cursor.beginEditBlock()
            for match, value in reversed(replacements):
                cursor.setPosition(positions[match.start()])
                cursor.setPosition(positions[match.end()], QTextCursor.MoveMode.KeepAnchor)
                cursor.insertText(value)
            cursor.endEditBlock()
            count += len(replacements)
        self.status.setText(tr("Заменено совпадений во всех файлах: {count}", count=count))
        self._search_project()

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
        dialog.setWindowTitle(tr("Настройки редактора"))
        form = QFormLayout(dialog)
        width = QSpinBox()
        width.setRange(1, 16)
        width.setValue(self.tab_width)
        spaces = QCheckBox(tr("Вставлять пробелы при Tab"))
        spaces.setChecked(self.use_spaces)
        automatic = QCheckBox(tr("Показывать список при вводе"))
        automatic.setChecked(self.auto_complete)
        form.addRow(tr("Ширина табуляции"), width)
        form.addRow(spaces)
        form.addRow(automatic)
        conditional = QCheckBox(tr("Проверять вызовы API перед импортом (при отсутствии — импортировать всё)"))
        update = QCheckBox(tr("Обновлять существующие исходники в папке TriggerAPI"))
        for key, box, default in (("api_conditional", conditional, True), ("api_update", update, False)):
            box.setChecked(self.preferences.value("trigger/" + key, default, type=bool))
            form.addRow(box)
        hint = QLabel(tr("Ctrl+Space — подсказки · Ctrl+/ — комментарий · Ctrl+G — строка"))
        form.addRow(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.Accepted:
            return
        self.tab_width, self.use_spaces, self.auto_complete = width.value(), spaces.isChecked(), automatic.isChecked()
        for key, value in (("tab_width", self.tab_width), ("use_spaces", self.use_spaces),
                           ("auto_complete", self.auto_complete), ("api_conditional", conditional.isChecked()),
                           ("api_update", update.isChecked())):
            self.preferences.setValue(f"trigger/{key}", value)
        for _, editor in self.editors.values():
            editor.configure(self.tab_width, self.use_spaces, self.auto_complete)

    def _update_search_actions(self):
        editor = self._active_editor()
        editable = editor is not None and not editor.isReadOnly()
        for widget in (self.replace_text, self.replace_button, self.replace_all_button):
            widget.setEnabled(editable)
        project_editable = any(not candidate.isReadOnly()
                               for _, candidate in self.editors.values())
        for widget in (self.project_replace_text, self.project_replace_one, self.project_replace_all):
            widget.setEnabled(project_editable and self._task is None)

    @staticmethod
    def _qt_positions(text):
        positions = [0]
        for char in text:
            positions.append(positions[-1] + (2 if ord(char) > 0xFFFF else 1))
        return positions

    @staticmethod
    def _python_position(positions, qt_position):
        return max(0, min(len(positions) - 1, bisect_right(positions, qt_position) - 1))

    def _local_pattern(self):
        query = self.find_text.text()
        if not query:
            return None
        try:
            return _search_pattern(query, match_case=self.match_case.isChecked(),
                                   whole_words=self.match_words.isChecked(),
                                   regex=self.search_regex.isChecked())
        except re.error as exc:
            self.find_count.setText("!")
            self.find_count.setToolTip(str(exc))
            self.status.setText(tr("Ошибка регулярного выражения: {error}", error=exc))
            return None

    def _local_search_data(self, editor):
        pattern = self._local_pattern()
        if pattern is None:
            return None
        text = editor.toPlainText()
        try:
            matches = list(pattern.finditer(text))
        except re.error as exc:
            self.status.setText(tr("Ошибка поиска: {error}", error=exc))
            return None
        return text, pattern, matches, self._qt_positions(text)

    def _update_search_highlights(self, *_args):
        editor = self._active_editor()
        previous = getattr(self, "_search_editor", None)
        if previous is not None and previous is not editor:
            previous.search_selections = []
            previous._paint_markers()
        self._search_editor = editor
        if editor is None or not self.search_panel.isVisible() or not self.find_text.text():
            self.find_count.setText("0 из 0")
            self.find_count.setToolTip("")
            if editor is not None:
                editor.search_selections = []
                editor._paint_markers()
            return
        data = self._local_search_data(editor)
        if data is None:
            editor.search_selections = []
            editor._paint_markers()
            return
        text, pattern, matches, positions = data
        selections = []
        for match in matches[:1000]:
            if match.start() == match.end():
                continue
            selection = QTextEdit.ExtraSelection()
            selection.cursor = QTextCursor(editor.document())
            selection.cursor.setPosition(positions[match.start()])
            selection.cursor.setPosition(positions[match.end()], QTextCursor.MoveMode.KeepAnchor)
            selection.format.setBackground(QColor("#514123"))
            selections.append(selection)
        editor.search_selections = selections
        editor._paint_markers()
        cursor = editor.textCursor()
        py_start = self._python_position(positions, cursor.selectionStart())
        py_end = self._python_position(positions, cursor.selectionEnd())
        current = next((i for i, match in enumerate(matches, 1)
                        if match.start() == py_start and match.end() == py_end), 0)
        self.find_count.setText(f"{current} из {len(matches)}")
        self.find_count.setToolTip(tr("Совпадений: {count}", count=len(matches)))

    def _show_search(self, replace=False):
        if self._task:
            return
        self.project_search.hide()
        editor = self._active_editor()
        if editor and editor.textCursor().hasSelection():
            text = editor.textCursor().selectedText()
            if "\u2029" not in text:
                self.find_text.setText(text)
        self.replace_row.setVisible(True)
        self.search_panel.show()
        self._update_search_actions()
        self._update_search_highlights()
        field = self.replace_text if replace and self.replace_text.isEnabled() and self.find_text.text() else self.find_text
        field.setFocus()
        field.selectAll()

    def _hide_search(self):
        self.search_panel.hide()
        editor = self._active_editor()
        if editor is not None:
            editor.search_selections = []
            editor._paint_markers()
        self.find_count.setText("0 из 0")
        editor = self._active_editor()
        if editor:
            editor.setFocus()

    def _find(self, *, backward=False):
        editor = self._active_editor()
        if self._task or not editor or not self.find_text.text():
            return False
        data = self._local_search_data(editor)
        if data is None:
            return False
        text, pattern, matches, positions = data
        if not matches:
            self.find_count.setText("0 из 0")
            self.status.setText(tr("Совпадений нет"))
            self._update_search_highlights()
            return False
        cursor = editor.textCursor()
        position = self._python_position(
            positions, cursor.selectionStart() if backward else cursor.selectionEnd())
        signature = (editor, pattern.pattern, pattern.flags, editor.document().revision())
        if (not cursor.hasSelection() and self._last_local_match
                and self._last_local_match[:4] == signature
                and self._last_local_match[4:] == (position, position)):
            position = max(0, position - 1) if backward else min(len(text), position + 1)
        if backward:
            target = next((match for match in reversed(matches) if match.end() <= position), matches[-1])
        else:
            target = next((match for match in matches if match.start() >= position), matches[0])
        self._last_local_match = (*signature, target.start(), target.end())
        cursor = QTextCursor(editor.document())
        cursor.setPosition(positions[target.start()])
        cursor.setPosition(positions[target.end()], QTextCursor.MoveMode.KeepAnchor)
        editor.setTextCursor(cursor)
        editor.centerCursor()
        self._update_search_highlights()
        return True

    def _f3_action(self, *, backward=False):
        if self.search_panel.isVisible() and self.find_text.text():
            return self._find(backward=backward)
        if self.project_search.isVisible() and self.project_query.text():
            return self._next_project_result(backward=backward)
        return False if backward else self._run_selected()

    def _replace_one(self):
        editor = self._active_editor()
        if not editor or editor.isReadOnly() or not self.find_text.text() or self._task:
            return
        data = self._local_search_data(editor)
        if data is None:
            return
        text, _pattern, matches, positions = data
        cursor = editor.textCursor()
        py_start = self._python_position(positions, cursor.selectionStart())
        py_end = self._python_position(positions, cursor.selectionEnd())
        match = next((candidate for candidate in matches
                      if candidate.start() == py_start and candidate.end() == py_end), None)
        if match is None:
            if not self._find():
                return
            data = self._local_search_data(editor)
            if data is None:
                return
            text, _pattern, matches, positions = data
            cursor = editor.textCursor()
            py_start = self._python_position(positions, cursor.selectionStart())
            py_end = self._python_position(positions, cursor.selectionEnd())
            match = next((candidate for candidate in matches
                          if candidate.start() == py_start and candidate.end() == py_end), None)
        if match is None:
            return
        try:
            cursor.insertText(_replace_text(match, self.replace_text.text(),
                                            self.search_regex.isChecked()))
        except (re.error, IndexError) as exc:
            self.status.setText(tr("Ошибка замены: {error}", error=exc))
            return
        editor.setTextCursor(cursor)
        self._find()

    def _replace_all(self):
        editor = self._active_editor()
        if not editor or editor.isReadOnly() or not self.find_text.text() or self._task:
            return
        data = self._local_search_data(editor)
        if data is None:
            return
        text, _pattern, matches, positions = data
        try:
            replacements = [(match, _replace_text(match, self.replace_text.text(),
                                                   self.search_regex.isChecked()))
                            for match in matches]
        except (re.error, IndexError) as exc:
            self.status.setText(tr("Ошибка замены: {error}", error=exc))
            return
        cursor = QTextCursor(editor.document())
        cursor.beginEditBlock()
        for match, value in reversed(replacements):
            cursor.setPosition(positions[match.start()])
            cursor.setPosition(positions[match.end()], QTextCursor.MoveMode.KeepAnchor)
            cursor.insertText(value)
        cursor.endEditBlock()
        self.status.setText(tr("Заменено совпадений: {count}", count=len(replacements)))
        self._update_search_highlights()

    def _go_to_line(self):
        editor = self._active_editor()
        if not editor or self._task:
            return
        line, ok = QInputDialog.getInt(self, tr("Перейти к строке"), tr("Строка"),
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
        if item and self.missing_branch:
            if item == self.missing_branch:
                return
            if item.parent() == self.missing_branch:
                menu = QMenu(self.tree)
                menu.addAction(icon("vjass"), tr("Просмотреть исходник…"), lambda: self._preview_api_source(item))
                menu.exec(self.tree.viewport().mapToGlobal(point))
                return
        if item is not None:
            self.tree.setCurrentItem(item)
        menu = QMenu(self.tree)
        if self._task is None and self.project.structured and not self.project.error:
            menu.addAction(icon("folder_add"), tr("Добавить категорию…"), self._new_folder)
            menu.addAction(icon("blocks"), tr("Добавить блочный триггер…"), lambda: self._new_file(item, gui=True))
            menu.addAction(icon("jass"), tr("Добавить JASS-триггер…"), lambda: self._new_file(item, language="jass"))
            menu.addAction(icon("vjass"), tr("Добавить vJASS-триггер…"), lambda: self._new_file(item, language="vjass"))
            index = item.data(0, Qt.ItemDataRole.UserRole) if item else None
            if index in self.project.blocks:
                menu.addSeparator()
                menu.addAction(icon("edit"), tr("Переименовать…"), lambda: self._rename_gui(index))
                menu.addAction(icon("copy"), tr("Дублировать…"), lambda: self._new_file(item, gui=True, copy=index))
                enabled = self.project.triggers[index].enabled
                menu.addAction(icon("pause" if enabled else "play"), tr("Отключить") if enabled else tr("Включить триггер"),
                               self.block_pages[index][0].enabled.click)
                menu.addAction(icon("jass"), tr("Просмотреть код"), lambda: self.block_pages[index][1].setCurrentIndex(1))
                menu.addAction(icon("jass"), tr("Преобразовать в JASS"), lambda: self._convert(index, "jass"))
                menu.addAction(icon("vjass"), tr("Преобразовать в vJASS"), lambda: self._convert(index, "vjass"))
            elif (isinstance(index, int) and index >= 0 and index in self.original
                  and not self.project.triggers[index].comment):
                menu.addAction(icon("edit"), tr("Переименовать файл-триггер…"), lambda: self._rename_gui(index))
            elif index in self.original and index >= 0 and self.project.triggers[index].name in self.project.backups:
                menu.addAction(icon("undo"), tr("Восстановить визуальные блоки…"), lambda: self._convert(index, "blocks"))
            if index in self.original or index in self.project.blocks:
                menu.addAction(icon("check"), tr("Проверить исходники карты"), lambda: self._compile(False))
                menu.addAction(icon("cleanup"), tr("Проверить утечки памяти"), self._preview_cleanup)
        if self._can_delete(item):
            if not menu.isEmpty():
                menu.addSeparator()
            menu.addAction(icon("delete"), tr("Удалить"), self._delete_selected, QKeySequence("Delete"))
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
            detail = tr("Удалить триггер «{name}»?", name=self.project.triggers[indices[0]].name)
        else:
            indices = [index for index, trigger in enumerate(self.project.triggers)
                       if trigger.category == key and index not in self.project.deleted_triggers]
            detail = tr("Удалить папку «{name}» и её триггеры ({count})?", name=self.project.folders[key], count=len(indices))
        if QMessageBox.question(self, tr("Удаление триггеров"), detail,
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                                QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            return
        if key is None:
            self.project.remove_source(indices[0])
        else:
            self.project.remove_folder(key)
            del self.folder_items[key]
        self.tree.setCurrentItem(self.items[self.project.GENERATED])
        self._completion_generation += 1
        self._completion_timer.start()
        for index in indices:
            self.block_pages.pop(index, None)
            self.block_errors.pop(index, None)
            self.original.pop(index, None)
            self._completion_source_cache.pop(index, None)
            self._completion_pending_indexes.discard(index)
            self._dirty_editors.discard(index)
            self._new_files.discard(index)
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
        self._reschedule()
        self.status.setText(tr("Удаление будет применено при сохранении карты"))

    def has_unpublished_edits(self):
        return (self.loaded_draft is not None or self.project.structure_changed
                or self._snapshot() != self.original)

    def _mark_saved(self):
        self.original = self._snapshot()
        self._completion_source_cache = dict(self.original)
        self._completion_pending_indexes.clear()
        self._completion_generation += 1
        self._completion_timer.start()
        self._new_files.clear()
        self._dirty_editors.clear()
        for index, item in self.items.items():
            item.setText(0, item.text(0).removesuffix(" *"))
            tab = self._tab_for(index)
            if tab >= 0:
                self.tabs.setTabText(tab, item.text(0))
            self.editors[index][1].document().setModified(False)

    def _save_draft(self, *, recovery=False):
        if self.draft_error or (not recovery and not self._read_vscode(silent=True)):
            return False
        draft = self.project.draft(self._snapshot())
        try:
            with tempfile.TemporaryDirectory(dir=self.work_dir) as temp:
                local = Path(temp) / self.draft_path.name
                local.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
                local.replace(self.draft_path)
        except OSError as exc:
            QMessageBox.warning(self, tr("Черновик"), str(exc))
            return False
        self.loaded_draft = draft
        if not recovery:
            self._mark_saved()
        self.status.setText(tr("Черновик сохранён в рабочей папке карты"))
        return True

    def _completion_symbols(self):
        return self._completion_cache

    def _start_completion_update(self):
        for index in self._completion_pending_indexes:
            if index in self.editors and index in self.original:
                self._completion_source_cache[index] = self.editors[index][1].toPlainText()
        self._completion_pending_indexes.clear()
        sources = [*self._completion_source_cache.values(), *self.api.values()]
        self._completion_generation += 1
        task = _CompletionTask(self._completion_generation, sources,
                               dict(self.api_types), dict(self.global_types))
        task.signals.finished.connect(self._completion_update_finished)
        self.pool.start(task)

    def _completion_update_finished(self, generation, entries):
        if generation != self._completion_generation:
            return
        self._completion_cache = entries
        self._completion_model_generation += 1
        self._completion_model_rows = sorted(entries.items(), key=lambda pair: pair[0].casefold())
        self._completion_model_index = 0
        self.completion_model.clear()
        self._append_completion_rows(self._completion_model_generation)

    def _append_completion_rows(self, generation):
        if generation != self._completion_model_generation:
            return
        icon_keys = {"function": "function", "variable": "variable",
                     "type": "game", "constant": "report"}
        labels = {"function": tr("Функция"), "variable": tr("Переменная"),
                  "type": tr("Тип"), "constant": tr("Константа"),
                  "keyword": tr("Ключевое слово")}
        end = min(self._completion_model_index + 120, len(self._completion_model_rows))
        for name, value in self._completion_model_rows[self._completion_model_index:end]:
            kind, _, detail = value.partition("\t")
            row = QStandardItem(icon(icon_keys.get(kind, "jass")), name)
            row.setData(_SourceEdit._format_signature(detail) if kind == "function" else detail,
                        Qt.ItemDataRole.UserRole + 1)
            row.setToolTip((labels.get(kind, kind) + " · " + detail).strip(" ·"))
            self.completion_model.appendRow(row)
        self._completion_model_index = end
        if end < len(self._completion_model_rows):
            QTimer.singleShot(0, lambda current=generation: self._append_completion_rows(current))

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
        path, _ = QFileDialog.getOpenFileName(self, tr("Карта-источник"), str(self.map_root.parent),
                                               tr("Карты Warcraft III (*.w3x *.w3m)"))
        if not path:
            return
        try:
            with tempfile.TemporaryDirectory(prefix="wc3-trigger-import-") as temp:
                archive = MPQ(path)
                for name in ("war3map.wtg", "war3map.wct"):
                    if not archive.extract(name, temp, verbose=False):
                        raise ValueError(tr("В карте отсутствует {name}.", name=name))
                script = (archive.extract("war3map.j", temp, verbose=False)
                          or archive.extract(r"scripts\war3map.j", temp, verbose=False)
                          or Path(temp) / "war3map.j")
                donor = TriggerProject(Path(temp), script, self.trigger_data)
                if donor.error:
                    raise ValueError(donor.error)
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, tr("Импорт триггеров"), str(exc))
            return

        dialog = QDialog(self)
        dialog.setWindowTitle(tr("Импорт триггеров"))
        dialog.resize(570, 510)
        layout = QVBoxLayout(dialog)
        explanation = QLabel(tr("Выберите папки и триггеры. GUI-триггеры импортируются как JASS из игрового скрипта. Зависимости от переменных, объектов, регионов и ресурсов карты-источника нужно перенести отдельно."))
        explanation.setWordWrap(True)
        layout.addWidget(explanation)
        tree = QTreeWidget()
        tree.setHeaderLabel(tr("Папки и триггеры"))
        layout.addWidget(tree, 1)
        folders = {key: _folder_item(tree, name) for key, name in donor.folders.items()}
        items = []
        for trigger in donor.triggers:
            suffix = tr(" (комментарий)") if trigger.comment else (" (GUI → JASS)" if not trigger.custom else "")
            item = QTreeWidgetItem(folders[trigger.category], [trigger.name + suffix])
            item.setIcon(0, icon("comment" if trigger.comment else "jass" if trigger.custom else "visual"))
            item.setCheckState(0, Qt.CheckState.Checked)
            item.setToolTip(0, trigger.description)
            items.append(item)
        for item in folders.values():
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsAutoTristate)
            item.setCheckState(0, Qt.CheckState.Checked)
        tree.expandAll()
        header = QCheckBox(tr("Добавить общий код и комментарий карты"))
        header.setEnabled(donor.HEADER in donor.source and self.project.HEADER in self.project.source)
        layout.addWidget(header)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Импортировать"))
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
            QMessageBox.warning(self, tr("Импорт триггеров"), str(exc))
            return
        for key, name in self.project.folders.items():
            if key not in self.folder_items and key not in self.project.deleted_folders:
                self.folder_items[key] = _folder_item(self.tree, name)
        for index in added:
            trigger = self.project.triggers[index]
            name = trigger.name + (tr(" (комментарий)") if trigger.comment else ".j")
            if not trigger.enabled:
                name += tr(" (отключён)")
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
        QTimer.singleShot(0, self._fit_screen)
        if added:
            self.tree.setCurrentItem(self.items[added[0]])
        self._set_busy(False)
        self._reschedule()
        if self.project_search.isVisible():
            self.project_search_timer.start()
        self.status.setText(tr("Импортировано триггеров и комментариев: {count}", count=len(added)))

    def _new_folder(self):
        name, ok = QInputDialog.getText(self, tr("Новая папка"), tr("Имя папки"))
        if not ok:
            return
        try:
            key = self.project.add_folder(name)
        except ValueError as exc:
            QMessageBox.warning(self, tr("Новая папка"), str(exc))
            return
        item = _folder_item(self.tree, self.project.folders[key])
        self.folder_items[key] = item
        self.tree.setCurrentItem(item)
        self.status.setText(tr("Папка будет добавлена при сохранении карты"))
        return key

    def _new_file(self, current=None, gui=False, language=None, copy=None):
        category = next((key for key, item in self.folder_items.items()
                         if current is not None and item in (current, current.parent())), None)
        if category is None:
            if not self.folder_items:
                category = self._new_folder()
                if category is None:
                    return
            else:
                folders = {self.project.folders[key]: key for key in self.folder_items}
                folder, ok = QInputDialog.getItem(self, tr("Новый триггер"), tr("Категория"),
                                                  list(folders), editable=False)
                if not ok:
                    return
                category = folders[folder]
        name, ok = QInputDialog.getText(self, tr("Новый триггер"), tr("Имя триггера"))
        if not ok:
            return
        try:
            if gui:
                nodes = []
                if copy is not None:
                    nodes = deepcopy(self.project.blocks[copy])
                else:
                    templates = {tr("Пустой"): "", tr("Инициализация карты"): "MapInitializationEvent",
                                 tr("Периодическое событие"): "TriggerRegisterTimerEventPeriodic",
                                 tr("Событие юнита"): "TriggerRegisterAnyUnitEventBJ"}
                    template, ok = QInputDialog.getItem(self, tr("Блочный триггер"), tr("Шаблон"), list(templates), editable=False)
                    if not ok:
                        return
                    if templates[template]:
                        nodes.append(self.project.catalogue.new(0, templates[template]))
                index = self.project.add_gui(name, category, nodes)
                if copy is not None:
                    old = self.project.triggers[copy]
                    self.project.touch(index, description=old.description, initially_off=old.initially_off, enabled=False)
                self._add_blocks(index)
                self.folder_items[category].setExpanded(True)
                self.tree.setCurrentItem(self.items[index])
                self._blocks_changed(index)
                return
            index = self.project.add_source(name, category, language or self.language.currentData())
        except (ValueError, KeyError) as exc:
            QMessageBox.warning(self, tr("Новый триггер"), str(exc))
            return
        parent = self.folder_items[category]
        self._add_file(self.project.triggers[index].name + ".j", index,
                       self.project.source[index], folder=parent)
        parent.setExpanded(True)
        self.tree.setCurrentItem(self.items[index])
        self.editors[index][1].setFocus()
        self.status.setText(tr("Триггер будет добавлен при сохранении карты"))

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
            QMessageBox.warning(self, tr("Вставить область"), str(exc))
            return
        if not regions:
            QMessageBox.information(self, tr("Вставить область"), tr("На карте пока нет областей."))
            return
        symbols = region_jass_symbols(regions)
        choices = {f"{region.name} · {symbols[region.region_id]}": symbols[region.region_id]
                   for region in regions}
        choice, ok = QInputDialog.getItem(self, tr("Вставить область"), tr("Область"),
                                          list(choices), editable=False)
        if ok:
            editor.insertPlainText(choices[choice])
            editor.setFocus()

    def _goto_object(self):
        editor = self._active_editor()
        if editor is None:
            return
        cursor = editor.textCursor()
        line = cursor.block().text()
        literal = next((match[1] for match in re.finditer(r"'([A-Za-z0-9]{4})'", line)
                        if match.start() <= cursor.positionInBlock() <= match.end()), "")
        if not literal:
            literal, ok = QInputDialog.getText(self, tr("Перейти к объекту"), tr("ID объекта"))
            if not ok:
                return
            literal = literal.strip().strip("'")
        candidates = {kind: row for kind in KIND_LABELS if (row := self.object_db.get_object(kind, literal))}
        if not candidates:
            QMessageBox.information(self, tr("Объект"), tr("Объект «{literal}» не найден.", literal=literal))
            return
        kind = next(iter(candidates))
        if len(candidates) > 1:
            labels = {f"{KIND_LABELS[key]} · {row.label}": key for key, row in candidates.items()}
            label, ok = QInputDialog.getItem(self, tr("Перейти к объекту"), tr("Объект"),
                                             list(labels), editable=False)
            if not ok:
                return
            kind = labels[label]
        if not self._read_vscode(silent=True):
            return
        if self.project.structure_changed or self._snapshot() != self.original:
            if not self._save_draft():
                QMessageBox.warning(self, tr("Черновик"), tr("Сначала сохраните текущие изменения."))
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
            QMessageBox.warning(self, "VS Code", tr("Не найден Code.exe."))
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
        self.status.setText(tr("Файлы VS Code · {path}", path=self.vscode_root) if ok else tr("Не удалось открыть VS Code"))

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
                errors.append(tr("{name} изменён в обоих редакторах. Согласуйте текст в двух окнах.", name=path.name))
            else:
                updates.append((index, path, disk, editor, current))
        if errors:
            QMessageBox.warning(self, tr("Изменения в VS Code"), "\n".join(errors))
            return False
        for index, path, disk, editor, current in updates:
            if current != disk:
                cursor = editor.textCursor()
                cursor.select(QTextCursor.SelectionType.Document)
                cursor.insertText(disk)
            self.external[index] = (path, disk)
        if not silent:
            self.status.setText(tr("Загружено из VS Code · {count}", count=len(updates)))
        return True

    def _gui_source(self, symbol):
        return "\n\n".join(match[0].strip() for match in FUNCTION.finditer(self.project.script)
                           if match[1] == f"InitTrig_{symbol}" or match[1].startswith(f"Trig_{symbol}_"))

    def _add_file(self, name, index, text, description="", folder=None, read_only=False):
        item = QTreeWidgetItem(self.tree if folder is None else folder, [name])
        if index in (self.project.HEADER, self.project.GENERATED):
            key = "map"
        elif index in self.project.blocks:
            key = "visual" if self.project.triggers[index].enabled else "pause"
        elif self.project.triggers[index].comment:
            key = "comment"
        else:
            key = "vjass" if re.search(r"(?m)^\s*(library|scope|struct)\s", text) else "jass"
        item.setIcon(0, icon(key))
        item.setData(0, Qt.ItemDataRole.UserRole, index)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        if description:
            label = QLabel(description)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            description_box = QScrollArea()
            description_box.setWidgetResizable(True)
            description_box.setWidget(label)
            description_box.setMaximumHeight(min(84, label.heightForWidth(650) + 12))
            layout.addWidget(description_box)
        editor = _SourceEdit(self._completion_symbols, self._map_resource_paths,
                             self.completion_model)
        editor.setFont(QFont("Consolas", 11))
        editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        editor.setReadOnly(read_only)
        editor.configure(self.tab_width, self.use_spaces, self.auto_complete)
        editor.signatureChanged.connect(self.signature.setText)
        editor.setPlainText(text)
        editor.highlighter = _Highlighter(editor.document())
        editor.highlighter.rehighlight()
        editor.cursorPositionChanged.connect(self._update_position)
        editor.cursorPositionChanged.connect(self._update_search_highlights)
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
            self._completion_source_cache[index] = self.original[index]
            if index >= self.project.original_trigger_count and index not in self.draft_sources:
                self._new_files.add(index)
                self._dirty_editors.add(index)
                item.setText(0, name + " *")
            editor.textChanged.connect(lambda: self._changed(index, name))
        self._completion_timer.start()

    def _select(self, current, _previous):
        self.signature.clear()
        index = current.data(0, Qt.ItemDataRole.UserRole) if current else None
        if index in self.editors:
            self.stack.setCurrentWidget(self.editors[index][0])
            self.tabs.blockSignals(True)
            tab = self._tab_for(index)
            if tab < 0:
                title = current.text(0)
                if index in self.original and title.endswith(" *"):
                    title = title[:-2] + "  ●"
                tab = self.tabs.addTab(current.icon(0), title)
                self.tabs.setTabData(tab, index)
            self.tabs.setCurrentIndex(tab)
            self.tabs.blockSignals(False)
        self.outline_timer.stop()
        self._update_outline()
        self._update_position()
        self._update_search_actions()
        self._update_search_highlights()
        self.object_button.setEnabled(self.object_db is not None and index in self.original
                                      and self._task is None)
        self.region_button.setEnabled(index in self.original and self._task is None)
        self.goto_object_button.setEnabled(self.object_db is not None and index in self.editors
                                           and self._task is None)

    def _snapshot(self):
        return {index: self.editors[index][1].toPlainText() for index in self.original}

    def _reschedule(self):
        self._generation += 1
        self._auto_timer.stop()
        self._live_timer.start()

    def _changed(self, index, name):
        self._generation += 1
        self._completion_generation += 1
        self._completion_pending_indexes.add(index)
        self._auto_timer.stop()
        dirty = index in self._new_files or self.editors[index][1].document().isModified()
        if dirty:
            self._dirty_editors.add(index)
        else:
            self._dirty_editors.discard(index)
        self.items[index].setText(0, name + (" *" if dirty else ""))
        tab = self._tab_for(index)
        if tab >= 0:
            self.tabs.setTabText(tab, name + ("  ●" if dirty else ""))
        self._update_position()
        if (self.search_panel.isVisible()
                and self.editors[index][0] == self.stack.currentWidget()):
            self._update_search_highlights()
        self._live_timer.start()
        self._completion_timer.start()
        if self.project_search.isVisible():
            self.project_search_timer.start()
        has_changes = bool(self._dirty_editors or self.project.structure_changed or self.loaded_draft is not None)
        self.status.setText(tr("Есть несохранённые изменения") if has_changes else "")

    def _set_busy(self, busy):
        self.check_button.setEnabled(not busy and not self.project.error)
        self.runtime_button.setEnabled(not busy)
        self.save_button.setEnabled(not busy and not self.project.error)
        self.language.setEnabled(not busy)
        self.close_button.setEnabled(not busy)
        self.stack.setEnabled(not busy)
        self.tabs.setEnabled(not busy)
        self.tree.setEnabled(not busy)
        self.move_buttons.setEnabled(not busy and self.project.structured and not self.project.error)
        self.outline.setEnabled(not busy)
        self.search_panel.setEnabled(not busy)
        self.project_search.setEnabled(not busy)
        structured = self.project.structured and not self.project.error
        self.gui_button.setEnabled(not busy and structured and bool(self.project.catalogue.defs))
        self.variables_button.setEnabled(self.gui_button.isEnabled())
        self.cleanup.setEnabled(not busy)
        self.folder_button.setEnabled(not busy and structured)
        self.file_button.setEnabled(not busy and structured)
        self.import_button.setEnabled(not busy and structured)
        self.package_action.setEnabled(not busy and structured and not self.draft_error)
        self.vscode_button.setEnabled(not busy and bool(self.original))
        self.read_button.setEnabled(not busy and bool(self.external))
        self.draft_button.setEnabled(not busy and (bool(self.original) or self.project.structure_changed)
                                     and not self.draft_error)
        index = next((key for key, (page, _) in self.editors.items()
                      if page == self.stack.currentWidget()), None)
        self.object_button.setEnabled(not busy and self.object_db is not None and index in self.original)
        self.region_button.setEnabled(not busy and index in self.original)
        self.goto_object_button.setEnabled(not busy and self.object_db is not None and index in self.editors)
        self._update_search_actions()

    def _save_failed(self, message):
        if self._save_on_success and self.has_unpublished_edits() and self._save_draft(recovery=True):
            message += tr(" Карта не изменена. Исходники сохранены в черновике и откроются повторно.")
        self.status.setText(message)

    def _compile(self, save, *, runtime=False):
        if not runtime and not self._read_vscode(silent=True):
            return
        self._live_timer.stop()
        self._auto_timer.stop()
        self._generation += 1
        self._clear_diagnostics()
        self._edits = self._snapshot()
        self._save_on_success = save
        if save:
            self._saved_without_compile = False
        self._spans = []
        try:
            if runtime:
                self._source = self.project.script
            else:
                self._source, self._spans = self.project.assemble(self._edits)
                report = analyse(self._source, self.cleanup.currentData())
                self._origins = report.origins
                self.last_report = self._report_text(report)
                self._source = report.code
        except BlockError as exc:
            self._block_diagnostic(exc.index, exc.block, str(exc))
            if save and self.ignore_errors.isChecked() and self.project.structured:
                self._save_unchecked()
                return
            self._save_failed(tr("Исправьте параметры блока перед сборкой."))
            return
        except (ValueError, OSError) as exc:
            self._diagnostic(str(exc))
            if save and self.ignore_errors.isChecked() and self.project.structured:
                self._save_unchecked()
                return
            self._save_failed(tr("Не удалось подготовить скрипт карты"))
            return
        self._task = _CompileTask(self._source, self.language.currentData(),
                                  self.compiler_paths, self.compiler_args,
                                  self.script_paths, self.map_root, runtime=runtime)
        self._task.spans = list(self._spans)
        self._task.edits = dict(self._edits)
        self._task.origins = list(self._origins) if not runtime else []
        if not runtime:
            self._task.check_only = not save
        self._task.signals.finished.connect(self._compile_finished)
        self._set_busy(True)
        self.status.setText(tr("Проверка игрового JASS…") if runtime else tr("Компиляция исходников…"))
        self.pool.start(self._task)

    def _diagnostic(self, message, index=None, line=None, *, repaint=True):
        row = self.diagnostics.rowCount()
        self.diagnostics.insertRow(row)
        name = self.project.filename(index) if index is not None else ""
        file_item = QTableWidgetItem(icon("warning"), name)
        file_item.setData(Qt.ItemDataRole.UserRole, index)
        self.diagnostics.setItem(row, 0, file_item)
        self.diagnostics.setItem(row, 1, QTableWidgetItem(str(line) if line else ""))
        message_item = QTableWidgetItem(message)
        message_item.setToolTip(message)
        message_item.setForeground(QColor("#edc27e" if message.startswith("⚠") else "#ef9296"))
        self.diagnostics.setItem(row, 2, message_item)
        if index in self.editors and line and line > 0:
            editor = self.editors[index][1]
            if line <= editor.blockCount():
                editor.problems.setdefault(line - 1, []).append(message)
                if repaint:
                    editor._paint_markers()
                    editor.overview.update()

    @staticmethod
    def _aligned_line(stage, source, line):
        """Map a compiler-context line back to the text passed to the compiler."""
        if not (0 < line <= len(stage)) or not stage[line - 1].strip() or not source:
            return None
        if len(stage) == len(source) and stage == source:
            return line
        normalize = str.strip
        matcher = difflib.SequenceMatcher(
            None, [normalize(text) for text in stage],
            [normalize(text) for text in source], autojunk=True)
        line_index = line - 1
        blocks = matcher.get_matching_blocks()
        for block in blocks:
            if block.a <= line_index < block.a + block.size:
                return block.b + line_index - block.a + 1

        # Preprocessing can change line counts between unchanged sections. An
        # equal-size gap maps exactly; a bounded changed gap maps to its nearest
        # corresponding source line (for example, a generated struct method).
        previous = next((block for block in reversed(blocks)
                         if block.size and block.a + block.size <= line_index), None)
        following = next((block for block in blocks
                          if block.size and block.a > line_index), None)
        if previous and following:
            stage_start = previous.a + previous.size
            source_start = previous.b + previous.size
            stage_gap = following.a - stage_start
            source_gap = following.b - source_start
            if stage_gap == source_gap:
                return source_start + line_index - stage_start + 1
            before = line_index - stage_start
            after = following.a - line_index - 1
            if (stage_gap > 0 and source_gap >= 0 and min(previous.size, following.size) >= 2
                    and before <= 250 and after <= 250):
                if source_gap:
                    offset = min(source_gap - 1,
                                  int((before + 0.5) * source_gap / stage_gap))
                    return source_start + offset + 1
                return max(1, source_start)
        return None

    @staticmethod
    def _source_location(stage, line, sources):
        """Find the source file around a transformed line using its neighbors."""
        if not (0 < line <= len(stage)) or not stage[line - 1].strip():
            return None
        context_start = max(0, line - 301)
        context_end = min(len(stage), line + 300)
        line_index = line - 1 - context_start
        normalized_stage = [text.strip() for text in stage[context_start:context_end]]
        candidates = []
        for index, text in sources.items():
            source = text.splitlines()
            if not source:
                continue
            matcher = difflib.SequenceMatcher(
                None, normalized_stage, [row.strip() for row in source], autojunk=True)
            blocks = matcher.get_matching_blocks()
            match = next((block for block in blocks
                          if block.a <= line_index < block.a + block.size), None)
            if match is not None:
                if match.size < 2:
                    continue
                source_line = match.b + line_index - match.a + 1
                score = match.size * 10
            else:
                previous = next((block for block in reversed(blocks)
                                 if block.size and block.a + block.size <= line_index), None)
                following = next((block for block in blocks
                                  if block.size and block.a > line_index), None)
                if not previous or not following or min(previous.size, following.size) < 2:
                    continue
                stage_start = previous.a + previous.size
                source_start = previous.b + previous.size
                stage_gap = following.a - stage_start
                source_gap = following.b - source_start
                before = line_index - stage_start
                after = following.a - line_index - 1
                if (stage_gap <= 0 or source_gap < 0 or before > 250 or after > 250):
                    continue
                if source_gap:
                    offset = min(source_gap - 1,
                                  int((before + 0.5) * source_gap / stage_gap))
                    source_index = source_start + offset
                else:
                    source_index = max(0, source_start - 1)
                source_line = source_index + 1
                score = ((previous.size + following.size) * 4
                         / (1 + before + after + abs(stage_gap - source_gap) * 0.1))
            candidates.append((score, index, source_line))

        candidates.sort(reverse=True)
        if not candidates:
            return None
        if len(candidates) > 1 and candidates[0][0] < candidates[1][0] * 1.5:
            return None
        _, index, source_line = candidates[0]
        return index, source_line

    def _location(self, error, line, task=None):
        task = task or self._task
        spans = getattr(task, "spans", self._spans)
        origins = getattr(task, "origins", self._origins)
        source_text = getattr(task, "text", self._source)
        stage = getattr(error, "source", "").splitlines()

        if getattr(error, "translated", False):
            aligned = self._aligned_line(stage, source_text.splitlines(), line)
            if aligned is not None:
                line = aligned
            elif 0 < line <= len(stage):
                source_indexes = {index for _, _, index in spans}
                snippet = stage[line - 1].strip()
                edits = getattr(task, "edits", self._edits)
                sources = {index: code for index, code in edits.items()
                           if index in source_indexes}
                for index in source_indexes - sources.keys():
                    if index in self.project.blocks:
                        sources[index] = self.project.generate(index)
                    elif index in self.editors:
                        sources[index] = self.editors[index][1].toPlainText()
                mapped = self._source_location(stage, line, sources)
                if mapped is not None:
                    return mapped
                candidates = [(index, n) for index, code in sources.items()
                              for n, text in enumerate(code.splitlines(), 1)
                              if snippet and text.strip() == snippet]
                if len(candidates) == 1:
                    return candidates[0]
                return None, line

        if 0 < line <= len(origins):
            line = origins[line - 1]
        for start, end, index in spans:
            if start <= line < end:
                return index, line - start + 1
        if not self.project.structured or self.project.error:
            return self.project.GENERATED, line
        return None, line

    def _compile_finished(self, output, error, _task):
        self._task = None
        self._set_busy(False)
        if error is not None:
            self._compiler_diagnostics(error, _task)
            # A missing runtime API is a hard stop even when the user allows
            # saving scripts with ordinary compiler errors. Otherwise the
            # unchecked-save path would publish calls with no implementation.
            if self._save_on_success and _task.memhack.error:
                self._save_failed(tr("Скрипт карты не прошёл проверку"))
                QMessageBox.warning(self, "MemHack v1.7", _task.memhack.error + "\n\n" + self.status.text())
                return
            if self._save_on_success and self.ignore_errors.isChecked() and self.project.structured:
                self._save_unchecked()
                return
            self._save_failed(tr("Скрипт карты не прошёл проверку"))
            return
        if self._save_on_success:
            try:
                project, edits = self.project, self._edits
                if _task.memhack.additions:
                    message = tr(
                        "Найдены вызовы {names}.\n\nВ карту будет установлен весь игровой API MemHack v1.7, "
                        "включая переименование. Будет добавлено библиотек — {count}. "
                        "Имеющиеся реализации останутся без изменений.\n\n"
                        "Для одиночной игры. Переименование героев проверено на Warcraft III 1.26a "
                        "(1.26.0.6401). Другая сборка может завершиться с ошибкой.\n\nУстановить и сохранить?",
                        names=_task.memhack.preview(), count=len(_task.memhack.additions))
                    if QMessageBox.warning(self, "MemHack v1.7", message,
                                           QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                                           QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
                        self.status.setText(tr("Установка MemHack отменена. Изменения остались в редакторе."))
                        return
                    if project.structured:
                        project, edits = deepcopy(project), dict(edits)
                        memhack_api.add_sources(project, edits, _task.memhack.source())
                project.source.update(edits)
                if self.save_handler is not None:
                    self._set_busy(True)
                    self.status.setText(tr("Запись триггеров в карту…"))
                    self._task = self.save_handler(self, project, edits, output)
                    return
                changed = project.write(edits, output)
            except (OSError, ValueError, RuntimeError) as exc:
                self.finish_trigger_save(False, exc)
                return
            self.finish_trigger_save(changed, None)
        elif _task.memhack.error:
            self.status.setText(tr("Сигнатуры проверены. Для сборки нужна основа MemHack v1.7."))
        elif _task.memhack.additions:
            self.status.setText(tr("Проверено с игровым API MemHack v1.7. Установка при сохранении."))
        else:
            self.status.setText(tr("Игровой JASS прошёл проверку") if _task.runtime
                                else tr("Исходники карты прошли компиляцию"))

    def _save_unchecked(self):
        """Save the assembled JASS even when the external compiler rejected it."""
        self._saved_without_compile = True
        try:
            edits = self._edits
            # Persist WTG/WCT edits while keeping the map's last known playable script.
            raw = self.project.script_bytes
            if self.save_handler is not None:
                self._set_busy(True)
                self.status.setText(tr("Запись триггеров без проверки компилятора…"))
                self._task = self.save_handler(self, self.project, edits, raw)
                return
            changed = self.project.write(edits, raw)
        except (OSError, ValueError, RuntimeError) as exc:
            self.finish_trigger_save(False, exc)
            return
        self.finish_trigger_save(changed, None)

    def finish_trigger_save(self, changed, error):
        self._task = None
        self._set_busy(False)
        if error is not None:
            self._diagnostic(str(error))
            self._save_failed(tr("Не удалось сохранить триггеры"))
            return
        self.modified = changed
        self.status.setText(
            tr("Триггеры сохранены. Игровой war3map.j оставлен прежним из-за ошибки компиляции.")
            if self._saved_without_compile else tr("Триггеры и игровой скрипт сохранены в карте"))
        self._mark_saved()
        if self.loaded_draft is not None:
            try:
                self.draft_path.unlink(missing_ok=True)
                self.loaded_draft = None
            except OSError as exc:
                QMessageBox.warning(self, tr("Черновик"), str(exc))
        self._adopt_saved_project()
        if self.last_report and self.parent() is not None:
            self.preferences.setValue("trigger/last_cleanup", self.last_report[:12000])
        if not self._saved_without_compile:
            self._live_timer.start()
        else:
            self._live_timer.stop()
        if not self._saved_without_compile:
            self._live_timer.start()
        else:
            self._live_timer.stop()
        self._auto_timer.start()
        self.setResult(QDialog.DialogCode.Accepted)
        self.save_finished.emit(changed)

    def _adopt_saved_project(self):
        """Refresh the in-memory baseline after saving, while keeping this dialog open."""
        try:
            saved = TriggerProject(self.map_root, self.project.script_path, self.trigger_data,
                                   catalogue=self.project.catalogue, work_dir=self.work_dir)
            if saved.error:
                return
        except (OSError, ValueError, RuntimeError):
            return
        self.project = saved
        for key, name in saved.folders.items():
            if key not in self.folder_items and key not in saved.deleted_folders:
                self.folder_items[key] = _folder_item(self.tree, name)
        for panel, _tabs in self.block_pages.values():
            panel.project = saved
            panel.cat = saved.catalogue
            panel.refresh(dirty=False)
        if saved.GENERATED in self.editors:
            self.editors[saved.GENERATED][1].setPlainText(saved.script)
        for index, code in saved.source.items():
            if index in (saved.HEADER, saved.GENERATED) or index in self.items:
                continue
            trigger = saved.triggers[index]
            suffix = tr(" (комментарий)") if trigger.comment else ".j"
            self._add_file(trigger.name + suffix, index, code, trigger.description,
                           folder=self.folder_items.get(trigger.category))
        self._mark_saved()
        self._refresh_missing()

    def _rename_selected(self):
        item = self.tree.currentItem()
        index = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        if isinstance(index, int) and 0 <= index < len(self.project.triggers):
            self._rename_gui(index)

    def _go_to_diagnostic(self, row, _column):
        index = self.diagnostics.item(row, 0).data(Qt.ItemDataRole.UserRole)
        line = self.diagnostics.item(row, 1).text()
        if index in self.block_pages:
            item = self.diagnostics.item(row, 0)
            identity = item.data(Qt.ItemDataRole.UserRole + 1)
            panel, tabs = self.block_pages[index]
            self.tree.setCurrentItem(self.items[index])
            if identity and identity in panel.items:
                tabs.setCurrentIndex(0)
                panel.tree.setCurrentItem(panel.items[identity])
                panel.tree.setFocus()
                return
            if line.isdecimal() and (node := self.project.line_maps.get(index, {}).get(int(line))):
                tabs.setCurrentIndex(0)
                panel.focus_node(node)
                return
            tabs.setCurrentIndex(1)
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
                self, tr("Несохранённый код"), tr("Закрыть редактор и отменить изменения?"),
                QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel)
            if choice != QMessageBox.StandardButton.Discard:
                return
        self._closing = True
        self._auto_timer.stop()
        super().reject()

    @property
    def is_compiling(self):
        return self._task is not None

    def closeEvent(self, event):
        event.ignore()
        self.reject()

    def _add_blocks(self, index):
        trigger = self.project.triggers[index]
        name = trigger.name + tr(" · Блоки") + ("" if trigger.enabled else tr(" (отключён)"))
        self._add_file(name, index, "", folder=self.folder_items[trigger.category], read_only=True)
        page, editor = self.editors[index]
        layout = page.layout()
        code = QWidget()
        source = layout.takeAt(0)
        source.setParent(None)
        code.setLayout(source)
        tabs = QTabWidget()
        panel = BlockPanel(self, index)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(panel)
        tabs.addTab(scroll, icon("visual"), tr("Визуальные блоки"))
        tabs.addTab(code, icon("jass"), tr("Просмотр JASS"))
        layout.addWidget(tabs)
        self.block_pages[index] = panel, tabs
        panel.changed.connect(lambda: self._blocks_changed(index))
        self._refresh_preview(index)

    def _refresh_preview(self, index):
        panel, tabs = self.block_pages[index]
        self.block_errors.pop(index, None)
        for item in panel.items.values():
            if getattr(item, "error", False):
                item.setForeground(0, QColor("#e1e4e9"))
                item.setToolTip(0, item.node.name)
                item.setIcon(0, panel.node_icon(item.node))
                item.error = False
        try:
            code = self.project.generate(index)
        except BlockError as exc:
            self.block_errors[index] = exc
            code = "// " + str(exc)
            self.project.line_maps.pop(index, None)
            item = panel.items.get(id(exc.block))
            if item:
                item.setForeground(0, QColor("#ef777d"))
                item.setToolTip(0, str(exc))
                item.setIcon(0, icon("warning"))
                item.error = True
        self.editors[index][1].setPlainText(code)

    def _blocks_changed(self, index):
        self._refresh_preview(index)
        trigger = self.project.triggers[index]
        text = trigger.name + tr(" · Блоки") + ("" if trigger.enabled else tr(" (отключён)")) + " *"
        self.items[index].setText(0, text)
        self.items[index].setIcon(0, icon("visual" if trigger.enabled else "pause"))
        tab = self._tab_for(index)
        if tab >= 0:
            self.tabs.setTabText(tab, text)
            self.tabs.setTabIcon(tab, self.items[index].icon(0))
        self._reschedule()
        self._set_busy(False)
        self.status.setText(tr("Есть несохранённые изменения блоков"))

    def _run_selected(self):
        """Запустить запущенный триггер или запустить новый."""
        from core import memhack_api
        
        for i, (panel, _) in self.block_pages.items():
            if panel.run_button.isChecked():
                # Если триггер уже запущен - останавливаем
                self._stop_selected(i)
                return
        else:
            # Ни один триггер не запущен - запускаем выделенный
            pass
        
        # Запуск триггера через API
        for i, (panel, _) in self.block_pages.items():
            if panel.run_button.isChecked() and panel.run_trigger():
                return
        else:
            # Запуск триггера из текущего файла
            trigger = self.project.triggers[self.tree.currentItem().data(0, Qt.ItemDataRole.UserRole)]
            filename = self.project.filename(self._get_index(trigger))
            try:
                memhack_api.run(filename, "war3map.j")
                QMessageBox.information(self, tr("Запуск"), tr("Триггер запущен"))
            except Exception as exc:
                QMessageBox.warning(self, tr("Ошибка запуска"), str(exc))

    def _stop_selected(self):
        """Остановить запущенный триггер."""
        from core import memhack_api
        
        for i, (panel, _) in self.block_pages.items():
            if panel.run_button.isChecked():
                # Остановка запущенного триггера
                try:
                    memhack_api.kill_running(self.project.filename(i), "war3map.j")
                    QMessageBox.information(self, tr("Стоп"), tr("Триггер остановлен"))
                except Exception as exc:
                    QMessageBox.warning(self, tr("Ошибка остановки"), str(exc))
                return

    def _rename_gui(self, index):
        name, ok = QInputDialog.getText(self, tr("Переименование"), tr("Имя файла-триггера"),
                                       text=self.project.triggers[index].name)
        if ok:
            try:
                self.project.source.update(self._snapshot())
                self.project.rename(index, name)
                self._sync_references()
                if index in self.block_pages:
                    self._blocks_changed(index)
                else:
                    suffix = " *" if index in self._new_files or self.editors[index][1].toPlainText() != self.original[index] else ""
                    trigger = self.project.triggers[index]
                    label = trigger.name + (tr(" (комментарий)") if trigger.comment else ".j")
                    self.items[index].setText(0, label + suffix)
                    tab = self._tab_for(index)
                    if tab >= 0:
                        self.tabs.setTabText(tab, label + ("  ●" if suffix else ""))
            except ValueError as exc:
                QMessageBox.warning(self, tr("Переименование"), str(exc))

    def _convert(self, index, target):
        trigger = self.project.triggers[index]
        try:
            if target == "blocks":
                if QMessageBox.question(self, tr("Восстановление блоков"),
                        tr("Заменить текущий код сохранёнными блоками? Последующие правки кода будут потеряны.")
                        ) != QMessageBox.StandardButton.Yes:
                    return
                self.project.restore_blocks(index)
            else:
                self.project.convert(index, target == "vjass")
        except (ValueError, KeyError, TypeError) as exc:
            QMessageBox.warning(self, tr("Преобразование триггера"), str(exc))
            return
        item = self.items.pop(index)
        parent = item.parent()
        pos = parent.indexOfChild(item)
        self.tree.setCurrentItem(self.items[self.project.GENERATED])
        tab = self._tab_for(index)
        if tab >= 0:
            self.tabs.removeTab(tab)
        page, _ = self.editors.pop(index)
        self.stack.removeWidget(page)
        page.deleteLater()
        parent.removeChild(item)
        self.original.pop(index, None)
        self._completion_source_cache.pop(index, None)
        self._completion_pending_indexes.discard(index)
        self._dirty_editors.discard(index)
        self._new_files.discard(index)
        self._completion_generation += 1
        self._completion_timer.start()
        self.external.pop(index, None)
        self.block_pages.pop(index, None)
        self.block_errors.pop(index, None)
        self._live_cache.pop(index, None)
        self._completion_timer.start()
        if target == "blocks":
            self._add_blocks(index)
        else:
            self._add_file(trigger.name + ".j", index, self.project.source[index], trigger.description, parent)
            if target == "vjass":
                self.language.setCurrentIndex(self.language.findData("vjass"))
        parent.insertChild(pos, parent.takeChild(parent.indexOfChild(self.items[index])))
        self.tree.setCurrentItem(self.items[index])
        self._set_busy(False)
        self._reschedule()
        self.status.setText(tr("Блоки восстановлены") if target == "blocks" else
                            tr("Исходные блоки будут сохранены в резервной копии проекта"))

    def _sync_references(self):
        for i, code in self.project.source.items():
            if i in self.original and self.editors[i][1].toPlainText() != code:
                self.editors[i][1].setPlainText(code)
        for i, (panel, _) in self.block_pages.items():
            panel.refresh(dirty=False)
            self._refresh_preview(i)
        self.global_types = symbols(self.project.script)[1]
        self.editors[self.project.GENERATED][1].setPlainText(self.project.script)

    def _variables(self):
        dialog = VariablesDialog(self)
        if dialog.exec() and dialog.variables != self.project.variables:
            self.project.source.update(self._snapshot())
            self.project.set_variables(dialog.variables, dialog.original_names)
            self._sync_references()
            self._reschedule()
            self._set_busy(False)
            self.status.setText(tr("Переменные изменены"))

    def _mode_changed(self):
        self.preferences.setValue("trigger/cleanup", self.cleanup.currentData())
        self._reschedule()

    def _newgen_folder(self):
        path = QFileDialog.getExistingDirectory(self, tr("Каталог NewGen WE"))
        if path:
            if not (Path(path) / "umswe" / "TriggerDataAddon.txt").is_file():
                QMessageBox.warning(self, "NewGen", tr("Не найден umswe/TriggerDataAddon.txt."))
                return
            self.preferences.setValue("trigger/newgen", path)
            self.status.setText(tr("Каталог NewGen изменён. Откройте редактор триггеров заново."))

    @staticmethod
    def _report_text(report):
        return "\n".join([tr("Добавлено очисток: {fixes}    Предупреждений: {warnings}", fixes=len(report.fixes), warnings=len(report.warnings)),
                          *(f"{line}   +  {msg}" for line, msg in report.fixes),
                          *(f"{line}   ⚠  {msg}" for line, msg in report.warnings)])

    def _view_text(self, title, text, *, jass=False):
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        area = self.screen().availableGeometry()
        dialog.resize(min(850, area.width() - 24), min(580, int(area.height() * .88)))
        layout = QVBoxLayout(dialog)
        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setFont(QFont("Consolas", 10))
        view.setPlainText(text)
        if jass:
            view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
            view.highlighter = _Highlighter(view.document())
        layout.addWidget(view)
        close = QPushButton(icon("close"), tr("Закрыть"))
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        dialog.exec()

    def _memhack_status(self):
        try:
            code, _ = self.project.assemble(self._snapshot())
            report = memhack_api.installation_report(code, self.project.script)
        except (OSError, ValueError, BlockError) as exc:
            QMessageBox.warning(self, "MemHack v1.7", str(exc))
            return
        self._view_text(tr("Состояние MemHack v1.7"), report)

    def _preview_cleanup(self):
        editor = self._active_editor()
        if editor:
            import difflib
            source = editor.toPlainText()
            report = analyse(source)
            diff = "\n".join(difflib.unified_diff(source.splitlines(), report.code.splitlines(),
                              tr("Исходник"), tr("После безопасной очистки"), lineterm=""))
            self._view_text(tr("Безопасная очистка · текущая вкладка"), self._report_text(report) + "\n\n" + diff)

    def _report_cleanup(self):
        self._view_text(tr("Отчёт об очистке · строки сборки"), self.last_report or
                        self.preferences.value("trigger/last_cleanup", tr("Сборка ещё не выполнялась.")))

    def _block_diagnostic(self, index, block, message):
        self._diagnostic(message, index)
        item = self.diagnostics.item(self.diagnostics.rowCount() - 1, 0)
        item.setData(Qt.ItemDataRole.UserRole + 1, id(block))

    def _auto_check(self):
        if self.packages_added:
            return  # Only explicit compiler runs for newly imported packages.
        if (self._closing or self._task is not None or not self.live_check.isChecked()
                or self.project.error or self.language.currentData() == "cjass"):
            return
        if self._background:
            self._auto_timer.start()
            return
        edits = self._snapshot()
        try:
            text, spans = self.project.assemble(edits)
        except (ValueError, OSError):
            return
        # Never run map-provided build commands or external imports on a keystroke.
        if re.search(r"(?mi)^\s*//!\s*(?:external|import|inject|dovalidate|runtextmacro)\b", text):
            return
        task = self._background = _CompileTask(text, self.language.currentData(), self.compiler_paths,
                                               self.compiler_args, self.script_paths, self.map_root)
        task.check_only = True
        task.generation = self._generation
        task.spans, task.edits = spans, edits
        task.origins = []
        task.signals.finished.connect(self._auto_finished)
        self.pool.start(task)

    def _auto_finished(self, output, error, task):
        self._background = None
        if (self._closing or self._task or task.generation != self._generation
                or not self.live_check.isChecked() or task.edits != self._snapshot()):
            return
        if error:
            self.status.setText(tr("Фоновая проверка обнаружила ошибки · F8 для перехода"))
            self._spans, self._edits, self._origins = task.spans, task.edits, []
            self._compiler_diagnostics(error, task)
        elif task.memhack.error:
            self.status.setText(tr("Сигнатуры проверены. Для сборки нужна основа MemHack v1.7."))
        elif task.memhack.additions:
            self.status.setText(tr("Проверено с игровым API MemHack v1.7. Установка при сохранении."))
        else:
            self.status.setText(tr("Фоновая проверка завершена · исходники компилируются"))

    def _compiler_diagnostics(self, error, task):
        existing = {self.diagnostics.item(i, 2).text() for i in range(self.diagnostics.rowCount())}
        for message in str(error).splitlines()[:100]:
            if not message.strip() or message in existing or message.strip().lower() == "pjass.exe":
                continue
            match = (re.search(r"\bline\s+(\d+)\b", message, re.I)
                     or re.search(r"\.j\((\d+)(?:,\d+)?\)", message, re.I)
                     or re.search(r"(?:[.:])(\d+)(?=[:),\s]|$)", message, re.I))
            if match and task.runtime and "war3map.j" in message:
                index, line = self.project.GENERATED, int(match[1])
            else:
                index, line = (self._location(error, int(match[1]), task)
                               if match and not task.runtime else (None, None))
            self._diagnostic(message, index, line)
        self.diagnostics.resizeColumnToContents(0)
