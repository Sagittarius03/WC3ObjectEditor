"""Interactive graph view for map object references."""
from __future__ import annotations

from utils.i18n import tr
from collections import defaultdict, deque

from PySide6.QtCore import Qt, QRectF, QPointF, Signal, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QBrush, QPolygonF
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QPushButton,
    QGraphicsObject, QGraphicsPathItem, QGraphicsScene, QGraphicsSimpleTextItem,
    QGraphicsView,
)

from core.object_db import EDITABLE_KINDS, KIND_LABELS


_COLORS = {
    "unit": "#4c9b74", "item": "#c39443", "ability": "#5b8ed1",
    "buff": "#a16ec7", "upgrade": "#d37952", "destructable": "#7f9a62",
    "doodad": "#8297a8",
}
_INITIAL_SCALE = 0.7


class _GraphView(QGraphicsView):
    def wheelEvent(self, event):
        if not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            super().wheelEvent(event)
            return
        delta = event.angleDelta().y()
        if delta:
            current = self.transform().m11()
            target = max(min(current, 0.03), min(3.0, current * 1.15 ** (delta / 120)))
            self.scale(target / current, target / current)
        event.accept()


class _GraphNode(QGraphicsObject):
    activated = Signal(str, str)
    WIDTH, HEIGHT = 238, 78

    def __init__(self, obj, icon, parent=None):
        super().__init__(parent)
        self.obj = obj
        self.icon = icon
        self.edges = []
        self.setFlag(QGraphicsObject.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsObject.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QGraphicsObject.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setZValue(2)

    def boundingRect(self):
        return QRectF(0, 0, self.WIDTH, self.HEIGHT)

    def paint(self, painter, _option, _widget=None):
        rect = self.boundingRect()
        kind_color = QColor(_COLORS.get(self.obj.kind, "#6688aa"))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(kind_color, 2 if self.isSelected() else 1))
        painter.setBrush(QColor("#202832"))
        painter.drawRoundedRect(rect, 11, 11)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(kind_color)
        painter.drawRoundedRect(QRectF(0, 0, 5, self.HEIGHT), 2, 2)
        self.icon.paint(painter, QRectF(13, 14, 48, 48).toRect())
        painter.setPen(QColor("#d9e2eb"))
        painter.drawText(QRectF(72, 12, 153, 36),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         self.obj.display_name[:34])
        painter.setPen(QColor("#91a1b2"))
        painter.drawText(QRectF(72, 48, 153, 19),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         f"{tr(KIND_LABELS.get(self.obj.kind, self.obj.kind))} · {self.obj.object_id}")

    def anchor(self, toward: QPointF) -> QPointF:
        center = self.sceneBoundingRect().center()
        dx, dy = toward.x() - center.x(), toward.y() - center.y()
        if abs(dx) * self.HEIGHT > abs(dy) * self.WIDTH:
            return QPointF(center.x() + (self.WIDTH / 2 if dx > 0 else -self.WIDTH / 2), center.y())
        return QPointF(center.x(), center.y() + (self.HEIGHT / 2 if dy > 0 else -self.HEIGHT / 2))

    def mouseDoubleClickEvent(self, event):
        self.activated.emit(self.obj.kind, self.obj.object_id)
        super().mouseDoubleClickEvent(event)

    def itemChange(self, change, value):
        result = super().itemChange(change, value)
        if change == QGraphicsObject.GraphicsItemChange.ItemPositionHasChanged:
            for edge in self.edges:
                edge.update_path()
        return result


class _GraphEdge(QGraphicsPathItem):
    def __init__(self, source: _GraphNode, target: _GraphNode, label: str):
        super().__init__()
        self.source, self.target = source, target
        source.edges.append(self)
        target.edges.append(self)
        self.label = QGraphicsSimpleTextItem(label)
        self.label.setBrush(QColor("#93a7ba"))
        self.label.setFont(self.label.font())
        self.label.setZValue(1)
        self.setZValue(0)
        self.setPen(QPen(QColor("#657b91"), 1.7))
        self.setBrush(QBrush(QColor("#8fa8bf")))
        self.update_path()

    def update_path(self):
        start_center = self.source.sceneBoundingRect().center()
        end_center = self.target.sceneBoundingRect().center()
        start = self.source.anchor(end_center)
        end = self.target.anchor(start_center)
        dx = max(42.0, abs(end.x() - start.x()) * .42)
        path = QPainterPath(start)
        path.cubicTo(QPointF(start.x() + (dx if end.x() >= start.x() else -dx), start.y()),
                     QPointF(end.x() - (dx if end.x() >= start.x() else -dx), end.y()), end)
        self.setPath(path)
        mid = path.pointAtPercent(.5)
        self.label.setPos(mid.x() - self.label.boundingRect().width() / 2,
                          mid.y() - self.label.boundingRect().height() - 3)

    def paint(self, painter, option, widget=None):
        super().paint(painter, option, widget)
        path = self.path()
        end = path.pointAtPercent(1.0)
        angle = path.angleAtPercent(1.0)
        from math import radians, cos, sin
        a = radians(-angle)
        p1 = QPointF(end.x() - 10 * cos(a - .48), end.y() + 10 * sin(a - .48))
        p2 = QPointF(end.x() - 10 * cos(a + .48), end.y() + 10 * sin(a + .48))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#8fa8bf"))
        painter.drawPolygon(QPolygonF([end, p1, p2]))


