# field_editors.py
"""
field_editors.py — фабрика редакторов полей по type_code.

v3: StringListDialog принимает db → пробрасывает в color-picker →
    в диалоге «Вставить переменную...» работает ссылка на объекты.
"""
from __future__ import annotations

from utils.i18n import tr
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QVBoxLayout, QHBoxLayout, QListWidget,
    QListWidgetItem, QPushButton, QCheckBox, QScrollArea, QWidget,
    QLineEdit, QInputDialog, QMessageBox, QLabel, QAbstractItemView,
)

from ui.color_picker import edit_text_with_colors


# ═══════════════════════════════════════════════════════════
#  Fallback эвристика
# ═══════════════════════════════════════════════════════════

_INT_TYPES = {
    "int", "leaderBoard", "teamColor", "deathType", "channelType",
    "attackBits", "difficulty", "version", "versionFlags",
    "attackType", "weaponType", "moveType", "defenseType",
    "regenType", "unitRace", "itemClass", "defenseTypeInt",
}

_REAL_TYPES = {"real", "unreal"}

_ICON_TYPES = {
    "icon", "pathingTexture", "texture", "shadowTexture",
    "uberSplat", "shadowImage",
}

_OBJ_PICKER_TYPES = {
    "unitCode", "abilCode", "itemCode", "upgradeCode", "destructableCode",
    "unitList", "abilList", "techList", "itemList", "upgradeList",
    "buffList", "abilityList", "heroAbilityList",
}

_DROPDOWN_TYPES = {
    "deathType", "attackType", "weaponType", "moveType",
    "defenseType", "armorType", "regenType", "versionFlags",
    "teamColor", "unitRace",
}

_FLAGS_TYPES = {"targetList", "unitClass", "tilesetList"}


def _guess_editor_kind(tc: str) -> str:
    if tc == "bool":
        return "checkbox"
    if tc == "char":
        return "char"
    if tc == "model":
        return "model_picker"
    if tc == "modelList":
        return "model_picker"
    if tc in _ICON_TYPES:
        return "icon_picker"
    if tc == "stringList":
        return "string_list"
    if tc == "intList":
        return "int_list"
    if tc == "unrealList":
        return "real_list"
    if tc in _OBJ_PICKER_TYPES:
        return "object_picker"
    if tc in _FLAGS_TYPES:
        return "flags"
    if tc in _DROPDOWN_TYPES:
        return "dropdown"
    if tc in _REAL_TYPES:
        return "real_spin"
    if tc in _INT_TYPES:
        return "int_spin"
    return "text"


# ═══════════════════════════════════════════════════════════
#  Настройка стандартных спинбоксов
# ═══════════════════════════════════════════════════════════

def configure_int_spin(w, meta) -> None:
    lo, hi = -2147483648, 2147483647
    if meta is not None and meta.min_val is not None:
        try:
            lo = int(meta.min_val)
        except (TypeError, ValueError):
            pass
    if meta is not None and meta.max_val is not None:
        try:
            hi = int(meta.max_val)
        except (TypeError, ValueError):
            pass
    if lo > hi:
        lo, hi = -2147483648, 2147483647
    w.setRange(lo, hi)


def configure_real_spin(w, meta, is_unreal: bool = False) -> None:
    lo = 0.0 if is_unreal else -1e9
    hi = 1e9
    if meta is not None and meta.min_val is not None:
        try:
            lo = float(meta.min_val)
        except (TypeError, ValueError):
            pass
    if meta is not None and meta.max_val is not None:
        try:
            hi = float(meta.max_val)
        except (TypeError, ValueError):
            pass
    if lo > hi:
        lo = 0.0 if is_unreal else -1e9
        hi = 1e9
    if is_unreal and lo < 0.0:
        lo = 0.0
    w.setRange(lo, hi)
    w.setDecimals(4)


