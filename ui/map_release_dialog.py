"""Options for exporting an optimized Warcraft III map release."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
import json
from pathlib import Path

from PIL import Image
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QSpinBox, QTabWidget,
    QVBoxLayout, QWidget,
)

from utils.i18n import tr


class _LoadingPreviewLabel(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._source_pixmap = QPixmap()

    def set_source_pixmap(self, pixmap: QPixmap):
        self._source_pixmap = pixmap
        if pixmap.isNull():
            self.clear()
            return
        self._resize_pixmap()

    def _resize_pixmap(self):
        if not self._source_pixmap.isNull():
            self.setPixmap(self._source_pixmap.scaled(
                self.size(), Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._resize_pixmap()


class MapReleaseDialog(QDialog):
    """Configure internal release optimization, protection, MIX and W3I edits."""

    def __init__(self, info: dict, parent=None, *, session=None,
                 loading_layout: dict | None = None):
        super().__init__(parent)
        self.setWindowTitle(tr("Релиз карты"))
        self.resize(900, 720)
        self.session = session
        from ui.loading_screen_editor import normalized_layout
        self.loading_layout = normalized_layout(loading_layout)
        self.loading_layout["map_parameters"] = dict(
            self.loading_layout.get("map_parameters") or {})
        self._loading_source = None
        self._loading_source_path = None
        self._loading_source_editable = False
        self._loading_image_dirty = False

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
            tr("Сократить JASS и убрать список файлов карты"))
        self.protect_scripts_and_names.setToolTip(tr(
            "Уплотняет JASS и убирает служебный (listfile) из карты. "
            "Игра продолжит находить модели, иконки и текстуры по прежним путям."))
        self.pack_mix = QCheckBox(tr("Вынести модели, текстуры и звук в MIX"))
        self.pack_mix.setToolTip(tr(
            "Загрузочный экран, скрипты и данные карты остаются в карте. "
            "Для загрузки этих ресурсов нужна поддержка MIX в используемом загрузчике."))

        optimize_tab = QWidget()
        optimize_layout = QVBoxLayout(optimize_tab)
        optimize_layout.addWidget(QLabel(tr(
            "По умолчанию создаётся обычная копия карты. Оптимизация, протект и MIX отключены.\n"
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
        optimize_layout.addStretch(1)

        package_tab = QWidget()
        package_layout = QVBoxLayout(package_tab)
        package_layout.addWidget(QLabel(tr("Протект релизной копии")))
        package_layout.addWidget(self.protect_editor_data)
        package_layout.addWidget(self.protect_scripts_and_names)
        package_layout.addWidget(QLabel(tr(
            "Протект затрагивает только копию. Исходная карта остаётся без изменений.")))
        package_layout.addSpacing(12)
        package_layout.addWidget(QLabel(tr("Упаковка ресурсов")))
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
        loading_outer = QVBoxLayout(loading_tab)
        loading_tabs = QTabWidget()
        loading_outer.addWidget(loading_tabs, 1)
        loading_settings = QWidget()
        loading_form = QFormLayout(loading_settings)
        self.loading_mode = QComboBox()
        self.loading_mode.addItem(tr("Стандартный экран (фон 1)"), 1)
        self.loading_mode.addItem(tr("Импортированная модель"), -1)
        from ui.map_info_editor import _loading_screen_entries
        for screen_id, label, _model in _loading_screen_entries():
            self.loading_mode.addItem(label, screen_id)
        background = info.get("loading_screen_background")
        current_mode = int(background) if background is not None else 1
        if current_mode == 0xFFFFFFFF:
            current_mode = -1
        mode_index = self.loading_mode.findData(current_mode)
        if mode_index < 0:
            self.loading_mode.addItem(tr("Текущий фон карты"), current_mode)
            mode_index = self.loading_mode.count() - 1
        self.loading_mode.setCurrentIndex(mode_index)
        self.loading_path = QLineEdit(str(info.get("loading_screen_path") or ""))
        self.loading_image = QLineEdit()
        self.loading_image.setReadOnly(True)
        self.loading_image.setPlaceholderText(tr(
            "Текущий фон карты будет сохранён без повторной загрузки"))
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
        self.loading_preset.setCurrentIndex(self.loading_preset.findData("FHD"))
        initial_loading_text = (self.loading_layout.get("custom_text", {})
                                if self.loading_layout.get("source") == "custom"
                                else self.loading_layout["map_parameters"])
        self.loading_titles = {
            "loading_screen_title": QLineEdit(str(
                info.get("loading_screen_title") or
                initial_loading_text.get("title") or "")),
            "loading_screen_subtitle": QLineEdit(str(
                info.get("loading_screen_subtitle") or
                initial_loading_text.get("subtitle") or "")),
            "loading_screen_text": QPlainTextEdit(str(
                info.get("loading_screen_text") or
                initial_loading_text.get("description") or "")),
        }
        self.loading_titles["loading_screen_text"].setMaximumHeight(110)
        loading_form.addRow(tr("Изображение на экране загрузки:"), self.loading_mode)
        loading_form.addRow(tr("Путь к модели экрана загрузки:"), self.loading_path)
        loading_form.addRow(tr("Создать экран из изображения:"), image_row)
        loading_form.addRow(tr("Нарезка:"), self.loading_preset)
        loading_form.addRow(tr("Заголовок экрана загрузки:"),
                            self.loading_titles["loading_screen_title"])
        loading_form.addRow(tr("Подзаголовок экрана загрузки:"),
                            self.loading_titles["loading_screen_subtitle"])
        loading_form.addRow(tr("Текст на экране загрузки:"),
                            self.loading_titles["loading_screen_text"])
        self.loading_editor_button = QPushButton(tr("Редактор фона и текста…"))
        self.loading_editor_button.clicked.connect(self._edit_loading_screen)
        loading_form.addRow(self.loading_editor_button)
        loading_tabs.addTab(loading_settings, tr("Настройки"))
        loading_preview_page = QWidget()
        preview_layout = QVBoxLayout(loading_preview_page)
        self.loading_image_preview = _LoadingPreviewLabel()
        self.loading_image_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.loading_image_preview.setMinimumHeight(300)
        self.loading_image_preview.setMinimumWidth(600)
        self.loading_image_preview.setStyleSheet(
            "background:#080a0f;border:1px solid #454b57;border-radius:4px;")
        preview_layout.addWidget(self.loading_image_preview, 1)
        preview_layout.addWidget(QLabel(tr(
            "Предпросмотр фона, надписей и индикатора загрузки.")), 0,
            Qt.AlignmentFlag.AlignHCenter)
        loading_tabs.addTab(loading_preview_page, tr("Предпросмотр"))
        self.loading_mode.currentIndexChanged.connect(self._sync_loading_path)
        self.loading_preset.currentIndexChanged.connect(self._sync_generated_model_path)
        self.loading_mode.currentIndexChanged.connect(self._refresh_loading_preview)
        self.loading_preset.currentIndexChanged.connect(self._refresh_loading_preview)
        self.loading_path.textChanged.connect(self._refresh_loading_preview)
        self.loading_titles["loading_screen_title"].textChanged.connect(
            self._loading_text_changed)
        self.loading_titles["loading_screen_subtitle"].textChanged.connect(
            self._loading_text_changed)
        self.loading_titles["loading_screen_text"].textChanged.connect(
            self._loading_text_changed)
        self._sync_loading_path()
        self._load_current_loading_source(info)
        self._initial_release_info = self._release_info()
        self._refresh_loading_preview()

        tabs = QTabWidget()
        tabs.addTab(optimize_tab, tr("Оптимизация"))
        tabs.addTab(package_tab, tr("Защита и упаковка"))
        tabs.addTab(info_tab, tr("Информация карты (w3i)"))
        tabs.addTab(loading_tab, tr("Экран загрузки"))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText(tr("Сохранить релизную копию"))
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
            try:
                self._loading_source = Image.open(path).convert("RGB")
            except (OSError, ValueError) as exc:
                self._loading_source = None
                self.loading_image_preview.setText(str(exc))
                return
            self._loading_source_path = Path(path)
            self._loading_source_editable = True
            self._loading_image_dirty = True
            self.loading_layout["enabled"] = True
            self.loading_layout["source"] = "map"
            self.loading_layout["map_parameters"] = self._release_loading_text()
            self.loading_mode.setCurrentIndex(self.loading_mode.findData(-1))
            self._sync_generated_model_path()
            self._refresh_loading_preview()

    def _load_current_loading_source(self, info: dict):
        if self.session is None or self.loading_mode.currentData() != -1:
            self.loading_editor_button.setEnabled(False)
            return
        model_internal = str(info.get("loading_screen_path") or "").strip()
        model_parts = model_internal.replace("\\", "/").strip("/").split("/")
        model_path = Path(self.session.extracted_dir).joinpath(*model_parts)
        source_path = model_path.parent / "source.png"
        layout_path = model_path.parent / "layout.json"
        try:
            if layout_path.is_file():
                from ui.loading_screen_editor import normalized_layout
                self.loading_layout = normalized_layout(
                    json.loads(layout_path.read_text(encoding="utf-8")))
            if source_path.is_file():
                self._loading_source = Image.open(source_path).convert("RGB")
                self._loading_source_path = source_path
                self._loading_source_editable = True
                if not layout_path.is_file():
                    self.loading_layout["enabled"] = True
                    self.loading_layout["source"] = "map"
            elif model_path.is_file():
                from core.loading_screen import reconstruct_loading_screen_image
                self._loading_source = reconstruct_loading_screen_image(
                    self.session.extracted_dir, model_internal)
                if self._loading_source is not None:
                    self._loading_source_path = None
                    self._loading_source_editable = False
                    # Reconstructed fragments already contain their baked text.
                    self.loading_layout["enabled"] = False
        except (OSError, ValueError, json.JSONDecodeError):
            self._loading_source = None

        from core.loading_screen import PRESETS
        filename = Path(model_internal.replace("\\", "/")).name.casefold()
        preset = next((key for key, spec in PRESETS.items()
                       if spec[0].casefold() == filename), None)
        if preset is not None:
            index = self.loading_preset.findData(preset)
            if index >= 0:
                self.loading_preset.setCurrentIndex(index)
        self.loading_editor_button.setEnabled(self._loading_source is not None)

    def _release_loading_text(self) -> dict:
        return {
            "title": self.loading_titles["loading_screen_title"].text(),
            "subtitle": self.loading_titles["loading_screen_subtitle"].text(),
            "description": self.loading_titles["loading_screen_text"].toPlainText(),
        }

    def _loading_text_changed(self, *_):
        if not hasattr(self, "loading_layout"):
            return
        if self.loading_layout.get("source") == "custom":
            self.loading_layout["custom_text"] = self._release_loading_text()
        else:
            self.loading_layout["map_parameters"] = self._release_loading_text()
        if self._loading_source is not None and self.loading_mode.currentData() == -1:
            if self._loading_source_editable:
                self.loading_layout["enabled"] = True
                self._loading_image_dirty = True
        self._refresh_loading_preview()

    def _edit_loading_screen(self):
        if self._loading_source is None:
            return
        from ui.loading_screen_editor import LoadingScreenEditor
        self.loading_layout["map_parameters"] = self._release_loading_text()
        editor = LoadingScreenEditor(self._loading_source, self.loading_layout,
                                     self._release_loading_text(), self)
        if editor.exec() == QDialog.DialogCode.Accepted:
            self.loading_layout = editor.result_config()
            self.loading_layout["map_parameters"] = self._release_loading_text()
            text_values = (self.loading_layout.get("custom_text", {})
                           if self.loading_layout.get("source") == "custom"
                           else self.loading_layout.get("map_parameters", {}))
            for key, value in (("loading_screen_title", "title"),
                               ("loading_screen_subtitle", "subtitle")):
                widget = self.loading_titles[key]
                widget.blockSignals(True)
                widget.setText(str(text_values.get(value) or ""))
                widget.blockSignals(False)
            body = self.loading_titles["loading_screen_text"]
            body.blockSignals(True)
            body.setPlainText(str(text_values.get("description") or ""))
            body.blockSignals(False)
            self._loading_image_dirty = True
            self._refresh_loading_preview()

    def _refresh_loading_preview(self, *_):
        if not hasattr(self, "loading_image_preview"):
            return
        if self._loading_source is None:
            self.loading_image_preview.set_source_pixmap(QPixmap())
            self.loading_image_preview.setText(tr(
                "Для стандартного экрана будет сохранён выбранный фон Warcraft III.\n"
                "Чтобы использовать свой фон, выберите изображение во вкладке «Настройки»."))
            self.loading_editor_button.setEnabled(False)
            return

        from ui.loading_screen_editor import _pil_to_pixmap, compose_loading_artwork
        layout = dict(self.loading_layout)
        layout["enabled"] = bool(layout.get("enabled"))
        if layout.get("source") == "custom":
            layout["custom_text"] = self._release_loading_text()
        else:
            layout["map_parameters"] = self._release_loading_text()
        artwork = compose_loading_artwork(
            self._loading_source, layout, layout["map_parameters"])
        pixmap = _pil_to_pixmap(artwork)
        painter = QPainter(pixmap)
        width, height = pixmap.width(), pixmap.height()
        bar = pixmap.rect().adjusted(int(width * 0.22), 0,
                                     -int(width * 0.22), 0)
        bar.setTop(int(height * 0.87))
        bar.setHeight(max(18, round(height * 0.052)))
        painter.setPen(QPen(QColor("#16191e"), 3))
        painter.setBrush(QColor("#08090c"))
        painter.drawRoundedRect(bar, 7, 7)
        inner = bar.adjusted(5, 5, -5, -5)
        inner.setWidth(int(inner.width() * 0.28))
        gradient = QLinearGradient(inner.topLeft(), inner.bottomLeft())
        gradient.setColorAt(0, QColor("#1b8fd2"))
        gradient.setColorAt(1, QColor("#062b69"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(gradient)
        painter.drawRoundedRect(inner, 4, 4)
        painter.end()
        self.loading_image_preview.setText("")
        self.loading_image_preview.set_source_pixmap(pixmap)
        self.loading_editor_button.setEnabled(self._loading_source_editable)

    def _sync_generated_model_path(self, *_):
        if self._loading_source is not None and self.loading_image.text().strip():
            preset = self.loading_preset.currentData()
            model_name = {"HD": "LS_HD", "FHD": "LS_FHD"}.get(preset, f"LS_{preset}")
            self.loading_path.setText(
                "war3mapImported\\WC3ObjectEditor\\LoadingScreen\\"
                f"{model_name}.mdx")

    def _sync_loading_path(self, *_):
        self.loading_path.setEnabled(self.loading_mode.currentData() == -1)
        self._refresh_loading_preview()

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self._refresh_loading_preview)

    def _release_info(self) -> dict:
        info = {key: (widget.toPlainText() if isinstance(widget, QPlainTextEdit)
                      else widget.text())
                for key, widget in self.fields.items()}
        info.update({
            "loading_screen_background": (
                int(self.loading_mode.currentData())),
            "loading_screen_path": self.loading_path.text().strip(),
            "loading_screen_title": self.loading_titles["loading_screen_title"].text(),
            "loading_screen_subtitle": self.loading_titles["loading_screen_subtitle"].text(),
            "loading_screen_text": self.loading_titles["loading_screen_text"].toPlainText(),
        })
        return info

    def options(self) -> dict:
        info = self._release_info()
        image_path = ""
        source_image_path = (str(self._loading_source_path)
                             if self._loading_source_path else "")
        if self._loading_image_dirty and self._loading_source is not None:
            if self.session is None:
                raise RuntimeError(tr("Для подготовки фона требуется открытая карта."))
            from core.loading_screen import PRESET_OUTPUT_SIZE
            from ui.loading_screen_editor import compose_loading_artwork
            preset = self.loading_preset.currentData()
            output_size = PRESET_OUTPUT_SIZE[preset]
            artwork = compose_loading_artwork(
                self._loading_source, self.loading_layout,
                self._release_loading_text(), size=output_size)
            target = Path(self.session.work_dir) / "release_loading_screen.png"
            artwork.save(target, format="PNG")
            image_path = str(target)
            if not source_image_path:
                source_target = Path(self.session.work_dir) / "release_loading_screen_source.png"
                self._loading_source.save(source_target, format="PNG")
                source_image_path = str(source_target)
        if image_path:
            preset = self.loading_preset.currentData()
            model_name = {"HD": "LS_HD", "FHD": "LS_FHD"}.get(
                preset, f"LS_{preset}")
            info["loading_screen_background"] = -1
            info["loading_screen_path"] = (
                "war3mapImported\\WC3ObjectEditor\\LoadingScreen\\"
                f"{model_name}.mdx")
        if (info["loading_screen_background"] == -1
                and not info["loading_screen_path"]):
            info["loading_screen_background"] = 1
        if image_path:
            # Custom-screen copy already contains the artwork and text. Do not
            # let Warcraft draw its default W3I labels over the baked image.
            info["loading_screen_title"] = ""
            info["loading_screen_subtitle"] = ""
            info["loading_screen_text"] = ""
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
            "loading_screen_image": image_path,
            "loading_screen_source_image": source_image_path,
            "loading_screen_preset": self.loading_preset.currentData(),
            "loading_screen_layout": self.loading_layout,
            "info": info if image_path or info != self._initial_release_info else {},
        }
