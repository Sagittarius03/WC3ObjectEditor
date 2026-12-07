# map_info_editor.py
"""Редактор свойств карты (w3i): основное, окружение, загрузка, игроки, силы."""
from utils.i18n import tr
import json
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QFormLayout, QLineEdit, QPlainTextEdit,
    QDialogButtonBox, QTableWidget, QTableWidgetItem, QTabWidget,
    QWidget, QMessageBox, QScrollArea, QDoubleSpinBox,
    QGridLayout, QLabel
)
from core.object_db import ObjectDB

class MapInfoEditor(QDialog):
    def __init__(self, db: ObjectDB, parent=None):
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("Свойства карты (w3i)")
        self.resize(950, 750)
        self._info = db.get_map_info()
        self._widgets = {}
        self._json_fields = {"camera_bounds", "unplayable", "fog", "water_tint"}

        tabs = QTabWidget()
        tabs.addTab(self._make_basic_tab(), "Основное")
        tabs.addTab(self._make_env_tab(), "Окружение")
        tabs.addTab(self._make_loading_tab(), "Загрузка и Пролог")
        tabs.addTab(self._make_players_tab(), "Игроки")
        tabs.addTab(self._make_forces_tab(), "Силы")

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._on_ok)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(tabs, 1)
        layout.addWidget(buttons)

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
                if val is not None and str(val).strip() != "":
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

    def _wrap_scroll(self, widget: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(widget)
        return scroll

    def _make_basic_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        self._add_field(form, "name", "Название:")
        self._add_field(form, "author", "Автор:")
        self._add_field(form, "description", "Описание:", is_multiline=True)
        self._add_field(form, "recommended_players", "Рекоменд. игроков:")
        
        form.addRow(QLabel("<hr>"))
        
        self._add_field(form, "format_version", "Формат (version):", is_int=True)
        self._add_field(form, "tileset", "Тайлсет (Tileset):")
        self._add_field(form, "width", "Ширина (Width):", is_int=True)
        self._add_field(form, "height", "Высота (Height):", is_int=True)
        self._add_field(form, "flags", "Флаги (Flags):", is_int=True)
        
        form.addRow(QLabel("<hr>"))
        
        self._add_field(form, "saves", "Сохранений:", is_int=True)
        self._add_field(form, "editor_version", "Версия редактора:", is_int=True)
        self._add_field(form, "game_major", "Game Major:", is_int=True)
        self._add_field(form, "game_minor", "Game Minor:", is_int=True)
        self._add_field(form, "game_patch", "Game Patch:", is_int=True)
        self._add_field(form, "game_build", "Game Build:", is_int=True)
        self._add_field(form, "game_data_set", "Game Data Set:", is_int=True)
        
        return self._wrap_scroll(w)

    def _make_env_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        self._add_field(form, "camera_bounds", "Camera Bounds (JSON):", is_json=True)
        self._add_field(form, "unplayable", "Unplayable (JSON):", is_json=True)
        self._add_field(form, "fog", "Fog (JSON):", is_json=True)
        self._add_field(form, "water_tint", "Water Tint (JSON):", is_json=True)
        
        form.addRow(QLabel("<hr>"))
        
        self._add_field(form, "weather", "Погода (Weather):")
        self._add_field(form, "sound_environment", "Sound Environment:")
        self._add_field(form, "light_environment", "Light Environment:")
        return self._wrap_scroll(w)

    def _make_loading_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        form.addRow(QLabel("<b>Экран загрузки</b>"))
        self._add_field(form, "loading_screen_background", "ID фона:", is_int=True)
        self._add_field(form, "loading_screen_path", "Путь к картинке:")
        self._add_field(form, "loading_screen_text", "Текст:", is_multiline=True)
        self._add_field(form, "loading_screen_title", "Заголовок:")
        self._add_field(form, "loading_screen_subtitle", "Подзаголовок:")
        
        form.addRow(QLabel("<hr><b>Пролог</b>"))
        self._add_field(form, "prologue_path", "Путь к картинке:")
        self._add_field(form, "prologue_text", "Текст:", is_multiline=True)
        self._add_field(form, "prologue_title", "Заголовок:")
        self._add_field(form, "prologue_subtitle", "Подзаголовок:")
        return self._wrap_scroll(w)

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