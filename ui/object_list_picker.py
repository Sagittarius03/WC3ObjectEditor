# object_list_picker.py
"""
object_list_picker.py — обозреватель объектов карты.

Исправления:
  • Поиск теперь включает editor_suffix (через ObjectRow.search_text).
  • Иконки грузятся из кэша игры (~/.cache/wc3_game_icons/), если нет
    локально — с дедупликацией (QPixmap кэшируется по icon_path).
  • Показывает editor_suffix в скобках рядом с именем.
"""
from __future__ import annotations

from utils.i18n import tr
import hashlib
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QTreeWidget, QTreeWidgetItem,
    QLineEdit, QPushButton, QLabel, QDialogButtonBox, QComboBox,
)

from core.object_db import ObjectDB, KIND_LABELS, ObjectRow


#: Роль для хранения search_text (для поиска)
ROLE_SEARCH = Qt.UserRole + 1
ROLE_ICON_PATH = Qt.UserRole + 2


def _try_load_icon(icon_path: str, size: int,
                   work_dir: Path | None,
                   game_cache: Path) -> QPixmap | None:
    """Локальный BLP → кэш игры (без обращения к MPQ)."""
    if not icon_path:
        return None
    from ui.blp_picker import _blp_pixmap

    rel = icon_path.replace("\\", "/")
    # 1) локальный файл в work_dir
    if work_dir:
        for cand in (work_dir / rel, work_dir / rel.lower(),
                     work_dir / Path(rel).name):
            if cand.is_file():
                pm = _blp_pixmap(cand, size)
                if pm:
                    return pm
    # 2) кэш игры (пополняется главным окном через IconCache)
    if game_cache.is_dir():
        base = Path(rel).name
        key = hashlib.sha1(rel.lower().encode("utf-8")).hexdigest()
        for cand in (game_cache / key / base,
                     game_cache / key / base.lower(),
                     game_cache / base, game_cache / base.lower()):
            if cand.is_file():
                pm = _blp_pixmap(cand, size)
                if pm:
                    return pm
    return None


