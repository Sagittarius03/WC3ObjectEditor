"""Modeless tools sharing the terrain editor's selection, preview and undo stack."""
from dataclasses import asdict
from pathlib import Path
import json
import math
import struct

from PySide6.QtCore import QPointF, Qt, QSize, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog,
    QLabel, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSpinBox,
    QStackedWidget, QVBoxLayout, QWidget, QScrollArea, QSizePolicy, QGridLayout,
)
from core.landscape_tools import Stamp, layout_points, route, scatter, starter_presets
from core.terrain_section import Section
from core.decoration_tilt import variants
from core.terrain import Placements, TILE_SIZE
from ui.terrain_icons import preset_symbol
from ui.trigger_icons import icon as ui_icon

PAGE_ICONS = ("blocks", "cleanup", "visual", "branch", "map", "blocks")
ACTION_ICONS = {
    "Выделить участок": "map", "Выбрать место": "action",
    "Сохранить выделение": "save", "Удалить": "delete", "Импорт": "import",
    "Экспорт": "open", "В быструю вставку": "action",
    "Сохранить": "save", "Из библиотеки": "add", "Вес": "settings", "Убрать": "delete",
    "Создать": "add", "Имя": "edit", "Назначить выделению": "check", "Снять слой": "close",
    "Показать / скрыть": "expand", "Защитить / снять": "pause", "Выделить слой": "visual",
    "Показать карту путей": "map", "Начать": "play", "Сбросить": "undo",
}



def layer_key(entry):
    return f"{int(entry.unit_file)}:{entry.id}:{entry.rawcode}"


def spin(low, high, value, suffix=""):
    box = QSpinBox()
    box.setRange(low, high)
    box.setValue(value)
    box.setSuffix(suffix)
    return box


def check(text, checked=True):
    box = QCheckBox(text)
    box.setChecked(checked)
    return box


def buttons(*actions):
    row = QHBoxLayout()
    row.setSpacing(7)
    for title, fn in actions:
        button = QPushButton(ui_icon(ACTION_ICONS[title]), title)
        button.setAutoDefault(False)
        button.clicked.connect(lambda _=False, callback=fn: callback())
        row.addWidget(button)
    return row


