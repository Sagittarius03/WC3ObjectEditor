"""Editing widgets for Classic World Editor blocks."""
from copy import deepcopy
from dataclasses import replace
import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
    QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
    QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget, QScrollArea,
)
from core.trigger_blocks import Argument, Block, GROUPS, RAW_TYPES, Variable
from core import memhack_api
from core.trigger_names import identifier
from core.trigger_codegen import Generator, BlockError
from core.regions import read_regions, region_jass_symbols
from core.map_to_db import parse_wts
from ui.object_list_picker import ObjectListPickerDialog
from utils.i18n import tr
from ui.trigger_icons import icon, block_icon, GROUP_ICONS


def button(title, slot, parent_layout, key):
    btn = QPushButton(icon(key), title)
    btn.setAutoDefault(False)
    btn.clicked.connect(lambda: slot())
    parent_layout.addWidget(btn)
    return btn


def controls(dialog, layout):
    box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    box.accepted.connect(dialog.accept)
    box.rejected.connect(dialog.reject)
    layout.addWidget(box)


def display_text(value, strings):
    # NewGen moves literal strings into WTS on save. Keep the key in the
    # model until the user actually types a replacement.
    if strings and re.fullmatch(r"TRIGSTR_[0-9]{1,10}", value):
        return strings.get(int(value[8:]), value)
    return value


def argument_text(cat, a, strings=None):
    if a.call:
        return block_text(cat, a.call, strings)
    if a.kind == 0 and a.value in cat.params:
        return cat.params[a.value][2]
    value = display_text(a.value, strings) if a.kind == 3 else a.value
    return (value or "…") + ("[" + argument_text(cat, a.index, strings) + "]" if a.index else "")


def block_text(cat, node, strings=None):
    values = "  ·  ".join(argument_text(cat, a, strings) for a in node.arguments)
    return cat.title(node.name) + ("  —  " + values if values else "")


class Picker(QDialog):
    def __init__(self, panel, kind, expected=None):
        super().__init__(panel)
        self.panel, self.kind, self.expected = panel, kind, expected
        self.setWindowTitle(tr("Выбор блока · ") + tr(GROUPS[kind]))
        self.setWindowIcon(block_icon(kind))
        self.resize(630, 510)
        self.cat = panel.cat
        self.prefs = panel.host.preferences
        self.favorites = set(self.prefs.value("trigger/favorites", [], type=list))
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.query = QLineEdit()
        self.query.setPlaceholderText(tr("Поиск по названию или имени функции"))
        self.query.setClearButtonEnabled(True)
        row.addWidget(self.query, 1)
        self.select = QComboBox()
        self.select.addItem(block_icon(kind), tr("Все категории"), "")
        self.select.addItem(icon("favorite"), tr("Избранные"), "*")
        self.options = []
        groups = set()
        for (k, name), spec in self.cat.defs.items():
            if k != kind or (expected and not panel.generator().compatible(expected, spec.result)):
                continue
            group = self.cat.categories.get(spec.category, spec.category.removeprefix("TC_"))
            groups.add(group)
            self.options.append((name, self.cat.title(name), group))
        if kind == 2 and (2, "CustomScriptCode") in self.cat.defs:
            groups.add("MemHack v1.7")
            self.options.extend((name, name, "MemHack v1.7") for name in memhack_api.catalogue()
                                if (2, name) not in self.cat.defs)
        for group in sorted(groups - {""}):
            self.select.addItem(group, group)
        row.addWidget(self.select)
        self.listing = QListWidget()
        layout.addWidget(self.listing, 1)
        self.listing.itemDoubleClicked.connect(self.accept)
        self.query.textChanged.connect(self.refresh)
        self.select.currentIndexChanged.connect(self.refresh)
        button(tr("Добавить или убрать из избранного"), self.favorite, layout, "favorite")
        controls(self, layout)
        self.refresh()
        self.query.setFocus()

    def refresh(self):
        self.listing.clear()
        q, group = self.query.text().casefold(), self.select.currentData()
        selected = 0
        for name, caption, category in self.options:
            if group == "*" and name not in self.favorites or group not in ("", "*", category):
                continue
            if q not in (caption + " " + name + " " + category).casefold():
                continue
            # SetUnitNameMemHack is also a substring of ResetUnitNameMemHack.
            if q and name.casefold() == q:
                selected = self.listing.count()
            text = ("★  " if name in self.favorites else "") + caption
            if caption != name:
                text += "   ·   " + name
            spec = self.cat.defs.get((self.kind, name))
            symbol = block_icon(self.kind, name, spec.category) if spec else icon("jass")
            item = QListWidgetItem(symbol, text, self.listing)
            item.setData(Qt.ItemDataRole.UserRole, name)
            item.setToolTip(memhack_api.catalogue()[name].signature if category == "MemHack v1.7" else category)
        self.listing.setCurrentRow(selected)

    def favorite(self):
        if self.listing.currentItem():
            self.favorites.symmetric_difference_update({self.listing.currentItem().data(Qt.ItemDataRole.UserRole)})
            self.prefs.setValue("trigger/favorites", sorted(self.favorites))
            self.refresh()

    def pick(self):
        if not self.exec() or not self.listing.currentItem():
            return None
        name = self.listing.currentItem().data(Qt.ItemDataRole.UserRole)
        if self.kind == 2 and (2, name) not in self.cat.defs and name in memhack_api.catalogue():
            params = memhack_api.catalogue()[name].parameters
            return Block(2, "CustomScriptCode", [Argument(3, f"call {name}({', '.join(params)})")])
        return self.cat.new(self.kind, name)