class RelationshipGraphDialog(QDialog):
    def __init__(self, db, icon_cache, start: tuple[str, str] | None,
                 navigate, parent=None):
        super().__init__(parent)
        self.db, self.icon_cache, self.start, self.navigate = db, icon_cache, start, navigate
        self.setWindowTitle(tr("Карта связей объектов"))
        self.resize(1160, 780)
        root = QVBoxLayout(self)
        bar = QHBoxLayout()
        self.depth = QComboBox()
        self.depth.addItem(tr("Прямые связи"), 1)
        self.depth.addItem(tr("Два уровня"), 2)
        self.depth.addItem(tr("Весь граф (до 120 узлов)"), 99)
        self.depth.currentIndexChanged.connect(self._build_graph)
        self.info = QLabel()
        fit = QPushButton(tr("Вписать граф"))
        fit.clicked.connect(self._fit)
        bar.addWidget(QLabel(tr("Показывать:")))
        bar.addWidget(self.depth)
        bar.addStretch(1)
        bar.addWidget(self.info)
        bar.addWidget(fit)
        root.addLayout(bar)
        self.scene = QGraphicsScene(self)
        self.view = _GraphView(self.scene)
        self.view.setRenderHints(QPainter.RenderHint.Antialiasing |
                                 QPainter.RenderHint.SmoothPixmapTransform)
        self.view.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.view.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.view.setBackgroundBrush(QColor("#12181f"))
        root.addWidget(self.view, 1)
        self._nodes = {}
        self._nodes_by_icon = defaultdict(list)
        if self.icon_cache is not None:
            self.icon_cache.signals.loaded.connect(self._icons_loaded)
        self._build_graph()

    def set_start(self, start: tuple[str, str] | None) -> None:
        if start != self.start:
            self.start = start
            self._build_graph()

    def _build_graph(self, *_):
        self._nodes.clear()
        self._nodes_by_icon.clear()
        self.scene.clear()
        edges = self.db.reference_edges()
        if not edges:
            self.info.setText(tr("Связей пока нет"))
            return
        start = self.start
        if start is None:
            start = (edges[0][0], edges[0][1])
        adjacency = defaultdict(set)
        for sk, si, _field, tk, ti in edges:
            src, dst = (sk, si), (tk, ti)
            adjacency[src].add(dst)
            adjacency[dst].add(src)
        limit = int(self.depth.currentData())
        if limit >= 99:
            nodes = set()
            for row in edges:
                nodes.add((row[0], row[1])); nodes.add((row[3], row[4]))
            nodes = set(sorted(nodes)[:120])
        else:
            nodes = {start}
            q = deque([(start, 0)])
            while q:
                node, distance = q.popleft()
                if distance >= limit:
                    continue
                for linked in adjacency[node]:
                    if linked not in nodes:
                        nodes.add(linked)
                        q.append((linked, distance + 1))
        selected_edges = [edge for edge in edges
                          if (edge[0], edge[1]) in nodes and (edge[3], edge[4]) in nodes]
        objects = {}
        for kind, oid in nodes:
            obj = self.db.get_object(kind, oid)
            if obj:
                objects[(kind, oid)] = obj
        groups = defaultdict(list)
        for key, obj in objects.items():
            groups[key[0]].append((key, obj))
        positions = {}
        for col, kind in enumerate(EDITABLE_KINDS):
            group = sorted(groups.get(kind, []), key=lambda pair: (pair[1].display_name.casefold(), pair[0][1]))
            for row, (key, _obj) in enumerate(group):
                positions[key] = QPointF(col * 290, row * 112)
        node_items = {}
        self._nodes = {}
        if self.icon_cache is not None:
            self.icon_cache.preload([obj.icon_path for obj in objects.values()])
        for key, obj in objects.items():
            icon = self.icon_cache.get(obj.icon_path) if self.icon_cache else self.windowIcon()
            item = _GraphNode(obj, icon)
            item.setPos(positions[key])
            item.activated.connect(self.navigate)
            self.scene.addItem(item)
            node_items[key] = item
            self._nodes[key] = item
            if self.icon_cache and obj.icon_path:
                icon_key = self.icon_cache._normalize_icon_path(obj.icon_path).lower()
                self._nodes_by_icon[icon_key].append(item)
        for sk, si, field_id, tk, ti in selected_edges:
            source, target = node_items.get((sk, si)), node_items.get((tk, ti))
            if not source or not target:
                continue
            edge = _GraphEdge(source, target, field_id)
            edge.label.setParentItem(None)
            self.scene.addItem(edge)
            self.scene.addItem(edge.label)
        self.info.setText(tr(
            "{objects} объектов · {links} связей · двойной щелчок открывает объект",
            objects=len(node_items), links=len(selected_edges)))
        self.scene.setSceneRect(self.scene.itemsBoundingRect().adjusted(-80, -80, 80, 80))
        self._fit_graph(initial=True)

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self, lambda: self._fit_graph(initial=True))

    def _fit(self):
        self._fit_graph(initial=False)

    def _fit_graph(self, *, initial):
        if not self._nodes:
            return
        rect = self.scene.itemsBoundingRect().adjusted(-30, -30, 30, 30)
        self.view.resetTransform()
        self.view.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)
        if initial:
            factor = min(_INITIAL_SCALE / self.view.transform().m11(), 0.8)
            self.view.scale(factor, factor)
        self.view.centerOn(rect.center())

    def _icons_loaded(self, key, _width, _height, _rgba):
        if not self.icon_cache:
            return
        for graph_item in self._nodes_by_icon.get(key, ()):
            graph_item.icon = self.icon_cache.get(key)
            graph_item.update()
