"""Editor for native Warcraft III rectangular map regions."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QBrush, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QColorDialog, QComboBox, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFormLayout, QGraphicsPixmapItem,
                               QGraphicsRectItem, QGraphicsScene, QGraphicsView,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QSplitter,
                               QVBoxLayout, QWidget)

from core.regions import MapRegion, read_regions, sync_region_globals, write_regions


class _RegionShape(QGraphicsRectItem):
    def __init__(self, key, rect, color, moved):
        super().__init__(rect)
        self.key = key
        self.moved = moved
        self.setBrush(QBrush(QColor(color.red(), color.green(), color.blue(), 48)))
        self.setPen(QPen(color, 2))
        self.setFlag(QGraphicsRectItem.GraphicsItemFlag.ItemIsSelectable)
        self.setFlag(QGraphicsRectItem.GraphicsItemFlag.ItemIsMovable)
        self.setFlag(QGraphicsRectItem.GraphicsItemFlag.ItemSendsGeometryChanges)
        self.setZValue(3)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        self.moved(self.key, self)


class _RegionMap(QGraphicsView):
    area_created = Signal(QRectF)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.scene = QGraphicsScene(self)
        self.setScene(self.scene)
        self.setBackgroundBrush(QColor("#101821"))
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.drawing = False
        self.start = None
        self.rubber = None

    def mousePressEvent(self, event):
        if self.drawing and event.button() == Qt.MouseButton.LeftButton:
            self.start = self.mapToScene(event.position().toPoint())
            self.rubber = QGraphicsRectItem(QRectF(self.start, self.start))
            self.rubber.setPen(QPen(QColor("#ffd36a"), 2, Qt.PenStyle.DashLine))
            self.rubber.setBrush(QColor(255, 211, 106, 38))
            self.rubber.setZValue(10)
            self.scene.addItem(self.rubber)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.start is not None and self.rubber is not None:
            end = self.mapToScene(event.position().toPoint())
            self.rubber.setRect(QRectF(self.start, end).normalized())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.start is not None and event.button() == Qt.MouseButton.LeftButton:
            end = self.mapToScene(event.position().toPoint())
            rect = QRectF(self.start, end).normalized()
            if self.rubber is not None:
                self.scene.removeItem(self.rubber)
            self.start = self.rubber = None
            self.drawing = False
            if rect.width() > 1 and rect.height() > 1:
                self.area_created.emit(rect)
            event.accept()
            return
        super().mouseReleaseEvent(event)


class RegionEditorDialog(QDialog):
    """Edit map rectangles on top of the terrain overview and save W3R/JASS."""

    def __init__(self, terrain_editor, parent=None, selected_key=None):
        super().__init__(parent or terrain_editor)
        self.terrain_editor = terrain_editor
        self.session = terrain_editor.session
        self.w3r_path = self.session.extracted_dir / "war3map.w3r"
        self.script_path = self.session.extracted_dir / "war3map.j"
        self._source_w3r = self.w3r_path.read_bytes() if self.w3r_path.is_file() else b""
        self._source_script = self.script_path.read_bytes() if self.script_path.is_file() else b""
        self.version, self.regions = read_regions(self._source_w3r)
        self._region_items = {}
        self._loading = False
        self.selected_key = selected_key
        self.setWindowTitle("Редактор областей карты")
        self.resize(1050, 720)

        root = QVBoxLayout(self)
        toolbar = QHBoxLayout()
        self.add_button = QPushButton("Создать область · выделить прямоугольник на карте")
        self.add_button.clicked.connect(self.begin_create)
        toolbar.addWidget(self.add_button)
        toolbar.addWidget(QLabel("Перетаскивайте рамки мышью; точные границы задаются справа."))
        root.addLayout(toolbar)

        split = QSplitter(Qt.Orientation.Horizontal)
        self.map = _RegionMap()
        self.map.area_created.connect(self.create_region_from_rect)
        self.map.scene.selectionChanged.connect(self._scene_selection_changed)
        split.addWidget(self.map)

        side = QWidget()
        side_layout = QVBoxLayout(side)
        self.list = QListWidget()
        self.list.currentItemChanged.connect(self._list_selected)
        side_layout.addWidget(QLabel("Области"))
        side_layout.addWidget(self.list, 1)
        self.form = QFormLayout()
        self.name = QLineEdit()
        self.bounds = []
        for label in ("Слева", "Справа", "Снизу", "Сверху"):
            value = QDoubleSpinBox()
            value.setRange(-1000000, 1000000)
            value.setDecimals(2)
            value.setSingleStep(32)
            self.form.addRow(label, value)
            self.bounds.append(value)
        self.weather = QComboBox()
        self.weather.setEditable(True)
        self.weather.addItem("Без погоды", "")
        self.weather.addItem("Дождь Ашенвейла · лёгкий", "RAlr")
        self.weather.addItem("Дождь Ашенвейла · ливень", "RAhr")
        self.weather.addItem("Дождь Лордерона · лёгкий", "RLlr")
        self.weather.addItem("Дождь Лордерона · ливень", "RLhr")
        self.weather.addItem("Снег · лёгкий", "SNls")
        self.weather.addItem("Снег · сильный", "SNhs")
        self.weather.addItem("Подземный туман · синий", "FDbh")
        self.weather.addItem("Подземный туман · зелёный", "FDgh")
        self.weather.addItem("Подземный туман · красный", "FDrh")
        self.weather.setEditable(True)
        self.sound = QLineEdit()
        self.color = QColor(127, 127, 255)
        self.color_button = QPushButton("Выбрать цвет")
        self.color_button.clicked.connect(self.choose_color)
        self.form.addRow("Название", self.name)
        self.form.addRow("Погодный эффект (rawcode)", self.weather)
        self.form.addRow("Фоновый звук", self.sound)
        self.form.addRow("Цвет", self.color_button)
        side_layout.addLayout(self.form)
        self.name.editingFinished.connect(self._sync_form)
        for widget in self.bounds:
            widget.valueChanged.connect(self._sync_form)
        self.weather.currentIndexChanged.connect(self._sync_form)
        if self.weather.lineEdit() is not None:
            self.weather.lineEdit().editingFinished.connect(self._sync_form)
        self.sound.editingFinished.connect(self._sync_form)
        row = QHBoxLayout()
        self.delete_button = QPushButton("Удалить область")
        self.delete_button.clicked.connect(self.delete_region)
        row.addWidget(self.delete_button)
        side_layout.addLayout(row)
        split.addWidget(side)
        split.setSizes([720, 320])
        root.addWidget(split, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Сохранить")
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        self._build_map()
        self._refresh_list()
        region = self._selected_region()
        if region is None:
            self._set_form_enabled(False)
        else:
            self._load_form(region)
            item = next((self.list.item(i) for i in range(self.list.count())
                         if self.list.item(i).data(Qt.ItemDataRole.UserRole) == selected_key), None)
            if item:
                self.list.setCurrentItem(item)

    def _build_map(self):
        terrain = self.terrain_editor.terrain
        pixmap = self.terrain_editor.ground.pixmap()
        if not pixmap.isNull():
            item = QGraphicsPixmapItem(QPixmap(pixmap))
            item.setZValue(0)
            self.map.scene.addItem(item)
        self.map.scene.setSceneRect(0, 0, terrain.width, terrain.height)
        for region in self.regions:
            self._add_region_item(region)
        self.map.fitInView(self.map.scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def _region_rect(self, region):
        a = self.terrain_editor.scene_point(region.left, region.top)
        b = self.terrain_editor.scene_point(region.right, region.bottom)
        return QRectF(QPointF(*a), QPointF(*b)).normalized()

    def _add_region_item(self, region):
        color = QColor(*region.color)
        item = _RegionShape(region.region_id, self._region_rect(region), color,
                            self._region_moved)
        item.setToolTip(region.name)
        self.map.scene.addItem(item)
        self._region_items[region.region_id] = item

    def _refresh_list(self):
        self.list.blockSignals(True)
        self.list.clear()
        current = None
        for region in self.regions:
            item = QListWidgetItem(region.name)
            item.setData(Qt.ItemDataRole.UserRole, region.region_id)
            self.list.addItem(item)
            if region.region_id == self.selected_key:
                current = item
        self.list.setCurrentItem(current)
        self.list.blockSignals(False)

    def begin_create(self):
        self.map.drawing = True
        self.add_button.setText("Выделите прямоугольник на карте…")
        self.map.setCursor(Qt.CursorShape.CrossCursor)

    def create_region_from_rect(self, rect):
        self.map.unsetCursor()
        self.add_button.setText("Создать область · выделить прямоугольник на карте")
        a = self.terrain_editor.world_point(rect.topLeft())
        b = self.terrain_editor.world_point(rect.bottomRight())
        ident = max((region.region_id for region in self.regions), default=-1) + 1
        region = MapRegion(min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]),
                           max(a[1], b[1]), f"Область {ident:03d}", ident,
                           color=(127, 127, 255))
        self.regions.append(region)
        self.selected_key = ident
        self._add_region_item(region)
        self._refresh_list()
        self._load_form(region)

    def _list_selected(self, current, _previous=None):
        if current is None:
            self.selected_key = None
            self._set_form_enabled(False)
            return
        self.selected_key = current.data(Qt.ItemDataRole.UserRole)
        region = self._selected_region()
        self._load_form(region)
        item = self._region_items.get(self.selected_key)
        if item:
            self.map.centerOn(item)

    def _scene_selection_changed(self):
        items = self.map.scene.selectedItems()
        if items and isinstance(items[0], _RegionShape):
            key = items[0].key
            row = next((i for i in range(self.list.count())
                        if self.list.item(i).data(Qt.ItemDataRole.UserRole) == key), -1)
            if row >= 0:
                self.list.setCurrentRow(row)

    def _selected_region(self):
        return next((r for r in self.regions if r.region_id == self.selected_key), None)

    def _set_form_enabled(self, enabled):
        for widget in (self.name, self.weather, self.sound, self.color_button,
                       self.delete_button, *self.bounds):
            widget.setEnabled(enabled)

    def _load_form(self, region):
        if region is None:
            self._set_form_enabled(False)
            return
        self._loading = True
        self._set_form_enabled(True)
        self.name.setText(region.name)
        for widget, value in zip(self.bounds, (region.left, region.right,
                                              region.bottom, region.top)):
            widget.setValue(value)
        self.weather.setCurrentIndex(max(0, self.weather.findData(region.weather)))
        if self.weather.currentData() != region.weather:
            self.weather.setEditText(region.weather)
        self.sound.setText(region.ambient_sound)
        self.color = QColor(*region.color)
        self.color_button.setStyleSheet(f"background: {self.color.name()};")
        self._loading = False

    def _sync_form(self, *_):
        if self._loading:
            return
        region = self._selected_region()
        if region is None:
            return
        region.name = self.name.text().strip() or "Область"
        region.left, region.right = sorted((self.bounds[0].value(), self.bounds[1].value()))
        region.bottom, region.top = sorted((self.bounds[2].value(), self.bounds[3].value()))
        weather_index = self.weather.findText(self.weather.currentText(), Qt.MatchFlag.MatchExactly)
        region.weather = (self.weather.itemData(weather_index) or "" if weather_index >= 0
                          else self.weather.currentText()).strip()
        region.ambient_sound = self.sound.text().strip()
        region.color = (self.color.red(), self.color.green(), self.color.blue())
        item = self._region_items.get(region.region_id)
        if item:
            item.setPos(0, 0)
            item.setRect(self._region_rect(region))
            item.setPen(QPen(self.color, 2))
            item.setBrush(QColor(self.color.red(), self.color.green(), self.color.blue(), 48))
            item.setToolTip(region.name)
        current = self.list.currentItem()
        if current:
            current.setText(region.name)

    def _region_moved(self, key, item):
        region = next((r for r in self.regions if r.region_id == key), None)
        if region is None:
            return
        bounds = item.mapRectToScene(item.rect()).normalized()
        a = self.terrain_editor.world_point(bounds.topLeft())
        b = self.terrain_editor.world_point(bounds.bottomRight())
        region.left, region.right = sorted((a[0], b[0]))
        region.bottom, region.top = sorted((a[1], b[1]))
        item.setPos(0, 0)
        item.setRect(self._region_rect(region))
        if key == self.selected_key:
            self._load_form(region)

    def choose_color(self):
        selected = QColorDialog.getColor(self.color, self, "Цвет области")
        if selected.isValid():
            self.color = selected
            self.color_button.setStyleSheet(f"background: {selected.name()};")
            self._sync_form()

    def delete_region(self):
        region = self._selected_region()
        if region is None:
            return
        item = self._region_items.pop(region.region_id, None)
        if item:
            self.map.scene.removeItem(item)
        self.regions.remove(region)
        self.selected_key = None
        self._refresh_list()
        self._set_form_enabled(False)

    def save(self):
        for widget in (self.name, self.sound):
            if widget.hasFocus():
                widget.clearFocus()
        self._sync_form()
        data = write_regions(self.regions, self.version)
        script_before = self.script_path.read_bytes() if self.script_path.is_file() else b""
        try:
            script_after = sync_region_globals(script_before, self.regions)
            changes = {"war3map.w3r": data}
            if script_after != script_before:
                changes["war3map.j"] = script_after
            for name, before in (("war3map.w3r", self._source_w3r),
                                 ("war3map.j", self._source_script)):
                path = self.session.extracted_dir / name
                current = path.read_bytes() if path.is_file() else b""
                if current != before:
                    raise ValueError(f"Файл {name} изменился после открытия редактора областей.")
            self.session.write_terrain_files(changes)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Области карты", str(exc))
            return
        self.terrain_editor.script = script_after
        self.terrain_editor.region_version = self.version
        self.terrain_editor.regions = list(self.regions)
        self.terrain_editor.refresh_placements()
        self.terrain_editor.changesApplied.emit()
        self.accept()