class Workshop(QDialog):
    pages = ("Композиции", "Кисть декораций", "Расстановка", "Слои", "Проверка пути", "Копирование участка")
    shapes = {"line": "Линия", "circle": "Окружность", "box": "Прямоугольник",
              "curve": "Кривая", "grid": "Сетка", "region": "Контур области"}

    def __init__(self, editor):
        super().__init__(editor, Qt.Tool)
        self.editor = e = editor
        self.setWindowTitle("Ландшафт · Инструменты")
        self.key = e._bookmark_setting_key() + "/workshop"
        try:
            data = json.loads(e._ui_settings.value(self.key, "{}", type=str))
        except ValueError:
            data = {}
        self.compositions = data.get("compositions", {})
        self.brushes = data.get("brushes", {})
        self.direct = None
        self.defaults_installed = data.get("defaults_installed", False)
        self.plan = []
        self.points = []
        self.overlay = None
        self.stage = None
        self.batch = []
        self.root = QVBoxLayout(self)
        self.page = QComboBox()
        self.setObjectName("terrainWorkshop")
        self.setStyleSheet("""
            #terrainWorkshop QComboBox, #terrainWorkshop QSpinBox { min-height: 24px; }
            #terrainWorkshop QPushButton { min-height: 23px; padding: 4px 9px; }
            #terrainWorkshop QListWidget::item { padding: 5px; border-radius: 4px; }
            #terrainWorkshop QListWidget::item:selected { background: #174f85; color: white; }
            #terrainWorkshop #workshopApply { background: #1559ac; color: white; }
            #terrainWorkshop #workshopApply:disabled { background: #232933; color: #8896a9; }
            #terrainWorkshop #workshopMessage { color: #bdcfe5; background: #1b2532; padding: 9px; }
            #terrainWorkshop #workshopPage { font-weight: bold; padding: 6px; }
        """)
        self.page.setObjectName("workshopPage")
        self.page.setIconSize(QSize(22,22))
        for key, name in zip(PAGE_ICONS, self.pages):
            self.page.addItem(ui_icon(key), name)
        self.root.addWidget(self.page)
        self.stack = QStackedWidget()
        scroll = QScrollArea()
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.stack)
        self.root.addWidget(scroll,1)
        self.composition_ui()
        self.brush_ui()
        self.layout_ui()
        self.layers_ui()
        self.route_ui()
        self.section_ui()
        self.message = QLabel()
        self.message.setObjectName("workshopMessage")
        self.message.setWordWrap(True)
        self.message.setMinimumWidth(300)
        self.root.addWidget(self.message)
        self.commands = QWidget()
        actions = buttons(("Начать", self.start), ("Сбросить", self.reset))
        actions.setContentsMargins(0,0,0,0)
        self.commands.setLayout(actions)
        self.root.addWidget(self.commands)
        self.apply = QPushButton(ui_icon("check"), "Вставить на карту")
        self.apply.setObjectName("workshopApply")
        self.apply.setAutoDefault(False)
        self.apply.clicked.connect(self.commit)
        self.root.addWidget(self.apply)
        self.page.currentIndexChanged.connect(self.switch)
        e.mode.currentIndexChanged.connect(self.mode_changed)
        self.switch(0)
        self.load_brush()
        area = editor.screen().availableGeometry()
        self.setMinimumWidth(min(500,area.width()-32))
        self.ensurePolished()
        margins = self.root.contentsMargins()
        width = (self.stack.minimumSizeHint().width() + margins.left() + margins.right()
                 + scroll.verticalScrollBar().sizeHint().width() + 12)
        self.resize(min(max(720, width), area.width()-32), min(710,area.height()-70))
        self.icon_timer = QTimer(self, singleShot=True, interval=120)
        self.icon_timer.timeout.connect(self.refresh_icons)
        if e.icon_cache:
            e.icon_cache.signals.loaded.connect(self.queue_icon_refresh)
        if e.library.thumbs:
            e.library.thumbs.preview.snapshot_ready.connect(self.queue_icon_refresh)

    def form(self):
        panel = QWidget()
        self.stack.addWidget(panel)
        form = QFormLayout(panel)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(9)
        return form

    def open_page(self, index):
        if self.page.currentIndex() == index:
            self.switch(index)
        else:
            self.page.setCurrentIndex(index)
        self.show()
        self.refresh_icons()
        self.raise_()

    def switch(self, index):
        self.reset()
        self.stack.setCurrentIndex(index)
        self.commands.setVisible(index not in (3,5))
        self.apply.setVisible(index < 3 or index == 5)
        self.message.setText((
            "Выделите объекты на карте и сохраните их. Для вставки выберите композицию.",
            "Выберите декорации в библиотеке и добавьте их в кисть. Числа задают относительные веса.",
            "Выберите объект в библиотеке, затем задайте фигуру и шаг в единицах карты.",
            "Выделите объекты на карте. Скрытые и заблокированные слои защищены от выбора.",
            "Выберите юнита в библиотеке или задайте тип движения. Расчёт приблизительный.",
            "Выделите участок двумя щелчками или загрузите его из файла."
        )[index])
        selected_tile = self.tile.currentData()
        self.region.clear()
        for r in self.editor.regions:
            self.region.addItem(r.name, r.region_id)
        self.tile.clear()
        self.tile.addItem("Любое покрытие", None)
        for raw in self.editor.terrain.tiles:
            self.tile.addItem(self.editor.catalog.get(raw, (raw,))[0] + " · " + raw, raw)
        self.tile.setCurrentIndex(max(0,self.tile.findData(selected_tile)))
        self.refresh_layers()

    def mode_changed(self):
        if self.editor.mode.currentData() != "workshop":
            self.clear_preview()

    def reset(self):
        if self.editor.mode.currentData() == "workshop":
            self.editor.set_tool("select")
        self.clear_preview()

    def reject(self):
        self.reset()
        self.hide()

    def clear_preview(self):
        if self.direct:
            self.direct = None
            self.editor.library.quick.viewport().update()
        self.stage = self.destination = None
        self.plan.clear()
        self.points.clear()
        self.batch.clear()
        self.apply.setEnabled(False)
        self.draw([])

    def save(self):
        self.editor._ui_settings.setValue(self.key, json.dumps(
            dict(compositions=self.compositions, brushes=self.brushes, defaults_installed=self.defaults_installed), ensure_ascii=False))

    def composition_ui(self):
        form = self.form()
        self.names = QListWidget()
        self.names.setIconSize(QSize(58, 46))
        self.names.setMinimumHeight(150)
        self.names.setSpacing(2)
        form.addRow(self.names)
        self.rebuild_names()
        form.addRow(buttons(("Сохранить выделение", self.capture), ("Удалить", self.delete_composition)))
        form.addRow(buttons(("Импорт", self.load_file), ("Экспорт", self.export),
                            ("В быструю вставку", self.pin)))
        self.angle = spin(-360, 360, 0, "°")
        self.scale = spin(1, 1000, 100, "%")
        self.mirror = check("Отразить по X", False)
        self.adapt = check("Повторять рельеф")
        form.addRow("Поворот", self.angle)
        form.addRow("Масштаб", self.scale)
        form.addRow(self.mirror)
        form.addRow(self.adapt)
        self.names.currentTextChanged.connect(self.reset)
        for control in (self.angle, self.scale):
            control.valueChanged.connect(self.update_composition)
        self.mirror.toggled.connect(self.update_composition)
        self.adapt.toggled.connect(self.update_composition)

    def preset_icon(self, key):
        prefix, name = key.split(":",1)
        symbol = preset_symbol(name, prefix == "brush")
        if symbol:
            return symbol
        if prefix == "composition":
            return self.icon(name)
        items = self.brushes[name]["items"]
        image = QPixmap(64,64)
        image.fill(QColor("#192f31"))
        painter = QPainter(image)
        for (obj, _), (x,y) in zip(items, ((3,3),(33,3),(3,33))):
            painter.drawPixmap(x,y,28,28,self.object_icon(obj).pixmap(28,28))
        ui_icon("cleanup").paint(painter,33,33,28,28)
        painter.end()
        return QIcon(image)

    def icon(self, name):
        parts = self.compositions[name]
        image = QPixmap(80, 64)
        image.fill(QColor("#131b25"))
        painter = QPainter(image)
        span = max(1, max(max(abs(p["x"]), abs(p["y"])) for p in parts))
        for p in parts[:120]:
            icon = self.object_icon(p["kind"]+":"+p["raw"])
            painter.drawPixmap(int(29+p["x"]*27/span), int(21-p["y"]*20/span), 22, 22, icon.pixmap(22,22))
        painter.end()
        return QIcon(image)

    def rebuild_names(self, selected=""):
        self.names.clear()
        for name in sorted(self.compositions):
            item = QListWidgetItem(preset_symbol(name,False) or self.icon(name), name)
            item.setToolTip(f"{name} · {len(self.compositions[name])} объектов")
            self.names.addItem(item)
            if name == selected:
                self.names.setCurrentItem(item)
        if not self.names.currentItem():
            self.names.setCurrentRow(0)

    def current_name(self):
        return self.names.currentItem().text() if self.names.currentItem() else ""

    def store_composition(self, parts, suggestion=""):
        name, ok = QInputDialog.getText(self, "Композиция", "Название", text=suggestion)
        name = name.strip()
        if ok and name and name not in self.compositions:
            self.compositions[name] = parts
            self.rebuild_names(name)
            self.save()
        elif ok:
            self.message.setText("Введите уникальное название")

    def capture(self):
        e = self.editor
        entries = e._editable_group()
        if not entries or len(entries) > 1000:
            self.message.setText("Выделите от 1 до 1000 объектов")
            return
        cx, cy = (sum(p.xy[i] for p in entries)/len(entries) for i in range(2))
        parts = []
        catalog = {raw:(source,angles) for _,raw,source,angles in variants(e.db)}
        for p in entries:
            kind = e._placement_kind(p)
            x, y = p.xy
            base = e.surface_for(kind, p.rawcode, x, y)
            dz = 0 if p.unit_file and p.z == 0 else p.z-base
            raw, angles = catalog.get(p.rawcode,(p.rawcode,None)) if not p.unit_file else (p.rawcode,None)
            parts.append(asdict(Stamp(kind, raw, x-cx, y-cy, dz, p.angle,
                                      p.scales, p.owner, p.variation, p.tilt or angles)))
        self.store_composition(parts)

    def delete_composition(self):
        name = self.current_name()
        if name and QMessageBox.question(self, "Композиции", f"Удалить «{name}»?") == QMessageBox.Yes:
            del self.compositions[name]
            lib = self.editor.library
            for slots in lib.sets.values():
                for i, key in enumerate(slots):
                    if key == "composition:" + name:
                        slots[i] = None
            lib.update_set()
            self.rebuild_names()
            self.save()

    def install_defaults(self, restore=False):
        if self.defaults_installed and not restore:
            return
        lib = self.editor.library
        compositions, brushes = starter_presets(lib.objects)
        keys = []
        for prefix, group, presets in (("composition", self.compositions, compositions),
                                        ("brush", self.brushes, brushes)):
            for name, preset in presets.items():
                # JSON also converts tuples (scales, weighted items) to lists.
                preset = json.loads(json.dumps(preset))
                if name in group and group[name] != preset:
                    continue
                group.setdefault(name,preset)
                keys.append(prefix+":"+name)
        if not keys:
            return
        if not any(slots[:len(keys)] == keys for slots in lib.sets.values()):
            name = "Стартовые"
            number = 2
            while name in lib.sets:
                name = f"Стартовые {number}"
                number += 1
            lib.sets[name] = keys + [None]*(len(lib.slots())-len(keys))
            current = lib.combo.currentText()
            lib.refresh_collections(True, current if any(lib.slots()) and not restore else name)
        self.defaults_installed = True
        self.rebuild_names(self.current_name())
        current_brush = self.presets.currentText()
        self.presets.clear()
        self.fill_brush_names()
        self.presets.setCurrentText(current_brush)
        self.load_brush()
        self.save()

    def object_icon(self, key):
        e = self.editor
        obj = e.library.objects.get(key)
        if not obj:
            return ui_icon("warning")
        if obj.kind in ("doodad", "destructable") and e.library.thumbs and e.library.thumbs.enabled:
            thumb = e.library.model_icon(key,obj)
            if thumb:
                return thumb
        if e.icon_cache and obj.icon_path:
            return e.icon_cache.get(obj.icon_path)
        return e._kind_icons[obj.kind]

    def queue_icon_refresh(self):
        if self.isVisible() and not self.icon_timer.isActive():
            self.icon_timer.start()

    def refresh_icons(self):
        for row in range(self.names.count()):
            item = self.names.item(row)
            item.setIcon(preset_symbol(item.text(),False) or self.icon(item.text()))
        for row in range(self.mix.count()):
            item = self.mix.item(row)
            item.setIcon(self.object_icon(item.data(Qt.UserRole)[0]))

    def pin(self):
        if self.current_name():
            self.pin_key("composition:" + self.current_name())

    def pin_brush(self):
        if not self.mix.count():
            self.message.setText("Сначала добавьте объекты в кисть")
            return
        saved = self.brushes.get(self.presets.currentText())
        if saved != self.brush_settings() and not self.save_brush():
            return
        self.pin_key("brush:" + self.presets.currentText())

    def pin_key(self, key):
        slots = self.editor.library.slots()
        if key in slots:
            self.message.setText("Уже есть в текущем наборе")
        elif None not in slots:
            self.message.setText("Освободите ячейку в текущем наборе")
        else:
            slots[slots.index(None)] = key
            self.editor.library.update_set()
            self.message.setText("Добавлено в быструю вставку")

    def activate(self, key):
        """Arm a saved preset without opening or changing the user's form."""
        self.reset()
        self.hide()
        e = self.editor
        self.direct = key
        self.stage = 0 if key.startswith("composition:") else 1
        e.set_tool("workshop")
        e.library.quick.viewport().update()
        e.views.currentWidget().setFocus()

    def hover(self, x, y):
        if self.direct and self.stage == 0:
            self.points = [(x,y)]
            self.update_composition()

    def export(self):
        if not self.current_name():
            return
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт композиции", "", "Композиция (*.json)")
        if path:
            try:
                Path(path).write_text(json.dumps(self.compositions[self.current_name()]), encoding="utf8")
            except OSError as error:
                self.message.setText(str(error))

    def load_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Импорт композиции", "", "Композиция (*.json)")
        if path:
            try:
                if Path(path).stat().st_size > 2_000_000:
                    raise ValueError("Файл слишком большой")
                parts = json.loads(Path(path).read_text(encoding="utf8"))
                if not isinstance(parts, list) or not 1 <= len(parts) <= 1000:
                    raise ValueError("Ожидается список от 1 до 1000 объектов")
                self.store_composition([asdict(Stamp.parse(p)) for p in parts], Path(path).stem)
            except (ValueError, TypeError, OSError, OverflowError, RecursionError) as error:
                self.message.setText(str(error))

    def fill_brush_names(self):
        for name in self.brushes:
            self.presets.addItem(preset_symbol(name, True) or ui_icon("cleanup"), name)

    def brush_ui(self):
        form = self.form()
        self.presets = QComboBox()
        self.presets.setIconSize(QSize(22,22))
        self.presets.setPlaceholderText("Новая кисть")
        form.addRow("Набор", self.presets)
        form.addRow(buttons(("Создать", self.new_brush), ("Сохранить", self.save_brush)))
        form.addRow(buttons(("В быструю вставку", self.pin_brush), ("Удалить", self.delete_brush)))
        self.mix = QListWidget()
        self.mix.setMinimumHeight(130)
        self.mix.setIconSize(QSize(24,24))
        self.mix.itemDoubleClicked.connect(lambda *_: self.weight())
        form.addRow(self.mix)
        form.addRow(buttons(("Из библиотеки", self.add_choice), ("Вес", self.weight),
                            ("Убрать", lambda: self.mix.takeItem(self.mix.currentRow()))))
        self.radius, self.density = spin(16,4096,256), spin(1,100,10)
        self.spacing = spin(1,4096,90)
        self.low, self.high = spin(1,1000,80,"%"), spin(1,1000,130,"%")
        self.slope = spin(0,90,40,"°")
        self.tile = QComboBox()
        self.random_angle = check("Случайный поворот")
        self.random_variant = check("Случайная вариация")
        self.dry = check("Исключить воду")
        self.fields = ("radius","density","spacing","low","high","slope")
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(7)
        for i, (label, field) in enumerate((
                ("Радиус", "radius"), ("Попыток за шаг", "density"),
                ("Мин. интервал", "spacing"), ("Макс. уклон", "slope"),
                ("Масштаб от", "low"), ("Масштаб до", "high"))):
            row, column = divmod(i, 2)
            grid.addWidget(QLabel(label),row,column*2)
            control = getattr(self,field)
            control.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            grid.addWidget(control,row,column*2+1)
        grid.setColumnStretch(1,1)
        grid.setColumnStretch(3,1)
        form.addRow(grid)
        form.addRow("Текстура", self.tile)
        flags = QHBoxLayout()
        for box in (self.random_angle, self.random_variant):
            flags.addWidget(box)
        form.addRow(flags)
        form.addRow(self.dry)
        self.fill_brush_names()
        self.presets.activated.connect(self.load_brush)
        self.low.valueChanged.connect(lambda v: self.high.setValue(max(v,self.high.value())))
        self.high.valueChanged.connect(lambda v: self.low.setValue(min(v,self.low.value())))

    def choice(self, key, weight):
        obj = self.editor.library.objects.get(key)
        item = QListWidgetItem(self.object_icon(key), f"{obj.display_name if obj else key}     ·     вес {weight}")
        item.setData(Qt.UserRole, (key,weight))
        self.mix.addItem(item)
        self.mix.setCurrentItem(item)

    def add_choice(self):
        key = self.editor.library.active
        if key and key.startswith(("doodad:", "destructable:")):
            self.choice(key, 1)
        else:
            self.message.setText("Выберите декорацию или разрушаемый объект в библиотеке")

    def weight(self):
        item = self.mix.currentItem()
        if item:
            key, weight = item.data(Qt.UserRole)
            value, ok = QInputDialog.getInt(self, "Кисть", "Относительный вес", weight, 1, 10000)
            if ok:
                self.mix.takeItem(self.mix.currentRow())
                self.choice(key, value)

    def choices(self):
        return [list(self.mix.item(i).data(Qt.UserRole)) for i in range(self.mix.count())]

    def new_brush(self):
        self.reset()
        self.presets.setCurrentIndex(-1)
        self.mix.clear()
        self.tile.setCurrentIndex(0)
        for field, value in zip(self.fields, (256,10,90,80,130,40)):
            getattr(self,field).setValue(value)
        for control in (self.random_angle, self.random_variant, self.dry):
            control.setChecked(True)
        self.message.setText("Выберите декорацию и нажмите «Из библиотеки». Двойной щелчок меняет вес.")

    def save_brush(self):
        if not self.mix.count():
            return
        name, ok = QInputDialog.getText(self, "Кисть", "Название")
        name = name.strip()
        if not ok or not name:
            return
        if name in self.brushes and QMessageBox.question(self, "Кисть", "Заменить кисть?") != QMessageBox.Yes:
            return
        self.brushes[name] = self.brush_settings()
        self.editor.library.quick.viewport().update()
        self.presets.clear()
        self.fill_brush_names()
        self.presets.setCurrentText(name)
        self.save()
        return True

    def load_brush(self):
        preset = self.brushes.get(self.presets.currentText())
        if preset:
            self.reset()
            self.mix.clear()
            for key, weight in preset["items"]:
                self.choice(key,weight)
            for f,v in zip(self.fields,preset["values"]):
                getattr(self,f).setValue(v)
            for b,v in zip((self.random_angle,self.random_variant,self.dry),preset["flags"]):
                b.setChecked(v)
            self.tile.setCurrentIndex(max(0,self.tile.findData(preset["tile"])))

    def delete_brush(self):
        if self.presets.currentIndex() >= 0 and QMessageBox.question(self, "Кисть", "Удалить набор?") == QMessageBox.Yes:
            lib = self.editor.library
            for slots in lib.sets.values():
                for i,key in enumerate(slots):
                    if key == "brush:" + self.presets.currentText():
                        slots[i] = None
            lib.update_set()
            del self.brushes[self.presets.currentText()]
            self.presets.removeItem(self.presets.currentIndex())
            self.mix.clear()
            self.load_brush()
            self.save()

    def layout_ui(self):
        form = self.form()
        self.shape = QComboBox()
        for key, name in self.shapes.items():
            self.shape.addItem(name,key)
        self.step = spin(8,8192,128)
        self.turn = check("Поворачивать вдоль линии")
        self.region = QComboBox()
        form.addRow("Фигура", self.shape)
        form.addRow("Шаг", self.step)
        form.addRow(self.turn)
        form.addRow("Область", self.region)
        self.shape.currentIndexChanged.connect(self.reset)

    def layers_ui(self):
        form = self.form()
        self.layers = QListWidget()
        form.addRow(self.layers)
        form.addRow(buttons(("Создать", self.new_layer), ("Имя", lambda: self.new_layer(True)),
                            ("Удалить", self.remove_layer)))
        form.addRow(buttons(("Назначить выделению", self.assign_layer), ("Снять слой", lambda: self.assign_layer(True))))
        form.addRow(buttons(("Показать / скрыть", lambda: self.toggle("hidden")),
                            ("Защитить / снять", lambda: self.toggle("locked"))))
        form.addRow(buttons(("Выделить слой", self.select_layer)))

    def layer(self):
        return self.layers.currentItem().data(Qt.UserRole) if self.layers.currentItem() else None

    def refresh_layers(self, selected=None):
        name = selected or self.layer()
        self.layers.clear()
        e = self.editor
        for key, flags in e.layers.items():
            label = ("× " if flags["hidden"] else "● ") + ("🔒 " if flags["locked"] else "")
            item = QListWidgetItem(f"{label}{key}  ({list(e.layer_members.values()).count(key)})")
            item.setData(Qt.UserRole,key)
            self.layers.addItem(item)
            if key == name:
                self.layers.setCurrentItem(item)
        if not self.layers.currentItem():
            self.layers.setCurrentRow(0)

    def new_layer(self, rename=False):
        old = self.layer() if rename else None
        name, ok = QInputDialog.getText(self, "Слой", "Название", text=old or "")
        name = name.strip()
        e = self.editor
        if ok and name and name not in e.layers:
            e.checkpoint()
            e.layers[name] = e.layers.pop(old) if old else dict(hidden=False,locked=False)
            if old:
                for key, value in e.layer_members.items():
                    if value == old:
                        e.layer_members[key] = name
            self.refresh_layers(name)

    def remove_layer(self):
        name, e = self.layer(), self.editor
        if name and QMessageBox.question(self, "Удаление слоя", "Удалить слой, сохранив объекты?") == QMessageBox.Yes:
            e.checkpoint()
            del e.layers[name]
            e.layer_members = {k:v for k,v in e.layer_members.items() if v != name}
            self.layers_changed()

    def assign_layer(self, clear=False):
        e = self.editor
        if e.selection and (clear or self.layer()):
            e.checkpoint()
            for p in e.selection:
                if clear:
                    e.layer_members.pop(layer_key(p),None)
                else:
                    e.layer_members[layer_key(p)] = self.layer()
            self.layers_changed()

    def toggle(self, flag):
        name, e = self.layer(), self.editor
        if name:
            e.checkpoint()
            e.layers[name][flag] = not e.layers[name][flag]
            self.layers_changed()

    def layers_changed(self):
        e = self.editor
        e.select_entry(None)
        e.refresh_placements()
        self.refresh_layers()

    def select_layer(self):
        e = self.editor
        if self.layer():
            e.mixed.setChecked(True)
            e._activate_object_layer("unit")
            e._update_selection([p for p in e._visible_selectable_entries()
                                 if e.layer_members.get(layer_key(p)) == self.layer()])

    def section_ui(self):
        form = self.form()
        self.section = self.destination = None
        self.section_info = QLabel("Участок не выбран")
        form.addRow(self.section_info)
        form.addRow(buttons(("Выделить участок", self.start), ("Выбрать место", self.target_section)))
        self.turns = QComboBox()
        self.turns.addItems(["0°", "90°", "180°", "270°"])
        self.section_mirror = check("Отразить по горизонтали до поворота", False)
        form.addRow("Поворот против часовой стрелки", self.turns)
        form.addRow(self.section_mirror)
        self.section_flags = [check(label) for label in (
            "Рельеф, покрытия и вода", "Карта проходимости", "Юниты, здания и предметы",
            "Декорации и разрушаемые объекты")]
        for box in self.section_flags:
            form.addRow(box)
        form.addRow(buttons(("Импорт", self.load_section), ("Экспорт", self.export_section)))
        hint = QLabel("Покрытие и проходимость заменяются. Объекты добавляются к существующим. "
                      "Стартовые позиции, триггеры и определения объектов не переносятся.")
        hint.setWordWrap(True)
        form.addRow(hint)
        self.turns.currentIndexChanged.connect(self.preview_section)
        self.section_mirror.toggled.connect(self.preview_section)

    def load_section(self):
        path, _ = QFileDialog.getOpenFileName(self, "Загрузить участок", "", "Участок (*.w3section)")
        if path:
            try:
                with open(path, "rb") as stream:
                    data = stream.read(32*1024**2+1)
                if len(data)>32*1024**2:
                    raise ValueError("Размер файла превышает 32 МБ.")
                self.section = Section.decode(data)
                self.target_section()
            except (OSError, ValueError, struct.error) as exc:
                self.message.setText(str(exc))

    def export_section(self):
        if not self.section:
            self.message.setText("Сначала выделите участок.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить участок", "Участок.w3section",
                                               "Участок (*.w3section)")
        if path:
            try:
                Path(path).write_bytes(self.section.encode())
            except OSError as exc:
                self.message.setText(str(exc))

    def target_section(self):
        if not self.section:
            self.message.setText("Сначала выделите или загрузите участок.")
            return
        self.reset()
        self.stage = 6
        self.editor.set_tool("workshop")
        w,h = self.section.size(0)
        self.section_info.setText(f"{w} × {h} клеток · объектов {len(self.section.objects)}")
        self.message.setText("Укажите нижний левый угол вставки. Место можно изменить повторным щелчком.")
        self.editor.activateWindow()

    def section_point(self, pos):
        e = self.editor
        t = e.terrain
        x,y = (round((v-origin)/128) for v,origin in zip(pos,(t.x,t.y)))
        if self.stage == 6:
            self.destination = (x,y)
            self.preview_section()
            return
        if not self.points:
            self.points.append((x,y))
            self.draw([(t.x+x*128,t.y+y*128)])
            self.message.setText("Укажите противоположный угол участка.")
            return
        a,b = self.points[0]
        try:
            self.section = Section.capture(t,e.pathing,e.units.entries+e.decoration.entries,
                                           min(x,a),min(y,b),abs(x-a),abs(y-b))
            catalog = {raw:(source,angles) for _,raw,source,angles in variants(e.db)}
            for obj in self.section.objects:
                if not obj.unit_file and obj.rawcode in catalog:
                    source, angles = catalog[obj.rawcode]
                    obj.raw[:4] = source.encode("ascii")
                    obj.tilt = obj.tilt or angles
        except ValueError as exc:
            self.message.setText(str(exc))
            return
        self.target_section()
        self.section_border(min(x,a),min(y,b),abs(x-a),abs(y-b),"#67c7ff")

    def section_border(self,x,y,w,h,color):
        t = self.editor.terrain
        corners = [(x,y),(x+w,y),(x+w,y+h),(x,y+h),(x,y)]
        self.draw([(t.x+128*i,t.y+128*j) for i,j in corners],color,line=True)

    def preview_section(self, *_):
        if self.stage != 6 or not self.destination:
            return
        x,y = self.destination
        w,h = self.section.size(self.turns.currentIndex())
        t = self.editor.terrain
        valid = min(x,y)>=0 and x+w<t.width and y+h<t.height
        self.section_border(x,y,w,h,"#58edab" if valid else "#ff5959")
        self.apply.setEnabled(valid)
        self.message.setText(f"Вставка {w} × {h} · выберите место или подтвердите." if valid
                             else "Участок выходит за границы карты.")

    def commit_section(self):
        e = self.editor
        ground, paths, units, decor = (box.isChecked() for box in self.section_flags)
        if (ground or paths) and e.lock_terrain_action.isChecked():
            self.message.setText("Рельеф защищён. Снимите защиту или отключите рельеф и проходимость.")
            return
        try:
            t,p,added = self.section.paste(e.terrain,e.pathing,*self.destination,self.turns.currentIndex(),
                                          self.section_mirror.isChecked(),ground,paths,
                                          e.units if units else None,e.decoration if decor else None)
            kinds = {}
            for obj in added:
                kind = e._placement_kind(obj)
                if f"{kind}:{obj.rawcode}" not in e.library.objects:
                    raise ValueError(f"В карте нет объекта {obj.rawcode}. Отключите соответствующую категорию.")
                if obj.unit_file:
                    kinds[obj.id] = kind
            if not added and not ground and not paths:
                raise ValueError("Нет данных для вставки.")
        except (ValueError, struct.error) as exc:
            self.message.setText(str(exc))
            return
        e.checkpoint()
        self.reset()
        e.terrain, e.pathing = t,p
        for obj in added:
            (e.units if obj.unit_file else e.decoration).entries.append(obj)
        e.managed.update(kinds)
        e.refresh_palette()
        e.refresh_scene()
        self.message.setText(f"Участок вставлен · добавлено объектов {len(added)}. Для повтора нажмите «Выбрать место».")

    def route_ui(self):
        form = self.form()
        self.travel = QComboBox()
        for value,title in (("unit","По выбранному юниту"),("foot","Пешком"),("fly","Полёт"),
                            ("float","По воде"),("amph","Амфибия")):
            self.travel.addItem(title,value)
        self.clearance = spin(0,512,16)
        form.addRow("Движение", self.travel)
        form.addRow("Радиус", self.clearance)
        form.addRow(buttons(("Показать карту путей", lambda: self.editor.path_overlay.setChecked(True))))

    def start(self):
        e = self.editor
        self.reset()
        index = self.page.currentIndex()
        if index == 3:
            self.select_layer()
            return
        if index == 0 and not self.current_name():
            self.message.setText("Сначала сохраните или импортируйте композицию")
            return
        if index == 1 and not self.choices():
            self.message.setText("Добавьте хотя бы одну декорацию")
            return
        if index == 2 and not e.library.active:
            self.message.setText("Выберите объект в библиотеке")
            return
        if index == 4 and self.travel.currentData() == "unit" and not (e.library.active or "").startswith("unit:"):
            self.message.setText("Выберите юнита в библиотеке")
            return
        self.stage = index
        e.set_tool("workshop")
        e.activateWindow()
        self.message.setText(("Щёлкните на карте для предпросмотра.",
                              "Проведите кистью по карте, затем подтвердите вставку.",
                              "Укажите начало и конец. Для кривой третья точка задаёт изгиб.",
                              "", "Укажите начало и конец пути.", "Укажите первый угол участка.")[index])
        if index == 2 and self.shape.currentData() == "region":
            r = next((r for r in e.regions if r.region_id == self.region.currentData()), None)
            if not r:
                self.message.setText("На карте нет выбранной области")
                return
            self.points = [(r.left,r.bottom)]
            self.point((r.right,r.top))

    def draw(self, coords, color="#58edab", line=False):
        e = self.editor
        if self.overlay is not None:
            e.canvas.scene().removeItem(self.overlay)
            self.overlay = None
        path = QPainterPath()
        points = []
        c = QColor(color)
        for i,(x,y) in enumerate(coords):
            sx, sy = e.scene_point(x,y)
            points.append([sx,e.terrain.height-1-sy])
            if line:
                (path.lineTo if i else path.moveTo)(sx,sy)
            else:
                path.addEllipse(QPointF(sx,sy),.27,.27)
        if points:
            self.overlay = e.canvas.scene().addPath(path,QPen(c,.13))
            self.overlay.setZValue(12)
        e.viewport3d.bridge.toolPreview.emit(json.dumps([points,c.redF(),c.greenF(),c.blueF(),line]))

    def point(self, pos, begin=True):
        e = self.editor
        if self.stage is None or (not begin and self.stage != 1):
            return
        try:
            if self.stage in (5,6):
                self.section_point(pos)
                return
            if self.stage == 1:
                radius = self.brush_settings()["values"][0] if self.direct else self.radius.value()
                if not self.batch or math.dist(pos,self.batch[-1]) > radius*.35:
                    self.batch.append(pos)
                    self.draw(self.batch)
                return
            if self.stage == 0:
                self.points = [pos]
                self.update_composition()
                if self.direct:
                    self.commit()
                return
            shape = self.shape.currentData()
            needed = 3 if self.stage == 2 and shape == "curve" else 2
            if len(self.points) >= needed:
                self.points.clear()
                self.plan.clear()
                self.apply.setEnabled(False)
            self.points.append(pos)
            self.draw(self.points)
            if len(self.points) < needed:
                return
            if self.stage == 4:
                self.find_path()
                return
            kind, raw = e.library.active.split(":",1)
            layout = layout_points("box" if shape == "region" else shape, self.points, self.step.value())
            self.plan = [Stamp(kind, raw, x, y, angle=e.angle.value()+(a if self.turn.isChecked() else 0),
                               scales=tuple(s.value()/100 for s in e.scale_values),
                               owner=e.owner.currentData() or 0, variation=e.variation_value.value())
                         for x,y,a in layout]
            self.preview()
        except (ValueError, TypeError) as error:
            self.message.setText(str(error))

    def update_composition(self):
        if self.stage == 0 and self.points:
            self.plan = [Stamp(**p).transform(self.points[0],self.angle.value(),self.scale.value()/100,
                                               self.mirror.isChecked())
                         for p in self.compositions[self.direct[12:] if self.direct else self.current_name()]]
            self.preview()

    def brush_settings(self):
        if self.direct:
            return self.brushes[self.direct.split(":",1)[1]]
        return dict(items=self.choices(), tile=self.tile.currentData(),
                    values=[getattr(self,f).value() for f in self.fields],
                    flags=[b.isChecked() for b in (self.random_angle,self.random_variant,self.dry)])

    def finish_stroke(self):
        if not self.batch or self.stage != 1:
            return
        e, t = self.editor, self.editor.terrain
        choices, counts = [], {}
        settings = self.brush_settings()
        radius, density, spacing, low, high, slope_limit = settings["values"]
        rotate, variants, dry = settings["flags"]
        tile = settings["tile"]
        for key, weight in settings["items"]:
            if key not in e.library.objects:
                self.feedback(f"Нет объекта {key}")
                self.batch.clear()
                return
            kind, raw = key.split(":",1)
            choices.append((Stamp(kind,raw,angle=e.angle.value()),weight))
            if variants:
                field = "dvar" if kind == "doodad" else "bvar"
                try:
                    counts[raw] = min(256,max(1,int(e.db.effective_value(kind,raw,field) or 1)))
                except (TypeError,ValueError):
                    counts[raw] = 1
        def allowed(obj,x,y):
            i,j = math.floor((x-t.x)/128), math.floor((y-t.y)/128)
            if not (0 <= i < t.width-1 and 0 <= j < t.height-1):
                return False
            if tile and (tile not in t.tiles or t.tile(i,j) != t.tiles.index(tile)):
                return False
            offset = t.offset(i,j)
            if dry and t.points[offset+4] & 64:
                level = struct.unpack_from("<H", t.points, offset+2)[0] & 0x3fff
                if (level-8192)/4 + e.water_offset*TILE_SIZE > t.height_at(x,y):
                    return False
            slope = math.hypot(t.height_at(x+32,y)-t.height_at(x-32,y),
                               t.height_at(x,y+32)-t.height_at(x,y-32))
            return math.degrees(math.atan(slope/64)) <= slope_limit
        occupied = [p.xy for p in e.decoration.entries] + [(p.x,p.y) for p in self.plan]
        if len(self.plan) < 1000:
            self.plan += scatter(self.batch,choices,radius,density,spacing,
                                 (low/100,high/100),counts,allowed,
                                 occupied,rotate=rotate,limit=1000-len(self.plan))
        self.batch.clear()
        self.preview()
        if self.direct:
            if self.plan:
                self.commit()
            else:
                self.feedback("Нет подходящих точек для кисти")

    def find_path(self):
        e = self.editor
        if e._object_paths is None:
            e.ensure_object_paths()
            self.message.setText("Дождитесь загрузки проходимости и повторите выбор")
            return
        move, radius = self.travel.currentData(), self.clearance.value()
        if move == "unit":
            raw = e.rawcode.text()
            move = e.path_profile("unit",raw)[1]
            try:
                radius = float(e.db.effective_value("unit",raw,"ucol") or 0)
            except (TypeError,ValueError):
                radius = 16
        grid = e.walkable_grid(move,radius)
        t = e.terrain
        points = [(math.floor((x-t.x)/32),math.floor((y-t.y)/32)) for x,y in self.points]
        cells = route(grid,*points)
        if cells:
            self.draw([(t.x+32*x+16,t.y+32*y+16) for x,y in cells],line=True)
            self.message.setText(f"Путь найден · {len(cells)} ячеек · радиус {radius:g}")
        else:
            self.draw(self.points,"#ff5959")
            e.path_overlay.setChecked(True)
            self.message.setText("Проход не найден. Включена карта препятствий.")

    def feedback(self, text):
        (self.editor.status if self.direct else self.message).setText(text)

    def preview(self):
        self.draw([(p.x,p.y) for p in self.plan])
        if self.direct:
            return
        self.message.setText(f"Предпросмотр · {len(self.plan)} объектов. Esc — отмена")
        self.apply.setEnabled(bool(self.plan))

    def commit(self):
        if self.stage == 6 and self.destination:
            self.commit_section()
            return
        if not self.plan:
            return
        e = self.editor
        flat = self.stage == 0 and not self.adapt.isChecked()
        staged = []
        last_ids = {f.unit_file:max((p.id for p in f.entries),default=-1) for f in (e.units,e.decoration)}
        for p in self.plan:
            if f"{p.kind}:{p.raw}" not in e.library.objects or p.raw == "sloc":
                self.feedback(f"Объект недоступен для вставки · {p.raw}")
                return
            if not e.canvas.sceneRect().contains(QPointF(*e.scene_point(p.x,p.y))):
                self.feedback("Часть объектов выходит за границу карты")
                return
            z = e.surface_for(p.kind,p.raw,*(self.points[0] if flat else (p.x,p.y))) + p.z
            unit = p.kind in ("unit","item")
            last_ids[unit] += 1
            entry = Placements.create(p.raw,p.x,p.y,z,p.angle,p.scales[0],p.owner,unit,last_ids[unit])
            entry.scales = p.scales
            entry.variation = p.variation
            entry.tilt = p.tilt
            staged.append((entry,p.kind))
        e.checkpoint()
        entries = []
        for entry, kind in staged:
            entries.append(entry)
            if entry.unit_file:
                e.units.entries.append(entry)
                e.managed[entry.id] = kind
            else:
                e.decoration.entries.append(entry)
        if self.stage == 0 and len(entries)>1:
            e.groups.append(frozenset(map(layer_key,entries)))
        if self.direct:
            self.plan.clear()
            self.points.clear()
            self.draw([])
        else:
            self.reset()
            e.mixed.setChecked(True)
        e._update_selection(entries)
        e.refresh_placements()
        self.feedback(f"Добавлено объектов · {len(entries)}")