def populate_choices(combo, db, kind: str, field_id: str) -> None:
    combo.clear()
    for val, lbl in db.get_field_choices(kind, field_id):
        combo.addItem(lbl if lbl != val else (val or tr("(пусто)")), val)


# ═══════════════════════════════════════════════════════════
#  DropdownPickerDialog
# ═══════════════════════════════════════════════════════════

class DropdownPickerDialog(QDialog):
    def __init__(self, choices: list[tuple[str, str]],
                 current_value: str, title: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title or "Выбор значения")
        self.resize(480, 520)
        self._result = current_value

        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("Поиск...")
        self.filter_edit.textChanged.connect(self._apply_filter)

        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda _: self._on_ok())

        for val, lbl in choices:
            display = lbl if lbl else (val if val else tr("(пусто)"))
            item = QListWidgetItem(display)
            item.setData(Qt.UserRole, val)
            self.list.addItem(item)
            if val == current_value:
                item.setSelected(True)

        if not self.list.selectedItems() and self.list.count() > 0:
            self.list.setCurrentRow(0)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._on_ok)
        buttons.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"Поле: <b>{title}</b>"))
        lay.addWidget(self.filter_edit)
        lay.addWidget(self.list, 1)
        lay.addWidget(buttons)

    def _apply_filter(self, text: str):
        text = text.strip().lower()
        for i in range(self.list.count()):
            item = self.list.item(i)
            label = item.text().lower()
            val = (item.data(Qt.UserRole) or "").lower()
            match = (not text) or (text in label) or (text in val)
            item.setHidden(not match)

    def _on_ok(self):
        cur = self.list.currentItem()
        if cur is None:
            self.reject()
            return
        self._result = cur.data(Qt.UserRole) or ""
        self.accept()

    def value(self) -> str:
        return self._result


# ═══════════════════════════════════════════════════════════
#  FlagsPopupDialog
# ═══════════════════════════════════════════════════════════

