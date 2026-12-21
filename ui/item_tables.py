"""Random item sets shared by unit and destructible placements."""
from copy import deepcopy
import sqlite3
import struct

from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QMessageBox, QPushButton, QSpinBox, QSplitter, QStackedWidget,
    QStyle, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from core.item_tables import ItemTable, random_item, read_tables, save_tables
from utils.i18n import tr

_CLASSES = {"Y": "Любой класс", "i": "Постоянные", "j": "Расходуемые", "k": "Усиления",
            "l": "Артефакты", "m": "Покупаемые", "n": "Кампания", "o": "Разное"}


def _label(code, catalog):
    if random := random_item(code):
        category, level = random
        text = tr("Любой уровень") if level == -1 else tr("Уровень {n}", n=level)
        return tr("Случайный предмет") + f" · {tr(_CLASSES[category])} · {text}"
    if code in catalog:
        return f"{catalog[code].display_name} ({code})"
    if not code.isprintable():
        return "0x" + code.encode("latin1").hex()
    return code


class _DropItem(QTreeWidgetItem):
    def __init__(self, parent, text, icon_cache, path):
        self.cache, self.path = icon_cache, path
        super().__init__(parent, [text])

    def data(self, column, role):
        if role == Qt.DecorationRole and self.cache and self.path:
            return self.cache.get(self.path)
        return super().data(column, role)


class _ItemEditor(QDialog):
    def __init__(self, owner, code, chance):
        super().__init__(owner)
        self.setWindowTitle(tr("Предмет и вероятность"))
        self.resize(500, 410)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.mode = QComboBox()
        self.mode.addItems([tr("Конкретный предмет"), tr("Случайный предмет")])
        form.addRow(tr("Тип"), self.mode)
        self.chance = QSpinBox()
        self.chance.setRange(1, 100)
        self.chance.setSuffix("%")
        self.chance.setValue(chance)
        form.addRow(tr("Вероятность"), self.chance)
        layout.addLayout(form)
        pages = QStackedWidget()
        fixed = QWidget()
        body = QVBoxLayout(fixed)
        body.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Поиск по названию или ID предмета…"))
        self.search.setClearButtonEnabled(True)
        body.addWidget(self.search)
        self.items = QTreeWidget()
        self.items.setHeaderHidden(True)
        self.items.setUniformRowHeights(True)
        body.addWidget(self.items)
        if owner.icons:
            owner.icons.signals.loaded.connect(self.items.viewport().update)
        pages.addWidget(fixed)
        random_page = QWidget()
        options = QFormLayout(random_page)
        self.category = QComboBox()
        for token, title in _CLASSES.items():
            self.category.addItem(tr(title), token)
        self.level = QComboBox()
        self.level.addItem(tr("Любой уровень"), -1)
        for level in range(11):
            self.level.addItem(str(level), level)
        options.addRow(tr("Класс"), self.category)
        options.addRow(tr("Уровень"), self.level)
        pages.addWidget(random_page)
        self.mode.currentIndexChanged.connect(pages.setCurrentIndex)
        layout.addWidget(pages, 1)
        items = owner.catalog
        for obj in sorted(items.values(), key=lambda obj: obj.display_name.casefold()):
            item = _DropItem(self.items, _label(obj.object_id, items), owner.icons, obj.icon_path)
            item.setData(0, Qt.UserRole, obj.object_id)
            if obj.object_id == code:
                self.items.setCurrentItem(item)
        if random := random_item(code):
            self.mode.setCurrentIndex(1)
            self.category.setCurrentIndex(self.category.findData(random[0]))
            if self.level.findData(random[1]) == -1:
                self.level.addItem(str(random[1]), random[1])
            self.level.setCurrentIndex(self.level.findData(random[1]))
        elif code and code not in items:
            item = _DropItem(self.items, _label(code, items), None, "")
            item.setData(0, Qt.UserRole, code)
            self.items.setCurrentItem(item)
        elif not code:
            self.items.setCurrentItem(self.items.topLevelItem(0))
        self.search.textChanged.connect(self._filter)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.items.itemDoubleClicked.connect(self._accept)
        self.search.setFocus()

    def _filter(self, text):
        first = None
        words = text.casefold().split()
        for index in range(self.items.topLevelItemCount()):
            item = self.items.topLevelItem(index)
            match = all(word in item.text(0).casefold() for word in words)
            item.setHidden(not match)
            if match and first is None:
                first = item
        self.items.setCurrentItem(first)

    def _accept(self):
        if self.mode.currentIndex():
            self.code = "Y" + self.category.currentData() + "I" + chr(ord("0") + self.level.currentData())
        else:
            item = self.items.currentItem()
            if not item or item.isHidden():
                return
            self.code = item.data(0, Qt.UserRole)
        self.accept()


