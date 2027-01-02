"""Lightweight staging diagram using the working map's W3E coordinates."""

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.terrain import TILE_SIZE, WATER, Placements, Terrain
from core.voice_dialogue import timeline, timestamp


def relief(terrain):
    points = np.frombuffer(terrain.points, np.uint8).reshape(
        terrain.height, terrain.width, 7
    )
    colors = np.array(
        [
            [82, 108, 74],
            [134, 108, 72],
            [92, 120, 93],
            [104, 90, 76],
            [149, 135, 100],
            [91, 94, 101],
            [103, 133, 80],
            [134, 106, 80],
        ]
        * 2
    )
    winter = {
        "Nice": (84,151,179), "Iice": (71,143,176), "Nsnw": (206,223,234),
        "Nsnr": (128,151,169), "Wsnw": (205,222,238), "Isnw": (216,232,246),
        "Nrck": (97,116,134), "Wrok": (113,128,143), "Irbk": (84,111,134),
    }
    for i, texture in enumerate(terrain.tiles):
        if texture in winter:
            colors[i] = winter[texture]
    rgb = colors[points[:, :, 4] & 15]
    rgb[(points[:, :, 4] & WATER) != 0] = [49, 101, 140]
    height = points[:, :, 0] / 256 + points[:, :, 1] + (points[:, :, 6] & 15) * 2
    dy, dx = np.gradient(height)
    pixels = np.ascontiguousarray(
        np.clip(rgb + np.clip((dy - dx) * 18, -50, 50)[:, :, None], 0, 255)[::-1],
        dtype=np.uint8,
    )
    return QImage(
        pixels.data,
        terrain.width,
        terrain.height,
        terrain.width * 3,
        QImage.Format_RGB888,
    ).copy()