class Param(QWidget):
    def __init__(self, panel, typ, arg, label=""):
        super().__init__()
        self.panel, self.cat, self.typ = panel, panel.cat, typ
        self.arg = deepcopy(arg)
        self.line = QComboBox()
        self.line.setEditable(True)
        self.line.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.line.setMinimumWidth(240)
        self.line.setMaxVisibleItems(18)
        self.line.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        self.line.completer().setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.line.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(0, 0, 0, 3)
        row = QHBoxLayout()
        self.layout_.addLayout(row)
        row.addWidget(self.line, 1)
        self.label = label
        self.nested = None
        self.index_field = None
        self.generator = panel.generator()
        for v in panel.project.variables:
            if typ in ("AnyGlobal", "Null") or self.generator.compatible(typ, v.type):
                self.line.addItem(icon("variable"), f"{v.name}  ·  {v.type}" + ("[]" if v.array else ""),
                                  ("variable", v.name))
        for key, (kind, value, caption) in self.cat.params.items():
            if kind == typ:
                self.line.addItem(caption + "  ·  " + key, ("preset", key))
        if typ in ("rect", "region"):
            path = panel.host.map_root / "war3map.w3r"
            if path.is_file():
                try:
                    _, regions = read_regions(path.read_bytes())
                    names = region_jass_symbols(regions)
                    for r in regions:
                        self.line.addItem(r.name, ("variable", names[r.region_id]))
                except (ValueError, OSError):
                    pass
        for name, t in panel.host.global_types.items():
            if name.startswith("gg_") and t == typ:
                self.line.addItem(name, ("variable", name))
        if typ not in ("AnyGlobal", "integervar", "scriptcode"):
            button(tr("Выбрать"), self.choose, row, "function")
            self.nested = button(tr("Изменить"), self.edit, row, "edit")
        if typ in RAW_TYPES and panel.host.object_db is not None:
            button(tr("Объект…"), self.object, row, "game")
        self.line.activated.connect(self.select)
        self.line.lineEdit().textEdited.connect(self.typed)
        self.show_value()

    def object(self):
        kind = {"abilcode": "ability", "heroskillcode": "ability", "techcode": "upgrade"}.get(
            self.typ, self.typ.removesuffix("code"))
        picker = ObjectListPickerDialog(self.panel.host.object_db, work_dir=self.panel.host.map_root,
                                        parent=self, kinds=[kind], multi=False)
        if picker.exec() and picker.selected():
            self.arg = Argument(3, picker.selected())
            self.show_value()

    def typed(self, value):
        self.arg = Argument(3, value)
        self.update_index()

    def select(self, index):
        data = self.line.itemData(index)
        if data:
            kind, value = data
            self.arg = Argument(0 if kind == "preset" else 1, value)
            self.show_value()

    def update_index(self):
        if self.nested:
            self.nested.setEnabled(bool(self.arg.call))
        if self.index_field:
            self.index_field.deleteLater()
            self.index_field = None
        if self.arg.kind == 1 and any(v.name == self.arg.value and v.array for v in self.panel.project.variables):
            self.index_field = Param(self.panel, "integer", self.arg.index or Argument(3, "0"))
            self.index_field.line.setToolTip(tr("Индекс массива"))
            self.layout_.addWidget(self.index_field)

    def show_value(self):
        self.line.setCurrentIndex(-1)
        if self.arg.kind in (0, 2):
            text = argument_text(self.cat, self.arg, self.panel.strings)
        elif self.arg.kind == 3:
            text = display_text(self.arg.value, self.panel.strings)
        else:
            text = self.arg.value
        self.line.setEditText(text)
        self.update_index()

    def choose(self):
        kind = {"code": 2, "boolcall": 1, "boolexpr": 1, "eventcall": 0}.get(self.typ, 3)
        expected = self.typ if kind == 3 and self.typ != "Null" else None
        fn = Picker(self.panel, kind, expected).pick()
        if fn and edit_block(self.panel, fn):
            self.arg = Argument(2, fn.name, fn)
            self.show_value()

    def edit(self):
        if self.arg.call and edit_block(self.panel, self.arg.call):
            self.show_value()

    def value(self):
        if self.index_field:
            self.arg.index = self.index_field.value()
        return self.arg


