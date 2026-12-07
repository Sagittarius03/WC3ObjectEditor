# field_filter.py
"""Продвинутый фильтр: условия (kind + field + op + value)."""
from utils.i18n import tr
from dataclasses import dataclass
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTableWidget, QTableWidgetItem,
    QPushButton, QComboBox, QLineEdit, QDialog, QDialogButtonBox,
    QLabel, QFormLayout, QMessageBox,
)

from core.object_db import ObjectDB, FieldMeta, KIND_LABELS


STRING_OPS = ["contains", "not_contains", "equals", "starts", "ends"]
NUMERIC_OPS = ["=", "!=", "<", "<=", ">", ">="]
BOOL_OPS = ["=", "!="]
RAWCODE_OPS = ["=", "!="]
LIST_OPS = ["has_member", "not_has_member"]

OP_LABELS = {
    "contains": tr("содержит"), "not_contains": tr("не содержит"),
    "equals": tr("равно"), "starts": tr("начинается"), "ends": tr("заканчивается"),
    "=": "=", "!=": "≠", "<": "<", "<=": "≤", ">": ">", ">=": "≥",
    "has_member": tr("содержит член"), "not_has_member": tr("не содержит член"),
}


SPECIAL_FIELDS = [
    ("__object_id", tr("ID объекта")),
    ("__display_name", tr("Название")),
    ("__editor_suffix", tr("Суффикс редактора")),
    ("__folder_path", tr("Папка")),
]


@dataclass
class FilterCondition:
    kind: str
    field_id: str
    op: str
    value: object

    def label(self) -> str:
        return f"{self.field_id} {OP_LABELS.get(self.op, self.op)} {self.value!r}"


def classify(meta: FieldMeta | None, field_id: str) -> str:
    if field_id.startswith("__"):
        return "special"
    if meta is None:
        return "string"
    tc = meta.type_code or ""
    if tc == "bool":
        return "bool"
    if tc in ("int", "real", "unreal"):
        return "num"
    if tc in ("unitCode", "abilCode", "itemCode", "upgradeCode",
              "destructableCode", "code"):
        return "rawcode"
    if tc in ("stringList", "unitList"):
        return "list"
    return "string"


class AddConditionDialog(QDialog):
    def __init__(self, db: ObjectDB, kind: str, parent=None,
                 condition: FilterCondition | None = None):
        super().__init__(parent)
        self.setWindowTitle(
            f"Редактировать условие ({tr(KIND_LABELS.get(kind, kind))})"
            if condition is not None
            else f"Условие ({tr(KIND_LABELS.get(kind, kind))})")
        self._db = db
        self._kind = kind
        self._result: FilterCondition | None = None

        self.field_combo = QComboBox()
        for key, label in SPECIAL_FIELDS:
            self.field_combo.addItem(f"[{label}]", key)
        for m in db.list_metadata(kind):
            self.field_combo.addItem(
                f"{m.field_id} — {m.display_name}", m.field_id)
        self.field_combo.currentIndexChanged.connect(self._on_field_changed)

        self.op_combo = QComboBox()
        self.value_edit = QLineEdit()

        form = QFormLayout()
        form.addRow(tr("Поле:"), self.field_combo)
        form.addRow(tr("Оператор:"), self.op_combo)
        form.addRow(tr("Значение:"), self.value_edit)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._on_ok)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)
        self._on_field_changed()

        # ── предзаполнение при редактировании ──
        if condition is not None:
            idx = self.field_combo.findData(condition.field_id)
            if idx >= 0:
                self.field_combo.setCurrentIndex(idx)
            op_idx = self.op_combo.findData(condition.op)
            if op_idx >= 0:
                self.op_combo.setCurrentIndex(op_idx)
            if condition.value is not None:
                self.value_edit.setText(str(condition.value))
            self._result = condition

    def _on_field_changed(self) -> None:
        fid = self.field_combo.currentData()
        meta = self._db.get_metadata(self._kind, fid) if fid else None
        self._type = classify(meta, fid)
        self.op_combo.clear()
        ops = {
            "special": STRING_OPS, "num": NUMERIC_OPS,
            "bool": BOOL_OPS, "rawcode": RAWCODE_OPS,
            "list": LIST_OPS, "string": STRING_OPS,
        }[self._type]
        for op in ops:
            self.op_combo.addItem(OP_LABELS.get(op, op), op)

    def _on_ok(self) -> None:
        fid = self.field_combo.currentData()
        if not fid:
            self.reject(); return
        op = self.op_combo.currentData()
        raw = self.value_edit.text().strip()
        value: object = raw
        if self._type == "num":
            try:
                value = float(raw)
            except ValueError:
                QMessageBox.warning(self, tr("Ошибка"), tr("Ожидается число"))
                return
        elif self._type == "bool":
            value = raw.lower() in ("1", "true", "yes", "y", "on")
        self._result = FilterCondition(
            kind=self._kind, field_id=fid, op=op, value=value)
        self.accept()

    def condition(self) -> FilterCondition | None:
        return self._result