class ObjectListPickerDialog(QDialog):
    def __init__(self, db: ObjectDB, kind: str | None = None,
                 current_value: str = "", work_dir: Path | None = None,
                 parent=None, *, kinds: list[str] | None = None,
                 multi: bool = True, icon_cache=None):
        super().__init__(parent)
        if kinds is None:
            kinds = [kind] if kind else ["unit"]
        self.db = db
        self.kinds = kinds
        self.multi = multi
        self.work_dir = Path(work_dir) if work_dir else None
        self._icon_cache = icon_cache
        self._result = current_value
        self._game_cache = Path.home() / ".cache" / "wc3_game_icons"
        self._pixmap_cache: dict[str, QPixmap | None] = {}
        if self._icon_cache is not None:
            self._icon_cache.signals.loaded.connect(self._on_icon_loaded)

        if multi:
            self.setWindowTitle("Выбор объектов (множественный)")
        else:
            self.setWindowTitle(tr("Выбор объекта"))
        self.resize(900, 720)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText(
            "Поиск по названию / ID / суффиксу...")
        self.search_edit.textChanged.connect(self._apply_filter)

        self.kind_combo: QComboBox | None = None
        if len(kinds) > 1:
            self.kind_combo = QComboBox()
            self.kind_combo.addItem(tr("Все типы"), None)
            for k in kinds:
                self.kind_combo.addItem(tr(KIND_LABELS.get(k, k)), k)
            self.kind_combo.currentIndexChanged.connect(self._populate)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("Объект"), "ID"])
        self.tree.setColumnWidth(0, 480)
        self.tree.itemChanged.connect(self._on_item_changed)
        self.tree.itemDoubleClicked.connect(self._on_double_clicked)
        if not multi:
            self.tree.setSelectionMode(QTreeWidget.SingleSelection)

        self.manual_edit = QLineEdit()
        self.manual_edit.setPlaceholderText(
            "Ввести ID вручную (4 символа) и нажать «+»")
        self.manual_edit.returnPressed.connect(self._manual_add)
        self.manual_add_btn = QPushButton("+")
        self.manual_add_btn.setFixedWidth(32)
        self.manual_add_btn.clicked.connect(self._manual_add)

        self.value_edit = QLineEdit(current_value)
        self.value_edit.setReadOnly(True)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._on_ok)
        buttons.rejected.connect(self.reject)

        top = QHBoxLayout()
        if self.kind_combo is not None:
            top.addWidget(QLabel(tr("Тип:")))
            top.addWidget(self.kind_combo)
        top.addWidget(QLabel(tr("Поиск:")))
        top.addWidget(self.search_edit, 1)

        manual_row = QHBoxLayout()
        manual_row.addWidget(QLabel("Ручной ID:"))
        manual_row.addWidget(self.manual_edit, 1)
        manual_row.addWidget(self.manual_add_btn)

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.tree, 1)
        lay.addLayout(manual_row)
        if multi:
            lay.addWidget(QLabel("Выбранные ID (через запятую):"))
            lay.addWidget(self.value_edit)
        lay.addWidget(buttons)

        self._populate()
        self._initial_checks(current_value)

    # ── иконки ─────────────────────────────────────────────

    def _get_icon(self, icon_path: str) -> QIcon | None:
        if not icon_path:
            return None
        if icon_path in self._pixmap_cache:
            pm = self._pixmap_cache[icon_path]
            return QIcon(pm) if pm else None
        pm = None
        if self._icon_cache is not None:
            icon = self._icon_cache.get(icon_path)
            pixmap = icon.pixmap(24, 24)
            if not pixmap.isNull():
                pm = pixmap
        self._pixmap_cache[icon_path] = pm
        return QIcon(pm) if pm else None

    def _on_icon_loaded(self, key: str, width: int, height: int,
                        rgba: bytes):
        if self._icon_cache is None or not hasattr(self, "tree"):
            return
        self._icon_cache.on_loaded(key, width, height, rgba)
        normalized = key.replace("\\", "/").lower()

        def walk(item: QTreeWidgetItem):
            icon_path = (item.data(0, ROLE_ICON_PATH) or "")
            if icon_path.replace("\\", "/").lower() == normalized:
                item.setIcon(0, self._icon_cache.get(key))
            for i in range(item.childCount()):
                walk(item.child(i))

        for i in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(i))

    # ── сборка дерева ──────────────────────────────────────

    def _populate(self):
        self.tree.blockSignals(True)
        self.tree.clear()
        kind_filter = (self.kind_combo.currentData()
                       if self.kind_combo is not None else None)

        for k in self.kinds:
            if kind_filter is not None and k != kind_filter:
                continue
            objects = self.db.list_standard(k) + self.db.list_custom(k)
            if not objects:
                continue
            if self._icon_cache is not None:
                self._icon_cache.preload(
                    obj.icon_path for obj in objects if obj.icon_path)

            if len(self.kinds) > 1:
                kind_node = QTreeWidgetItem(
                    self.tree, [tr(KIND_LABELS.get(k, k)), ""])
                kind_node.setFlags(
                    kind_node.flags() & ~Qt.ItemIsUserCheckable)
                parent = kind_node
            else:
                parent = self.tree

            groups: dict[str, list[ObjectRow]] = {}
            for o in objects:
                g = o.group_key or "Другое"
                groups.setdefault(g, []).append(o)
            for lst in groups.values():
                lst.sort(key=lambda x: x.display_name.lower())

            self._build_group_tree(parent, "", groups, k)

        if len(self.kinds) > 1:
            self.tree.expandAll()
        else:
            self.tree.expandToDepth(1)
        self.tree.blockSignals(False)
        self._update_value()

    def _build_group_tree(self, parent_item, prefix: str,
                          groups: dict[str, list], kind: str):
        children: set[str] = set()
        for path in groups:
            if prefix == "":
                children.add(path.split("/")[0])
            elif path.startswith(prefix + "/"):
                rest = path[len(prefix) + 1:]
                children.add(rest.split("/")[0])

        for child_name in sorted(children):
            child_path = (f"{prefix}/{child_name}" if prefix
                          else child_name)
            group_node = QTreeWidgetItem(parent_item, [child_name, ""])
            group_node.setFlags(
                group_node.flags() & ~Qt.ItemIsUserCheckable)
            group_node.setData(0, Qt.UserRole, None)

            for obj in groups.get(child_path, []):
                # Показываем editor_suffix в скобках, если есть
                label = obj.display_name
                if obj.editor_suffix and obj.editor_suffix.lower() not in (
                        label.lower()):
                    label = f"{label} [{obj.editor_suffix}]"
                item = QTreeWidgetItem(group_node, [label, obj.object_id])
                if self.multi:
                    item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                    item.setCheckState(0, Qt.Unchecked)
                item.setData(0, Qt.UserRole, obj.object_id)
                item.setData(0, ROLE_SEARCH, obj.search_text)
                item.setData(0, ROLE_ICON_PATH, obj.icon_path)

                icon = self._get_icon(obj.icon_path)
                if icon:
                    item.setIcon(0, icon)

            self._build_group_tree(group_node, child_path, groups, kind)

    # ── взаимодействие ──────────────────────────────────────

    def _apply_filter(self):
        text = self.search_edit.text().strip().lower()

        def walk(item: QTreeWidgetItem) -> bool:
            has_visible_child = False
            for i in range(item.childCount()):
                if walk(item.child(i)):
                    has_visible_child = True
            oid = (item.data(0, Qt.UserRole) or "").lower()
            search = (item.data(0, ROLE_SEARCH) or "").lower()
            name = item.text(0).lower()
            match = (not text or text in name
                     or text in oid or text in search)
            item.setHidden(not (match or has_visible_child))
            return not item.isHidden()

        for i in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(i))

    def _on_item_changed(self, item, col):
        if col == 0:
            self._update_value()

    def _on_double_clicked(self, item, _col):
        oid = item.data(0, Qt.UserRole)
        if not oid:
            return
        if self.multi:
            cur = item.checkState(0)
            item.setCheckState(
                0, Qt.Unchecked if cur == Qt.Checked else Qt.Checked)
        else:
            self._result = oid
            self.accept()

    def _manual_add(self):
        text = self.manual_edit.text().strip()
        if not text:
            return
        found = self._find_and_check(self.tree.invisibleRootItem(), text)
        self.manual_edit.clear()
        if not found and self.multi:
            current = self.value_edit.text().strip()
            ids = [x.strip() for x in current.split(",") if x.strip()]
            if text not in ids:
                ids.append(text)
                self.value_edit.setText(",".join(ids))
        elif not found and not self.multi:
            self._result = text
            self.accept()

    def _find_and_check(self, parent: QTreeWidgetItem, oid: str) -> bool:
        for i in range(parent.childCount()):
            item = parent.child(i)
            child_oid = item.data(0, Qt.UserRole)
            if child_oid == oid:
                if self.multi:
                    item.setCheckState(0, Qt.Checked)
                else:
                    self.tree.setCurrentItem(item)
                return True
            if self._find_and_check(item, oid):
                return True
        return False

    # ── инициализация / результат ──────────────────────────

    def _initial_checks(self, value: str):
        ids = {x.strip().lower() for x in value.split(",") if x.strip()}
        if not ids:
            return
        self.tree.blockSignals(True)
        self._initial_walk(self.tree.invisibleRootItem(), ids)
        self.tree.blockSignals(False)
        self._update_value()

    def _initial_walk(self, parent: QTreeWidgetItem, ids: set[str]):
        for i in range(parent.childCount()):
            item = parent.child(i)
            oid = item.data(0, Qt.UserRole)
            if oid and oid.lower() in ids:
                if self.multi:
                    item.setCheckState(0, Qt.Checked)
                else:
                    self.tree.setCurrentItem(item)
            self._initial_walk(item, ids)

    def _collect_checked(self) -> list[str]:
        result: list[str] = []

        def walk(parent: QTreeWidgetItem):
            for i in range(parent.childCount()):
                item = parent.child(i)
                oid = item.data(0, Qt.UserRole)
                if oid and item.checkState(0) == Qt.Checked:
                    result.append(oid)
                walk(item)

        walk(self.tree.invisibleRootItem())
        return result

    def _update_value(self):
        if not self.multi:
            return
        selected = self._collect_checked()
        current = self.value_edit.text().strip()
        manual = [x.strip() for x in current.split(",") if x.strip()]
        in_tree = set()

        def collect_ids(parent: QTreeWidgetItem):
            for i in range(parent.childCount()):
                item = parent.child(i)
                oid = item.data(0, Qt.UserRole)
                if oid:
                    in_tree.add(oid)
                collect_ids(item)

        collect_ids(self.tree.invisibleRootItem())
        manual = [x for x in manual if x not in in_tree]
        final = selected + manual
        self.value_edit.setText(",".join(final))

    def _on_ok(self):
        if self.multi:
            self._result = self.value_edit.text()
        else:
            cur = self.tree.currentItem()
            oid = cur.data(0, Qt.UserRole) if cur else None
            self._result = oid or self._result
        self.accept()

    def selected(self) -> str:
        return self._result
