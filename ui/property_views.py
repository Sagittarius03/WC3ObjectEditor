"""Property views over the same editable field model and search proxy."""
from __future__ import annotations

from collections import Counter
from math import isfinite
import sys

from PySide6.QtCore import QModelIndex, QSize, Qt, QSignalBlocker, QTimer
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import (
    QColorDialog, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
    QLabel, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSizePolicy,
    QSpinBox, QSplitter, QTabBar, QToolButton, QVBoxLayout, QWidget,
)

from core.object_db import ICON_FIELDS
from ui.field_editors import configure_int_spin, configure_real_spin
from ui.model_preview import ModelPreview
from utils.i18n import tr


VIEWS = {"standard": "Стандарт", "tabs": "Вкладки", "rpg": "RPG"}
CATEGORIES = {
    "": "Все", "combat": "Бой", "art": "Графика", "stats": "Характеристики",
    "abil": "Способности", "move": "Движение", "path": "Проходимость",
    "tech": "Дерево технологий", "data": "Данные", "text": "Текст",
    "sound": "Звук", "faction": "Фракция", "editor": "Редактор", "other": "Прочее",
}
SCALES = {"unit": "usca", "item": "isca", "doodad": "ddes"}
TINTS = {"unit": "ucl", "item": "icl", "destructable": "bvc", "doodad": "dvc"}
MODELS = {"unit": "umdl", "item": "ifil", "destructable": "bfil",
          "doodad": "dfil", "ability": "atat", "buff": "ftat"}


def category(field):
    code = field.meta.category if field.meta else ""
    return {"movement": "move", "pathing": "path"}.get(code, code or "other")


def field_rows(model):
    for node in model._root.children:
        for child in node.children if node.is_group else (node,):
            if child.fv:
                yield child.fv


class PropertyViews(QWidget):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.mode = "standard"
        self.selected = ""
        self.card = None
        self.model = owner.field_model
        self.proxy = owner.field_proxy
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setAccessibleName(tr("Категории свойств"))
        self.tabs.currentChanged.connect(self.choose)
        layout.addWidget(self.tabs)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        layout.addLayout(body, 1)
        self.categories = QListWidget()
        self.categories.setAccessibleName(self.tabs.accessibleName())
        self.categories.setObjectName("propertyCategories")
        self.categories.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.categories.setStyleSheet("""
            QListWidget#propertyCategories {border: none; padding: 4px 0;}
            QListWidget#propertyCategories::item {padding: 10px 8px; border-left: 3px solid transparent;}
            QListWidget#propertyCategories::item:selected {background: #213851; color: #ffffff; border-left-color: #e1ad58;}
        """)
        self.categories.currentRowChanged.connect(self.choose)
        body.addWidget(self.categories)
        self.split = QSplitter(Qt.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.split.addWidget(owner.field_table)
        body.addWidget(self.split, 1)
        self.model.modelReset.connect(self.refresh)
        self.model.dataChanged.connect(self.updated)
        self.set_mode(owner.settings.value("property_view", "standard", type=str), persist=False)

    def set_mode(self, mode, *, persist=True):
        self.mode = mode if mode in VIEWS else "standard"
        self.proxy.compact_ids = self.mode == "rpg"
        self.owner.property_actions[self.mode].setChecked(True)
        if persist:
            self.owner.settings.setValue("property_view", self.mode)
        if self.mode == "rpg" and self.card is None:
            self.card = CharacterPreview(self.owner)
            self.split.insertWidget(0, self.card)
            self.split.setSizes([460, 550])
        if self.card and self.mode != "rpg":
            self.card.clear()
        self.refresh()
        self.resize_columns()

    def resize_columns(self):
        header = self.owner.field_table.header()
        header.setSectionResizeMode(0, QHeaderView.Fixed)
        header.resizeSection(0, 24)
        for col, size in ((1, 78), (2, 184)):
            if self.mode == "rpg":
                header.setSectionResizeMode(col, QHeaderView.Interactive)
                header.resizeSection(col, size)
            else:
                header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.Stretch)

    def refresh(self):
        have_object = bool(self.model._oid)
        self.tabs.setVisible(have_object and self.mode == "tabs")
        self.categories.setVisible(have_object and self.mode == "rpg")
        if self.card:
            self.card.setVisible(have_object and self.mode == "rpg")
            if not have_object:
                self.card.clear()
        if self.mode == "standard" or not have_object:
            self.proxy.set_category("")
            return
        fields = list(field_rows(self.model))
        counts = Counter(category(field) for field in fields)
        codes = [""] + sorted(counts, key=lambda k: list(CATEGORIES).index(k) if k in CATEGORIES else 999)
        if self.selected not in codes:
            self.selected = ""
        with QSignalBlocker(self.tabs), QSignalBlocker(self.categories):
            if codes != [self.tabs.tabData(i) for i in range(self.tabs.count())]:
                while self.tabs.count():
                    self.tabs.removeTab(0)
                self.categories.clear()
                width = 120
                for key in codes:
                    name = tr(CATEGORIES.get(key, key))
                    index = self.tabs.addTab(name)
                    self.tabs.setTabData(index, key)
                    QListWidgetItem(name, self.categories)
                    width = max(width, self.categories.fontMetrics().horizontalAdvance(name) + 40)
                self.categories.setFixedWidth(width)
            for index, key in enumerate(codes):
                name = self.tabs.tabText(index)
                tip = f"{name} · {counts[key] if key else len(fields)}"
                self.tabs.setTabToolTip(index, tip)
                self.categories.item(index).setToolTip(tip)
        self.choose(codes.index(self.selected))
        if self.mode == "rpg":
            self.card.bind(self.model._kind, self.model._oid, fields)

    def choose(self, index):
        if index < 0:
            return
        self.selected = self.tabs.tabData(index) or ""
        with QSignalBlocker(self.tabs), QSignalBlocker(self.categories):
            self.categories.setCurrentRow(index)
            self.tabs.setCurrentIndex(index)
        if self.proxy.set_category(self.selected):
            self.owner.field_table.expandAll()
            self.owner.field_table.scrollToTop()

    def updated(self, first, *_):
        if self.mode == "rpg" and self.card and first.column() == 3:
            field = first.data(Qt.UserRole)
            if field:
                self.card.field_changed(field)


