"""Options for exporting an optimized Warcraft III map release."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QSpinBox, QTabWidget,
    QVBoxLayout, QWidget,
)

from utils.i18n import tr


class MapReleaseDialog(QDialog):
    """Configure optimizer groups, protection, MIX output and quick w3i edits."""

    def __init__(self, info: dict, optimizer_path: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Релиз карты"))
        self.resize(900, 720)

        self.optimizer_path = QLineEdit(optimizer_path)
        self.optimizer_path.setPlaceholderText("VXJWTSOPT.exe")
        browse = QPushButton(tr("Обзор…"))
        browse.clicked.connect(self._browse_optimizer)
        optimizer_row = QHBoxLayout()
        optimizer_row.addWidget(self.optimizer_path, 1)
        optimizer_row.addWidget(browse)

        self.optimize_map = QCheckBox(tr("Перепаковать MPQ и оптимизировать данные карты"))
        self.optimize_map.setChecked(True)
        self.optimize_map.setToolTip(tr(
            "Параметр оптимизатора --checkmapstuff: сжатие Zlib, размер буфера и листфайл."))
        self.optimize_scripts = QCheckBox(tr("Оптимизировать скрипты"))
        self.optimize_scripts.setChecked(True)
        self.optimize_scripts.setToolTip(tr(
            "Параметр оптимизатора --checkscriptstuff для JASS, AI и PLD."))
        self.protect_map = QCheckBox(tr("Защитить карту (удалить данные редактора)"))
        self.protect_map.setToolTip(tr(
            "Параметр --checkcrash включает защитные настройки оптимизатора. "
            "Защищённая карта может стать непригодной для World Editor."))
        self.pack_mix = QCheckBox(tr("Вынести импортированные файлы в соседний MIX-файл"))
        self.pack_mix.setToolTip(tr(
            "Опция выносит пользовательские ресурсы в соседний MIX. "
            "Для загрузки этих ресурсов нужна поддержка MIX в используемом загрузчике."))

        optimize_tab = QWidget()
        optimize_layout = QVBoxLayout(optimize_tab)
        optimize_layout.addWidget(QLabel(tr(
            "Настройки соответствуют группам параметров VXJWTSOPT. "
            "Для запуска оптимизатора укажите его exe-файл.")))
        optimize_layout.addLayout(optimizer_row)
        optimize_layout.addWidget(self.optimize_map)
        optimize_layout.addWidget(self.optimize_scripts)
        optimize_layout.addWidget(self.protect_map)
        optimize_layout.addWidget(QLabel(tr(
            "Протект убирает редакторские данные; результат сохраняется отдельным файлом.")))
        optimize_layout.addStretch(1)

        package_tab = QWidget()
        package_layout = QVBoxLayout(package_tab)
        package_layout.addWidget(self.pack_mix)
        package_layout.addWidget(QLabel(tr(
            "MIX хранится рядом с картой и содержит вынесенные пользовательские ресурсы. "
            "Для чтения ресурсов загрузчик должен поддерживать этот MIX.")))
        package_layout.addStretch(1)

        self.fields = {
            "name": QLineEdit(str(info.get("name") or "")),
            "author": QLineEdit(str(info.get("author") or "")),
            "recommended_players": QLineEdit(str(info.get("recommended_players") or "")),
            "description": QPlainTextEdit(str(info.get("description") or "")),
        }
        self.fields["description"].setMinimumHeight(180)
        info_tab = QWidget()
        form = QFormLayout(info_tab)
        form.addRow(tr("Название карты:"), self.fields["name"])
        form.addRow(tr("Автор:"), self.fields["author"])
        form.addRow(tr("Рекомендуемые игроки:"), self.fields["recommended_players"])
        form.addRow(tr("Описание:"), self.fields["description"])
        form.addRow(QLabel(tr(
            "Изменения w3i применяются только к релизному файлу, исходная карта не меняется.")))

        loading_tab = QWidget()
        loading_form = QFormLayout(loading_tab)
        self.loading_mode = QComboBox()
        self.loading_mode.addItem(tr("Стандартный экран (фон 0)"), 0)
        self.loading_mode.addItem(tr("Экран кампании"), 1)
        self.loading_mode.addItem(tr("Файл импорта (модель MDX)"), -1)
        current_mode = int(info.get("loading_screen_background") or 0)
        if current_mode == 0xFFFFFFFF:
            current_mode = -1
        campaign_mode = current_mode > 0
        self.loading_mode.setCurrentIndex(self.loading_mode.findData(
            1 if campaign_mode else current_mode))
        self.campaign_index = QSpinBox()
        self.campaign_index.setRange(1, 255)
        self.campaign_index.setValue(current_mode if campaign_mode else 1)
        self.loading_path = QLineEdit(str(info.get("loading_screen_path") or ""))
        self.loading_image = QLineEdit()
        self.loading_image.setPlaceholderText(tr("Исходное изображение для нарезки…"))
        self.loading_image_preview = QLabel(tr(
            "Выберите изображение, чтобы увидеть предпросмотр и создать набор текстур."))
        self.loading_image_preview.setAlignment(Qt.AlignCenter)
        self.loading_image_preview.setMinimumHeight(190)
        self.loading_image_preview.setMaximumHeight(260)
        self.loading_image_preview.setFixedWidth(620)
        self.loading_pixmap = QPixmap()
        image_browse = QPushButton(tr("Выбрать изображение…"))
        image_browse.clicked.connect(self._browse_loading_image)
        image_row = QHBoxLayout()
        image_row.addWidget(self.loading_image, 1)
        image_row.addWidget(image_browse)
        self.loading_preset = QComboBox()
        self.loading_preset.addItem(tr("512 × 512 — 1 фрагмент"), "512")
        self.loading_preset.addItem(tr("1024 × 768 — 4 фрагмента"), "1024")
        self.loading_preset.addItem(tr("1280 × 720 HD — 6 фрагментов"), "HD")
        self.loading_preset.addItem(tr("1920 × 1080 Full HD — 9 фрагментов"), "FHD")
        self.loading_titles = {
            "loading_screen_title": QLineEdit(str(info.get("loading_screen_title") or "")),
            "loading_screen_subtitle": QLineEdit(str(info.get("loading_screen_subtitle") or "")),
            "loading_screen_text": QPlainTextEdit(str(info.get("loading_screen_text") or "")),
        }
        self.loading_titles["loading_screen_text"].setMaximumHeight(110)
        loading_form.addRow(tr("Изображение на экране загрузки:"), self.loading_mode)
        loading_form.addRow(tr("Номер фона кампании:"), self.campaign_index)
        loading_form.addRow(tr("Путь модели:"), self.loading_path)
        loading_form.addRow(tr("Изображение для генератора:"), image_row)
        loading_form.addRow(tr("Нарезка:"), self.loading_preset)
        loading_form.addRow(self.loading_image_preview)
        loading_form.addRow(tr("Заголовок экрана загрузки:"),
                            self.loading_titles["loading_screen_title"])
        loading_form.addRow(tr("Подзаголовок экрана загрузки:"),
                            self.loading_titles["loading_screen_subtitle"])
        loading_form.addRow(tr("Текст на экране загрузки:"),
                            self.loading_titles["loading_screen_text"])
        self.loading_mode.currentIndexChanged.connect(self._sync_loading_path)
        self.loading_preset.currentIndexChanged.connect(self._sync_generated_model_path)
        self._sync_loading_path()

        tabs = QTabWidget()
        tabs.addTab(optimize_tab, tr("Оптимизация"))
        tabs.addTab(package_tab, tr("Защита и упаковка"))
        tabs.addTab(info_tab, tr("Информация карты (w3i)"))
        tabs.addTab(loading_tab, tr("Экран загрузки"))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText(tr("Создать релиз"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(tabs, 1)
        layout.addWidget(buttons)

    def _browse_optimizer(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Выбрать оптимизатор карты"), self.optimizer_path.text(),
            tr("Программы Windows (*.exe);;Все файлы (*)"))
        if path:
            self.optimizer_path.setText(path)

    def _browse_loading_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Выбрать изображение экрана загрузки"), self.loading_image.text(),
            tr("Изображения (*.png *.jpg *.jpeg *.bmp *.tif *.tiff);;Все файлы (*)"))
        if path:
            self.loading_image.setText(path)
            self.loading_pixmap = QPixmap(path)
            self.loading_image_preview.setPixmap(self.loading_pixmap.scaled(
                620, 240, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            self.loading_mode.setCurrentIndex(self.loading_mode.findData(-1))
            self._sync_generated_model_path()

    def _sync_generated_model_path(self, *_):
        if self.loading_image.text().strip():
            preset = self.loading_preset.currentData()
            model_name = {"HD": "LS_HD", "FHD": "LS_FHD"}.get(preset, f"LS_{preset}")
            self.loading_path.setText(f"war3mapImported\\{model_name}.mdx")

    def _sync_loading_path(self, *_):
        self.loading_path.setEnabled(self.loading_mode.currentData() == -1)
        self.campaign_index.setEnabled(self.loading_mode.currentData() == 1)

    def options(self) -> dict:
        info = {key: (widget.toPlainText() if isinstance(widget, QPlainTextEdit)
                      else widget.text())
                for key, widget in self.fields.items()}
        info.update({
            "loading_screen_background": (
                self.campaign_index.value() if self.loading_mode.currentData() == 1
                else int(self.loading_mode.currentData())),
            "loading_screen_path": self.loading_path.text().strip(),
            "loading_screen_title": self.loading_titles["loading_screen_title"].text(),
            "loading_screen_subtitle": self.loading_titles["loading_screen_subtitle"].text(),
            "loading_screen_text": self.loading_titles["loading_screen_text"].toPlainText(),
        })
        return {
            "optimizer_path": self.optimizer_path.text().strip(),
            "optimize_map": self.optimize_map.isChecked(),
            "optimize_scripts": self.optimize_scripts.isChecked(),
            "protect_map": self.protect_map.isChecked(),
            "pack_mix": self.pack_mix.isChecked(),
            "loading_screen_image": self.loading_image.text().strip(),
            "loading_screen_preset": self.loading_preset.currentData(),
            "info": info,
        }