def edit_block(panel, node):
    spec = panel.cat.defs[node.kind, node.name]
    if not spec.types:
        return True
    dialog = QDialog(panel)
    dialog.setWindowIcon(panel.node_icon(node))
    dialog.setWindowTitle(panel.cat.title(node.name) + " · " + node.name)
    layout = QVBoxLayout(dialog)
    area, widget = QScrollArea(), QWidget()
    area.setWidgetResizable(True)
    area.setWidget(widget)
    layout.addWidget(area)
    form = QFormLayout(widget)
    fields = []
    for i, (t, arg) in enumerate(zip(spec.types, node.arguments)):
        field = Param(panel, t, arg)
        fields.append(field)
        form.addRow(f"{i + 1}  ·  {panel.cat.types.get(t, (t, t))[1]}", field)
    controls(dialog, layout)
    dialog.resize(730, min(520, max(210, 122 + len(fields) * 52)))
    if not dialog.exec():
        return False
    node.arguments = [f.value() for f in fields]
    return True


class BlockTree(QTreeWidget):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.setHeaderHidden(True)
        self.setIndentation(21)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(panel.menu)
        self.itemDoubleClicked.connect(panel.edit)
        self.setStyleSheet("QTreeWidget::item {padding: 4px 2px;} QTreeWidget::item:selected {background: #39495e;}")

    def dropEvent(self, event):
        src = self.currentItem()
        dst = self.itemAt(event.position().toPoint())
        if not src or not dst or not src.node or src is dst:
            event.ignore()
            return
        parent = dst
        while parent:
            if parent is src:
                event.ignore()
                return
            parent = parent.parent()
        if src.kind != dst.kind:
            event.ignore()
            return
        self.panel.remember()
        src.nodes.pop(src.pos)
        pos = dst.pos if dst.node else len(dst.nodes)
        if src.nodes is dst.nodes and dst.node and src.pos < pos:
            pos -= 1
        if dst.node and event.position().y() > self.visualItemRect(dst).center().y():
            pos += 1
        src.node.branch = dst.branch
        dst.nodes.insert(pos, src.node)
        event.ignore()  # Qt must not remove the source a second time.
        self.panel.refresh(src.node)


