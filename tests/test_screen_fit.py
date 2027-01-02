"""Regression checks for logical work areas and narrow tool rows."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRect, Qt
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QLineEdit, QPushButton,
    QVBoxLayout, QWidget,
)

from ui.screen_fit import CommandRow, fit_window, WindowFit


class ScreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_work_area_and_overflow(self):
        d = QDialog()
        self.addCleanup(d.deleteLater)
        d.setAttribute(Qt.WA_DontShowOnScreen)
        layout = QVBoxLayout(d)
        field = QLineEdit("Сохранить текст")
        layout.addWidget(field)
        field.setMinimumWidth(1060)
        panel = QWidget()
        panel.setMinimumHeight(810)
        layout.addWidget(panel)
        end = QPushButton("Применить")
        layout.addWidget(end)
        d.show()
        self.app.processEvents()
        # IconStudio and Director have a size field and a move command.
        d.size = QComboBox(d)
        d.move = lambda *a: self.fail("Не вызывать команду перемещения главы")
        area = QRect(-1024, 32, 1024, 688)
        fit_window(d, area)
        self.app.processEvents()
        self.assertTrue(area.contains(d.frameGeometry()))
        scrolling = d._fit_area
        self.assertTrue(scrolling.isVisible())
        self.assertTrue(end.isVisible())
        self.assertGreater(scrolling.horizontalScrollBar().maximum(), 0)
        self.assertGreater(scrolling.verticalScrollBar().maximum(), 0)
        scrolling.verticalScrollBar().setValue(0)
        WindowFit.reveal(None, end)
        self.assertGreater(scrolling.verticalScrollBar().value(), 0)
        fit_window(d, area)
        self.assertIs(d._fit_area, scrolling)
        self.assertEqual(field.text(), "Сохранить текст")
        d.resize(1500, 970)
        fit_window(d, QRect(0, 0, 1920, 1040))
        self.app.processEvents()
        self.assertEqual(scrolling.horizontalScrollBar().maximum(), 0)
        self.assertEqual(scrolling.verticalScrollBar().maximum(), 0)

    def test_command_wrap(self):
        d = QDialog()
        self.addCleanup(d.deleteLater)
        layout = QVBoxLayout(d)
        commands = CommandRow()
        layout.addLayout(commands)
        items = [QPushButton(str(i)) for i in range(4)]
        for item in items:
            item.setFixedSize(102, 30)
        for item in [items[0], *items[2:]]:
            commands.addWidget(item)
        commands.insertWidget(1, items[1])
        lower = QLineEdit()
        layout.addWidget(lower)
        layout.addStretch()
        d.setAttribute(Qt.WA_DontShowOnScreen)
        d.resize(260, 300)
        d.show()
        self.app.processEvents()
        self.assertLess(items[0].x(), items[1].x())
        self.assertLess(items[1].y(), items[2].y())
        self.assertLess(items[3].geometry().bottom(), lower.y())
        d.resize(700, 300)
        self.app.processEvents()
        self.assertEqual(len({i.y() for i in items}), 1)

