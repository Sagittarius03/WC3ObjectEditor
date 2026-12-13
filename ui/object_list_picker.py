# object_list_picker.py
"""
object_list_picker.py — обозреватель объектов карты.

Исправления:
  • Поиск теперь включает editor_suffix (через ObjectRow.search_text).
  • Иконки объектов загружаются через общий кэш редактора.
  • Показывает editor_suffix в скобках рядом с именем.
"""
from __future__ import annotations

from utils.i18n import tr
import hashlib
from pathlib import Path

from PySide6.QtCore import QSettings, QSignalBlocker, QSize, Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QTreeWidget, QTreeWidgetItem,
    QLineEdit, QPushButton, QLabel, QDialogButtonBox, QComboBox,
    QListView, QListWidget, QListWidgetItem, QMessageBox, QTabWidget, QWidget,
)

from core.object_db import ObjectDB, KIND_LABELS, ObjectRow


#: Роль для хранения search_text (для поиска)
ROLE_SEARCH = Qt.UserRole + 1
ROLE_TEMPLATE_KEY = Qt.UserRole + 2


class _ObjectTreeItem(QTreeWidgetItem):
    def __init__(self, parent, labels, icon_path, icon_cache):
        self.icon_path = icon_path
        self.icon_cache = icon_cache
        super().__init__(parent, labels)

    def data(self, column, role):
        value = super().data(column, role)
        if column == 0 and role == Qt.DecorationRole and value is None:
            return self.icon_cache.get(self.icon_path)
        return value


class _TemplateItem(QListWidgetItem):
    def __init__(self, label, icon_path, icon_cache):
        self.icon_path = icon_path
        self.icon_cache = icon_cache
        super().__init__(label)

    def data(self, role):
        value = super().data(role)
        if role == Qt.DecorationRole and value is None and self.icon_path and self.icon_cache:
            return self.icon_cache.get(self.icon_path)
        return value


def _object_label(obj: ObjectRow) -> str:
    label = obj.display_name
    if obj.editor_suffix and obj.editor_suffix.lower() not in label.lower():
        return f"{label} [{obj.editor_suffix}]"
    return label


