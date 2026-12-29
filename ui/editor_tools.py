"""Shared controls for the campaign, cast and dialogue workspaces."""

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QWidget,
)

from ui.trigger_icons import icon


def studio_style(dialog):
    dialog.setStyleSheet("""
        QPushButton { padding: 5px 9px; }
        QPushButton:hover:enabled { background: #304b66; color: white; }
        QPushButton:pressed { background: #19334c; }
        QPushButton:disabled { color: #8293a5; }
        QLineEdit, QComboBox, QSpinBox { min-height: 25px; }
        QPushButton:focus, QLineEdit:focus, QComboBox:focus, QTableWidget:focus,
        QSpinBox:focus { border: 1px solid #76bfff; }
        QLineEdit[invalid="true"] { border: 1px solid #ff997b; }
        QLabel#editorStatus { padding: 6px; background: #1c3040; color: #c0ddf1; }
        QLabel#editorError { padding: 6px; background: #462930; color: #ffd1ba; }
    """)


def message(label, text, *, error=False):
    label.setTextFormat(Qt.PlainText)
    label.setWordWrap(True)
    name = "editorError" if error else "editorStatus"
    if label.objectName() != name:
        label.setObjectName(name)
        label.style().polish(label)
    label.setText(text)


def mark_cell(item, error="", tip=""):
    # Decoration changes must not look like a second edit.
    with QSignalBlocker(item.tableWidget()):
        item.setData(Qt.BackgroundRole, QColor("#73383c") if error else None)
        item.setData(Qt.ForegroundRole, QColor("#ffffff") if error else None)
        item.setData(Qt.DecorationRole, icon("warning") if error else None)
        item.setToolTip(error or tip)


def confirm_delete(parent, text):
    return (
        QMessageBox.question(
            parent,
            "Подтвердите удаление",
            text,
            QMessageBox.Yes | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        == QMessageBox.Yes
    )


def finish_edit(table):
    """A shortcut may run before the cell delegate has received FocusOut."""
    focus = QApplication.focusWidget()
    if focus and table.isAncestorOf(focus):
        table.setFocus()


def action(parent, label, symbol, slot, shortcut=None):
    button = QPushButton(icon(symbol), label, parent)
    button.setAutoDefault(False)
    button.clicked.connect(slot)
    if shortcut:
        button.setShortcut(QKeySequence(shortcut))
        button.setToolTip(f"{label} ({shortcut})")
    return button


class History(QWidget):
    """Bounded history of detached document snapshots, independent of view filters."""

    def __init__(self, parent, restore):
        super().__init__(parent)
        self.restore = restore
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.back = action(self, "Отменить", "undo", lambda: self.step(-1), "Ctrl+Z")
        self.forward = action(self, "Повторить", "redo", lambda: self.step(1), "Ctrl+Y")
        row.addWidget(self.back)
        row.addWidget(self.forward)
        self.reset(None)

    def reset(self, state):
        self.states = [state]
        self.index = 0
        self.update_actions()

    def record(self, state):
        if self.states[self.index] == state:
            return
        self.states = self.states[max(0, self.index - 48) : self.index + 1] + [state]
        self.index = len(self.states) - 1
        self.update_actions()

    def step(self, delta):
        if 0 <= self.index + delta < len(self.states):
            self.index += delta
            self.restore(self.states[self.index])
            self.update_actions()

    def update_actions(self):
        self.back.setEnabled(self.index > 0)
        self.forward.setEnabled(self.index + 1 < len(self.states))


class RowFilter(QWidget):
    """Hide non-matches without rebuilding cells or changing document indices."""

    filtered = Signal()

    def __init__(self, table, hint, empty):
        super().__init__()
        self.table = table
        self.empty = empty
        self.edit = QLineEdit()
        self.edit.setClearButtonEnabled(True)
        self.edit.setPlaceholderText(hint + "  ·  Ctrl+F")
        self.edit.setAccessibleName(hint)
        self.edit.addAction(icon("search"), QLineEdit.LeadingPosition)
        self.count = QLabel()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.edit, 1)
        row.addWidget(self.count)
        table.setAccessibleName(hint)
        table.setAlternatingRowColors(True)
        table.setWordWrap(False)
        table.verticalHeader().setDefaultSectionSize(35)
        self.timer = QTimer(self, singleShot=True, interval=120)
        self.timer.timeout.connect(self.apply)
        self.edit.textChanged.connect(lambda: self.timer.start())
        self.find = QShortcut(QKeySequence.Find, self)
        self.find.activated.connect(self.focus_search)
        self.edit.returnPressed.connect(self.jump)
        self.apply()

    def focus_search(self):
        self.edit.setFocus()
        self.edit.selectAll()

    def jump(self):
        self.apply()
        if self.table.currentRow() >= 0:
            self.table.setFocus()

    def reveal(self, row, col=0):
        self.edit.clear()
        self.apply()
        self.table.setCurrentCell(row, col)
        self.table.setFocus()

    def apply(self):
        self.timer.stop()
        terms = self.edit.text().casefold().split()
        table = self.table
        visible = []
        for row in range(table.rowCount()):
            match = True
            if terms:
                parts = []
                for col in range(table.columnCount()):
                    item = table.item(row, col)
                    if item:
                        parts.append(item.text())
                    widget = table.cellWidget(row, col)
                    if isinstance(widget, QComboBox):
                        parts.append(widget.currentText())
                text = " ".join(parts).casefold()
                match = all(term in text for term in terms)
            if table.isRowHidden(row) == match:
                table.setRowHidden(row, not match)
            if match:
                visible.append(row)
        if table.currentRow() not in visible:
            table.setCurrentCell(visible[0] if visible else -1, 0)
        self.count.setText(
            self.empty
            if not table.rowCount()
            else f"Показано {len(visible)} из {table.rowCount()}"
            if visible
            else "Нет совпадений"
        )
        self.filtered.emit()
