# map_info_editor.py
"""Редактор свойств карты (w3i): основное, окружение, загрузка, игроки, силы."""
from utils.i18n import tr
import json
from pathlib import Path
import shutil
from PIL import Image
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import (QPixmap, QImage, QPainter, QColor, QFont,
                           QLinearGradient, QPen, QIcon, QKeySequence, QShortcut)
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QFormLayout, QLineEdit, QPlainTextEdit,
    QDialogButtonBox, QTableWidget, QTableWidgetItem, QTabWidget,
    QWidget, QMessageBox, QScrollArea, QDoubleSpinBox, QLayout,
    QGridLayout, QLabel, QFileDialog, QComboBox, QPushButton, QHBoxLayout
)
from core.object_db import ObjectDB


_LOADING_ICON_DIR = Path(__file__).resolve().parent.parent / "assets" / "icons" / "loading"


def _loading_icon(name: str) -> QIcon:
    path = _LOADING_ICON_DIR / name
    return QIcon(str(path)) if path.is_file() else QIcon()


class _LoadingPreviewLabel(QLabel):
    def __init__(self, resized, parent=None):
        super().__init__(parent)
        self._resized = resized

    def resizeEvent(self, event):
        super().resizeEvent(event)
        QTimer.singleShot(0, self._resized)


def _loading_screen_entries():
    """Read Blizzard's campaign loading-screen catalog bundled from WorldEditData."""
    import re
    import sys
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    path = root / "assets/warcraft3/WorldEditData.txt"
    try:
        text = path.read_text(encoding="cp1252")
    except OSError:
        return []
    section = re.search(r"\[LoadingScreens\](.*?)(?:\n\[|\Z)", text, re.S | re.I)
    if not section:
        return []
    result = []
    for line in section.group(1).splitlines():
        match = re.match(r"\s*(\d+)=(?:\d+,)?(WESTRING_LOADINGSCREEN_[A-Z0-9_]+),\d+,([^,]+)", line, re.I)
        if not match:
            continue
        index, key, model = match.groups()
        code = key.removeprefix("WESTRING_LOADINGSCREEN_")
        campaign = next((name for prefix, name in (
            ("TUTORIAL", "Пролог"), ("HUMAN", "Альянс"),
            ("UNDEAD", "Нежить"), ("ORC", "Орда"),
            ("NIGHTELF", "Ночные эльфы"), ("NIGHT_ELF", "Ночные эльфы"),
            ("CREDITS", "Титры"), ("GENERIC", "Стандартный"))
            if code.startswith(prefix)), None)
        rest = code
        for prefix in ("TUTORIAL", "NIGHTELF", "NIGHT_ELF", "UNDEAD", "HUMAN", "ORC", "CREDITS", "GENERIC"):
            if rest.startswith(prefix):
                rest = rest[len(prefix):]
                break
        rest = rest.replace("_INTERLUDE", " (интерлюдия)").replace("_", " ")
        rest = re.sub(r"(?<=[A-Z])(?=[0-9])", " ", rest).strip()
        label = " ".join(part for part in (campaign, rest) if part) or code
        result.append((int(index) + 2, label, model.strip()))
    return result

