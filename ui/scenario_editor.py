"""Edit the player and rules sections of war3map.w3i."""

from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
    QGroupBox, QHeaderView, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox,
    QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from core.db_to_map import build_w3i
from core.map_to_db import parse_w3i, WtsResolver
from core.scenario import slot_limit, update_scenario_script
from core.terrain import Placements

RACES = ("Любая", "Альянс", "Орда", "Нежить", "Ночные эльфы")
CONTROLLERS = ("Нет", "Игрок", "Компьютер", "Нейтральный", "Спасаемый")
PRIORITIES = ("Нет", "Низкий", "Высокий")
UPGRADE_STATES = ("Недоступно", "Доступно", "Изучено")
FORCE_FLAGS = {
    1: "Союз", 2: "Общая победа", 8: "Общий обзор",
    16: "Общее управление", 32: "Полное управление",
}
PLAYER_COLORS = ("#f42e28", "#354cff", "#24d5c9", "#8f47bd", "#e5d82b",
                 "#e97a30", "#40b641", "#e686c3", "#9699a3", "#76bde8",
                 "#26806c", "#87563b", "#ab2d2b", "#3358a5", "#52d7b4",
                 "#ce61e9", "#ddd299", "#e8a873", "#b7dd67", "#bb8eaa",
                 "#a9a7a5", "#9dbbd4", "#4b7777", "#a19263")


def _choice(labels, current=0):
    combo = QComboBox()
    for value, label in enumerate(labels):
        combo.addItem(label, value)
    if current not in range(len(labels)):
        combo.addItem(f"Значение {current}", current)
    combo.setCurrentIndex(combo.findData(current))
    return combo


def _table(headers):
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().hide()
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    return table


def _readonly(text):
    item = QTableWidgetItem(str(text))
    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
    return item


def _checkmark(checked):
    item = _readonly("")
    item.setCheckState(Qt.Checked if checked else Qt.Unchecked)
    return item