class Stage(QWidget):
    picked = Signal(float, float)

    def __init__(self, root):
        super().__init__()
        self.setMinimumSize(245, 240)
        self.setCursor(Qt.CrossCursor)
        self.terrain = t = Terrain((root / "war3map.w3e").read_bytes())
        self.image = relief(t)
        from core.regions import read_regions
        from core.scene_map import resources
        try:
            self.regions = read_regions((root/"war3map.w3r").read_bytes())[1]
        except (OSError, ValueError):
            self.regions = []
        self.cameras = resources(root)[0]
        self.w = (t.width - 1) * TILE_SIZE
        self.h = (t.height - 1) * TILE_SIZE
        self.positions = {}
        try:
            for u in Placements((root / "war3mapUnits.doo").read_bytes(), True).entries:
                self.positions[f"gg_unit_{u.rawcode}_{u.id:04d}"] = u.xy
        except (ValueError, OSError):
            pass
        self.origin = None
        self.route = []
        self.focus = -1
        self.zoom = 1
        self.center = QPointF(0.5, 0.5)

    def area(self):
        scale = (
            min((self.width() - 18) / self.w, (self.height() - 18) / self.h) * self.zoom
        )
        w, h = self.w * scale, self.h * scale
        return QRectF(
            self.width() / 2 - w * self.center.x(),
            self.height() / 2 - h * self.center.y(),
            w,
            h,
        )

    def screen(self, x, y):
        a = self.area()
        return QPointF(
            a.left() + a.width() * (x - self.terrain.x) / self.w,
            a.bottom() - a.height() * (y - self.terrain.y) / self.h,
        )

    def wheelEvent(self, event):
        a = self.area()
        p = event.position()
        zoom = max(
            1, min(32, self.zoom * (1.4 if event.angleDelta().y() > 0 else 1 / 1.4))
        )
        shift = 1 - self.zoom / zoom
        self.center += QPointF(
            (p.x() - self.width() / 2) / a.width() * shift,
            (p.y() - self.height() / 2) / a.height() * shift,
        )
        if zoom == 1:
            self.center = QPointF(0.5, 0.5)
        else:
            self.center = QPointF(
                *(max(0, min(1, v)) for v in (self.center.x(), self.center.y()))
            )
        self.zoom = zoom
        self.update()

    def mousePressEvent(self, event):
        a = self.area()
        p = event.position()
        if event.button() == Qt.LeftButton and a.contains(p):
            self.picked.emit(
                round(self.terrain.x + self.w * (p.x() - a.left()) / a.width()),
                round(self.terrain.y + self.h * (a.bottom() - p.y()) / a.height()),
            )

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#10161c"))
        p.drawImage(self.area(), self.image)
        p.save()
        p.setClipRect(self.area())
        p.setRenderHint(QPainter.Antialiasing)
        tags = []
        for r in self.regions:
            rect = QRectF(self.screen(r.left,r.top),self.screen(r.right,r.bottom)).normalized()
            p.setPen(QPen(QColor(18,35,47,190), 3.2))
            p.drawRect(rect)
            p.setPen(QPen(QColor(*r.color), 1.6))
            p.fillRect(rect, QColor(*r.color, 14 if r.weather else 55))
            p.drawRect(rect)
            if rect.width() >= 26:
                label = p.fontMetrics().elidedText(r.name, Qt.ElideRight, max(146, int(rect.width())))
                w = p.fontMetrics().horizontalAdvance(label)+12
                h = p.fontMetrics().height()+4
                tag = QRectF(max(0,min(rect.left(),self.width()-w)),rect.top()-h,w,h)
                if not tag.intersects(QRectF(self.rect())) or any(tag.intersects(b) for b in tags):
                    continue
                tags.append(tag)
                p.fillRect(tag, QColor(10,17,28,210))
                p.setPen(Qt.white)
                p.drawText(tag,Qt.AlignCenter,label)
        import math
        for name, cam in self.cameras.items():
            p.save()
            p.translate(self.screen(cam.x,cam.y))
            p.rotate(180-cam.rotation)
            p.setPen(QPen(QColor("#074f83"), 1.6))
            width = 16*math.tan(math.radians(min(130,max(10,cam.fov)))/2)
            p.drawLine(QPointF(),QPointF(16, width))
            p.drawLine(QPointF(),QPointF(16,-width))
            p.drawEllipse(QPointF(), 2.5, 2.5)
            p.restore()
            if self.zoom >= 2:
                mark = self.screen(cam.x,cam.y)
                tag = QRectF(mark.x()+6,mark.y()+2,p.fontMetrics().horizontalAdvance(name)+8,p.fontMetrics().height()+4)
                if not any(tag.intersects(b) for b in tags):
                    tags.append(tag)
                    p.fillRect(tag, QColor(8,43,66,205))
                    p.setPen(QColor("#dff5ff"))
                    p.drawText(tag,Qt.AlignCenter,name)
        p.restore()
        p.setRenderHint(QPainter.Antialiasing)
        a = self.area()
        p.setPen(QPen(QColor(255, 255, 255, 50), 1))
        for i in range(1, 8):
            x = a.left() + i * a.width() / 8
            y = a.top() + i * a.height() / 8
            p.drawLine(QPointF(x, a.top()), QPointF(x, a.bottom()))
            p.drawLine(QPointF(a.left(), y), QPointF(a.right(), y))
        prev = self.screen(*self.origin) if self.origin else None
        if prev:
            p.setPen(Qt.white)
            p.setBrush(QColor("#157ca1"))
            p.drawEllipse(prev, 6, 6)
            p.drawText(prev + QPointF(9, -4), "Старт")
        for i, (mode, x, y) in self.route:
            pos = self.screen(x, y)
            if prev:
                p.setPen(
                    QPen(
                        QColor("#ffda89"),
                        2,
                        Qt.DashLine if mode == "place" else Qt.SolidLine,
                    )
                )
                p.drawLine(prev, pos)
            p.setBrush(QColor("#ffcb66" if i == self.focus else "#f2ede4"))
            p.setPen(QColor("#141721"))
            p.drawEllipse(pos, 10, 10)
            p.drawText(
                QRectF(pos.x() - 12, pos.y() - 10, 24, 20), Qt.AlignCenter, str(i + 1)
            )
            prev = pos