class BlockPanel(QWidget):
    changed = Signal()

    def __init__(self, host, index):
        super().__init__()
        self.host, self.project, self.index = host, host.project, index
        self.cat = self.project.catalogue
        if not hasattr(host, "block_strings"):
            try:
                host.block_strings = parse_wts((host.map_root / "war3map.wts").read_bytes())
            except (OSError, ValueError):
                host.block_strings = {}
        self.strings = host.block_strings
        self.undo, self.redo = [], []
        self.items = {}
        self.tree = BlockTree(self)
        self.tree.setMinimumHeight(135)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 5, 4, 4)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.enabled = QCheckBox(tr("Включён"))
        self.initial = QCheckBox(tr("Изначально включён"))
        row.addWidget(self.enabled)
        row.addWidget(self.initial)
        row.addStretch()
        for k, label in enumerate([tr("+ Событие"), tr("+ Условие"), tr("+ Действие")]):
            button(label, lambda k=k: self.add(self.roots[k]), row, GROUP_ICONS[k])
        self.comment = QPlainTextEdit()
        self.comment.setMaximumHeight(66)
        self.comment.setPlaceholderText(tr("Комментарий к триггеру"))
        layout.addWidget(self.comment)
        layout.addWidget(self.tree, 1)
        self.refresh(dirty=False)
        self.enabled.clicked.connect(self.flags)
        self.initial.clicked.connect(self.flags)
        self.comment.textChanged.connect(self.description)
        for key, slot in (("Ctrl+Z", lambda: self.restore(self.undo, self.redo)),
                          ("Ctrl+Y", lambda: self.restore(self.redo, self.undo)),
                          ("Ctrl+C", self.copy), ("Ctrl+V", self.paste), ("Delete", self.delete),
                          ("Space", self.toggle), ("Return", self.edit), ("Insert", self.add)):
            shortcut = QShortcut(QKeySequence(key), self.tree)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(slot)
        button(tr("⤇ Свернуть всё"), self.collapse_all, row, "collapse")
        button(tr("⤍ Развернуть"), self.expand_all, row, "expand")
        # Кнопка запуска/остановки триггера
        run_button = QPushButton(tr("▶ Запуск"))
        run_button.setCheckable(True)
        run_button.setChecked(False)
        run_button.toolTip = tr("Запуск: Ctrl+Space | Стоп: Ctrl+F4 | F3")
        row.addWidget(run_button, 1)
        self.run_button = run_button
        self.run_button.clicked.connect(self.run_trigger)
        # Горячие клавиши F2 (переименование), F3 (запуск), Ctrl+Space/Ctrl+F4
        for keys, slot in (("F2", self.rename), ("F3", self.run_trigger),
                           ("Ctrl+Space", lambda: self.run_trigger()),
                           ("Ctrl+F4", lambda: self.stop_trigger())):
            shortcut = QShortcut(QKeySequence(keys), self.tree)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(slot)

    def generator(self):
        return Generator(self.cat, self.project.variables, self.project.triggers[self.index])

    def snapshot(self):
        return self.project.triggers[self.index], deepcopy(self.project.blocks[self.index])

    def remember(self):
        self.undo.append(self.snapshot())
        del self.undo[:-60]
        self.redo.clear()

    def restore(self, source, target):
        if source:
            target.append(self.snapshot())
            self.project.triggers[self.index], self.project.blocks[self.index] = source.pop()
            self.refresh()

    def description(self):
        self.project.touch(self.index, description=self.comment.toPlainText())
        self.changed.emit()

    def flags(self):
        self.remember()
        self.project.touch(self.index, enabled=self.enabled.isChecked(), initially_off=not self.initial.isChecked())
        self.changed.emit()

    def refresh(self, focus=None, dirty=True):
        trigger = self.project.triggers[self.index]
        self.enabled.setChecked(trigger.enabled)
        self.initial.setChecked(not trigger.initially_off)
        description = display_text(trigger.description, self.strings)
        if description != self.comment.toPlainText():
            self.comment.blockSignals(True)
            self.comment.setPlainText(description)
            self.comment.blockSignals(False)
        self.tree.clear()
        self.items.clear()
        nodes = self.project.blocks[self.index]
        self.roots = [self.group(self.tree, nodes, k, 0, tr(GROUPS[k]), True) for k in range(3)]
        self.tree.expandAll()
        self.tree.setCurrentItem(self.items.get(id(focus), self.roots[0]))
        if dirty:
            self.project.touch(self.index)
            self.changed.emit()

    def node_icon(self, node):
        spec = self.cat.defs.get((node.kind, node.name))
        return block_icon(node.kind, node.name, spec.category if spec else "") if node.enabled else icon("pause")

    def group(self, parent, nodes, kind, branch, title, root=False):
        group = QTreeWidgetItem(parent, [title])
        group.setIcon(0, block_icon(kind))
        group.kind, group.branch, group.nodes, group.node = kind, branch, nodes, None
        group.setFlags(group.flags() & ~Qt.ItemFlag.ItemIsDragEnabled)
        group.setForeground(0, QColor(("#e99994", "#80ceb4", "#edc27e")[kind]))
        font = group.font(0)
        font.setBold(True)
        group.setFont(0, font)
        for pos, node in enumerate(nodes):
            if node.kind != kind or (not root and node.branch != branch):
                continue
            text = block_text(self.cat, node, self.strings)
            item = QTreeWidgetItem(group, [text])
            item.setIcon(0, self.node_icon(node))
            item.setToolTip(0, node.name + "\n" + text)
            item.node, item.kind, item.branch, item.nodes, item.pos = node, kind, branch, nodes, pos
            if not node.enabled:
                item.setForeground(0, QColor("#8792a0"))
            self.items[id(node)] = item
            for a in node.arguments:
                if a.call:
                    for child in a.call.walk():
                        self.items[id(child)] = item
            for n, (k, label) in enumerate(node.branches()):
                self.group(item, node.children, k, n, label)
        return group

    def menu(self, point):
        item = self.tree.itemAt(point)
        if not item:
            return
        self.tree.setCurrentItem(item)
        menu = QMenu(self)
        menu.addAction(icon("add"), tr("Добавить блок…"), lambda: self.add(item))
        if item.node:
            menu.addAction(icon("edit"), tr("Изменить параметры…"), self.edit)
            menu.addAction(icon("pause" if item.node.enabled else "play"),
                           tr("Отключить") if item.node.enabled else tr("Включить блок"), self.toggle)
            menu.addAction(icon("copy"), tr("Копировать"), self.copy)
            menu.addAction(icon("delete"), tr("Удалить"), self.delete)
        # Context menu for folding nested trigger structures.
        collapse_func = lambda: self.collapse_by_type(0, "Function")
        collapse_cond = lambda: self.collapse_by_type(1, "Condition")
        collapse_loop = lambda: self.collapse_by_type(2, "Loop")
        menu.addSeparator()
        action = menu.addAction(icon("collapse"), tr("Свернуть функции"))
        action.triggered.connect(collapse_func)
        action = menu.addAction(icon("expand"), tr("Развернуть функции"))
        action.triggered.connect(lambda: self.expand_by_type(0, "Function"))
        menu.addSeparator()
        action = menu.addAction(icon("collapse"), tr("Свернуть условия"))
        action.triggered.connect(collapse_cond)
        action = menu.addAction(icon("expand"), tr("Развернуть условия"))
        action.triggered.connect(lambda: self.expand_by_type(1, "Condition"))
        menu.addSeparator()
        action = menu.addAction(icon("collapse"), tr("Свернуть циклы"))
        action.triggered.connect(collapse_loop)
        action = menu.addAction(icon("expand"), tr("Развернуть циклы"))
        action.triggered.connect(lambda: self.expand_by_type(2, "Loop"))
        if getattr(self.host, "block_clipboard", None) and self.host.block_clipboard.kind == item.kind:
            menu.addAction(icon("paste"), tr("Вставить"), self.paste)
        menu.exec(self.tree.viewport().mapToGlobal(point))

    def insert(self, item, node):
        self.remember()
        node.branch = item.branch
        item.nodes.insert(item.pos + 1 if item.node else len(item.nodes), node)
        self.refresh(node)

    def add(self, item=None):
        item = item or self.tree.currentItem()
        if item:
            node = Picker(self, item.kind).pick()
            if node and edit_block(self, node):
                self.insert(item, node)

    def edit(self, *_):
        item = self.tree.currentItem()
        if not item:
            return
        if not item.node:
            self.add(item)
            return
        copy = deepcopy(item.node)
        if copy.arguments and edit_block(self, copy):
            self.remember()
            item.nodes[item.pos] = copy
            self.refresh(copy)

    def toggle(self):
        item = self.tree.currentItem()
        if item and item.node:
            self.remember()
            item.node.enabled = not item.node.enabled
            self.refresh(item.node)

    def delete(self):
        item = self.tree.currentItem()
        if item and item.node:
            self.remember()
            item.nodes.pop(item.pos)
            self.refresh()

    def copy(self):
        item = self.tree.currentItem()
        if item and item.node:
            self.host.block_clipboard = deepcopy(item.node)

    def paste(self):
        item = self.tree.currentItem()
        node = getattr(self.host, "block_clipboard", None)
        if item and node and item.kind == node.kind:
            self.insert(item, deepcopy(node))

    def run(self):
        """Запустить триггер."""
        from core import memhack_api
        
        trigger = self.project.triggers[self.index]
        try:
            # Проверка наличия вызовов API
            has_calls = hasattr(trigger, 'calls') and trigger.calls is not None and len(trigger.calls) > 0
            if has_calls:
                message = tr(
                    "Готовы запустить триггер.",
                    f"\n{self.project.filename(self.index)}.j · {trigger.name}"
                )
            else:
                message = tr("Нет вызовов API. Запуск триггера невозможен.")
            QMessageBox.information(self, tr("Триггер"), message)
        except Exception as exc:
            QMessageBox.warning(self, tr("Ошибка запуска"), str(exc))

    def stop_trigger(self):
        """Остановить запущенный триггер."""
        from core import memhack_api
        
        try:
            memhack_api.kill_running(self.project.filename(self.index), "war3map.j")
            QMessageBox.information(self, tr("Запуск"), tr("Триггер остановлен"))
        except Exception as exc:
            QMessageBox.warning(self, tr("Ошибка остановки"), str(exc))

    def run_trigger(self):
        """Запустить/остановить триггер."""
        if self.run_button.isChecked():
            # Если кнопка уже включена - останавливаем
            self.stop_trigger()
        else:
            # Иначе запускаем (и переключаем кнопку)
            self.run_trigger()
            self.run_button.setChecked(True)

    def rename(self):
        """Переименовать триггер по имени или файлу."""
        item = self.tree.currentItem()
        if not item or not item.node:
            return
        trigger = self.project.triggers[self.index]
        new_name = QInputDialog.getText(
            self,
            tr("Переименовать триггер"),
            f"{trigger.name} ({self.project.filename(self.index)}).j",
            "war3map.j",
            tr("Новое имя файла")
        )
        if new_name and not new_name.endswith(".j"):
            new_name += ".j"
        old_name = self.project.filename(self.index)
        try:
            if old_name != self.project._unique_name(new_name):
                # Обновляем иконку в панели блоков
                for node in self.project.blocks[self.index]:
                    spec = self.project.catalogue.defs.get((node.kind, node.name))
                    item.setIcon(0, block_icon(node.kind, node.name, spec.category if spec else ""))
                self.refresh()
            self.project.touch(self.index)
        except Exception:
            pass  # Игнорируем ошибки переименования

    def collapse_all(self):
        """Свернуть все группы и блоки"""
        for root in self.roots:
            root.collapsed = True
        self.refresh(None, dirty=True)

    def expand_all(self):
        """Развернуть все группы и блоки"""
        for root in self.roots:
            root.collapsed = False
        self.refresh(None, dirty=True)

    def collapse_by_type(self, kind, title):
        """Свернуть все элементы определённого типа (функции/условия/циклы)"""
        # Свернуть группы и блоки данного типа
        for root in self.roots:
            if root.kind == kind:
                root.collapsed = True
            for child in root.nodes:
                if child.kind == kind and not child.node:
                    child.collapsed = True
        self.refresh(None, dirty=True)

    def expand_by_type(self, kind, title):
        """Развернуть все элементы определённого типа (функции/условия/циклы)"""
        # Развернуть группы и блоки данного типа
        for root in self.roots:
            if root.kind == kind:
                root.collapsed = False
            for child in root.nodes:
                if child.kind == kind and not child.node:
                    child.collapsed = False
        self.refresh(None, dirty=True)

    def focus_node(self, node):
        item = self.items.get(id(node))
        if item:
            self.tree.setCurrentItem(item)
            self.tree.scrollToItem(item)
            self.tree.setFocus()



