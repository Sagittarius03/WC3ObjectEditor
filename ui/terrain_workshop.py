"""Modeless tools sharing the terrain editor's selection, preview and undo stack."""
from dataclasses import asdict, replace
from pathlib import Path
import json
import math

import numpy as np
from PySide6.QtCore import QPointF, Qt, QSize
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog,
    QLabel, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSpinBox,
    QStackedWidget, QVBoxLayout, QWidget,
)
from core.landscape_tools import Stamp, layout_points, route, scatter, walkable_grid
from core.terrain import Placements, TILE_SIZE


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
    for title, fn in actions:
        button = QPushButton(title)
        button.setAutoDefault(False)
        button.clicked.connect(lambda _=False, callback=fn: callback())
        row.addWidget(button)
    return row


class Workshop(QDialog):
    pages = ("Композиции", "Кисть декораций", "Расстановка", "Слои", "Проверка пути")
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
        self.plan = []
        self.points = []
        self.overlay = None
        self.stage = None
        self.batch = []
        self.root = QVBoxLayout(self)
        self.page = QComboBox()
        self.page.addItems(self.pages)
        self.root.addWidget(self.page)
        self.stack = QStackedWidget()
        self.root.addWidget(self.stack)
        self.composition_ui()
        self.brush_ui()
        self.layout_ui()
        self.layers_ui()
        self.route_ui()
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setMinimumWidth(300)
        self.root.addWidget(self.message)
        self.root.addLayout(buttons(("Начать", self.start), ("Сбросить", self.reset)))
        self.apply = QPushButton("Вставить на карту")
        self.apply.setAutoDefault(False)
        self.apply.clicked.connect(self.commit)
        self.root.addWidget(self.apply)
        self.page.currentIndexChanged.connect(self.switch)
        e.mode.currentIndexChanged.connect(self.mode_changed)
        self.switch(0)

    def form(self):
        panel = QWidget()
        self.stack.addWidget(panel)
        return QFormLayout(panel)

    def open_page(self, index):
        self.reset()
        self.page.setCurrentIndex(index)
        self.switch(index)
        self.show()
        self.raise_()

    def switch(self, index):
        self.reset()
        self.stack.setCurrentIndex(index)
        self.apply.setVisible(index < 3)
        self.message.setText((
            "Выделите объекты на карте и сохраните их. Для вставки выберите композицию.",
            "Выберите декорации в библиотеке и добавьте их в кисть. Числа задают относительные веса.",
            "Выберите объект в библиотеке, затем задайте фигуру и шаг в единицах карты.",
            "Выделите объекты на карте. Скрытые и заблокированные слои защищены от выбора.",
            "Выберите юнита в библиотеке или задайте тип движения. Расчёт приблизительный."
        )[index])
        self.region.clear()
        for r in self.editor.regions:
            self.region.addItem(r.name, r.region_id)
        self.tile.clear()
        self.tile.addItem("Любое покрытие", None)
        for raw in self.editor.terrain.tiles:
            self.tile.addItem(self.editor.catalog.get(raw, (raw,))[0] + " · " + raw, raw)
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
        self.stage = None
        self.plan.clear()
        self.points.clear()
        self.batch.clear()
        self.apply.setEnabled(False)
        self.draw([])

    def save(self):
        self.editor._ui_settings.setValue(self.key, json.dumps(
            dict(compositions=self.compositions, brushes=self.brushes), ensure_ascii=False))

    def composition_ui(self):
        form = self.form()
        self.names = QListWidget()
        self.names.setIconSize(QSize(66, 54))
        self.names.setMaximumHeight(162)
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

    def icon(self, name):
        parts = self.compositions[name]
        image = QPixmap(80, 64)
        image.fill(QColor("#131b25"))
        painter = QPainter(image)
        span = max(1, max(max(abs(p["x"]), abs(p["y"])) for p in parts))
        for p in parts[:120]:
            obj = self.editor.library.objects.get(p["kind"]+":"+p["raw"])
            if obj:
                icon = self.editor.icon_cache.get(obj.icon_path) if self.editor.icon_cache else self.editor._kind_icons[obj.kind]
                painter.drawPixmap(int(29+p["x"]*27/span), int(21-p["y"]*20/span), 22, 22, icon.pixmap(22,22))
        painter.end()
        return QIcon(image)

    def rebuild_names(self, selected=""):
        self.names.clear()
        for name in sorted(self.compositions):
            item = QListWidgetItem(self.icon(name), name)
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
        for p in entries:
            kind = e._placement_kind(p)
            x, y = p.xy
            base = e.surface_for(kind, p.rawcode, x, y)
            dz = 0 if p.unit_file and p.z == 0 else p.z-base
            parts.append(asdict(Stamp(kind, p.rawcode, x-cx, y-cy, dz, p.angle,
                                      p.scales, p.owner, p.variation)))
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

    def pin(self):
        slots = self.editor.library.slots()
        if None not in slots:
            self.message.setText("Освободите ячейку в текущем наборе")
        elif self.current_name():
            slots[slots.index(None)] = "composition:" + self.current_name()
            self.editor.library.update_set()

    def activate(self, name):
        self.open_page(0)
        self.names.setCurrentItem(self.names.findItems(name, Qt.MatchExactly)[0])
        self.start()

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

    def brush_ui(self):
        form = self.form()
        self.presets = QComboBox()
        self.presets.addItems(self.brushes)
        form.addRow("Кисть", self.presets)
        form.addRow(buttons(("Загрузить", self.load_brush), ("Сохранить", self.save_brush),
                            ("Удалить", self.delete_brush)))
        self.mix = QListWidget()
        self.mix.setMaximumHeight(110)
        form.addRow(self.mix)
        form.addRow(buttons(("+ Из библиотеки", self.add_choice), ("Вес", self.weight),
                            ("Убрать", lambda: self.mix.takeItem(self.mix.currentRow()))))
        self.radius, self.density = spin(16,4096,256), spin(1,100,10)
        self.spacing = spin(1,4096,90)
        self.low, self.high = spin(1,1000,80), spin(1,1000,130)
        self.slope = spin(0,90,40,"°")
        self.tile = QComboBox()
        self.random_angle = check("Случайный поворот")
        self.random_variant = check("Случайная вариация")
        self.dry = check("Исключить воду")
        self.fields = ("radius","density","spacing","low","high","slope")
        for label, field in zip(("Радиус","Попыток за шаг","Мин. расстояние","Масштаб от, %","До, %","Макс. уклон"), self.fields):
            form.addRow(label, getattr(self,field))
        form.addRow("Текстура", self.tile)
        for box in (self.random_angle, self.random_variant, self.dry):
            form.addRow(box)

    def choice(self, key, weight):
        obj = self.editor.library.objects.get(key)
        item = QListWidgetItem(f"{weight}  ·  {obj.display_name if obj else key}")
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
        return [self.mix.item(i).data(Qt.UserRole) for i in range(self.mix.count())]

    def save_brush(self):
        if not self.mix.count():
            return
        name, ok = QInputDialog.getText(self, "Кисть", "Название")
        name = name.strip()
        if not ok or not name:
            return
        if name in self.brushes and QMessageBox.question(self, "Кисть", "Заменить кисть?") != QMessageBox.Yes:
            return
        self.brushes[name] = dict(items=self.choices(), tile=self.tile.currentData(),
                                  values=[getattr(self,f).value() for f in self.fields],
                                  flags=[b.isChecked() for b in (self.random_angle,self.random_variant,self.dry)])
        self.presets.clear()
        self.presets.addItems(self.brushes)
        self.presets.setCurrentText(name)
        self.save()

    def load_brush(self):
        preset = self.brushes.get(self.presets.currentText())
        if preset:
            self.mix.clear()
            for key, weight in preset["items"]:
                self.choice(key,weight)
            for f,v in zip(self.fields,preset["values"]):
                getattr(self,f).setValue(v)
            for b,v in zip((self.random_angle,self.random_variant,self.dry),preset["flags"]):
                b.setChecked(v)
            self.tile.setCurrentIndex(max(0,self.tile.findData(preset["tile"])))

    def delete_brush(self):
        if self.presets.count() and QMessageBox.question(self, "Кисть", "Удалить набор?") == QMessageBox.Yes:
            del self.brushes[self.presets.currentText()]
            self.presets.removeItem(self.presets.currentIndex())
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
                              "", "Укажите начало и конец пути.")[index])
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
            if self.stage == 1:
                if not self.batch or math.dist(pos,self.batch[-1]) > self.radius.value()*.35:
                    self.batch.append(pos)
                    self.draw(self.batch)
                return
            if self.stage == 0:
                self.points = [pos]
                self.update_composition()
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
                         for p in self.compositions[self.current_name()]]
            self.preview()

    def finish_stroke(self):
        if not self.batch or self.stage != 1:
            return
        e, t = self.editor, self.editor.terrain
        choices, counts = [], {}
        for key, weight in self.choices():
            if key not in e.library.objects:
                self.message.setText(f"Нет объекта {key}")
                self.batch.clear()
                return
            kind, raw = key.split(":",1)
            choices.append((Stamp(kind,raw,angle=e.angle.value()),weight))
            if self.random_variant.isChecked():
                field = "dvar" if kind == "doodad" else "bvar"
                try:
                    counts[raw] = min(256,max(1,int(e.db.effective_value(kind,raw,field) or 1)))
                except (TypeError,ValueError):
                    counts[raw] = 1
        def allowed(obj,x,y):
            i,j = math.floor((x-t.x)/128), math.floor((y-t.y)/128)
            if not (0 <= i < t.width-1 and 0 <= j < t.height-1):
                return False
            if self.tile.currentData() and t.tile(i,j) != t.tiles.index(self.tile.currentData()):
                return False
            if self.dry.isChecked() and t.points[t.offset(i,j)+4] & 64:
                return False
            slope = math.hypot(t.height_at(x+32,y)-t.height_at(x-32,y),
                               t.height_at(x,y+32)-t.height_at(x,y-32))
            return math.degrees(math.atan(slope/64)) <= self.slope.value()
        occupied = [p.xy for p in e.decoration.entries] + [(p.x,p.y) for p in self.plan]
        if len(self.plan) < 1000:
            self.plan += scatter(self.batch,choices,self.radius.value(),self.density.value(),self.spacing.value(),
                                 (self.low.value()/100,self.high.value()/100),counts,allowed,
                                 occupied,rotate=self.random_angle.isChecked(),limit=1000-len(self.plan))
        self.batch.clear()
        self.preview()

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

    def preview(self):
        self.draw([(p.x,p.y) for p in self.plan])
        self.message.setText(f"Предпросмотр · {len(self.plan)} объектов. Esc — отмена")
        self.apply.setEnabled(bool(self.plan))

    def commit(self):
        if not self.plan:
            return
        e = self.editor
        flat = self.stage == 0 and not self.adapt.isChecked()
        staged = []
        last_ids = {f.unit_file:max((p.id for p in f.entries),default=-1) for f in (e.units,e.decoration)}
        for p in self.plan:
            if f"{p.kind}:{p.raw}" not in e.library.objects or p.raw == "sloc":
                self.message.setText(f"Объект недоступен для вставки · {p.raw}")
                return
            if not e.canvas.sceneRect().contains(QPointF(*e.scene_point(p.x,p.y))):
                self.message.setText("Часть объектов выходит за границу карты")
                return
            z = e.surface_for(p.kind,p.raw,*(self.points[0] if flat else (p.x,p.y))) + p.z
            unit = p.kind in ("unit","item")
            last_ids[unit] += 1
            entry = Placements.create(p.raw,p.x,p.y,z,p.angle,p.scales[0],p.owner,unit,last_ids[unit])
            entry.scales = p.scales
            entry.variation = p.variation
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
        self.reset()
        e.mixed.setChecked(True)
        e._update_selection(entries)
        e.refresh_placements()
        self.message.setText(f"Добавлено объектов · {len(entries)}")