class CharacterPreview(QFrame):
    """Quick edits share FieldValue instances with the ordinary tree delegate."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.preview = self.asset_key = self.model_key = None
        self.fields = {}
        self.kind = self.oid = ""
        self.load_timer = QTimer(self, singleShot=True, interval=80)
        self.load_timer.timeout.connect(self.load_model)
        self.setObjectName("characterCard")
        self.setStyleSheet("""
            QFrame#characterCard {background: #141a25; border: 1px solid #303944;}
            QLabel#characterName {color: #f0d29a; font-weight: bold; font-size: 17px;}
            QLabel#characterId {color: #aabbd0;}
            QToolButton#portrait {border: 1px solid #b28a49; border-radius: 5px; background: #0d1118;}
            QToolButton#portrait:hover {border: 2px solid #ffd477;}
        """)
        self.setMinimumWidth(330)
        self.layout_main = QVBoxLayout(self)
        self.layout_main.setContentsMargins(10, 10, 10, 10)
        self.layout_main.setSpacing(8)
        header = QHBoxLayout()
        self.layout_main.addLayout(header)
        self.no_model = QLabel()
        self.no_model.setAlignment(Qt.AlignCenter)
        self.no_model.hide()
        self.layout_main.addWidget(self.no_model, 1)
        self.icon = QToolButton()
        self.icon.setObjectName("portrait")
        self.icon.setFixedSize(54, 54)
        self.icon.setIconSize(QSize(48, 48))
        self.icon.setToolTip(tr("Изменить иконку"))
        self.icon.clicked.connect(lambda: self.pick(self.icon_field))
        header.addWidget(self.icon)
        labels = QVBoxLayout()
        self.name = QLabel()
        self.name.setObjectName("characterName")
        self.name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.name.setTextFormat(Qt.PlainText)
        self.code = QLabel()
        self.code.setObjectName("characterId")
        labels.addWidget(self.name)
        labels.addWidget(self.code)
        header.addLayout(labels, 1)
        self.model_button = QPushButton(tr("Модель…"))
        self.model_button.clicked.connect(lambda: self.pick(self.model_field))
        header.addWidget(self.model_button)
        self.controls = QWidget()
        self.grid = QGridLayout(self.controls)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(5)
        self.layout_main.addWidget(self.controls)
        self.spins = {}
        self.control_keys = None
        self.color = QPushButton()
        self.color.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.color.setToolTip(tr("Цвет модели"))
        self.color.clicked.connect(self.pick_color)
        self.icon_field = self.model_field = self.scale_field = None
        self.rgb_fields = []

    def clear(self):
        self.load_timer.stop()
        self.fields = {}
        self.kind = self.oid = ""
        self.model_key = None
        if self.preview:
            self.preview.clear()

    def bind(self, kind, oid, fields):
        if (kind, oid) != (self.kind, self.oid):
            self.name.clear()
            # ModelPreview.load already cancels the previous generation. Keep
            # its WebEngine surface alive through rapid selection changes.
        self.kind, self.oid = kind, oid
        self.fields = {}
        for field in fields:
            self.fields.setdefault(field.field_id, field)
        self.icon_field = next((self.fields[key] for key in ICON_FIELDS.get(kind, ())
                                if key in self.fields), None)
        self.model_field = self.fields.get(MODELS.get(kind))
        if self.model_field is None:
            self.model_field = next((f for f in fields if f.meta and f.meta.is_model), None)
        self.scale_field = self.fields.get(SCALES.get(kind))
        self.rgb_fields = [self.fields.get(TINTS.get(kind, "") + c) for c in "rgb"]
        self.icon.setEnabled(self.icon_field is not None)
        self.icon.setToolTip(tr("Изменить иконку") if self.icon_field else tr("У объекта нет иконки"))
        self.model_button.setVisible(self.model_field is not None)
        self.refresh_icon()
        self.code.setText(oid)
        self.rebuild_controls()
        self.load_timer.start()

    def load_model(self):
        host = self.owner
        if not self.oid or host.db is None:
            return
        obj = host.db.get_object(self.kind, self.oid)
        if obj is None:
            self.clear()
            return
        self.name.setText(obj.display_name)
        self.name.setToolTip(obj.display_name)
        root = host.session.extracted_dir if host.session else None
        sources = (root, tuple(host._asset_archives() if hasattr(host,"_asset_archives") else host.app_settings.discovered_game_mpqs()))
        if self.asset_key != sources:
            if self.preview:
                self.preview.clear()
                self.preview.hide()
                self.preview.deleteLater()
            self.preview = ModelPreview(*sources, parent=self, embedded=True)
            if sys.platform == "win32":
                # The first WebEngine frame switches its backing surface to
                # Direct3D. Isolate that switch so Qt keeps the main HWND.
                self.preview.setAttribute(Qt.WA_DontCreateNativeAncestors)
                self.preview.setAttribute(Qt.WA_NativeWindow)
            self.layout_main.insertWidget(1, self.preview, 1)
            self.asset_key = sources
            self.model_key = None
        path = host.db.preview_model_paths([obj]).get((self.kind, self.oid), "")
        self.no_model.setVisible(not path)
        self.preview.setVisible(bool(path))
        animation = str(host.db.effective_value("unit", self.oid, "uani") or "") if self.kind == "unit" else ""
        key = (self.kind, self.oid, path, animation, getattr(host.session, "_asset_revision", 0))
        if self.model_key != key:
            self.model_key = key
            self.preview.load(path, animation=animation)
            if not path:
                self.refresh_icon()
        self.update_appearance()

    def refresh_icon(self):
        if self.oid and self.icon_field and self.owner.icons:
            path = str(self.icon_field.value or "").split(",")[0].strip()
            self.icon.setIcon(self.owner.icons.get(path))
        else:
            self.icon.setIcon(QIcon())
        self.icon.setText(("+" if self.icon_field else "·") if self.icon.icon().isNull() else "")
        if not self.no_model.isHidden():
            if self.icon.icon().isNull():
                self.no_model.setText(tr("У объекта нет модели"))
            else:
                self.no_model.setPixmap(self.icon.icon().pixmap(128, 128))
            self.no_model.setToolTip(tr("У объекта нет модели"))

    def pick(self, field):
        if field and field.meta and self.owner.db:
            self.owner._edit_object_field(self.kind, self.oid, field, self.owner.field_table,
                                          QModelIndex(), self, self.owner.apply_field_edit)

    def rebuild_controls(self):
        quick = [(self.scale_field, "Масштаб")]
        if self.kind == "unit":
            quick.extend((self.fields.get(key), label) for key, label in (
                ("ua1b", "Атака"), ("ua1r", "Дальность"), ("uhpm", "Здоровье"), ("udef", "Защита")))
        keys = (bool(all(self.rgb_fields)), tuple(f.field_id for f, _ in quick if f))
        if self.control_keys == keys:
            for field, _ in quick:
                if field:
                    box = self.spins[field.field_id]
                    with QSignalBlocker(box):
                        configure = configure_real_spin if field is self.scale_field else configure_int_spin
                        configure(box, field.meta)
                        self.set_value(field)
            self.update_appearance()
            return
        self.control_keys = keys
        while self.grid.count():
            widget = self.grid.takeAt(0).widget()
            widget.hide()
            if widget is not self.color:
                widget.deleteLater()
        self.spins.clear()
        self.color.hide()
        row = 0

        def add(label, control):
            nonlocal row
            caption = QLabel(tr(label))
            caption.setBuddy(control)
            control.setAccessibleName(tr(label))
            col = (row % 2) * 2
            self.grid.addWidget(caption, row // 2, col)
            self.grid.addWidget(control, row // 2, col + 1)
            control.show()
            row += 1

        if all(self.rgb_fields):
            add("Цвет", self.color)
        for field, label in quick:
            if not field:
                continue
            if field is self.scale_field:
                box = QDoubleSpinBox()
                configure_real_spin(box, field.meta)
                box.setSingleStep(.05)
            else:
                box = QSpinBox()
                configure_int_spin(box, field.meta)
            box.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            box.setMinimumWidth(76)
            box.setKeyboardTracking(False)
            box.setToolTip(f"{field.meta.display_name if field.meta else label} ({field.field_id})")
            self.spins[field.field_id] = box
            self.set_value(field)
            box.valueChanged.connect(lambda v, key=field.field_id, source=box: self.commit_current(key, source, v))
            add(label, box)
        self.controls.setVisible(row > 0)
        self.update_appearance()

    def commit_current(self, key, source, value):
        field = self.fields.get(key)
        if field is not None and source is self.spins.get(key):
            self.commit(field, value)

    def set_value(self, field):
        box = self.spins.get(field.field_id)
        if box:
            with QSignalBlocker(box):
                value = self.number(field, 0)
                box.setValue(value if isinstance(box, QDoubleSpinBox) else int(value))

    @staticmethod
    def number(field, fallback):
        try:
            value = float(field.value)
            return value if isfinite(value) else fallback
        except (TypeError, ValueError, AttributeError):
            return fallback

    def commit(self, field, value):
        if self.fields.get(field.field_id) is not field:
            return
        try:
            if self.owner.apply_field_edit(self.kind, self.oid, field, value, field.meta):
                return
        except (ValueError, RuntimeError) as error:
            QMessageBox.warning(self, tr("Ошибка редактирования"), str(error))
        self.set_value(field)

    def field_changed(self, field):
        if self.fields.get(field.field_id) is not field:
            return
        self.set_value(field)
        if field is self.icon_field:
            self.refresh_icon()
        if field is self.scale_field or any(field is f for f in self.rgb_fields):
            self.update_appearance()
        if field is self.model_field or field.field_id in ("uani", "unam") or (field.meta and field.meta.is_model):
            self.load_timer.start()

    def update_appearance(self, color=None):
        if color is None:
            color = QColor(*(max(0, min(255, int(self.number(f, 255)))) for f in self.rgb_fields))
        self.color.setText(color.name().upper())
        text = "#10141b" if color.lightness() > 135 else "#ffffff"
        self.color.setStyleSheet(f"background-color: {color.name()}; color: {text}; border: 1px solid #667381;")
        if self.preview:
            self.preview.set_appearance(self.number(self.scale_field, 1), color.getRgb()[:3])
        return color

    def pick_color(self):
        color = self.update_appearance()
        dialog = QColorDialog(color, self)
        dialog.setWindowTitle(tr("Цвет модели"))
        dialog.setOption(QColorDialog.DontUseNativeDialog)
        dialog.currentColorChanged.connect(self.update_appearance)
        if dialog.exec():
            with self.owner.undo.group(tr("Цвет модели")):
                for field, value in zip(self.rgb_fields, dialog.selectedColor().getRgb()):
                    if value != self.number(field, 255):
                        self.commit(field, value)
        dialog.deleteLater()
        self.update_appearance()