class VariablesDialog(QDialog):
    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.project = host.project
        self.setWindowTitle(tr("Переменные карты"))
        self.setWindowIcon(icon("variable"))
        self.resize(690, 470)
        self.variables = deepcopy(self.project.variables)
        self.original_names = [v.name for v in self.variables]
        layout = QVBoxLayout(self)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("Имя"), tr("Тип"), tr("Размер"), tr("Начальное значение")])
        self.tree.itemDoubleClicked.connect(lambda *_: self.edit(False))
        layout.addWidget(self.tree)
        row = QHBoxLayout()
        layout.addLayout(row)
        button(tr("Добавить"), lambda: self.edit(True), row, "add")
        button(tr("Изменить"), lambda: self.edit(False), row, "edit")
        button(tr("Где используется"), self.uses, row, "search")
        button(tr("Удалить"), self.remove, row, "delete")
        controls(self, layout)
        self.refresh()

    def refresh(self):
        self.tree.clear()
        for v in self.variables:
            title = self.project.catalogue.types.get(v.type, (v.type, v.type))[1]
            item = QTreeWidgetItem(self.tree, [v.name, title, str(v.size) if v.array else "—",
                                              v.value if v.initialized else tr("По умолчанию")])
            item.setIcon(0, icon("variable"))
            item.setToolTip(1, v.type)
        self.tree.resizeColumnToContents(0)

    def uses(self):
        i = self.tree.indexOfTopLevelItem(self.tree.currentItem())
        if i < 0:
            return []
        name = self.original_names[i] or self.variables[i].name
        uses = []
        for index, code in self.host._snapshot().items():
            if re.search(rf"\budg_{re.escape(name)}\b", code):
                uses.append(self.project.filename(index))
        for index, nodes in self.project.blocks.items():
            if index in self.project.deleted_triggers:
                continue
            if any((a.kind == 1 and a.value == name) or (a.index and a.index.value == name)
                   or (b.name == "CustomScriptCode" and "udg_" + name in a.value)
                   for root in nodes for b in root.walk() for a in b.arguments):
                uses.append(self.project.triggers[index].name)
        QMessageBox.information(self, tr("Использование · ") + name, "\n".join(uses) or tr("Ссылки в триггерах не найдены."))
        return uses

    def remove(self):
        i = self.tree.indexOfTopLevelItem(self.tree.currentItem())
        if i >= 0 and not self.uses():
            self.variables.pop(i)
            self.original_names.pop(i)
            self.refresh()

    def edit(self, new):
        i = self.tree.indexOfTopLevelItem(self.tree.currentItem())
        if not new and i < 0:
            return
        v = Variable("", "integer") if new else self.variables[i]
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("Переменная карты"))
        form = QFormLayout(dialog)
        name, typ = QLineEdit(v.name), QComboBox()
        for key, (_, title, allowed) in self.project.catalogue.types.items():
            if allowed or key == v.type:
                typ.addItem(f"{key} · {title}", key)
        typ.setCurrentIndex(typ.findData(v.type))
        array, size = QCheckBox(tr("Массив")), QSpinBox()
        array.setChecked(bool(v.array))
        size.setRange(1, 8191)
        size.setValue(v.size)
        size.setEnabled(bool(v.array))
        array.toggled.connect(size.setEnabled)
        initial = QCheckBox(tr("Задать начальное значение"))
        initial.setChecked(bool(v.initialized))
        value = QLineEdit(v.value)
        value.setEnabled(bool(v.initialized))
        initial.toggled.connect(value.setEnabled)
        form.addRow(tr("Имя"), name)
        form.addRow(tr("Тип"), typ)
        form.addRow(array, size)
        form.addRow(initial, value)
        controls(dialog, form)
        while dialog.exec():
            key = name.text().strip()
            if not key or any(
                    var.name.casefold() == key.casefold() and (new or pos != i)
                    for pos, var in enumerate(self.variables)):
                QMessageBox.warning(self, tr("Переменная"), tr("Введите уникальное имя переменной."))
                continue
            key = identifier(key, (var.name for pos, var in enumerate(self.variables) if new or pos != i))
            data = replace(v, name=key, type=typ.currentData(), array=int(array.isChecked()),
                           size=size.value(), initialized=int(initial.isChecked()),
                           value=value.text() if initial.isChecked() else "")
            try:
                if data.initialized and data.value not in self.project.catalogue.params:
                    self.project.catalogue.literal(data.value, data.type)
            except ValueError as exc:
                QMessageBox.warning(self, tr("Переменная"), str(exc))
                continue
            if new:
                self.variables.append(data)
                self.original_names.append(None)
            else:
                self.variables[i] = data
            self.refresh()
            return