class ItemTablesEditor(QDialog):
    def __init__(self, db, session, parent=None, *, can_apply=lambda: True):
        super().__init__(parent)
        self.db, self.session, self.can_apply = db, session, can_apply
        self.icons = getattr(parent, "icons", None)
        self.changed = False
        self.original = read_tables(session.extracted_dir)
        self.tables = deepcopy(self.original)
        self.next_number = max((t.number for t in self.tables), default=-1) + 1
        self.catalog = {obj.object_id: obj for obj in db.list_all("item")}
        self.setWindowTitle(tr("Таблицы предметов"))
        self.resize(870, 460)
        layout = QVBoxLayout(self)
        split = QSplitter()
        left = QWidget()
        side = QVBoxLayout(left)
        side.setContentsMargins(0, 0, 4, 0)
        side.addWidget(QLabel(tr("Таблицы")))
        self.listing = QListWidget()
        self.listing.addItems([t.name for t in self.tables])
        side.addWidget(self.listing, 1)
        controls = QHBoxLayout()
        self.add_table = self._button(controls, tr("Добавить"), self._add_table)
        self.remove_table = self._button(controls, tr("Удалить"), self._remove_table)
        side.addLayout(controls)
        split.addWidget(left)
        right = QWidget()
        details = QVBoxLayout(right)
        details.setContentsMargins(4, 0, 0, 0)
        field = QHBoxLayout()
        field.addWidget(QLabel(tr("Название")))
        self.name = QLineEdit()
        self.name.textEdited.connect(self._rename)
        field.addWidget(self.name, 1)
        details.addLayout(field)
        row = QHBoxLayout()
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setExpandsOnDoubleClick(False)
        if self.icons:
            self.icons.signals.loaded.connect(self.tree.viewport().update)
        row.addWidget(self.tree, 1)
        actions = QVBoxLayout()
        self.add_set = self._button(actions, tr("Создать набор"), self._add_set)
        self.remove_set = self._button(actions, tr("Удалить набор"), self._remove_set)
        actions.addSpacing(14)
        self.add_item = self._button(actions, tr("Добавить предмет…"), lambda: self._edit_item(True))
        self.remove_item = self._button(actions, tr("Удалить предмет"), self._remove_item)
        self.edit_item = self._button(actions, tr("Изменить предмет…"), self._edit_item)
        actions.addStretch()
        row.addLayout(actions)
        details.addLayout(row, 1)
        split.addWidget(right)
        split.setSizes([210, 640])
        split.setChildrenCollapsible(False)
        layout.addWidget(split, 1)
        self.note = QLabel(tr("Каждый набор разыгрывается отдельно. Если сумма меньше 100%, "
                              "есть шанс, что из набора ничего не выпадет."))
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._apply)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.listing.currentRowChanged.connect(self._select)
        self.tree.currentItemChanged.connect(self._buttons)
        self.tree.itemDoubleClicked.connect(lambda: self._edit_item())
        QShortcut(QKeySequence.Delete, self.tree, context=Qt.WidgetShortcut, activated=self._remove_item)
        if self.tables:
            self.listing.setCurrentRow(0)
        else:
            self._select(-1)

    def _button(self, layout, title, slot):
        button = QPushButton(title)
        button.setAutoDefault(False)
        button.clicked.connect(slot)
        layout.addWidget(button)
        return button

    def _select(self, row):
        self.current = self.tables[row] if row >= 0 else None
        self.name.setText(self.current.name if self.current else "")
        self.name.setEnabled(self.current is not None)
        self.remove_table.setEnabled(self.current is not None)
        self.add_set.setEnabled(self.current is not None)
        self._rebuild()

    def _rename(self, text):
        self.current.name = text
        self.listing.currentItem().setText(text)

    def _add_table(self):
        self.tables.append(ItemTable(self.next_number, tr("Без названия")))
        self.next_number += 1
        self.listing.addItem(self.tables[-1].name)
        self.listing.setCurrentRow(len(self.tables) - 1)
        self.name.setFocus()
        self.name.selectAll()

    def _remove_table(self):
        row = self.listing.currentRow()
        if row < 0:
            return
        with QSignalBlocker(self.listing):
            self.tables.pop(row)
            self.listing.takeItem(row)
            self.listing.setCurrentRow(min(row, len(self.tables) - 1))
        self._select(self.listing.currentRow())

    def _selection(self):
        item = self.tree.currentItem()
        return item.data(0, Qt.UserRole) if item else (-1, -1)

    def _buttons(self):
        group, index = self._selection()
        self.remove_set.setEnabled(group >= 0)
        self.add_item.setEnabled(group >= 0)
        self.remove_item.setEnabled(index >= 0)
        self.edit_item.setEnabled(index >= 0)

    def _rebuild(self, selected=0, child=-1):
        with QSignalBlocker(self.tree):
            self.tree.clear()
            for index, group in enumerate(self.current.sets if self.current else []):
                total = sum(chance for _, chance in group)
                label = tr("Набор предметов {n} (Общая вероятность — {total}%)", n=index + 1, total=total)
                parent = QTreeWidgetItem(self.tree, [label])
                parent.setIcon(0, self.style().standardIcon(QStyle.SP_DirOpenIcon))
                parent.setData(0, Qt.UserRole, (index, -1))
                if total > 100:
                    parent.setForeground(0, QColor("#e2524e"))
                for number, (code, chance) in enumerate(group):
                    obj = self.catalog.get(code)
                    item = _DropItem(parent, f"{chance}% — {_label(code, self.catalog)}",
                                     self.icons, obj.icon_path if obj else "")
                    item.setData(0, Qt.UserRole, (index, number))
                parent.setExpanded(True)
                if index == selected:
                    self.tree.setCurrentItem(parent.child(child) if 0 <= child < len(group) else parent)
        self._buttons()

    def _add_set(self):
        self.current.sets.append([])
        self._rebuild(len(self.current.sets) - 1)

    def _remove_set(self):
        group, _ = self._selection()
        if group >= 0:
            self.current.sets.pop(group)
            self._rebuild(min(group, len(self.current.sets) - 1))

    def _remove_item(self):
        group, index = self._selection()
        if index >= 0:
            entries = self.current.sets[group]
            entries.pop(index)
            self._rebuild(group, min(index, len(entries) - 1))

    def _edit_item(self, add=False):
        group, index = self._selection()
        if group < 0 or (index < 0 and not add):
            return
        entries = self.current.sets[group]
        if add:
            code, chance = "", max(1, 100 - sum(chance for _, chance in entries))
        else:
            code, chance = entries[index]
        editor = _ItemEditor(self, code, chance)
        accepted = editor.exec() == QDialog.Accepted
        editor.deleteLater()
        if accepted:
            change = (editor.code, editor.chance.value())
            if add:
                index = len(entries)
                entries.append(change)
            else:
                entries[index] = change
            self._rebuild(group, index)

    def _apply(self):
        if self.tables == self.original:
            self.accept()
            return
        if not self.can_apply():
            QMessageBox.information(self, self.windowTitle(), tr("Дождитесь окончания операции с картой."))
            return
        try:
            tools = getattr(self.parent(), "_tool_windows", {})
            synced = save_tables(self.session, self.db._db, self.original, self.tables,
                                 terrain=tools.get("terrain"), triggers_open="triggers" in tools)
        except (OSError, ValueError, struct.error, sqlite3.Error) as error:
            QMessageBox.warning(self, self.windowTitle(), str(error))
            return
        self.changed = True
        previous = {table.number: table.sets for table in self.original}
        if any(t.number in previous and t.sets != previous[t.number] and t.number not in synced for t in self.tables):
            QMessageBox.information(self, self.windowTitle(), tr(
                "Таблицы обновлены в W3I. Для части наборов стандартный обработчик JASS не найден. "
                "Если выпадением управляет скрипт карты, обновите его в редакторе триггеров."))
        self.accept()
