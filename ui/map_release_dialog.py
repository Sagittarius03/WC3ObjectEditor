"""Options for exporting an optimized Warcraft III map release."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QSpinBox, QTabWidget,
    QVBoxLayout, QWidget,
)

from utils.i18n import tr


class MapReleaseDialog(QDialog):
    """Configure internal release optimization, protection, MIX and W3I edits."""

    def __init__(self, info: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Релиз карты"))
        self.resize(900, 720)

        self.optimize_map = QCheckBox(tr("Компактировать MPQ и убрать пустое место"))
        self.optimize_map.setChecked(False)
        self.optimize_map.setToolTip(tr(
            "Автоматически подбирает таблицу MPQ и уплотняет архив, не меняя содержимое файлов."))
        self.mpq_sector_size = QComboBox()
        self.mpq_sector_size.addItem(tr("Авто (минимальный размер)"), "auto")
        for label, size in (("512 байт", 512), ("1 КБ", 1024), ("2 КБ", 2048),
                            ("4 КБ", 4096), ("8 КБ", 8192), ("16 КБ", 16384),
                            ("32 КБ", 32768), ("64 КБ", 65536)):
            self.mpq_sector_size.addItem(tr(label), size)
        self.mpq_sector_size.setCurrentIndex(self.mpq_sector_size.findData("auto"))
        self.mpq_sector_size.setToolTip(tr(
            "Авто проверяет размеры сектора 1–32 КБ и выбирает вариант с наименьшим объёмом данных."))
        self.mpq_sector_size.setEnabled(self.optimize_map.isChecked())
        self.optimize_map.toggled.connect(self.mpq_sector_size.setEnabled)
        self.add_attributes = QCheckBox(tr("Добавить контрольные суммы MPQ (attributes)"))
        self.add_attributes.setChecked(False)
        self.add_attributes.setToolTip(tr(
            "Записывает CRC32 файлов карты в служебный файл attributes для проверки целостности."))
        self.optimize_scripts = QCheckBox(tr("Сжать пробелы и удалить комментарии JASS"))
        self.optimize_scripts.setChecked(False)
        self.optimize_scripts.setToolTip(tr(
            "Сокращает форматирование JASS, удаляет комментарии и подставляет строки WTS, "
            "используемые в скриптах. Имена функций не меняются."))
        self.optimize_other_scripts = QCheckBox(
            tr("Оптимизировать дополнительные скрипты (.ai, .pld)"))
        self.optimize_other_scripts.setToolTip(tr(
            "Сокращает пробелы и комментарии в AI-скриптах и скриптах предзагрузки. "
            "Состав и порядок JASS-токенов сохраняются."))
        self.compress_names = QCheckBox(tr("Сжимать имена JASS-функций и переменных"))
        self.compress_names.setToolTip(tr(
            "Переименовывает только статически объявленные функции, глобальные переменные, "
            "параметры и локальные переменные карты. При //! или динамических ссылках "
            "соответствующие имена остаются без изменений."))
        self.clean_blp = QCheckBox(tr("Очистить лишние нули в JPEG BLP"))
        self.clean_blp.setToolTip(tr(
            "Удаляет только завершающие нули общего JPEG-заголовка BLP1. "
            "Каждый mip-уровень сверяется декодированием; неподтверждённые файлы пропускаются."))
        self.remove_editor_suffixes = QCheckBox(
            tr("Удалить суффиксы редактора из объектов"))
        self.remove_editor_suffixes.setToolTip(tr(
            "Удаляет поля EditorSuffix из файлов модификаций объектов. "
            "Остальные поля проверяются на точное сохранение."))
        self.clean_slk = QCheckBox(tr("Удалить пустые ячейки из SLK"))
        self.clean_slk.setToolTip(tr(
            "Удаляет только SYLK-записи ячеек с явным пустым значением. "
            "Числовые нули, дефисы, формулы и неизвестные записи сохраняются."))
        self.inline_constants = QCheckBox(tr("Встраивать простые JASS-константы"))
        self.inline_constants.setToolTip(tr(
            "Встраивает числовые, логические и строковые global constant значения. "
            "Удаляет объявление только при защите данных редактора; иначе сохраняет его для триггеров и проверяет токены."))
        self.rawcodes_to_numbers = QCheckBox(tr("Преобразовывать равкоды в числа"))
        self.rawcodes_to_numbers.setToolTip(tr(
            "Преобразует только четырёхсимвольные ASCII rawcode в допустимом положительном "
            "диапазоне integer. Остальные и директивы //! не меняются."))
        self.protect_editor_data = QCheckBox(
            tr("Удалить данные редактора (триггеры и внутреннюю БД)"))
        self.protect_editor_data.setToolTip(tr(
            "Удаляет данные GUI-триггеров и внутреннюю БД из копии релиза. "
            "Регионы, камеры, SLK и игровые данные карты сохраняются."))
        self.protect_scripts_and_names = QCheckBox(
            tr("Сократить читаемость JASS и скрыть имена импортов"))
        self.protect_scripts_and_names.setToolTip(tr(
            "Удаляет форматирование JASS без переименования его функций, "
            "переименовывает импортированные ресурсы в карте и war3map.imp. "
            "Это обфускация, а не шифрование."))
        self.pack_mix = QCheckBox(tr("Вынести импортированные файлы в соседний MIX-файл"))
        self.pack_mix.setToolTip(tr(
            "Опция выносит пользовательские ресурсы в соседний MIX. "
            "Для загрузки этих ресурсов нужна поддержка MIX в используемом загрузчике."))

        optimize_tab = QWidget()
        optimize_layout = QVBoxLayout(optimize_tab)
        optimize_layout.addWidget(QLabel(tr(
            "Обработка выполняется внутри редактора и не открывает сторонние окна.")))
        optimize_layout.addWidget(self.optimize_map)
        sector_row = QHBoxLayout()
        sector_row.addWidget(QLabel(tr("Размер сектора MPQ:")))
        sector_row.addWidget(self.mpq_sector_size)
        sector_row.addStretch(1)
        optimize_layout.addLayout(sector_row)
        optimize_layout.addWidget(self.add_attributes)
        optimize_layout.addWidget(self.optimize_scripts)
        optimize_layout.addWidget(self.optimize_other_scripts)
        optimize_layout.addWidget(self.compress_names)
        optimize_layout.addWidget(self.clean_blp)
        optimize_layout.addWidget(self.remove_editor_suffixes)
        optimize_layout.addWidget(self.clean_slk)
        optimize_layout.addWidget(self.inline_constants)
        optimize_layout.addWidget(self.rawcodes_to_numbers)
        optimize_layout.addWidget(self.protect_editor_data)
        optimize_layout.addWidget(self.protect_scripts_and_names)
        optimize_layout.addWidget(QLabel(tr(
            "Защита затрагивает только копию релиза. Исходная карта останется без изменений.")))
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
            "optimize_map": self.optimize_map.isChecked(),
            "mpq_sector_size": self.mpq_sector_size.currentData(),
            "add_attributes": self.add_attributes.isChecked(),
            "optimize_scripts": self.optimize_scripts.isChecked(),
            "optimize_other_scripts": self.optimize_other_scripts.isChecked(),
            "compress_names": self.compress_names.isChecked(),
            "clean_blp": self.clean_blp.isChecked(),
            "remove_editor_suffixes": self.remove_editor_suffixes.isChecked(),
            "clean_slk": self.clean_slk.isChecked(),
            "inline_constants": self.inline_constants.isChecked(),
            "rawcodes_to_numbers": self.rawcodes_to_numbers.isChecked(),
            "protect_editor_data": self.protect_editor_data.isChecked(),
            "protect_scripts_and_names": self.protect_scripts_and_names.isChecked(),
            "pack_mix": self.pack_mix.isChecked(),
            "loading_screen_image": self.loading_image.text().strip(),
            "loading_screen_preset": self.loading_preset.currentData(),
            "info": info,
        }