class ObjectListPickerDialog(QDialog):
    def __init__(self, db: ObjectDB, kind: str | None = None,
                 current_value: str = "", work_dir: Path | None = None,
                 parent=None, *, kinds: list[str] | None = None,
                 multi: bool = True, icon_cache=None, show_templates: bool = False,
                 available_objects: list[ObjectRow] | None = None):
        super().__init__(parent)
        if kinds is None:
            kinds = [kind] if kind else ["unit"]
        self.db = db
        self.kinds = kinds
        self.multi = multi
        self._source_objects = available_objects
        self.work_dir = Path(work_dir) if work_dir else None
        self._icon_cache = icon_cache
        self._result = current_value
        self._icon_items = {}
        self._template_items = {}
        self._tree_objects = {}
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
        self.tree.setUniformRowHeights(True)
        self.tree.setHeaderLabels([tr("Объект"), "ID"])
        self.tree.setColumnWidth(0, 480)
        self.tree.itemChanged.connect(self._on_item_changed)
        self.tree.itemDoubleClicked.connect(self._on_double_clicked)
        if not multi:
            self.tree.setSelectionMode(QTreeWidget.SingleSelection)

        self.tabs = None
        self.templates = None
        if show_templates and not multi:
            self._setup_templates()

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
        lay.addWidget(self.tabs if self.tabs is not None else self.tree, 1)
        if self._source_objects is None:
            lay.addLayout(manual_row)
        else:
            self.manual_edit.hide()
            self.manual_add_btn.hide()
        if multi:
            lay.addWidget(QLabel("Выбранные ID (через запятую):"))
            lay.addWidget(self.value_edit)
        lay.addWidget(buttons)

        self._populate()
        self._initial_checks(current_value)

    # ── иконки ─────────────────────────────────────────────

    def _on_icon_loaded(self, key: str, width: int, height: int, rgba: bytes):
        items = self._icon_items.get(key, ())
        templates = self._template_items.get(key, ())
        if not items and not templates:
            return
        icon = self._icon_cache.get(key)
        with QSignalBlocker(self.tree):
            for item in items:
                item.setIcon(0, icon)
        for item in templates:
            item.setIcon(icon)

    def _setup_templates(self):
        self.tabs = QTabWidget()
        self.tabs.addTab(self.tree, tr("Папки"))
        page = QWidget()
        layout = QVBoxLayout(page)
        self.templates = QListWidget()
        self.templates.setUniformItemSizes(True)
        self.templates.setLayoutMode(QListView.LayoutMode.Batched)
        self.templates.setResizeMode(QListView.ResizeMode.Adjust)
        self.templates.itemActivated.connect(self._accept_template)

        self._settings = QSettings("wc3tools", "map_editor")
        scope = str(self.work_dir or self.db.db_path).replace("\\", "/").casefold()
        self._template_key = "object_picker/templates/" + hashlib.sha256(
            scope.encode("utf-8")).hexdigest()
        self._added_templates = set(self._settings.value(
            self._template_key + "/added", [], type=list))
        self._removed_templates = set(self._settings.value(
            self._template_key + "/removed", [], type=list))
        self.template_mode = QComboBox()
        self.template_mode.setAccessibleName(tr("Вид шаблонов"))
        self.template_mode.addItem(tr("Список"), False)
        self.template_mode.addItem(tr("Плитка"), True)
        self.template_mode.setCurrentIndex(int(self._settings.value(
            "object_picker/template_tiles", False, type=bool)))
        self._set_template_view()
        self.template_mode.currentIndexChanged.connect(self._save_template_view)
        add = QPushButton(tr("Добавить в шаблоны…"))
        add.clicked.connect(self._add_template)
        self._remove_template_button = QPushButton(tr("Удалить из шаблонов"))
        self._remove_template_button.setEnabled(False)
        self._remove_template_button.clicked.connect(self._remove_template)
        self.templates.currentItemChanged.connect(
            lambda item: self._remove_template_button.setEnabled(
                item is not None and not item.isHidden()))
        toolbar = QHBoxLayout()
        toolbar.addWidget(add)
        toolbar.addWidget(self._remove_template_button)
        toolbar.addStretch()
        toolbar.addWidget(self.template_mode)
        layout.addLayout(toolbar)
        layout.addWidget(self.templates, 1)
        self.tabs.addTab(page, tr("Шаблоны"))
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self._template_objects = None

    def _refresh_templates(self, object_id=None):
        self._settings.setValue(self._template_key + "/added", sorted(self._added_templates))
        self._settings.setValue(self._template_key + "/removed", sorted(self._removed_templates))
        self._populate_templates()
        self._filter_templates(self.search_edit.text().strip().lower())
        item = self._template_objects.get(object_id)
        if item is not None and not item.isHidden():
            self.templates.setCurrentItem(item)
            self.templates.scrollToItem(item)

    def _add_template(self):
        available = [obj for obj in self._available_objects
                     if obj.object_id not in self._template_objects]
        if not available:
            QMessageBox.information(self, tr("Шаблоны"),
                                    tr("Все объекты уже добавлены."))
            return
        picker = ObjectListPickerDialog(
            self.db, kinds=self.kinds, parent=self, multi=False,
            icon_cache=self._icon_cache, available_objects=available)
        picker.setWindowTitle(tr("Добавить объект в шаблоны"))
        try:
            if picker.exec() == QDialog.Accepted and picker.selected():
                obj = next((obj for obj in available if obj.object_id == picker.selected()), None)
                if obj is not None:
                    key = f"{obj.kind}:{obj.object_id}"
                    self._removed_templates.discard(key)
                    if obj.is_custom:
                        self._added_templates.add(key)
                    self._refresh_templates(obj.object_id)
        finally:
            picker.deleteLater()

    def _remove_template(self):
        item = self.templates.currentItem()
        if item is None or item.isHidden():
            return
        key = item.data(ROLE_TEMPLATE_KEY)
        self._added_templates.discard(key)
        self._removed_templates.add(key)
        self._refresh_templates()

    def _set_template_view(self):
        tiles = self.template_mode.currentData()
        self.templates.setViewMode(QListView.IconMode if tiles else QListView.ListMode)
        self.templates.setMovement(QListView.Static)
        self.templates.setWrapping(tiles)
        self.templates.setWordWrap(tiles)
        self.templates.setIconSize(QSize(48, 48) if tiles else QSize(24, 24))
        self.templates.setGridSize(QSize(144, 88) if tiles else QSize())
        current = self.templates.currentItem()
        if current is not None:
            self.templates.scrollToItem(current)

    def _save_template_view(self):
        self._set_template_view()
        self._settings.setValue("object_picker/template_tiles",
                                self.template_mode.currentData())

    def _on_tab_changed(self, index):
        if index == 1:
            if self._template_objects is None:
                self._populate_templates()
                self._filter_templates(self.search_edit.text().strip().lower())
            current = self.tree.currentItem()
            oid = current.data(0, Qt.UserRole) if current else None
            item = self._template_objects.get(oid)
            if item is not None and not item.isHidden():
                self.templates.setCurrentItem(item)
                self.templates.scrollToItem(item)
        else:
            current = self.templates.currentItem()
            oid = current.data(Qt.UserRole) if current else None
            item = self._tree_objects.get(oid)
            if item is not None and not item.isHidden():
                self.tree.setCurrentItem(item)
                self.tree.scrollToItem(item)

    def _populate_templates(self):
        self._template_objects = {}
        self._template_items.clear()
        self.templates.clear()
        for obj in sorted(self._available_objects,
                          key=lambda obj: (obj.display_name.casefold(), obj.object_id)):
            key = f"{obj.kind}:{obj.object_id}"
            if key in self._removed_templates or (obj.is_custom and key not in self._added_templates):
                continue
            label = f"{_object_label(obj)} ({obj.object_id})"
            item = _TemplateItem(label, obj.icon_path, self._icon_cache)
            item.setToolTip(label)
            item.setData(Qt.UserRole, obj.object_id)
            item.setData(ROLE_SEARCH, obj.search_text)
            item.setData(ROLE_TEMPLATE_KEY, key)
            self.templates.addItem(item)
            self._template_objects[obj.object_id] = item
            if obj.icon_path and self._icon_cache is not None:
                key = self._icon_cache._normalize_icon_path(obj.icon_path).lower()
                self._template_items.setdefault(key, []).append(item)

    def _filter_templates(self, text):
        if self.templates is None or self._template_objects is None:
            return
        text = text.replace("ё", "е")
        for row in range(self.templates.count()):
            item = self.templates.item(row)
            item.setHidden(bool(text and text not in item.data(ROLE_SEARCH)))
        current = self.templates.currentItem()
        self._remove_template_button.setEnabled(current is not None and not current.isHidden())

    def _accept_template(self, item):
        if item is not None and not item.isHidden():
            self._result = item.data(Qt.UserRole)
            self.accept()

    # ── сборка дерева ──────────────────────────────────────

    def _populate(self):
        self._icon_items.clear()
        self._tree_objects.clear()
        self._available_objects = []
        self.tree.blockSignals(True)
        self.tree.clear()
        kind_filter = (self.kind_combo.currentData()
                       if self.kind_combo is not None else None)

        for k in self.kinds:
            if kind_filter is not None and k != kind_filter:
                continue
            if self._source_objects is None:
                objects = self.db.list_standard(k) + self.db.list_custom(k)
            else:
                objects = [obj for obj in self._source_objects if obj.kind == k]
            if not objects:
                continue
            if self.templates is not None:
                self._available_objects.extend(objects)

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
        if self.templates is not None and self._template_objects is not None:
            self._populate_templates()
        self._apply_filter()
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
                labels = [_object_label(obj), obj.object_id]
                if obj.icon_path and self._icon_cache is not None:
                    item = _ObjectTreeItem(group_node, labels, obj.icon_path, self._icon_cache)
                    key = self._icon_cache._normalize_icon_path(obj.icon_path).lower()
                    self._icon_items.setdefault(key, []).append(item)
                else:
                    item = QTreeWidgetItem(group_node, labels)
                if self.multi:
                    item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                    item.setCheckState(0, Qt.Unchecked)
                item.setData(0, Qt.UserRole, obj.object_id)
                item.setData(0, ROLE_SEARCH, obj.search_text)
                if self.templates is not None:
                    self._tree_objects[obj.object_id] = item

            self._build_group_tree(group_node, child_path, groups, kind)

    # ── взаимодействие ──────────────────────────────────────

    def _apply_filter(self):
        text = self.search_edit.text().strip().lower()
        self._filter_templates(text)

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
        if found and self.tabs is not None and self.tabs.currentIndex() == 1:
            item = self._template_objects.get(text)
            if item is not None and not item.isHidden():
                self.templates.setCurrentItem(item)
            else:
                self.tabs.setCurrentIndex(0)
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
        elif self.tabs is not None and self.tabs.currentIndex() == 1:
            self._accept_template(self.templates.currentItem())
            return
        else:
            cur = self.tree.currentItem()
            oid = cur.data(0, Qt.UserRole) if cur else None
            self._result = oid or self._result
        self.accept()

    def selected(self) -> str:
        return self._result
