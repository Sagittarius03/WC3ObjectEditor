"""Application information and contributor credits."""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QVBoxLayout,
)

from utils.version import VERSION


def _asset_path(name: str) -> Path:
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return root / "assets" / "about" / name


def _logo(name: str) -> QLabel:
    image = QLabel()
    image.setFixedSize(112, 112)
    image.setAlignment(Qt.AlignmentFlag.AlignCenter)
    renderer = QSvgRenderer(str(_asset_path(name)))
    if renderer.isValid():
        pixmap = QPixmap(112, 112)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter, QRectF(4, 4, 104, 104))
        painter.end()
        image.setPixmap(pixmap)
    return image


class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("О программе")
        self.setMinimumWidth(510)

        layout = QVBoxLayout(self)
        layout.setSpacing(14)

        heading = QLabel(f"WC3 Object Editor <span style='color:#91a0b6'>v{VERSION}</span>")
        heading.setTextFormat(Qt.TextFormat.RichText)
        heading.setStyleSheet("font-size:20px; font-weight:600;")
        layout.addWidget(heading)

        summary = QLabel(
            "Редактор объектов и карт Warcraft III. Позволяет просматривать и менять "
            "данные объектов, рельеф, декорации, метки, области и триггеры карты."
        )
        summary.setWordWrap(True)
        layout.addWidget(summary)

        authors = QHBoxLayout()
        authors.setSpacing(12)
        for logo_name, name, role in (
            ("lev-butakov.svg", "Лев Бутаков", "Автор проекта"),
            ("codex.svg", "OpenAI Codex", "Соавтор"),
        ):
            card = QFrame()
            card.setStyleSheet("QFrame { background:#f4f6fa; border-radius:8px; color:#202838; }")
            card_layout = QVBoxLayout(card)
            card_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
            card_layout.addWidget(_logo(logo_name), alignment=Qt.AlignmentFlag.AlignCenter)
            name_label = QLabel(name)
            name_label.setStyleSheet("font-weight:600; background:transparent;")
            name_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            role_label = QLabel(role)
            role_label.setStyleSheet("color:#5c6879; background:transparent;")
            role_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            card_layout.addWidget(name_label)
            card_layout.addWidget(role_label)
            authors.addWidget(card, 1)
        layout.addLayout(authors)

        contact = QLabel(
            'Сообщество: <a href="https://discord.gg/pwpsqdrXr9">Discord сервер</a>'
        )
        contact.setOpenExternalLinks(True)
        layout.addWidget(contact)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