class MapInfoEditor(QDialog):
    def __init__(self, db: ObjectDB, parent=None, *, session=None):
        super().__init__(parent)
        self.db = db
        self.session = session
        self.setWindowTitle("Свойства карты (w3i)")
        self.resize(860, 680)
        self.setMinimumSize(720, 560)
        self._info = db.get_map_info()
        self._widgets = {}
        self._loading_screen_image = QPixmap()
        self._loading_screen_source_path = None
        self._rebuild_embedded_loading_image = False
        self._loading_screen_image_dirty = False
        self._loading_layout_dirty = False
        from ui.loading_screen_editor import normalized_layout
        try:
            self._loading_layout = normalized_layout(
                json.loads(db.get_config("loading_screen_layout_v1", "{}")))
        except (TypeError, ValueError):
            self._loading_layout = normalized_layout(None)
        self._has_loading_layout = False
        if session is not None:
            saved_layout = (Path(session.extracted_dir) / "war3mapImported" /
                            "WC3ObjectEditor" / "LoadingScreen" / "layout.json")
            try:
                if saved_layout.is_file():
                    self._has_loading_layout = True
                    self._loading_layout = normalized_layout(
                        json.loads(saved_layout.read_text(encoding="utf-8")))
            except (OSError, TypeError, ValueError):
                pass
        elif db.get_config("loading_screen_layout_v1"):
            self._has_loading_layout = True
        if self._has_loading_layout:
            saved_map_text = self._loading_layout.get("map_parameters") or {}
            for key, text_key in (("loading_screen_title", "title"),
                                  ("loading_screen_subtitle", "subtitle"),
                                  ("loading_screen_text", "description")):
                if text_key in saved_map_text:
                    self._info[key] = saved_map_text[text_key]
        self._json_fields = {"camera_bounds", "unplayable", "fog", "water_tint"}

        tabs = QTabWidget()
        self.main_tabs = tabs
        tabs.addTab(self._make_basic_tab(), "Описание")
        tabs.addTab(self._make_env_tab(), "Параметры")
        tabs.addTab(self._make_bounds_tab(), "Размер и границы карты")
        tabs.addTab(self._make_loading_tab(), "Экран загрузки")
        tabs.addTab(self._make_players_tab(), "Игроки")
        tabs.addTab(self._make_forces_tab(), "Силы")
        tabs.addTab(self._make_advanced_tab(), "Дополнительно")

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Применить")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        buttons.button(QDialogButtonBox.StandardButton.Ok).setIcon(
            _loading_icon("apply.svg"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setIcon(
            _loading_icon("cancel.svg"))
        buttons.accepted.connect(self._on_ok)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        layout.addWidget(tabs, 1)
        layout.addWidget(buttons)
        self._install_loading_shortcuts()

    def _add_field(self, layout: QFormLayout, key: str, label: str, 
                   is_json: bool = False, is_int: bool = False, is_float: bool = False,
                   is_multiline: bool = False):
        val = self._info.get(key)
        
        if is_json:
            w = QPlainTextEdit()
            w.setStyleSheet("font-family: monospace;")
            if val and str(val).strip():
                try:
                    w.setPlainText(json.dumps(json.loads(val), indent=2, ensure_ascii=False))
                except Exception:
                    w.setPlainText(str(val))
            w.setFixedHeight(80)
        elif is_multiline:
            w = QPlainTextEdit()
            w.setPlainText(str(val or ""))
            w.setFixedHeight(100)
        elif is_int:
            # Используем QDoubleSpinBox с 0 знаков после запятой, чтобы избежать OverflowError
            # (QSpinBox ограничен 2^31-1, а поля w3i часто u32 до 4294967295)
            w = QDoubleSpinBox()
            w.setDecimals(0)
            w.setRange(-2147483648, 4294967295)
            try:
                if (key == "loading_screen_background"
                        and (val is None or str(val).strip() in ("", "0"))):
                    w.setValue(1)
                elif val is not None and str(val).strip() != "":
                    w.setValue(int(val))
                else:
                    w.setValue(0)
            except (ValueError, TypeError, OverflowError):
                w.setValue(0)
            w.setSpecialValueText("")
        elif is_float:
            w = QDoubleSpinBox()
            w.setRange(-1e9, 1e9)
            w.setDecimals(4)
            try:
                if val is not None and str(val).strip() != "":
                    w.setValue(float(val))
                else:
                    w.setValue(0.0)
            except (ValueError, TypeError):
                w.setValue(0.0)
        else:
            w = QLineEdit(str(val or ""))
            
        self._widgets[key] = w
        layout.addRow(label, w)

    def _form_layout(self, widget: QWidget) -> QFormLayout:
        column = QVBoxLayout(widget)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        form = QFormLayout()
        form.setContentsMargins(12, 10, 12, 10)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(7)
        form.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        form.setFormAlignment(Qt.AlignmentFlag.AlignTop)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        column.addLayout(form)
        column.addStretch(1)
        return form

    def _install_loading_shortcuts(self):
        shortcuts = (
            ("Ctrl+O", self._browse_loading_image, "Выбрать изображение экрана загрузки"),
            ("Ctrl+Shift+E", self._edit_loading_layout, "Открыть редактор компоновки"),
            ("Ctrl+R", self._request_embedded_loading_rebuild, "Пересобрать фон"),
            ("Ctrl+Shift+P", self._show_loading_preview,
             "Открыть предпросмотр экрана загрузки"),
            ("Ctrl+Return", self._on_ok, "Применить свойства карты"),
            ("Ctrl+S", self._on_ok, "Сохранить свойства карты"),
        )
        for sequence, callback, _description in shortcuts:
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(callback)

    def _show_loading_preview(self):
        self.main_tabs.setCurrentIndex(3)
        self.loading_subtabs.setCurrentIndex(1)

    def _wrap_scroll(self, widget: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(widget)
        return scroll

    def _make_basic_tab(self) -> QWidget:
        w = QWidget()
        form = self._form_layout(w)
        self._add_field(form, "name", "Название:")
        self._add_field(form, "recommended_players", "Игроков:")
        self._add_field(form, "description", "Описание:", is_multiline=True)
        self._add_field(form, "author", "Автор:")
        self._add_field(form, "saves", "Версия:", is_int=True)
        self._add_field(form, "editor_version", "Версия редактора:", is_int=True)
        return self._wrap_scroll(w)

    def _make_env_tab(self) -> QWidget:
        w = QWidget()
        form = self._form_layout(w)
        self._add_field(form, "fog", "Туман (параметры):", is_json=True)
        self._add_field(form, "water_tint", "Цвет воды (RGBA):", is_json=True)
        form.addRow(QLabel("<hr>"))
        self._add_field(form, "weather", "Универсальная погода:")
        self._add_field(form, "sound_environment", "Звуковое окружение:")
        self._add_field(form, "light_environment", "Освещение:")
        return self._wrap_scroll(w)

    def _make_bounds_tab(self) -> QWidget:
        w = QWidget()
        form = self._form_layout(w)
        form.addRow(QLabel("<b>Размер карты</b>"))
        self._add_field(form, "width", "Ширина (ячейки):", is_int=True)
        self._add_field(form, "height", "Высота (ячейки):", is_int=True)
        form.addRow(QLabel("<b>Границы обзора и игровая область</b>"))
        self._add_field(form, "camera_bounds", "Границы обзора (JSON):", is_json=True)
        self._add_field(form, "unplayable", "Границы карты (JSON):", is_json=True)
        return self._wrap_scroll(w)

    def _make_advanced_tab(self) -> QWidget:
        w = QWidget()
        form = self._form_layout(w)
        self._add_field(form, "format_version", "Формат W3I:", is_int=True)
        self._add_field(form, "flags", "Флаги карты:", is_int=True)
        self._add_field(form, "tileset", "Набор ландшафта:")
        for key, label in (("game_major", "Game Major:"),
                            ("game_minor", "Game Minor:"),
                            ("game_patch", "Game Patch:"),
                            ("game_build", "Game Build:"),
                            ("game_data_set", "Набор игровых данных:")):
            self._add_field(form, key, label, is_int=True)
        return self._wrap_scroll(w)

    def _make_loading_tab(self) -> QWidget:
        w = QWidget()
        outer = QVBoxLayout(w)
        tabs = QTabWidget()
        self.loading_subtabs = tabs
        settings = QWidget()
        form = self._form_layout(settings)
        form.addRow(QLabel("<b>Изображение на экране загрузки</b>"))
        self.loading_background = QComboBox()
        self.loading_background.addItem("Стандартный экран (ID 1)", 1)
        for index, label, model in _loading_screen_entries():
            self.loading_background.addItem(label, index)
        self.loading_background.addItem("Импортированная модель", 0xFFFFFFFF)
        current = self._info.get("loading_screen_background")
        current = 1 if current in (None, 0, "0", "") else int(current)
        if current == -1:
            current = 0xFFFFFFFF
        found = self.loading_background.findData(current)
        self.loading_background.setCurrentIndex(found if found >= 0 else 0)
        self._widgets["loading_screen_background"] = self.loading_background
        form.addRow("Фон экрана загрузки:", self.loading_background)
        self._add_field(form, "loading_screen_path", "Путь к модели экрана загрузки:")
        self.loading_background.currentIndexChanged.connect(self._loading_background_changed)
        image_row = QHBoxLayout()
        self.loading_image_path = QLineEdit()
        self.loading_image_path.setPlaceholderText(
            "Картинка встроена в карту; выберите файл, чтобы заменить её…")
        image_button = QPushButton("Выбрать изображение…")
        image_button.setIcon(_loading_icon("image.svg"))
        image_button.setToolTip("Выбрать файл изображения (Ctrl+O)")
        image_button.clicked.connect(self._browse_loading_image)
        image_row.addWidget(self.loading_image_path, 1)
        image_row.addWidget(image_button)
        self.loading_preset = QComboBox()
        self.loading_preset.addItem("512 × 512 — 1 фрагмент", "512")
        self.loading_preset.addItem("1024 × 768 — 4 фрагмента", "1024")
        self.loading_preset.addItem("1280 × 720 HD — 6 фрагментов", "HD")
        self.loading_preset.addItem("1920 × 1080 Full HD — 12 сегментов / 9 текстур", "FHD")
        self.loading_preset.setCurrentIndex(self.loading_preset.findData("FHD"))
        self.loading_preset.currentIndexChanged.connect(self._sync_map_loading_model)
        self.loading_preview = QLabel("Выберите изображение для предпросмотра и генерации.")
        self.loading_preview.setAlignment(Qt.AlignCenter)
        self.loading_preview.setMinimumHeight(150)
        self.loading_preview.setMaximumHeight(230)
        self.loading_preview.setMinimumWidth(280)
        self.rebuild_loading_button = QPushButton(
            "Пересоздать встроенный фон для игры")
        self.rebuild_loading_button.setIcon(_loading_icon("rebuild.svg"))
        self.rebuild_loading_button.setToolTip("Пересобрать текстуры из исходного фона (Ctrl+R)")
        self.rebuild_loading_button.setEnabled(False)
        self.rebuild_loading_button.setToolTip(
            "Пересобрать текстуры из изображения, которое уже хранится в карте. "
            "Это отдельное действие; простое сохранение фон не меняет.")
        self.rebuild_loading_button.clicked.connect(
            self._request_embedded_loading_rebuild)
        self.loading_layout_button = QPushButton("Редактор фона и текста…")
        self.loading_layout_button.setIcon(_loading_icon("layout.svg"))
        self.loading_layout_button.setToolTip("Редактор надписей и подложки (Ctrl+Shift+E)")
        self.loading_layout_button.clicked.connect(self._edit_loading_layout)
        form.addRow("Создать экран из изображения:", image_row)
        form.addRow("Нарезка:", self.loading_preset)
        form.addRow(self.loading_preview)
        form.addRow(self.loading_layout_button)
        form.addRow(self.rebuild_loading_button)
        self._add_field(form, "loading_screen_title", "Заголовок экрана загрузки:")
        self._add_field(form, "loading_screen_subtitle", "Подзаголовок экрана загрузки:")
        self._add_field(form, "loading_screen_text", "Текст на экране загрузки:", is_multiline=True)

        form.addRow(QLabel("<hr><b>Пролог</b>"))
        self._add_field(form, "prologue_path", "Путь к картинке:")
        self._add_field(form, "prologue_text", "Текст:", is_multiline=True)
        self._add_field(form, "prologue_title", "Заголовок:")
        self._add_field(form, "prologue_subtitle", "Подзаголовок:")

        render_page = QWidget()
        render_layout = QVBoxLayout(render_page)
        self.loading_render_preview = _LoadingPreviewLabel(
            self._refresh_loading_render_preview)
        self.loading_render_preview.setAlignment(Qt.AlignCenter)
        self.loading_render_preview.setMinimumSize(500, 280)
        self.loading_render_preview.setStyleSheet(
            "background:#080a0f; border:1px solid #4b5362; border-radius:4px;")
        render_layout.addWidget(self.loading_render_preview, 1)
        render_hint = QLabel("Предпросмотр фона, заголовка, текста и полосы загрузки.")
        render_hint.setAlignment(Qt.AlignCenter)
        render_layout.addWidget(render_hint)

        tabs.addTab(self._wrap_scroll(settings), "Настройки")
        tabs.setTabIcon(0, _loading_icon("image.svg"))
        tabs.addTab(render_page, "Предпросмотр")
        tabs.setTabIcon(1, _loading_icon("layout.svg"))
        tabs.setTabToolTip(1, "Предпросмотр результата сборки (Ctrl+Shift+P)")
        outer.addWidget(tabs)

        title = self._widgets.get("loading_screen_title")
        subtitle = self._widgets.get("loading_screen_subtitle")
        body = self._widgets.get("loading_screen_text")
        for field in (title, subtitle):
            if isinstance(field, QLineEdit):
                field.textChanged.connect(self._refresh_loading_render_preview)
        if isinstance(body, QPlainTextEdit):
            body.textChanged.connect(self._refresh_loading_render_preview)
        self.loading_preset.currentIndexChanged.connect(
            self._refresh_loading_render_preview)
        self.loading_background.currentIndexChanged.connect(
            self._refresh_loading_render_preview)
        self._restore_loading_image_preview()
        self._refresh_loading_render_preview()
        return w

    def _restore_loading_image_preview(self):
        """Show the existing map image reconstructed from its embedded BLP tiles."""
        model_path = str(self._info.get("loading_screen_path") or "").strip()
        if (not model_path or self.session is None
                or int(self._info.get("loading_screen_background") or 0)
                not in (-1, 0xFFFFFFFF)):
            return
        try:
            from core.loading_screen import PRESETS, reconstruct_loading_screen_image
            filename = Path(model_path.replace("\\", "/")).name.casefold()
            preset = next((key for key, spec in PRESETS.items()
                           if spec[0].casefold() == filename), None)
            if preset:
                index = self.loading_preset.findData(preset)
                if index >= 0:
                    self.loading_preset.blockSignals(True)
                    self.loading_preset.setCurrentIndex(index)
                    self.loading_preset.blockSignals(False)
            # Keep the unmodified source beside the map's work directory. This
            # lets the owner edit typography/effects repeatedly without
            # stacking them onto the already-rasterized MPQ texture.
            source_candidates = [
                Path(self.session.extracted_dir) / "war3mapImported" / "WC3ObjectEditor" / "LoadingScreen" / "source.png",
                Path(self.session.work_dir) / "loading_screen_source.png",
            ]
            source_path = next((path for path in source_candidates if path.is_file()), None)
            if source_path is not None:
                self._loading_screen_source_path = source_path
                self._loading_screen_image = QPixmap(str(source_path))
                self._show_loading_thumbnail()
                self.rebuild_loading_button.setEnabled(True)
                if not self._loading_layout.get("enabled"):
                    # One-time migration: older builds could save a background
                    # with only Warcraft's separate W3I text. Bake that text
                    # into the image and remove the duplicate W3I overlay.
                    self._rebuild_embedded_loading_image = True
                    self.rebuild_loading_button.setText(
                        "Текст будет встроен в фон при сохранении")
                return
            image = reconstruct_loading_screen_image(
                self.session.extracted_dir, model_path)
            if image is None:
                self.loading_preview.setText(
                    "Экран загрузки встроен, но его текстуры не удалось собрать для превью.")
                return
            raw = image.tobytes()
            qimage = QImage(raw, image.width, image.height, image.width * 3,
                            QImage.Format_RGB888).copy()
            self._loading_screen_image = QPixmap.fromImage(qimage)
            self.rebuild_loading_button.setEnabled(True)
            if self._loading_layout.get("enabled"):
                self.loading_preview.setToolTip(
                    "Исходное изображение недоступно; предпросмотр собран из текстур карты. "
                    "Для редактирования надписей лучше выбрать исходный файл заново.")
            self._show_loading_thumbnail()
        except Exception as exc:
            self.loading_preview.setText(f"Не удалось восстановить превью: {exc}")

    def _map_loading_text(self) -> dict:
        def line(key):
            widget = self._widgets.get(key)
            return widget.text().strip() if isinstance(widget, QLineEdit) else ""
        body = self._widgets.get("loading_screen_text")
        return {
            "title": line("loading_screen_title"),
            "subtitle": line("loading_screen_subtitle"),
            "description": body.toPlainText() if isinstance(body, QPlainTextEdit) else "",
        }

    def _edit_loading_layout(self):
        if self._loading_screen_image.isNull():
            QMessageBox.information(
                self, "Редактор экрана загрузки",
                "Сначала выберите изображение или откройте карту с импортированным экраном загрузки.")
            return
        from ui.loading_screen_editor import LoadingScreenEditor
        image = Image.open(self._loading_screen_source_path).convert("RGB") \
            if self._loading_screen_source_path else Image.frombytes(
                "RGBA", (self._loading_screen_image.width(), self._loading_screen_image.height()),
                self._loading_screen_image.toImage().convertToFormat(
                    QImage.Format_RGBA8888).bits().tobytes()).convert("RGB")
        dialog = LoadingScreenEditor(image, self._loading_layout,
                                     self._map_loading_text(), self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._loading_layout = dialog.result_config()
            self._loading_layout_dirty = True
            self._rebuild_embedded_loading_image = True
            self.rebuild_loading_button.setText(
                "Фон и текст будут пересобраны при сохранении")
            self._refresh_loading_render_preview()

    def _show_loading_thumbnail(self):
        if self._loading_screen_image.isNull():
            return
        self.loading_preview.setText("")
        self.loading_preview.setPixmap(self._loading_screen_image.scaled(
            560, 210, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self._refresh_loading_render_preview()

    def _request_embedded_loading_rebuild(self):
        if self._loading_screen_image.isNull():
            return
        self._rebuild_embedded_loading_image = True
        self.rebuild_loading_button.setText(
            "Встроенный фон будет пересоздан при сохранении")

    def _refresh_loading_render_preview(self, *_):
        if not hasattr(self, "loading_render_preview"):
            return
        from core.loading_screen import PRESET_OUTPUT_SIZE
        preset = self.loading_preset.currentData()
        width, height = PRESET_OUTPUT_SIZE.get(preset, (1280, 720))
        canvas = QPixmap(width, height)
        canvas.fill(QColor("#080a0f"))
        painter = QPainter(canvas)
        custom = self.loading_background.currentData() in (-1, 0xFFFFFFFF)
        baked_overlay = custom and not self._loading_screen_image.isNull()
        if custom:
            if not self._loading_screen_image.isNull():
                from ui.loading_screen_editor import (
                    _pil_to_pixmap, compose_loading_artwork)
                preview_layout = dict(self._loading_layout)
                preview_layout["enabled"] = True
                rendered = compose_loading_artwork(
                    self._pixmap_to_pil(self._loading_screen_image),
                    preview_layout, self._map_loading_text())
                painter.drawPixmap(0, 0, _pil_to_pixmap(rendered).scaled(
                    width, height, Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
        else:
            painter.fillRect(0, 0, width, height, QColor("#10141d"))
            painter.setPen(QColor("#97a4b8"))
            painter.setFont(QFont("Serif", 20))
            painter.drawText(canvas.rect(), Qt.AlignCenter,
                             "Предпросмотр штатного экрана Warcraft III")

        if not baked_overlay:
            title = self._widgets.get("loading_screen_title")
            subtitle = self._widgets.get("loading_screen_subtitle")
            body = self._widgets.get("loading_screen_text")
            title_text = title.text().strip() if isinstance(title, QLineEdit) else ""
            subtitle_text = subtitle.text().strip() if isinstance(subtitle, QLineEdit) else ""
            body_text = body.toPlainText().strip() if isinstance(body, QPlainTextEdit) else ""
            painter.setPen(QColor("#ffd92f"))
            title_rect = canvas.rect().adjusted(int(width * 0.64), int(height * 0.49),
                                                -int(width * 0.14), -int(height * 0.47))
            painter.setFont(QFont("Serif", 20))
            painter.drawText(title_rect, Qt.AlignCenter, title_text)
            subtitle_rect = canvas.rect().adjusted(int(width * 0.64), int(height * 0.53),
                                                   -int(width * 0.14), -int(height * 0.41))
            painter.setFont(QFont("Serif", 29))
            painter.drawText(subtitle_rect, Qt.AlignCenter, subtitle_text)
            painter.setPen(QColor("#f2f2f2"))
            painter.setFont(QFont("Serif", 16))
            body_rect = canvas.rect().adjusted(int(width * 0.41), int(height * 0.60),
                                               -int(width * 0.26), -int(height * 0.20))
            painter.drawText(body_rect,
                             Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap, body_text)

        bar = canvas.rect().adjusted(int(width * 0.22), 0,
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
        painter.setPen(Qt.NoPen)
        painter.setBrush(gradient)
        painter.drawRoundedRect(inner, 4, 4)
        painter.end()
        self.loading_render_preview.setPixmap(canvas.scaled(
            self.loading_render_preview.size(), Qt.KeepAspectRatio,
            Qt.SmoothTransformation))

    @staticmethod
    def _pixmap_to_pil(pixmap):
        image = pixmap.toImage().convertToFormat(QImage.Format_RGB888)
        raw = image.bits().tobytes()
        return Image.frombytes("RGB", (image.width(), image.height()), raw,
                               "raw", "RGB", image.bytesPerLine(), 1)

    def _remove_previous_generated_loading_screen(self, model_internal_path: str):
        """Remove only editor-generated loading assets before replacing a screen."""
        if self.session is None or not model_internal_path:
            return
        from core.loading_screen import PRESETS, _mdx_chunks, _texture_paths, _tile_name

        extracted = Path(self.session.extracted_dir)
        normalized = model_internal_path.replace("/", "\\").strip("\\")
        parts = normalized.split("\\")
        private_parts = ["war3mapImported", "WC3ObjectEditor", "LoadingScreen"]
        private_key = "\\".join(private_parts).casefold()
        parent_key = "\\".join(parts[:-1]).casefold()
        delete_paths = []

        if parent_key == private_key:
            private_root = extracted.joinpath(*private_parts)
            if private_root.is_dir():
                for path in private_root.rglob("*"):
                    if path.is_file():
                        delete_paths.append(path)
        else:
            basename = parts[-1].casefold() if parts else ""
            known_model = any(spec[0].casefold() == basename
                              for spec in PRESETS.values())
            if (not known_model or len(parts) != 2
                    or parts[0].casefold() != "war3mapimported"):
                return
            model = extracted.joinpath(*parts)
            if not model.is_file():
                return
            try:
                for texture in _texture_paths(_mdx_chunks(model.read_bytes())):
                    texture_parts = texture.replace("/", "\\").split("\\")
                    if (len(texture_parts) != 2
                            or texture_parts[0].casefold() != "war3mapimported"):
                        return
                    _tile_name(texture_parts[-1])
                    target = extracted.joinpath(*texture_parts)
                    if target.is_file():
                        delete_paths.append(target)
            except Exception:
                return
            delete_paths.append(model)

        for path in delete_paths:
            try:
                relative = path.relative_to(extracted).as_posix()
                path.unlink(missing_ok=True)
                self.session._terrain_changes.add(relative)
                self.session._imports_changed = True
                deleted_import = relative.replace("/", "\\")
                self.session._deleted_imports.add(deleted_import)
            except OSError:
                continue

    def _loading_background_changed(self, index):
        value = self.loading_background.currentData()
        if value in (None, 0xFFFFFFFF):
            return
        entry = next((row for row in _loading_screen_entries() if row[0] == value), None)
        if entry:
            self._widgets["loading_screen_path"].setText(entry[2])

    def _browse_loading_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Выбрать изображение экрана загрузки", self.loading_image_path.text(),
            "Изображения (*.png *.jpg *.jpeg *.bmp *.tif *.tiff);;Все файлы (*)")
        if path:
            pixmap = QPixmap(path)
            if pixmap.isNull():
                QMessageBox.warning(self, tr("Ошибка"),
                                    "Не удалось открыть выбранное изображение.")
                return
            self.loading_image_path.setText(path)
            self._loading_screen_source_path = Path(path)
            self._loading_screen_image_dirty = True
            self._rebuild_embedded_loading_image = False
            self.rebuild_loading_button.setText(
                "Пересоздать встроенный фон для игры")
            self._loading_screen_image = pixmap
            self._show_loading_thumbnail()
            self._sync_map_loading_model()

    def _sync_map_loading_model(self, *_):
        selected_image = bool(self.loading_image_path.text().strip())
        if (not selected_image
                and (self._loading_screen_image.isNull()
                     or self.loading_background.currentData() not in (-1, 0xFFFFFFFF))):
            return
        preset = self.loading_preset.currentData()
        model_name = {"HD": "LS_HD", "FHD": "LS_FHD"}.get(
            preset, f"LS_{preset}")
        self.loading_background.setCurrentIndex(self.loading_background.findData(0xFFFFFFFF))
        self._widgets["loading_screen_path"].setText(
            f"war3mapImported\\WC3ObjectEditor\\LoadingScreen\\{model_name}.mdx")
        if not selected_image:
            self._rebuild_embedded_loading_image = True
            self.rebuild_loading_button.setText(
                "Фон будет пересобран при сохранении")
        self._refresh_loading_render_preview()

    def _make_players_tab(self) -> QWidget:
        w = QWidget()
        self.players_table = QTableWidget(0, 3)
        self.players_table.setHorizontalHeaderLabels([tr("Индекс"), tr("Имя"), tr("Тип")])
        try:
            rows = self.db._db.execute(
                "SELECT player_index, name, player_type FROM map_player "
                "ORDER BY player_index").fetchall()
        except Exception as e:
            print(f"[map_info] map_player: {e}")
            rows = []
        for idx, name, ptype in rows:
            r = self.players_table.rowCount()
            self.players_table.insertRow(r)
            item_idx = QTableWidgetItem(str(idx))
            item_idx.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.players_table.setItem(r, 0, item_idx)
            self.players_table.setItem(r, 1, QTableWidgetItem(name or ""))
            item_t = QTableWidgetItem(str(ptype or ""))
            item_t.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.players_table.setItem(r, 2, item_t)
        self.players_table.resizeColumnsToContents()
        layout = QVBoxLayout(w)
        layout.addWidget(self.players_table, 1)
        return w

    def _make_forces_tab(self) -> QWidget:
        w = QWidget()
        self.forces_table = QTableWidget(0, 3)
        self.forces_table.setHorizontalHeaderLabels([tr("Индекс"), tr("Имя"), tr("Флаги")])
        try:
            rows = self.db._db.execute(
                "SELECT force_index, name, flags FROM map_force "
                "ORDER BY force_index").fetchall()
        except Exception as e:
            print(f"[map_info] map_force: {e}")
            rows = []
        for idx, name, flags in rows:
            r = self.forces_table.rowCount()
            self.forces_table.insertRow(r)
            item_idx = QTableWidgetItem(str(idx))
            item_idx.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.forces_table.setItem(r, 0, item_idx)
            self.forces_table.setItem(r, 1, QTableWidgetItem(name or ""))
            item_f = QTableWidgetItem(str(flags or ""))
            item_f.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.forces_table.setItem(r, 2, item_f)
        self.forces_table.resizeColumnsToContents()
        layout = QVBoxLayout(w)
        layout.addWidget(self.forces_table, 1)
        return w

    def _on_ok(self):
        updates = {}
        for key, widget in self._widgets.items():
            if key in self._json_fields:
                text = widget.toPlainText().strip()
                if text:
                    try:
                        json.loads(text) # Валидация
                        updates[key] = text
                    except json.JSONDecodeError as e:
                        QMessageBox.critical(self, "Ошибка JSON", 
                            f"Неверный формат JSON в поле '{key}':\n{e}")
                        return
                else:
                    updates[key] = None
            elif isinstance(widget, QComboBox):
                updates[key] = widget.currentData()
            elif isinstance(widget, QDoubleSpinBox):
                if widget.decimals() == 0:
                    updates[key] = int(widget.value()) # Кастуем в int для БД
                else:
                    updates[key] = widget.value()
            elif isinstance(widget, QPlainTextEdit):
                updates[key] = widget.toPlainText()
            elif isinstance(widget, QLineEdit):
                updates[key] = widget.text().strip() or None

        try:
            if (self._has_loading_layout
                    and self._map_loading_text() != self._loading_layout.get("map_parameters", {})):
                self._rebuild_embedded_loading_image = True
            should_rebuild = (self._loading_screen_image_dirty
                              or self._rebuild_embedded_loading_image)
            image_path = self.loading_image_path.text().strip() if should_rebuild else ""
            if should_rebuild and not self._loading_screen_image.isNull():
                if self.session is None:
                    raise RuntimeError(
                        "Для пересоздания загрузочного экрана нужна открытая карта.")
                source_path = Path(self.session.work_dir) / "loading_screen_source.png"
                if self._loading_screen_image_dirty:
                    original_path = Path(self.loading_image_path.text().strip())
                    if not original_path.is_file():
                        raise FileNotFoundError("Исходное изображение экрана загрузки не найдено.")
                    shutil.copy2(original_path, source_path)
                    self._loading_screen_source_path = source_path
                elif not source_path.is_file():
                    if not self._loading_screen_image.save(str(source_path), "PNG"):
                        raise RuntimeError("Не удалось сохранить исходное изображение экрана загрузки.")

                base = Image.open(source_path).convert("RGB")
                preset = self.loading_preset.currentData()
                from core.loading_screen import PRESET_OUTPUT_SIZE, create_loading_screen_assets
                self._loading_layout["enabled"] = True
                self._loading_layout["map_parameters"] = self._map_loading_text()
                from ui.loading_screen_editor import compose_loading_artwork
                artwork = compose_loading_artwork(
                    base, self._loading_layout, self._loading_layout["map_parameters"],
                    size=PRESET_OUTPUT_SIZE[preset])
                embedded_source = Path(self.session.work_dir) / "loading_screen_rebuild.png"
                artwork.save(embedded_source, format="PNG")
                image_path = str(embedded_source)
            if image_path:
                if self.session is None:
                    raise RuntimeError("Для генерации загрузочного экрана нужна открытая карта.")
                format_version = updates.get("format_version", self._info.get("format_version", 0))
                if int(format_version or 0) < 20:
                    raise ValueError(
                        "Импортированная модель загрузочного экрана поддерживается "
                        "только в формате W3I 20 или новее.")
                preset = self.loading_preset.currentData()
                model_name = {"HD": "LS_HD", "FHD": "LS_FHD"}.get(
                    preset, f"LS_{preset}")
                model_internal = (
                    "war3mapImported\\WC3ObjectEditor\\LoadingScreen\\"
                    f"{model_name}.mdx")
                assets = create_loading_screen_assets(
                    image_path, preset, model_internal)
                # Keep the untouched source beside the generated model and BLPs.
                # It is editor-only and is ignored by the game, but lets later
                # edits start from the original instead of baking text twice.
                assets[model_internal.rpartition("\\")[0] + "\\source.png"] = source_path.read_bytes()
                assets[model_internal.rpartition("\\")[0] + "\\layout.json"] = json.dumps(
                    self._loading_layout, ensure_ascii=False, indent=2).encode("utf-8")
                previous_model = str(
                    self._info.get("loading_screen_path") or "").strip()
                self._remove_previous_generated_loading_screen(previous_model)
                for internal_path, data in assets.items():
                    relative = internal_path.replace("\\", "/")
                    target = self.session.extracted_dir / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                    self.session._terrain_changes.add(relative)
                self.session._imports_changed = True
                # W3I stores this mode as an unsigned DWORD. Keep it unsigned
                # for db_to_map._u32, which serializes the database value.
                updates["loading_screen_background"] = 0xFFFFFFFF
                updates["loading_screen_path"] = model_internal
                self.loading_background.setCurrentIndex(self.loading_background.findData(0xFFFFFFFF))
                self._widgets["loading_screen_path"].setText(model_internal)
                self._loading_screen_image_dirty = False
                self._rebuild_embedded_loading_image = False
                self.loading_image_path.clear()
                if self._loading_layout_dirty:
                    self.db._db.execute(
                        "INSERT OR REPLACE INTO map_config(key,value) VALUES(?,?)",
                        ("loading_screen_layout_v1",
                         json.dumps(self._loading_layout, ensure_ascii=False)))
            background = int(updates.get("loading_screen_background") or 0)
            if (self._loading_layout.get("enabled")
                    and background in (-1, 0xFFFFFFFF)):
                # The text is baked into the imported image and restored to the
                # editor from layout.json on reopen, so W3I must not draw it twice.
                for key in ("loading_screen_title", "loading_screen_subtitle",
                            "loading_screen_text"):
                    updates[key] = None
            loading_model = str(updates.get("loading_screen_path") or "").strip()
            previous_background = self._info.get("loading_screen_background")
            previous_model = str(self._info.get("loading_screen_path") or "").strip()
            if (not image_path
                    and previous_background in (-1, 0xFFFFFFFF)
                    and background not in (-1, 0xFFFFFFFF)):
                self._remove_previous_generated_loading_screen(previous_model)
            if background in (-1, 0xFFFFFFFF) and not loading_model:
                # The original editor treats the built-in screen as the
                # normal choice. A stale custom-screen flag can remain after
                # its files were removed in the map file browser.
                updates["loading_screen_background"] = 1
                updates["loading_screen_path"] = None
            set_clause = ", ".join(f"{k}=?" for k in updates.keys())
            values = list(updates.values())
            self.db._db.execute(f"UPDATE map_info SET {set_clause} WHERE pk=1", values)

            for r in range(self.players_table.rowCount()):
                try:
                    idx = int(self.players_table.item(r, 0).text())
                except (ValueError, AttributeError):
                    continue
                name = self.players_table.item(r, 1).text()
                self.db._db.execute(
                    "UPDATE map_player SET name=? WHERE player_index=?",
                    (name, idx))

            for r in range(self.forces_table.rowCount()):
                try:
                    idx = int(self.forces_table.item(r, 0).text())
                except (ValueError, AttributeError):
                    continue
                name = self.forces_table.item(r, 1).text()
                self.db._db.execute(
                    "UPDATE map_force SET name=? WHERE force_index=?",
                    (name, idx))
                    
            self.db.commit()
            self.accept()
        except Exception as e:
            QMessageBox.critical(self, tr("Ошибка"), str(e))