class FlagsPopupDialog(QDialog):
    def __init__(self, choices: list[tuple[str, str]],
                 current_value: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Выбор значений")
        self.resize(420, 560)
        self._choices = list(choices)
        current = {x.strip() for x in (current_value or "").split(",")
                   if x.strip()}

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        vbox = QVBoxLayout(content)
        self._checks: dict[str, QCheckBox] = {}
        for val, lbl in self._choices:
            display = lbl if lbl else val
            cb = QCheckBox(display)
            cb.setChecked(val in current)
            vbox.addWidget(cb)
            self._checks[val] = cb
        vbox.addStretch(1)
        scroll.setWidget(content)

        sel_all = QPushButton("Выбрать все")
        sel_none = QPushButton(tr("Сбросить"))
        sel_all.clicked.connect(self._select_all)
        sel_none.clicked.connect(self._select_none)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        row = QHBoxLayout()
        row.addWidget(sel_all)
        row.addWidget(sel_none)
        row.addStretch(1)

        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Отметьте значения:"))
        lay.addWidget(scroll, 1)
        lay.addLayout(row)
        lay.addWidget(buttons)

    def _select_all(self):
        for cb in self._checks.values():
            cb.setChecked(True)

    def _select_none(self):
        for cb in self._checks.values():
            cb.setChecked(False)

    def value(self) -> str:
        return ",".join(v for v, cb in self._checks.items() if cb.isChecked())


# ═══════════════════════════════════════════════════════════
#  StringListDialog
# ═══════════════════════════════════════════════════════════

class StringListDialog(QDialog):
    def __init__(self, items: list[str], mode: str = "string_list",
                 work_dir: Path | None = None, parent=None,
                 db=None, kind: str | None = None):
        super().__init__(parent)
        self.setWindowTitle({
            "string_list": "Редактор списка строк",
            "int_list": "Редактор списка целых",
            "real_list": "Редактор списка вещественных",
        }.get(mode, "Редактор списка"))
        self.resize(640, 520)
        self._mode = mode
        self._work_dir = Path(work_dir) if work_dir else None
        self._db = db
        self._kind = kind
        self._items = list(items)

        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.itemDoubleClicked.connect(lambda _it: self._edit_current())

        add_btn = QPushButton("+")
        rem_btn = QPushButton("−")
        up_btn = QPushButton("↑")
        down_btn = QPushButton("↓")
        edit_btn = QPushButton("Изменить...")
        add_btn.setFixedWidth(36)
        rem_btn.setFixedWidth(36)
        up_btn.setFixedWidth(36)
        down_btn.setFixedWidth(36)

        add_btn.clicked.connect(self._add)
        rem_btn.clicked.connect(self._remove)
        up_btn.clicked.connect(lambda: self._move(-1))
        down_btn.clicked.connect(lambda: self._move(1))
        edit_btn.clicked.connect(self._edit_current)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        top_row = QHBoxLayout()
        top_row.addWidget(add_btn)
        top_row.addWidget(rem_btn)
        top_row.addWidget(up_btn)
        top_row.addWidget(down_btn)
        top_row.addWidget(edit_btn)
        top_row.addStretch(1)

        hint = QLabel({
            "string_list": "Двойной клик — редактировать + цвет + переменные.",
            "int_list": "Целые числа.",
            "real_list": "Вещественные числа.",
        }.get(mode, ""))
        hint.setStyleSheet("color:#888; font-size:11px;")

        lay = QVBoxLayout(self)
        lay.addWidget(hint)
        lay.addWidget(self.list, 1)
        lay.addLayout(top_row)
        lay.addWidget(buttons)

        self._refresh()

    def _refresh(self):
        self.list.clear()
        for it in self._items:
            self.list.addItem(it)

    def _add(self):
        new, ok = self._edit_value("")
        if ok:
            self._items.append(new)
            self._refresh()
            self.list.setCurrentRow(len(self._items) - 1)

    def _remove(self):
        i = self.list.currentRow()
        if 0 <= i < len(self._items):
            del self._items[i]
            self._refresh()
            if self._items:
                self.list.setCurrentRow(min(i, len(self._items) - 1))

    def _move(self, delta: int):
        i = self.list.currentRow()
        j = i + delta
        if 0 <= i < len(self._items) and 0 <= j < len(self._items):
            self._items[i], self._items[j] = self._items[j], self._items[i]
            self._refresh()
            self.list.setCurrentRow(j)

    def _edit_current(self):
        i = self.list.currentRow()
        if 0 <= i < len(self._items):
            new, ok = self._edit_value(self._items[i])
            if ok:
                self._items[i] = new
                self._refresh()
                self.list.setCurrentRow(i)

    def _edit_value(self, current: str) -> tuple[str, bool]:
        if self._mode == "string_list":
            new = edit_text_with_colors(
                self, current or "",
                db=self._db, work_dir=self._work_dir, kind=self._kind)
            if new is None:
                return current, False
            return new, True
        if self._mode == "int_list":
            try:
                init = int(current or 0)
            except (TypeError, ValueError):
                init = 0
            v, ok = QInputDialog.getInt(
                self, "Целое", tr("Значение:"),
                init, -2147483648, 2147483647)
            return (str(v), ok)
        if self._mode == "real_list":
            try:
                init = float(current or 0.0)
            except (TypeError, ValueError):
                init = 0.0
            v, ok = QInputDialog.getDouble(
                self, "Вещественное", tr("Значение:"),
                init, -1e9, 1e9, 4)
            return (str(v), ok)
        v, ok = QInputDialog.getText(
            self, tr("Значение"), tr("Значение:"), text=current or "")
        return (v, ok)

    def value(self) -> str:
        return ",".join(self._items)


__all__ = [
    "_guess_editor_kind",
    "configure_int_spin",
    "configure_real_spin",
    "populate_choices",
    "DropdownPickerDialog",
    "FlagsPopupDialog",
    "StringListDialog",
]