# map_info_editor.py
"""Редактор свойств карты (w3i): основное, окружение, загрузка, игроки, силы."""
from utils.i18n import tr
import json
from pathlib import Path
from io import BytesIO
from PIL import Image, ImageOps
from PySide6.QtCore import Qt, QRectF, QTimer
from PySide6.QtGui import (QPixmap, QImage, QPainter, QColor, QFont,
                           QIcon, QKeySequence, QShortcut)
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QFormLayout, QLineEdit, QPlainTextEdit,
    QDialogButtonBox, QTabWidget,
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
        QTimer.singleShot(0, self, self._resized)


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
        self.resize(1040, 680)
        self.setMinimumSize(720, 560)
        self._info = db.get_map_info()
        self._widgets = {}
        self._loading_screen_image = QPixmap()
        self._loading_preview_flattened = False
        self._loading_screen_source_path = None
        self._rebuild_embedded_loading_image = False
        self._loading_screen_image_dirty = False
        self._loading_layout_dirty = False
        self._delete_loading_assets = False
        self._imported_model = (self._info.get("loading_screen_path") or "").strip() if (
            self._info.get("loading_screen_background") in (-1, 0xFFFFFFFF)) else ""
        from core.loading_screen import is_generated_loading_asset
        self._uses_editor_screen = is_generated_loading_asset(self._imported_model)
        from ui.loading_screen_editor import normalized_layout
        try:
            self._loading_layout = normalized_layout(
                json.loads(db.get_config("loading_screen_layout_v1", "{}")))
        except (TypeError, ValueError):
            self._loading_layout = normalized_layout(None)
        self._has_loading_layout = False
        if session is not None and self._uses_editor_screen:
            saved_layout = (Path(session.extracted_dir) / "war3mapImported" /
                            "WC3ObjectEditor" / "LoadingScreen" / "layout.json")
            try:
                if saved_layout.is_file():
                    self._has_loading_layout = True
                    self._loading_layout = normalized_layout(
                        json.loads(saved_layout.read_text(encoding="utf-8")))
            except (OSError, TypeError, ValueError):
                pass
        elif (session is None and self._imported_model
              and db.get_config("loading_screen_layout_v1")):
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
        self._lobby_preview = None
        for label, left, right in (
            ("Описание и лобби", self._make_basic_tab(), self._make_lobby_preview_tab()),
            ("Параметры и границы", self._make_env_tab(), self._make_bounds_tab()),
        ):
            page = QWidget()
            columns = QHBoxLayout(page)
            columns.addWidget(left, 1)
            columns.addWidget(right, 1)
            tabs.addTab(page, label)
        tabs.addTab(self._make_loading_tab(), "Экран загрузки")
        self._advanced = self._make_advanced_tab()
        self._advanced.setParent(self)
        self._advanced.hide()
        self._initial_values = self._read_values()

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.apply_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.apply_button.setText("Применить")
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
        self.main_tabs.setCurrentIndex(2)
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
        form.addRow("Формат W3I:", QLabel(str(self._info.get("format_version") or "—")))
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
        self.loading_background.addItem(tr("Без своего экрана (стандартное лобби)"), "none")
        self.loading_background.addItem("Стандартный экран (ID 1)", 1)
        for index, label, model in _loading_screen_entries():
            self.loading_background.addItem(label, index)
        self.loading_background.addItem("Импортированная модель", 0xFFFFFFFF)
        current = self._info.get("loading_screen_background")
        current = 1 if current in (None, 0, "0", "") else int(current)
        if current == -1:
            current = 0xFFFFFFFF
        if current == 0xFFFFFFFF and not self._info.get("loading_screen_path"):
            current = "none"
        found = self.loading_background.findData(current)
        self.loading_background.setCurrentIndex(found if found >= 0 else self.loading_background.findData(1))
        self._widgets["loading_screen_background"] = self.loading_background
        form.addRow("Фон экрана загрузки:", self.loading_background)
        actions = QHBoxLayout()
        self.detach_button = QPushButton(tr("Отвязать и оставить файлы"))
        self.remove_screen_button = QPushButton(tr("Отвязать и удалить файлы"))
        self.detach_button.clicked.connect(lambda: self._detach_loading_screen(False))
        self.remove_screen_button.clicked.connect(lambda: self._detach_loading_screen(True))
        from core.loading_screen import has_loading_assets
        self.remove_screen_button.setEnabled(bool(self.session and (
            self._imported_model or has_loading_assets(self.session.extracted_dir))))
        if not self._imported_model and self.remove_screen_button.isEnabled():
            self.remove_screen_button.setText(tr("Удалить остатки экрана"))
        self.remove_screen_button.setToolTip(tr("Удаление применяется при сохранении. Общие ресурсы сохраняются."))
        actions.addWidget(self.detach_button)
        actions.addWidget(self.remove_screen_button)
        form.addRow(actions)
        self._add_field(form, "loading_screen_path", "Путь к модели экрана загрузки:")
        self.loading_background.currentIndexChanged.connect(self._loading_background_changed)
        image_row = QHBoxLayout()
        self.loading_image_path = QLineEdit()
        self.loading_image_path.setReadOnly(True)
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
            source_path = (Path(self.session.extracted_dir)
                           / "war3mapImported" / "WC3ObjectEditor" / "LoadingScreen" / "source.png")
            if self._uses_editor_screen and source_path.is_file():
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
            self._loading_preview_flattened = bool(self._loading_layout.get("enabled"))
            self.rebuild_loading_button.setEnabled(not self._loading_preview_flattened)
            self.loading_preset.setEnabled(not self._loading_preview_flattened)
            if self._loading_preview_flattened:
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
        if self._loading_preview_flattened:
            QMessageBox.information(
                self, "Редактор экрана загрузки",
                "Фон и текст уже объединены в текстурах карты. Для редактирования выберите исходное изображение.")
            return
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
        if self._loading_screen_image.isNull() or self._loading_preview_flattened:
            return
        self._rebuild_embedded_loading_image = True
        self.rebuild_loading_button.setText(
            "Встроенный фон будет пересоздан при сохранении")

    def _refresh_loading_render_preview(self, *_):
        if not hasattr(self, "loading_render_preview"):
            return
        from core.loading_screen import PRESET_OUTPUT_SIZE
        from ui.loading_screen_editor import _paint_loading_bar, loading_preview_size
        preset = self.loading_preset.currentData()
        texture_size = PRESET_OUTPUT_SIZE.get(preset, (1280, 720))
        width, height = loading_preview_size(self._loading_layout)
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
                if self._loading_preview_flattened:
                    frame = self._loading_screen_image
                else:
                    rendered = compose_loading_artwork(
                        self._pixmap_to_pil(self._loading_screen_image),
                        preview_layout, self._map_loading_text(), size=texture_size)
                    frame = _pil_to_pixmap(rendered)
                painter.drawPixmap(0, 0, frame.scaled(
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

        _paint_loading_bar(painter, QRectF(canvas.rect()))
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

    def _detach_loading_screen(self, delete=False):
        from ui.loading_screen_editor import normalized_layout
        self._delete_loading_assets = delete
        keep_background = delete and self.loading_background.currentData() not in (-1, 0xFFFFFFFF)
        self._loading_layout = normalized_layout(None)
        self._has_loading_layout = self._loading_layout_dirty = False
        self._loading_screen_image_dirty = self._rebuild_embedded_loading_image = False
        self._loading_preview_flattened = False
        self._loading_screen_source_path = None
        self._loading_screen_image = QPixmap()
        self.loading_image_path.clear()
        self.loading_image_path.setPlaceholderText(tr("Изображение не выбрано"))
        self.loading_preset.setEnabled(True)
        self.rebuild_loading_button.setEnabled(False)
        if keep_background:
            self._widgets["loading_screen_path"].clear()
            self.loading_preview.setText(tr("Старые файлы будут удалены. Выбранный фон сохранится."))
            self._refresh_loading_render_preview()
            return
        self.loading_background.setCurrentIndex(self.loading_background.findData("none"))
        self._widgets["loading_screen_path"].clear()
        for key in ("loading_screen_title", "loading_screen_subtitle", "loading_screen_text"):
            self._widgets[key].clear()
        self.loading_preview.setText(
            tr("После применения будут удалены экран и файлы, которые использует только он.")
            if delete else tr("Экран отвязан. Файлы останутся в карте."))
        self._refresh_loading_render_preview()

    def _loading_background_changed(self, index):
        value = self.loading_background.currentData()
        if value == 0xFFFFFFFF:
            self._delete_loading_assets = False
        if value in (None, 0xFFFFFFFF):
            return
        entry = next((row for row in _loading_screen_entries() if row[0] == value), None)
        self._widgets["loading_screen_path"].setText(entry[2] if entry else "")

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
            self._loading_preview_flattened = False
            self.loading_preset.setEnabled(True)
            self.rebuild_loading_button.setEnabled(True)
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

    def _make_lobby_preview_tab(self):
        page = QWidget()
        form = self._form_layout(page)
        self._lobby_preview_label = QLabel("Используется стандартное превью карты.")
        self._lobby_preview_label.setAlignment(Qt.AlignCenter)
        self._lobby_preview_label.setMinimumHeight(256)
        choose = QPushButton("Выбрать изображение…")
        choose.setEnabled(self.session is not None)
        choose.clicked.connect(self._choose_lobby_preview)
        reset = QPushButton("Вернуть стандартное превью")
        existing = (Path(self.session.extracted_dir) / "war3mapPreview.tga"
                    if self.session else None)
        reset.setEnabled(bool(existing and existing.is_file()))
        if reset.isEnabled():
            try:
                self._show_lobby_preview(existing.read_bytes())
            except (OSError, ValueError):
                self._lobby_preview_label.setText("Не удалось прочитать текущее превью.")

        def clear_preview():
            self._lobby_preview = b""
            self._lobby_preview_label.setText("Используется стандартное превью карты.")
            reset.setEnabled(False)

        reset.clicked.connect(clear_preview)
        self._reset_lobby_preview = reset
        form.addRow(QLabel("Изображение 256 × 256 для списка карт и лобби."))
        form.addRow(self._lobby_preview_label)
        form.addRow(choose, reset)
        return self._wrap_scroll(page)

    def _show_lobby_preview(self, data):
        with Image.open(BytesIO(data)) as image:
            if image.width > 256 or image.height > 256:
                image.thumbnail((256, 256), Image.Resampling.LANCZOS)
            rgba = image.convert("RGBA")
        preview = QImage(rgba.tobytes(), rgba.width, rgba.height,
                         rgba.width * 4, QImage.Format_RGBA8888)
        self._lobby_preview_label.setPixmap(QPixmap.fromImage(preview))

    def _choose_lobby_preview(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Выбрать превью карты", "",
            "Изображения (*.png *.jpg *.jpeg *.bmp *.webp *.tga);;Все файлы (*)")
        if not path:
            return
        try:
            with Image.open(path) as image:
                preview = ImageOps.fit(
                    ImageOps.exif_transpose(image).convert("RGB"),
                    (256, 256), Image.Resampling.LANCZOS)
                output = BytesIO()
                preview.save(output, format="TGA")
            self._show_lobby_preview(output.getvalue())
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("Ошибка"), str(exc))
            return
        self._lobby_preview = output.getvalue()
        self._reset_lobby_preview.setEnabled(True)

    def _read_values(self):
        updates = {}
        for key, widget in self._widgets.items():
            if key in self._json_fields:
                text = widget.toPlainText().strip()
                if text:
                    try:
                        json.loads(text)
                    except json.JSONDecodeError as exc:
                        raise ValueError(f"Неверный формат JSON в поле {key}: {exc}") from exc
                updates[key] = text or None
            elif isinstance(widget, QComboBox):
                updates[key] = widget.currentData()
            elif isinstance(widget, QDoubleSpinBox):
                updates[key] = int(widget.value()) if widget.decimals() == 0 else widget.value()
            elif isinstance(widget, QPlainTextEdit):
                updates[key] = widget.toPlainText()
            elif isinstance(widget, QLineEdit):
                updates[key] = widget.text().strip() or None
        if updates.get("loading_screen_background") == "none":
            updates.update(loading_screen_background=0xFFFFFFFF, loading_screen_path=None)
        elif self._delete_loading_assets:
            # A built-in background is selected by ID and needs no imported model.
            updates["loading_screen_path"] = None
        return updates

    def _prepare_loading(self, updates):
        loading = {}
        background = updates["loading_screen_background"]
        if background != 0xFFFFFFFF:
            return loading
        if not updates["loading_screen_path"]:
            return loading
        map_text = self._map_loading_text()
        rebuild = (self._loading_screen_image_dirty or self._rebuild_embedded_loading_image
                   or (self._has_loading_layout
                       and map_text != self._loading_layout.get("map_parameters", {})))
        if rebuild and not self._loading_screen_image.isNull():
            if int(self._info.get("format_version") or 0) < 20:
                raise ValueError("Импортированная модель требует формат W3I 20 или новее.")
            from core.loading_screen import PRESET_OUTPUT_SIZE
            from ui.loading_screen_editor import compose_loading_artwork

            base = self._pixmap_to_pil(self._loading_screen_image).convert("RGB")
            if self._loading_screen_source_path:
                with Image.open(self._loading_screen_source_path) as image:
                    base = image.convert("RGB")
            preset = self.loading_preset.currentData()
            model = f"war3mapImported\\WC3ObjectEditor\\LoadingScreen\\LS_{preset}.mdx"
            updates["loading_screen_path"] = model
            self._loading_layout["enabled"] = True
            self._loading_layout["map_parameters"] = map_text
            artwork = compose_loading_artwork(
                base, self._loading_layout, map_text, size=PRESET_OUTPUT_SIZE[preset])
            source, rendered = BytesIO(), BytesIO()
            base.save(source, format="PNG")
            artwork.save(rendered, format="PNG")
            loading = {
                "loading_screen_image": rendered.getvalue(),
                "loading_screen_source_image": source.getvalue(),
                "loading_screen_preset": preset,
                "loading_screen_layout": self._loading_layout,
            }
        if loading:
            for key in ("loading_screen_title", "loading_screen_subtitle", "loading_screen_text"):
                updates[key] = None
        return loading

    def _apply(self, updates, loading, preview):
        previous = self._imported_model
        assets = {}
        if loading:
            from core.loading_screen import create_loading_screen_assets

            model = updates["loading_screen_path"]
            assets = create_loading_screen_assets(
                BytesIO(loading["loading_screen_image"]), loading["loading_screen_preset"], model)
            directory = model.rpartition("\\")[0]
            assets[directory + "\\source.png"] = loading["loading_screen_source_image"]
            assets[directory + "\\layout.json"] = json.dumps(
                self._loading_layout, ensure_ascii=False, indent=2).encode("utf-8")
        detached = previous and (not updates.get("loading_screen_path")
                                 or updates.get("loading_screen_background") not in (-1, 0xFFFFFFFF))
        if self.session and (self._delete_loading_assets or (previous and loading)):
            from core.loading_screen import remove_loading_assets
            removed = remove_loading_assets(
                self.session.extracted_dir, previous, custom=self._delete_loading_assets,
                keep=(updates.get("prologue_path", self._info.get("prologue_path")),))
            if removed:
                self.session.register_imports((), removed)
                self.session._imports_changed = True
        if detached or self._delete_loading_assets:
            self.db._db.execute("DELETE FROM map_config WHERE key='loading_screen_layout_v1'")
        if preview is not None:
            assets["war3mapPreview.tga"] = preview
        for name, data in assets.items():
            relative = name.replace("\\", "/")
            target = self.session.extracted_dir / relative
            if not data:
                target.unlink(missing_ok=True)
                self.session.register_imports((), (name,))
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                self.session.register_imports((name,))
                self.session._terrain_changes.add(relative)
            self.session._imports_changed = True
        if loading and self._loading_layout_dirty:
            self.db._db.execute(
                "INSERT OR REPLACE INTO map_config(key,value) VALUES(?,?)",
                ("loading_screen_layout_v1", json.dumps(self._loading_layout, ensure_ascii=False)))
        set_clause = ", ".join(f"{key}=?" for key in updates)
        self.db._db.execute(
            f"UPDATE map_info SET {set_clause} WHERE pk=1", list(updates.values()))
        self.db.commit()

    def _on_ok(self):
        try:
            updates = self._read_values()
            loading = self._prepare_loading(updates)
            if self._lobby_preview:
                updates["flags"] &= ~1
            self._apply(updates, loading, self._lobby_preview)
        except Exception as exc:
            QMessageBox.critical(self, tr("Ошибка"), str(exc))
            return
        self.accept()