class FieldFilterWidget(QWidget):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._db: ObjectDB | None = None
        self._kind: str | None = None
        self._conditions: list[FilterCondition] = []
        self._logic = "and"

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(
            [tr("Тип"), tr("Поле"), tr("Оператор"), tr("Значение")])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.doubleClicked.connect(lambda _idx: self._edit())

        self.logic_combo = QComboBox()
        self.logic_combo.addItem(tr("И (AND)"), "and")
        self.logic_combo.addItem(tr("ИЛИ (OR)"), "or")
        self.logic_combo.currentIndexChanged.connect(self._on_logic)

        self.add_btn = QPushButton(tr("+ Условие"))
        self.edit_btn = QPushButton(tr("✎ Изменить"))
        self.remove_btn = QPushButton(tr("− Удалить"))
        self.clear_btn = QPushButton(tr("Сбросить"))

        top = QHBoxLayout()
        top.addWidget(QLabel(tr("Логика:")))
        top.addWidget(self.logic_combo)
        top.addStretch(1)
        top.addWidget(self.add_btn)
        top.addWidget(self.edit_btn)
        top.addWidget(self.remove_btn)
        top.addWidget(self.clear_btn)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(top)
        layout.addWidget(self.table, 1)

        self.add_btn.clicked.connect(self._add)
        self.edit_btn.clicked.connect(self._edit)
        self.remove_btn.clicked.connect(self._remove)
        self.clear_btn.clicked.connect(self._clear)
        self._update_buttons()

    def set_db(self, db: ObjectDB | None) -> None:
        self._db = db
        if db is None:
            self._conditions.clear()
            self._refresh()

    def set_kind(self, kind: str | None) -> None:
        self._kind = kind

    def logic(self) -> str:
        return self._logic

    def conditions(self) -> list[FilterCondition]:
        return list(self._conditions)

    def add_condition(self, cond: FilterCondition) -> None:
        self._conditions.append(cond)
        self._refresh()
        self.changed.emit()

    def _update_buttons(self) -> None:
        has = bool(self._conditions)
        self.edit_btn.setEnabled(has)
        self.remove_btn.setEnabled(has)
        self.clear_btn.setEnabled(has)

    def _refresh(self) -> None:
        self.table.setRowCount(len(self._conditions))
        for i, c in enumerate(self._conditions):
            self.table.setItem(i, 0, QTableWidgetItem(
                tr(KIND_LABELS.get(c.kind, c.kind))))
            self.table.setItem(i, 1, QTableWidgetItem(c.field_id))
            self.table.setItem(i, 2, QTableWidgetItem(
                OP_LABELS.get(c.op, c.op)))
            self.table.setItem(i, 3, QTableWidgetItem(str(c.value)))
        self.table.resizeColumnsToContents()
        self._update_buttons()

    def _add(self) -> None:
        if self._db is None or self._kind is None:
            QMessageBox.information(
                self, tr("Фильтр"), tr("Сначала выберите тип объекта."))
            return
        dlg = AddConditionDialog(self._db, self._kind, self)
        if dlg.exec() == QDialog.Accepted:
            cond = dlg.condition()
            if cond:
                self.add_condition(cond)

    def _edit(self) -> None:
        if self._db is None:
            return
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        if not rows:
            r = self.table.currentRow()
            if r < 0:
                QMessageBox.information(
                    self, tr("Фильтр"),
                    tr("Выберите условие для редактирования."))
                return
            rows = [r]
        if len(rows) != 1:
            QMessageBox.information(
                self, tr("Фильтр"),
                tr("Для редактирования выберите только одно условие."))
            return
        r = rows[0]
        if r < 0 or r >= len(self._conditions):
            return
        cond = self._conditions[r]
        dlg = AddConditionDialog(
            self._db, cond.kind, self, condition=cond)
        if dlg.exec() == QDialog.Accepted:
            new_cond = dlg.condition()
            if new_cond is not None:
                self._conditions[r] = new_cond
                self._refresh()
                self.changed.emit()
                if r < self.table.rowCount():
                    self.table.selectRow(r)

    def _remove(self) -> None:
        rows = sorted({i.row() for i in self.table.selectedIndexes()},
                      reverse=True)
        for r in rows:
            if 0 <= r < len(self._conditions):
                del self._conditions[r]
        if rows:
            self._refresh()
            self.changed.emit()

    def _clear(self) -> None:
        if not self._conditions:
            return
        self._conditions.clear()
        self._refresh()
        self.changed.emit()

    def _on_logic(self) -> None:
        self._logic = self.logic_combo.currentData() or "and"
        if self._conditions:
            self.changed.emit()


def matches(cond: FilterCondition, field_value) -> bool:
    op = cond.op
    val = cond.value
    if op in ("contains", "not_contains", "equals", "starts", "ends"):
        s = "" if field_value is None else str(field_value).lower()
        n = str(val).lower()
        return {
            "contains": n in s, "not_contains": n not in s,
            "equals": s == n, "starts": s.startswith(n),
            "ends": s.endswith(n),
        }[op]
    if op in ("=", "!=", "<", "<=", ">", ">="):
        try:
            f = float(field_value) if field_value is not None else None
        except (TypeError, ValueError):
            return False
        if f is None:
            return False
        v = float(val)
        return {"=": f == v, "!=": f != v, "<": f < v,
                "<=": f <= v, ">": f > v, ">=": f >= v}[op]
    if op in ("has_member", "not_has_member"):
        s = "" if field_value is None else str(field_value)
        members = {x.strip().lower() for x in s.split(",")}
        n = str(val).strip().lower()
        r = n in members
        return r if op == "has_member" else not r
    return True