class Movement(QWidget):
    changed = Signal()

    def __init__(self, root, dialogue):
        super().__init__()
        self.stage = Stage(root)
        self.moves = {}
        self.units = {}
        layout = QHBoxLayout(self)
        layout.addWidget(self.stage, 3)
        side = QVBoxLayout()
        layout.addLayout(side, 2)
        self.line = QComboBox()
        self.line.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        for i, (start, _) in enumerate(timeline(dialogue.lines)):
            line = dialogue.lines[i]
            self.line.addItem(
                f"{i + 1} · {timestamp(start)} · {line.task['role']} · {line.subtitle}"
            )
        self.role = QComboBox()
        self.role.addItems(dialogue.roles)
        self.mode = QComboBox()
        self.mode.addItem("Идти к точке", "move")
        self.mode.addItem("Поставить сразу", "place")
        self.info = QLabel()
        self.info.setWordWrap(True)
        from ui.trigger_icons import icon
        self.clear = QPushButton(icon("delete"), "Удалить точку")
        for label, widget in (
            ("Реплика", self.line),
            ("Актёр", self.role),
            ("Действие", self.mode),
        ):
            side.addWidget(QLabel(label))
            side.addWidget(widget)
        coords = QHBoxLayout()
        self.x, self.y = QSpinBox(), QSpinBox()
        for field, axis, start, span in (
            (self.x, "X", self.stage.terrain.x, self.stage.w),
            (self.y, "Y", self.stage.terrain.y, self.stage.h),
        ):
            field.setPrefix(axis + " ")
            field.setRange(round(start), round(start + span))
            field.setKeyboardTracking(False)
            field.valueChanged.connect(self.adjust_point)
            coords.addWidget(field)
        side.addLayout(coords)
        side.addWidget(self.info)
        side.addWidget(self.clear)
        self.stage.picked.connect(self.pick)
        self.clear.clicked.connect(self.remove)
        self.line.currentIndexChanged.connect(self.draw)
        self.role.currentIndexChanged.connect(self.draw)
        self.mode.currentIndexChanged.connect(self.change_mode)
        self.draw()

    def key(self):
        return self.line.currentIndex(), self.role.currentText()

    def pick(self, x, y):
        self.moves[self.key()] = (self.mode.currentData(), x, y)
        self.changed.emit()

    def adjust_point(self):
        self.pick(self.x.value(), self.y.value())

    def change_mode(self):
        if self.key() in self.moves:
            self.pick(*self.moves[self.key()][1:])

    def remove(self):
        self.moves.pop(self.key(), None)
        self.changed.emit()

    def draw(self):
        i, role = self.key()
        self.stage.origin = self.stage.positions.get(self.units.get(role))
        self.stage.route = sorted(
            (n, p) for (n, r), p in self.moves.items() if r == role
        )
        self.stage.focus = i
        self.stage.update()
        point = self.moves.get(self.key())
        self.clear.setEnabled(bool(point))
        if point:
            self.mode.blockSignals(True)
            self.mode.setCurrentIndex(self.mode.findData(point[0]))
            self.mode.blockSignals(False)
        for index, field in enumerate((self.x, self.y), 1):
            field.blockSignals(True)
            field.setValue(round(point[index]) if point else 0)
            field.setEnabled(bool(point))
            field.blockSignals(False)
        self.info.setText(
            "Команда сработает в начале реплики."
            if point
            else "Щёлкните на схеме. Колесо меняет масштаб."
        )

    def commands(self, actors):
        self.units = {role: unit for role, (unit, _) in actors.items()}
        self.draw()
        result = {}
        for (i, role), point in self.moves.items():
            unit = self.units.get(role)
            if not unit:
                raise ValueError(
                    f"Назначьте юнита для роли «{role}» или удалите точку реплики {i + 1}."
                )
            commands = result.setdefault(i, {})
            if unit in commands:
                raise ValueError(
                    f"Реплика {i + 1}. У одного юнита две точки назначения."
                )
            commands[unit] = point
        return result