class _RuleTable(QWidget):
    def __init__(self, scenario, kind, flag, rows):
        super().__init__()
        self.scenario, self.kind = scenario, kind
        self.flag = flag
        self.catalog = {}
        self.loaded = False
        self.rows = list(rows)
        self.custom = QCheckBox("Пользовательские ограничения")
        self.custom.setChecked(bool(scenario.flags & flag))
        layout = QVBoxLayout(self)
        layout.addWidget(self.custom)
        bar = QHBoxLayout()
        self.objects = QComboBox()
        self.objects.setEditable(True)
        self.objects.setInsertPolicy(QComboBox.NoInsert)
        self.objects.lineEdit().setPlaceholderText("Название или rawcode")
        bar.addWidget(self.objects, 1)
        add = QPushButton("Добавить правило")
        add.clicked.connect(self._add)
        remove = QPushButton("Убрать правило")
        remove.clicked.connect(self._remove)
        bar.addWidget(add)
        bar.addWidget(remove)
        layout.addLayout(bar)
        headers = ["Объект", "Игроки"]
        if kind == "upgrade":
            headers += ["Уровень", "Состояние"]
        self.table = _table(headers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        layout.addWidget(self.table, 1)

    def load_catalog(self, catalog):
        if self.loaded:
            return
        self.loaded = True
        self.catalog = catalog
        for rawcode, name in sorted(catalog.items(), key=lambda item: item[1].casefold()):
            self.objects.addItem(f"{name} ({rawcode})", rawcode)
        self.objects.setCurrentIndex(-1)
        for row in self.rows:
            self._insert(row)

    def _insert(self, values):
        mask, rawcode, *upgrade = values
        row = self.table.rowCount()
        self.table.insertRow(row)
        item = _readonly(f"{self.catalog.get(rawcode, rawcode)} ({rawcode})")
        item.setData(Qt.UserRole, rawcode)
        self.table.setItem(row, 0, item)
        self.table.setCellWidget(row, 1, self.scenario.mask_button(mask))
        if upgrade:
            level, state = upgrade
            spin = QSpinBox()
            spin.setRange(1, max(100, level + 1))
            spin.setValue(level + 1)
            self.table.setCellWidget(row, 2, spin)
            self.table.setCellWidget(row, 3, _choice(UPGRADE_STATES, state))

    def _add(self):
        text = self.objects.currentText().strip()
        current = self.objects.currentIndex()
        rawcode = (self.objects.itemData(current) if current >= 0
                   and self.objects.itemText(current) == text else text)
        if rawcode not in self.catalog:
            QMessageBox.information(self, "Правило", "Выберите объект из списка или введите его rawcode.")
            return
        mask = self.scenario.slot_mask
        if not mask:
            return
        values = (mask, rawcode, 0, 0) if self.kind == "upgrade" else (mask, rawcode)
        self._insert(values)
        self.custom.setChecked(True)

    def _remove(self):
        for row in sorted({index.row() for index in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(row)

    def values(self):
        if not self.loaded:
            return self.rows
        result = []
        for row in range(self.table.rowCount()):
            mask = int(self.table.cellWidget(row, 1).property("playerMask"))
            rawcode = self.table.item(row, 0).data(Qt.UserRole)
            values = (mask, rawcode)
            if self.kind == "upgrade":
                values += (self.table.cellWidget(row, 2).value() - 1,
                           self.table.cellWidget(row, 3).currentData())
            if mask:
                result.append(values)
        return result


class ScenarioEditor(QDialog):
    def __init__(self, db, root, parent=None, *, can_apply=lambda: True, write_files=None):
        super().__init__(parent)
        self.db = db
        self._can_apply = can_apply
        self._write_files = write_files
        self.script_change = None
        self.w3i = root / "war3map.w3i"
        self.setWindowTitle("Свойства сценария")
        self.resize(1080, 710)
        connection = db._db
        info = db.get_map_info()
        self.flags = int(info.get("flags") or 0)
        self.limit = slot_limit(info)
        players = connection.execute(
            "SELECT player_index, internal, name, race, player_type, fixed_start, ally_low, ally_high "
            "FROM map_player ORDER BY player_index").fetchall()
        self.players = players
        self.original_count = len(players)
        self.slot_mask = sum(1 << player[1] for player in players)
        self.priorities = {slot: [low or 0, high or 0] for _, slot, _, _, _, _, low, high in players}

        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        panel = QWidget()
        column = QVBoxLayout(panel)
        upper = QHBoxLayout()
        upper.addWidget(self._player_tab(), 2)
        upper.addWidget(self._ally_tab(), 1)
        column.addLayout(upper, 3)
        column.addWidget(self._team_tab(), 2)
        self.tabs.addTab(panel, "Игроки, кланы и союзы")
        self.player_table.itemChanged.connect(self._name_changed)
        layout.addWidget(self.tabs, 1)

        self.tech_rows = connection.execute("SELECT player_mask, id FROM map_tech ORDER BY pk").fetchall()
        upgrades = connection.execute(
            "SELECT player_mask, id, level, available FROM map_upgrade ORDER BY pk").fetchall()
        self.tech = _RuleTable(self, "unit", 1 << 7, self.tech_rows)
        self.abilities = _RuleTable(self, "ability", 1 << 8, [])
        self.upgrades = _RuleTable(self, "upgrade", 1 << 9, upgrades)
        self._rules = (self.tech, self.abilities, self.upgrades)
        self._catalogs = {}
        for rule, title in zip(self._rules, ("Технологии", "Способности", "Улучшения")):
            self.tabs.addTab(rule, title)
        self.tabs.currentChanged.connect(self._load_rules)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Применить")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self._apply)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _catalog(self, kind):
        if kind not in self._catalogs:
            self._catalogs[kind] = {
                obj.object_id: obj.display_name or obj.object_id for obj in self.db.list_all(kind)
            }
        return self._catalogs[kind]

    def _load_rules(self):
        rule = self.tabs.currentWidget()
        if rule not in self._rules:
            return
        if rule.kind in ("unit", "ability"):
            abilities = self._catalog("ability")
            self.tech.rows = [row for row in self.tech_rows if row[1] not in abilities]
            self.abilities.rows = [row for row in self.tech_rows if row[1] in abilities]
        rule.load_catalog(self._catalog(rule.kind))

    def _player_tab(self):
        tab = QGroupBox("Игроки")
        body = QVBoxLayout(tab)
        bar = QHBoxLayout()
        self.free_slots = QComboBox()
        self.add_player = QPushButton("Добавить игрока")
        self.add_player.clicked.connect(self._add_player)
        bar.addWidget(self.free_slots)
        bar.addWidget(self.add_player)
        bar.addStretch()
        body.addLayout(bar)
        self._refresh_free_slots()
        self.player_table = _table(["Слот", "Имя", "Раса", "Управляет", "Фикс. старт"])
        self.player_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        body.addWidget(self.player_table)
        for player in self.players:
            self._insert_player(player)
        hint = QLabel("После применения выберите «Начальная позиция игрока» в редакторе ландшафта.")
        hint.setWordWrap(True)
        body.addWidget(hint)
        return tab

    def _refresh_free_slots(self):
        self.free_slots.clear()
        for slot in range(self.limit):
            if not self.slot_mask & (1 << slot):
                self.free_slots.addItem(f"Слот {slot + 1}", slot)
        self.add_player.setEnabled(bool(self.free_slots.count()))
        if not self.free_slots.count():
            self.free_slots.addItem("Все слоты заняты")

    def _insert_player(self, player):
        _, slot, name, race, controller, fixed, *_ = player
        row = self.player_table.rowCount()
        self.player_table.insertRow(row)
        item = _readonly(slot + 1)
        if slot < len(PLAYER_COLORS):
            item.setForeground(QColor(PLAYER_COLORS[slot]))
        self.player_table.setItem(row, 0, item)
        self.player_table.setItem(row, 1, QTableWidgetItem(name or ""))
        self.player_table.setCellWidget(row, 2, _choice(RACES, race or 0))
        self.player_table.setCellWidget(row, 3, _choice(CONTROLLERS, controller or 0))
        self.player_table.setItem(row, 4, _checkmark((fixed or 0) & 1))

    def _add_player(self):
        slot = self.free_slots.currentData()
        if slot is None:
            return
        index = max((p[0] for p in self.players), default=-1) + 1
        player = (index, slot, f"Игрок {slot + 1}", 0, 1, 0, 0, 0)
        self.players.append(player)
        self.slot_mask |= 1 << slot
        self.priorities[slot] = [0, 0]
        with QSignalBlocker(self.player_table):
            self._insert_player(player)
        self._refresh_free_slots()
        self.ally_source.addItem(f"{slot + 1} · {player[2]}", slot)
        self._populate_allies()
        for table in (self.teams, *(rule.table for rule in self._rules)):
            for row in range(table.rowCount()):
                button = table.cellWidget(row, 1)
                button.setText(self._mask_label(button.property("playerMask")))
        self.player_table.setCurrentCell(len(self.players) - 1, 1)
        self.player_table.scrollToItem(self.player_table.currentItem())

    def _name_changed(self, item):
        if item.column() == 1:
            slot = self.players[item.row()][1]
            self.ally_source.setItemText(item.row(), f"{slot + 1} · {item.text()}")
            self._populate_allies()

    def _ally_tab(self):
        tab = QGroupBox("Союзы")
        body = QVBoxLayout(tab)
        self.ally_enabled = QCheckBox("Задать приоритеты союзников")
        self.ally_enabled.setChecked(bool(self.flags & (1 << 1)))
        body.addWidget(self.ally_enabled)
        self.ally_source = QComboBox()
        for row, (_, slot, *_values) in enumerate(self.players):
            self.ally_source.addItem(f"{slot + 1} · {self.player_name(row)}", slot)
        form = QFormLayout()
        form.addRow("Игрок", self.ally_source)
        body.addLayout(form)
        self.ally_table = _table(["Союзник", "Приоритет"])
        self.ally_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        body.addWidget(self.ally_table, 1)
        self.ally_source.currentIndexChanged.connect(self._populate_allies)
        self._populate_allies()
        return tab

    def player_name(self, row):
        return self.player_table.item(row, 1).text()

    def _populate_allies(self):
        self.ally_table.setRowCount(0)
        source = self.ally_source.currentData()
        if source is None:
            return
        low, high = self.priorities[source]
        for player, (_, target, *_values) in enumerate(self.players):
            if target == source:
                continue
            row = self.ally_table.rowCount()
            self.ally_table.insertRow(row)
            self.ally_table.setItem(row, 0, _readonly(f"{target + 1} · {self.player_name(player)}"))
            bit = 1 << target
            combo = _choice(PRIORITIES, 2 if high & bit else 1 if low & bit else 0)
            combo.currentIndexChanged.connect(
                lambda value, origin=source, target_bit=bit: self._set_priority(origin, target_bit, value))
            self.ally_table.setCellWidget(row, 1, combo)

    def _set_priority(self, source, bit, value):
        low, high = self.priorities[source]
        self.priorities[source] = [(low & ~bit) | (bit if value == 1 else 0),
                                   (high & ~bit) | (bit if value == 2 else 0)]
        self.ally_enabled.setChecked(True)

    def mask_button(self, mask):
        button = QPushButton(self._mask_label(mask))
        button.setProperty("playerMask", mask)
        button.clicked.connect(lambda: self._edit_mask(button))
        return button

    def _mask_label(self, mask):
        slots = [str(slot + 1) for _, slot, *_ in self.players if mask & (1 << slot)]
        return ", ".join(slots) if slots else "Выбрать игроков…"

    def _edit_mask(self, button):
        mask = int(button.property("playerMask"))
        dialog = QDialog(self)
        dialog.setWindowTitle("Игроки")
        layout = QVBoxLayout(dialog)
        listing = QListWidget()
        for row, (_, slot, *_) in enumerate(self.players):
            item = QListWidgetItem(f"{slot + 1} · {self.player_name(row)}")
            item.setData(Qt.UserRole, slot)
            item.setCheckState(Qt.Checked if mask & (1 << slot) else Qt.Unchecked)
            listing.addItem(item)
        layout.addWidget(listing)
        every = QPushButton("Выбрать всех")
        def select_all():
            for row in range(listing.count()):
                listing.item(row).setCheckState(Qt.Checked)
        every.clicked.connect(select_all)
        layout.addWidget(every)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.Accepted:
            chosen = mask & ~self.slot_mask
            for row in range(listing.count()):
                item = listing.item(row)
                if item.checkState() == Qt.Checked:
                    chosen |= 1 << item.data(Qt.UserRole)
            button.setProperty("playerMask", chosen)
            button.setText(self._mask_label(chosen))
            if self.teams.isAncestorOf(button):
                self.custom_teams.setChecked(True)
                for row in range(self.teams.rowCount()):
                    other = self.teams.cellWidget(row, 1)
                    if other is not button:
                        remaining = int(other.property("playerMask")) & ~(chosen & self.slot_mask)
                        other.setProperty("playerMask", remaining)
                        other.setText(self._mask_label(remaining))

    def _team_tab(self):
        tab = QGroupBox("Кланы и команды")
        body = QVBoxLayout(tab)
        self.custom_teams = QCheckBox("Пользовательские команды")
        self.custom_teams.setChecked(bool(self.flags & (1 << 6)))
        self.fixed_settings = QCheckBox("Фиксированные настройки игроков")
        self.fixed_settings.setChecked(bool(self.flags & (1 << 5)))
        self.fixed_settings.setToolTip(
            "Включите, чтобы при тестировании использовать заданные типы игроков.\n"
            "Без этой настройки F9 в классическом сражении от трёх игроков "
            "заполняет свободные места компьютерами только в тестовой копии.")
        options = QHBoxLayout()
        options.addWidget(self.custom_teams)
        options.addWidget(self.fixed_settings)
        options.addStretch()
        body.addLayout(options)
        self.teams = _table(["Команда", "Игроки", *FORCE_FLAGS.values()])
        self.teams.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        body.addWidget(self.teams, 1)
        for flags, mask, name in self.db._db.execute(
                "SELECT flags, player_mask, name FROM map_force ORDER BY force_index"):
            self._add_team(name or "", flags or 0, mask or 0)
        self.teams.itemChanged.connect(lambda _: self.custom_teams.setChecked(True))
        bar = QHBoxLayout()
        add = QPushButton("Добавить команду")
        add.clicked.connect(self._new_team)
        remove = QPushButton("Убрать команду")
        remove.clicked.connect(self._remove_team)
        bar.addWidget(add)
        bar.addWidget(remove)
        bar.addStretch()
        body.addLayout(bar)
        return tab

    def _new_team(self):
        self._add_team(f"Команда {self.teams.rowCount() + 1}", 1, 0)
        self.custom_teams.setChecked(True)
        self.teams.scrollToBottom()

    def _add_team(self, name, flags, mask):
        row = self.teams.rowCount()
        self.teams.insertRow(row)
        item = QTableWidgetItem(name)
        item.setData(Qt.UserRole, flags & ~sum(FORCE_FLAGS))
        self.teams.setItem(row, 0, item)
        self.teams.setCellWidget(row, 1, self.mask_button(mask))
        for column, flag in enumerate(FORCE_FLAGS, 2):
            self.teams.setItem(row, column, _checkmark(flags & flag))

    def _remove_team(self):
        for row in sorted({index.row() for index in self.teams.selectedIndexes()}, reverse=True):
            self.teams.removeRow(row)

    def _insert_new_slots(self, connection):
        if self.original_count == len(self.players):
            return
        units = self.w3i.with_name("war3mapUnits.doo")
        starts = {}
        if units.is_file():
            try:
                starts = {p.owner: p.xy for p in Placements(units.read_bytes(), True).entries
                          if p.rawcode == "sloc"}
            except ValueError:
                # Newer DOO formats are outside the Classic terrain reader.
                # W3I slots are still editable independently.
                pass
        for index, slot, *_ in self.players[self.original_count:]:
            connection.execute(
                "INSERT INTO map_player (player_index, internal, start_x, start_y, enemy_low, enemy_high) "
                "VALUES (?, ?, ?, ?, 0, 0)", (index, slot, *starts.get(slot, (0., 0.))))

    def _save_scenario(self, connection, original, previous):
        data = build_w3i(connection, original)
        if not self._write_files or data == previous:
            return
        files = {"war3map.w3i": data}
        before = parse_w3i(previous, WtsResolver())
        after = parse_w3i(data, WtsResolver())
        script = self.w3i.with_name("war3map.j")

        def setup(scenario):
            return (scenario["info"]["flags"] & 0x62,
                    [{k: v for k, v in p.items() if k != "name"} for p in scenario["players"]],
                    [(t["flags"], t["player_mask"]) for t in scenario["forces"]])

        changed = setup(before) != setup(after)
        custom = (script.parent / "war3map.lua").is_file() or (script.parent / "Scripts/war3map.j").is_file()
        if changed and script.is_file() and not custom:
            old = script.read_bytes()
            updated = update_scenario_script(old, after)
            custom = updated is None
            if updated is not None and updated != old:
                files[script.name] = updated
                self.script_change = old, updated, after
        if changed and custom:
            QMessageBox.information(self, "Свойства сценария",
                "В карте используется нестандартная настройка игроков. Изменения будут записаны в W3I. "
                "Проверьте слоты и союзы в скрипте карты.")
        self._write_files(files, update_db=connection.commit)

    def _apply(self):
        if not self._can_apply():
            QMessageBox.information(self, "Свойства сценария", "Дождитесь завершения сборки карты.")
            return
        flags = self.flags
        for bit, control in ((1 << 1, self.ally_enabled), (1 << 5, self.fixed_settings),
                             (1 << 6, self.custom_teams),
                             *((rule.flag, rule.custom) for rule in self._rules)):
            flags = flags | bit if control.isChecked() else flags & ~bit
        connection = self.db._db
        self.script_change = None
        try:
            with connection:
                original = self.w3i.read_bytes()
                previous = build_w3i(connection, original)
                self._insert_new_slots(connection)
                current = int(self.db.get_map_info().get("flags") or 0)
                scenario_bits = sum((1 << pos) for pos in (1, 5, 6, 7, 8, 9))
                connection.execute("UPDATE map_info SET flags=? WHERE pk=1",
                                   ((current & ~scenario_bits) | (flags & scenario_bits),))
                for row, (index, slot, _name, _race, _controller, fixed, *_masks) in enumerate(self.players):
                    name = self.player_name(row)
                    if len(name.encode("utf-8")) > 95 or "\x00" in name:
                        raise ValueError(f"Недопустимое имя игрока {slot + 1}. Максимум 95 байт UTF-8.")
                    connection.execute(
                        "UPDATE map_player SET name=?, race=?, player_type=?, fixed_start=?, "
                        "ally_low=?, ally_high=? WHERE player_index=?",
                        (name, self.player_table.cellWidget(row, 2).currentData(),
                         self.player_table.cellWidget(row, 3).currentData(),
                         ((fixed or 0) & ~1) | int(self.player_table.item(row, 4).checkState() == Qt.Checked),
                         *self.priorities[slot], index))

                connection.execute("DELETE FROM map_force")
                for row in range(self.teams.rowCount()):
                    item = self.teams.item(row, 0)
                    name = item.text()
                    if len(name.encode("utf-8")) > 95 or "\x00" in name:
                        raise ValueError(f"Недопустимое имя команды {row + 1}. Максимум 95 байт UTF-8.")
                    mask = int(self.teams.cellWidget(row, 1).property("playerMask"))
                    team_flags = int(item.data(Qt.UserRole))
                    for column, flag in enumerate(FORCE_FLAGS, 2):
                        if self.teams.item(row, column).checkState() == Qt.Checked:
                            team_flags |= flag
                    connection.execute(
                        "INSERT INTO map_force (force_index, flags, player_mask, name) VALUES (?,?,?,?)",
                        (row, team_flags, mask, name))
                if self.tech.loaded or self.abilities.loaded:
                    connection.execute("DELETE FROM map_tech")
                    connection.executemany("INSERT INTO map_tech (player_mask, id) VALUES (?,?)",
                                           self.tech.values() + self.abilities.values())
                if self.upgrades.loaded:
                    connection.execute("DELETE FROM map_upgrade")
                    connection.executemany(
                        "INSERT INTO map_upgrade (player_mask, id, level, available) VALUES (?,?,?,?)",
                        self.upgrades.values())
                self._save_scenario(connection, original, previous)
        except Exception as error:
            QMessageBox.warning(self, "Свойства сценария", str(error))
            return
        self.accept()
