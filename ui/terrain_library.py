"""Map-local placement library. Keys include kind because rawcodes can overlap."""
import json

from PySide6.QtCore import QAbstractListModel, QMimeData, QModelIndex, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QPen
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListView,
    QTreeWidget, QTreeWidgetItem, QMenu, QMessageBox, QSizePolicy, QStyle, QStyledItemDelegate,
    QToolButton, QVBoxLayout, QWidget,
)

KINDS = {"unit": "Юниты и здания", "item": "Предметы", "doodad": "Декорации",
         "destructable": "Разрушаемые"}
COLUMNS = 8
ROWS = 3
MIME = "application/x-wc3-placement"


class LibrarySearch(QLineEdit):
    def keyPressEvent(self, event):
        # QLineEdit normally propagates Return to the dialog's Save button.
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            event.accept()
            self.returnPressed.emit()
            return
        super().keyPressEvent(event)


class Objects(QAbstractListModel):
    def __init__(self, library):
        super().__init__(library)
        self.library = library
        self.keys = []

    def reset(self, keys):
        self.beginResetModel()
        self.keys = list(keys)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.keys)

    def flags(self, index):
        flags = super().flags(index)
        if index.isValid() and self.library.can_assign(self.keys[index.row()]):
            flags |= Qt.ItemIsDragEnabled
        return flags

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        key = self.keys[index.row()]
        obj = self.library.objects.get(key)
        if role == Qt.UserRole:
            return key
        if self.library.is_preset(key):
            name = key.split(":",1)[1]
            if role == Qt.DecorationRole:
                return self.library.workshop.preset_icon(key)
            if role == Qt.ToolTipRole:
                return ("Кисть · " if key.startswith("brush:") else "Композиция · ") + name
            if role == Qt.DisplayRole:
                return name
        if role == Qt.ToolTipRole:
            if obj:
                return f"{obj.label} · {KINDS[obj.kind]}\nПКМ — действия с объектом"
            return "Объект недоступен" if key else "Перетащите объект или нажмите для привязки"
        if role == Qt.DisplayRole:
            return obj.display_name if obj else ("?" if key else "+")
        if role == Qt.DecorationRole and obj:
            if self.library.thumbs and self.library.thumbs.enabled and obj.kind in ("doodad", "destructable"):
                thumb = self.library.model_icon(key,obj)
                if thumb:
                    return thumb
            cache = self.library.cache
            return cache.get(obj.icon_path) if cache and obj.icon_path else self.library.icons[obj.kind]


class ObjectDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        grid = self.parent().gridSize()
        return grid if grid.isValid() else QSize(100, max(36, option.fontMetrics.height()+8))

    def paint(self, painter, option, index):
        lib = index.model().library
        key = index.data(Qt.UserRole)
        quick = index.model() is lib.quick.model()
        tile = quick or lib.tiles
        rect = option.rect.adjusted(2, 2, -2, -2)
        direct = lib.workshop.direct if lib.workshop else None
        selected = bool(key and key == (direct or lib.active))
        hover = bool(option.state & QStyle.State_MouseOver)
        painter.save()
        painter.setClipRect(rect)
        painter.setBrush(QColor("#16477c" if selected else "#29394d" if hover else "#191e25"))
        pen = QPen(QColor("#59afff" if selected else "#394350"), 2 if selected else 1)
        if not key:
            pen.setStyle(Qt.DashLine)
        painter.setPen(pen)
        painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 5, 5)
        painter.setPen(QColor("#edf3fb"))
        icon = index.data(Qt.DecorationRole)
        text = index.data()
        if not icon or icon.isNull():
            painter.drawText(rect, Qt.AlignCenter, text)
        elif tile:
            height = 0 if quick else option.fontMetrics.height() + 4
            # WorldEditUI category icons can be only 16 px. QIcon.paint never enlarges them.
            size = min(56, rect.width()-8, rect.height()-height-8)
            if size > 0:
                target = QRect(0, 0, size, size)
                target.moveCenter(rect.adjusted(0, 0, 0, -height).center())
                painter.drawPixmap(target, icon.pixmap(size, size))
            if height:
                label = option.fontMetrics.elidedText(text, Qt.ElideRight, rect.width()-6)
                painter.drawText(rect, Qt.AlignHCenter | Qt.AlignBottom, label)
        else:
            obj = lib.objects[key]
            painter.drawPixmap(rect.left()+4, rect.top()+2, 28, 28, icon.pixmap(28, 28))
            fields = [(obj.object_id, 55)]
            if rect.width() > 345:
                fields.append((KINDS[obj.kind], 135))
            if rect.width() > 520:
                fields.append((next((n for n, keys in lib.folders.items() if key in keys), ""), 110))
            area = rect.adjusted(40, 0, -24, 0)
            for value, width in reversed(fields):
                col = area.adjusted(area.width()-width, 0, 0, 0)
                painter.setPen(QColor("#b9cce2"))
                painter.drawText(col, Qt.AlignVCenter, option.fontMetrics.elidedText(value, Qt.ElideRight, width-4))
                area.adjust(0, 0, -width, 0)
            painter.setPen(QColor("#edf3fb"))
            painter.drawText(area, Qt.AlignVCenter, option.fontMetrics.elidedText(text, Qt.ElideRight, area.width()-4))
        if not quick and (hover or not tile or key in lib.favorites):
            favorite = key in lib.favorites
            painter.setPen(QColor("#ffbf39" if favorite else "#abbacc"))
            painter.drawText(rect.adjusted(0, 3, -5, 0), Qt.AlignRight | Qt.AlignTop, "★" if favorite else "☆")
        painter.restore()


class ObjectView(QListView):
    def __init__(self, lib, quick=False):
        super().__init__()
        self.lib = lib
        self.is_quick = quick
        self.setModel(Objects(lib))
        self.setItemDelegate(ObjectDelegate(self))
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda pos: lib.object_menu(self, pos))
        self.clicked.connect(self.choose)
        self.setResizeMode(QListView.Adjust)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        if quick:
            self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.configure(True)

    def configure(self, tiles):
        self.setViewMode(QListView.IconMode if tiles else QListView.ListMode)
        self.setMovement(QListView.Static)
        self.setDragDropMode(QListView.DragDrop if self.is_quick else QListView.DragOnly)
        self.setWrapping(tiles)
        self.setDragEnabled(True)
        self.setAcceptDrops(self.is_quick)
        # Static icon mode disables drops on the viewport even when the view accepts them.
        self.viewport().setAcceptDrops(self.is_quick)
        self.setGridSize(self.tile_size() if tiles else QSize())
        self.setIconSize(QSize(48, 48) if tiles else QSize(32, 32))
        self.doItemsLayout()

    def tile_size(self):
        height = self.viewport().height()
        return QSize(96, max(68, height // max(1, round(height/86))))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self.is_quick and self.viewMode() == QListView.IconMode:
            self.setGridSize(self.tile_size())
        if self.is_quick:
            self.setGridSize(QSize(max(1, (self.viewport().width()-1)//COLUMNS),
                                   max(1, self.viewport().height()//ROWS)))

    def mousePressEvent(self, event):
        pos = event.position().toPoint()
        index = self.indexAt(pos)
        if not self.is_quick and event.button() == Qt.LeftButton and index.isValid():
            rect = self.visualRect(index)
            if pos.x() >= rect.right()-23 and pos.y() < rect.top()+25:
                key = index.data(Qt.UserRole)
                self.lib.membership(self.lib.favorites, key, key not in self.lib.favorites)
                event.accept()
                return
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Enter, Qt.Key_Return):
            if self.currentIndex().isValid():
                self.choose(self.currentIndex())
            event.accept()
            return
        super().keyPressEvent(event)

    def choose(self, index):
        key = index.data(Qt.UserRole)
        if key:
            self.lib.choose(key, quick=self.is_quick)
        elif self.is_quick:
            if self.lib.active:
                self.lib.assign(index.row(), self.lib.active)
            else:
                self.lib.search.setFocus()

    def startDrag(self, actions):
        index = self.currentIndex()
        if not self.lib.can_assign(index.data(Qt.UserRole)):
            return
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(MIME, index.data(Qt.UserRole).encode())
        drag.setMimeData(mime)
        drag.setPixmap(index.data(Qt.DecorationRole).pixmap(36, 36))
        drag.exec(Qt.CopyAction)

    def dragEnterEvent(self, event):
        if self.is_quick and event.source() in (self.lib.results, self.lib.quick):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if self.indexAt(event.position().toPoint()).isValid():
            self.dragEnterEvent(event)

    def dropEvent(self, event):
        target = self.indexAt(event.position().toPoint())
        if target.isValid() and event.source() in (self.lib.results, self.lib.quick):
            source = self.currentIndex().row() if event.source() is self else None
            self.lib.assign(target.row(), bytes(event.mimeData().data(MIME)).decode(), source)
            event.acceptProposedAction()


class Collections(QTreeWidget):
    """The catalog mirrors the object editor. Personal collections stay map-local."""
    def __init__(self, lib):
        super().__init__()
        self.lib = lib
        self.nodes = {}
        self.groups = {}
        self.setHeaderHidden(True)
        self.setIndentation(13)
        self.setUniformRowHeights(True)
        self.setExpandsOnDoubleClick(False)
        self.itemClicked.connect(lambda item, _: item.setExpanded(True))
        self.setAcceptDrops(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(lib.folder_menu)

    def scope(self):
        item = self.currentItem()
        return item.data(0, Qt.UserRole) if item else "all"

    def rebuild(self, selected):
        expanded = {key for key, item in self.nodes.items() if item.isExpanded()}
        self.blockSignals(True)
        self.clear()
        self.nodes.clear()
        self.locations = {}
        self.groups = {"all": self.lib.objects, "favorites": self.lib.favorites,
                       "recent": self.lib.recent}
        folder_icon = self.style().standardIcon(QStyle.SP_DirIcon)

        def add(key, title, parent=None, tooltip="", folder=False):
            item = QTreeWidgetItem(parent if parent is not None else self, [title])
            item.setData(0, Qt.UserRole, key)
            item.setToolTip(0, tooltip or title)
            if folder:
                item.setIcon(0, folder_icon)
            self.nodes[key] = item
            item.setExpanded(key in expanded)
            return item

        add("all", "Все объекты")
        add("favorites", "★  Избранное")
        add("recent", "◷  Недавние")
        for name, keys in self.lib.folders.items():
            self.groups["personal:" + name] = keys
            add("personal:" + name, name, folder=True, tooltip="Мои папки / " + name)

        # Index every ancestor once so selecting a branch also shows its descendants.
        sections = {"standard": "Стандартные", "modified": "Изменённые", "custom": "Кастомные"}
        paths = {}
        for key, obj in self.lib.objects.items():
            section = "custom" if obj.is_custom else "modified" if obj.is_modified else "standard"
            path = obj.folder_path or obj.group_key or "Другое"
            paths.setdefault((obj.kind, section), {}).setdefault(path, []).append(key)
        for kind, label in KINDS.items():
            for path in self.lib.db.list_folders(kind):
                paths.setdefault((kind, "custom"), {}).setdefault(path, [])
            root = "catalog:" + kind
            keys = self.groups[root] = []
            kind_item = add(root, label, folder=True)
            for section, title in sections.items():
                folders = paths.get((kind, section))
                if not folders:
                    continue
                branch = root + "/" + section
                section_item = add(branch, title, kind_item, label + " / " + title, True)
                self.groups[branch] = []
                for path, members in sorted(folders.items(), key=lambda pair: pair[0].casefold()):
                    keys.extend(members)
                    self.groups[branch].extend(members)
                    parent, prefix = section_item, branch
                    for part in filter(None, path.split("/")):
                        prefix += "/" + part
                        if prefix not in self.nodes:
                            self.groups[prefix] = []
                            add(prefix, part, parent, parent.toolTip(0) + " / " + part, True)
                        parent = self.nodes[prefix]
                        self.groups[prefix].extend(members)
                    for key in members:
                        self.locations[key] = prefix
        for key, item in self.nodes.items():
            if key.startswith("catalog:"):
                item.setText(0, f"{item.text(0)}  ({len(self.groups[key])})")
        while selected not in self.nodes and selected.startswith("catalog:") and "/" in selected:
            selected = selected.rsplit("/", 1)[0]
        self.select_scope(selected)
        self.blockSignals(False)

    def select_scope(self, scope):
        item = self.nodes.get(scope, self.nodes["all"])
        parent = item.parent()
        while parent:
            parent.setExpanded(True)
            parent = parent.parent()
        self.setCurrentItem(item)
        self.scrollToItem(item)

    def search_folders(self, text):
        query = text.strip().casefold().replace("ё", "е")
        if query and not hasattr(self, "_before_search"):
            self._before_search = {k for k, item in self.nodes.items() if item.isExpanded()}
        for key, item in reversed(self.nodes.items()):
            match = query in item.toolTip(0).casefold().replace("ё", "е")
            children = any(not item.child(i).isHidden() for i in range(item.childCount()))
            item.setHidden(bool(query) and not match and not children)
            if query:
                item.setExpanded(children)
            elif hasattr(self, "_before_search"):
                item.setExpanded(key in self._before_search)
        if not query and hasattr(self, "_before_search"):
            del self._before_search
            self.select_scope(self.scope())

    def first_match(self):
        query = self.lib.folder_search.text().strip().casefold().replace("ё", "е")
        for key, item in self.nodes.items():
            if query in item.toolTip(0).casefold().replace("ё", "е"):
                self.select_scope(key)
                return

    def drop_group(self, pos):
        item = self.itemAt(pos)
        if item:
            key = item.data(0, Qt.UserRole)
            if key == "favorites" or key.startswith("personal:"):
                return self.groups[key]
        return None

    def dragEnterEvent(self, event):
        if event.source() in (self.lib.results, self.lib.quick):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if self.drop_group(event.position().toPoint()) is not None:
            self.dragEnterEvent(event)
        else:
            event.ignore()

    def dropEvent(self, event):
        group = self.drop_group(event.position().toPoint())
        if event.source() in (self.lib.results, self.lib.quick) and group is not None:
            self.lib.membership(group, bytes(event.mimeData().data(MIME)).decode(), True)
            event.acceptProposedAction()


def button(layout, text, tip, callback):
    control = QToolButton()
    control.setText(text)
    control.setToolTip(tip)
    control.setAccessibleName(tip)
    control.clicked.connect(lambda: callback())
    layout.addWidget(control)
    return control


class TerrainLibrary(QWidget):
    picked = Signal(str, str)
    quickPicked = Signal(str, str)

    def __init__(self, db, cache, icons, settings, setting_key, *, terrain=None):
        super().__init__()
        self.db, self.cache, self.icons = db, cache, icons
        self.workshop = None
        self.thumbs = None
        self.terrain = terrain
        self.models = {}
        self.settings, self.setting_key = settings, setting_key
        self.active = None
        self.objects = {}
        try:
            state = json.loads(settings.value(setting_key, "{}", type=str))
        except ValueError:
            state = {}
        self.folders = state.get("folders", {})
        self.favorites = state.get("favorites", [])
        self.recent = state.get("recent", [])
        self.sets = state.get("sets") or {"Основной": [None]*(COLUMNS*ROWS)}
        self.tiles = state.get("tiles", True)
        self.scope = state.get("scope", "all")
        self.setObjectName("placementLibrary")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setStyleSheet("""
            #placementLibrary { background:#12161c; }
            #placementLibrary QListView, #placementLibrary QTreeWidget { background:#12161c; border:0; outline:0; }
            #placementLibrary QTreeWidget::item { padding:2px; color:#e4ebf4; }
            #placementLibrary QTreeWidget::item:selected, #placementLibrary QToolButton:checked
                { background:#154f95; color:white; border-radius:4px; }
            #placementLibrary QLabel { font-weight:bold; color:#edf3fb; }
            #placementLibrary QToolButton { min-width:23px; min-height:23px; padding:2px; }
        """)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(5, 4, 5, 4)
        layout.setSpacing(10)
        left, center, right = QVBoxLayout(), QVBoxLayout(), QVBoxLayout()
        for column, stretch in ((left, 21), (center, 48), (right, 31)):
            layout.addLayout(column, stretch)
            column.setSpacing(3)
        header = QHBoxLayout()
        left.addLayout(header)
        self.folder_search = LibrarySearch()
        self.folder_search.setPlaceholderText("Библиотека · Поиск папок")
        self.folder_search.setClearButtonEnabled(True)
        header.addWidget(self.folder_search, 1)
        button(header, "−", "Свернуть папки", self.collapse_folders)
        button(header, "+", "Создать личную папку", lambda: self.name_collection(False))
        self.nav = Collections(self)
        self.nav.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        left.addWidget(self.nav)
        self.folder_search.textChanged.connect(self.nav.search_folders)
        self.folder_search.returnPressed.connect(self.nav.first_match)
        self.nav.currentItemChanged.connect(self.change_scope)
        bar = QHBoxLayout()
        center.addLayout(bar)
        self.search = LibrarySearch()
        self.search.setPlaceholderText("Поиск по имени или ID")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter)
        self.search.returnPressed.connect(self.first_result)
        bar.addWidget(self.search, 1)
        self.recursive = QCheckBox("С подпапками")
        self.recursive.setToolTip("Показывать также объекты из вложенных папок")
        self.recursive.setChecked(state.get("recursive", True))
        self.recursive.toggled.connect(self.filter)
        self.recursive.toggled.connect(self.save)
        bar.addWidget(self.recursive)
        self.kind = QComboBox()
        self.kind.addItem("Все типы", "")
        for key, title in KINDS.items():
            self.kind.addItem(title, key)
        self.kind.currentIndexChanged.connect(self.change_kind)
        bar.addWidget(self.kind)
        self.grid = button(bar, "▦", "Плитка", lambda: self.switch(True))
        self.lines = button(bar, "☰", "Список", lambda: self.switch(False))
        for control in (self.grid, self.lines):
            control.setCheckable(True)
        self.results = ObjectView(self)
        if terrain:
            from ui.resource_thumbnails import ResourceThumbnails
            self.thumbs = ResourceThumbnails(self.results,terrain.root,terrain.archives)
            self.thumbs.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Expanding)
            self.thumbs.enabled = True
        center.addWidget(self.thumbs or self.results)
        self.empty = QLabel("Нет объектов")
        self.empty.setAlignment(Qt.AlignCenter)
        center.addWidget(self.empty, 1)
        tools = QHBoxLayout()
        right.addLayout(tools)
        self.tools_button = button(tools, "⚒", "Инструменты ландшафта", lambda: None)
        self.tools_button.setVisible(terrain is not None)
        self.title = QLabel("Быстрая вставка")
        tools.addWidget(self.title)
        self.combo = QComboBox()
        self.combo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.combo.addItems(self.sets)
        self.combo.setCurrentText(state.get("current", ""))
        tools.addWidget(self.combo, 1)
        button(tools, "+", "Новый набор", lambda: self.name_collection(True))
        button(tools, "⋯", "Изменить набор", self.set_menu)
        button(tools, "⌄", "Свернуть библиотеку", self.hide)
        self.quick = ObjectView(self, True)
        if self.thumbs:
            self.thumbs.preview.snapshot_ready.connect(self.quick.viewport().update)
        right.addWidget(self.quick)
        self.combo.currentTextChanged.connect(self.update_set)
        self.quick.model().reset(self.slots())
        self.switch(self.tiles)
        if cache:
            for view in (self.results, self.quick):
                cache.signals.loaded.connect(view.viewport().update)
        self.setMinimumHeight(145)
        self.reload()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.title.setVisible(self.width() >= 1000)
        self.recursive.setText("С подпапками" if self.width() >= 980 else "Влож.")
        self.kind.setMaximumWidth(95 if self.width() < 850 else 170)

    def is_preset(self, key):
        if not key or not self.workshop:
            return False
        prefix, _, name = key.partition(":")
        return ((prefix == "composition" and name in self.workshop.compositions)
                or (prefix == "brush" and name in self.workshop.brushes))

    def can_assign(self, key):
        return key in self.objects or self.is_preset(key)

    def toggle_models(self, enabled):
        self.thumbs.reset(enabled)
        self.results.viewport().update()
        self.quick.viewport().update()

    def model_icon(self,key,obj):
        path = obj.icon_path or ""
        if path and "worldeditui" not in path.casefold() and "btnregeneration." not in path.casefold():
            return None
        if key not in self.models:
            from core.terrain import Placement
            p = Placement(bytearray(64), False)
            p.raw[:4] = obj.object_id.encode("latin1",errors="replace")
            model = self.terrain.viewport3d.describe(p,obj.kind)[0].split("|")[0]
            if model and not model.lower().endswith((".mdl",".mdx")):
                model += ".mdx"
            self.models[key] = model
        return self.thumbs.icon(self.models[key]) if self.models[key] else None

    def reload(self):
        self.models.clear()
        rows = [obj for kind in KINDS for obj in self.db.list_all(kind)]
        rows.sort(key=lambda obj: (obj.display_name.casefold().startswith("("), obj.display_name.casefold(), obj.object_id))
        self.objects = {f"{obj.kind}:{obj.object_id}": obj for obj in rows}
        if self.active not in self.objects:
            self.active = None
        self.update_nav(self.scope)
        self.quick.viewport().update()

    def save(self):
        state = dict(folders=self.folders, favorites=self.favorites, recent=self.recent,
                     sets=self.sets, current=self.combo.currentText(), tiles=self.tiles, scope=self.scope,
                     recursive=self.recursive.isChecked())
        self.settings.setValue(self.setting_key, json.dumps(state, ensure_ascii=False))

    def update_nav(self, scope):
        self.nav.rebuild(scope)
        self.nav.search_folders(self.folder_search.text())
        self.change_scope()

    def change_scope(self):
        self.scope = self.nav.scope()
        kind = self.scope.split("/", 1)[0].removeprefix("catalog:") if self.scope.startswith("catalog:") else ""
        self.kind.blockSignals(True)
        self.kind.setCurrentIndex(self.kind.findData(kind))
        self.kind.blockSignals(False)
        item = self.nav.currentItem()
        self.recursive.setVisible(self.scope.startswith("catalog:") and self.scope.count("/") >= 2
                                  and item.childCount() > 0)
        path = item.toolTip(0)
        self.search.setToolTip("Поиск по имени или ID · " + path)
        self.search.setPlaceholderText("Поиск по имени или ID" if self.scope == "all" else "Поиск · " + path)
        self.filter()
        self.save()

    def change_kind(self):
        if self.scope == "all" or self.scope.startswith("catalog:"):
            kind = self.kind.currentData()
            self.folder_search.clear()
            self.nav.select_scope("catalog:" + kind if kind else "all")
            self.nav.currentItem().setExpanded(True)
        else:
            self.filter()

    def collapse_folders(self):
        self.folder_search.clear()
        self.nav.collapseAll()
        self.nav.select_scope("all")

    def switch(self, tiles):
        self.tiles = tiles
        self.grid.setChecked(tiles)
        self.lines.setChecked(not tiles)
        self.results.configure(tiles)
        self.save()

    def filter(self):
        group = self.nav.groups[self.scope]
        direct = not self.recursive.isHidden() and not self.recursive.isChecked()
        if direct:
            group = [key for key in group if self.nav.locations[key] == self.scope]
        kind = self.kind.currentData()
        text = self.search.text().strip()
        query = text.casefold().replace("ё", "е")
        keys = [k for k in group if k in self.objects and
                (not kind or self.objects[k].kind == kind) and
                (not query or query in self.objects[k].search_text)]
        if query:
            def rank(key):
                obj = self.objects[key]
                # Rawcodes are case-sensitive, but also allow case-insensitive lookup.
                if obj.object_id == text:
                    return 0
                if obj.object_id.casefold() == query:
                    return 1
                if obj.search_text.startswith(query):
                    return 2
                return 3

            keys.sort(key=rank)
        self.results.model().reset(keys)
        self.empty.setVisible(not keys)
        (self.thumbs or self.results).setVisible(bool(keys))
        if not group and self.scope.startswith("catalog:"):
            self.empty.setText("Объекты находятся в подпапках" if direct and self.nav.groups[self.scope] else "Папка пуста")
        else:
            self.empty.setText("Ничего не найдено" if query or kind else "Добавьте объекты через ПКМ в каталоге")

    def first_result(self):
        if self.results.model().keys:
            self.choose(self.results.model().keys[0])

    def choose(self, key, *, quick=False):
        if self.is_preset(key):
            self.workshop.activate(key)
            return
        obj = self.objects.get(key)
        if obj:
            self.active = key
            self.recent[:] = [key] + [k for k in self.recent if k != key][:49]
            if self.scope == "recent":
                self.filter()
            self.save()
            self.results.viewport().update()
            self.quick.viewport().update()
            signal = self.quickPicked if quick and self.terrain else self.picked
            signal.emit(obj.kind, obj.object_id)

    def slots(self):
        return self.sets[self.combo.currentText()]

    def update_set(self):
        self.quick.model().reset(self.slots())
        self.save()

    def assign(self, row, key, source=None):
        if key is not None and not self.can_assign(key):
            return
        slots = self.slots()
        if source is not None:
            slots[source] = slots[row]
        slots[row] = key
        self.update_set()

    def membership(self, keys, key, enabled):
        if enabled and key not in keys and key in self.objects:
            keys.append(key)
        elif not enabled and key in keys:
            keys.remove(key)
        self.save()
        if self.nav.groups[self.scope] is keys:
            self.filter()
        self.results.viewport().update()

    def show_in_folder(self, key):
        self.folder_search.clear()
        self.search.clear()
        self.nav.select_scope(self.nav.locations[key])
        model = self.results.model()
        self.results.scrollTo(model.index(model.keys.index(key)), QListView.PositionAtCenter)

    def object_menu(self, view, pos):
        index = view.indexAt(pos)
        if not index.isValid():
            return
        key, row = index.data(Qt.UserRole), index.row()
        menu = QMenu(self)
        if view is self.quick:
            if self.active in self.objects:
                menu.addAction("Назначить выбранный объект", lambda: self.assign(row, self.active))
            if key:
                menu.addAction("Очистить ячейку", lambda: self.assign(row, None))
        elif None in self.slots():
            menu.addAction("В быструю вставку", lambda: self.assign(self.slots().index(None), key))
        if key in self.objects:
            menu.addAction("Показать в папке", lambda: self.show_in_folder(key))
            for name, group in [("★ Избранное", self.favorites), *self.folders.items()]:
                action = menu.addAction(name)
                action.setCheckable(True)
                action.setChecked(key in group)
                action.triggered.connect(lambda checked, g=group: self.membership(g, key, checked))
            menu.addAction("Новая папка…", lambda: self.name_collection(False, key=key))
        menu.exec(view.viewport().mapToGlobal(pos))
        menu.deleteLater()

    def folder_menu(self, pos):
        item = self.nav.itemAt(pos)
        if item and item.data(0, Qt.UserRole).startswith("personal:"):
            self.manage(False, item.data(0, Qt.UserRole).removeprefix("personal:"),
                        self.nav.viewport().mapToGlobal(pos))

    def set_menu(self):
        self.manage(True, self.combo.currentText(), self.combo.mapToGlobal(self.combo.rect().bottomLeft()))

    def manage(self, quick, name, pos):
        menu = QMenu(self)
        menu.addAction("Переименовать", lambda: self.name_collection(quick, name))
        if not quick or len(self.sets) > 1:
            menu.addAction("Удалить", lambda: self.remove_collection(quick, name))
        menu.exec(pos)
        menu.deleteLater()

    def remove_collection(self, quick, name):
        if QMessageBox.question(self, "Удаление", f"Удалить «{name}» из библиотеки?") == QMessageBox.Yes:
            groups = self.sets if quick else self.folders
            del groups[name]
            self.refresh_collections(quick)

    def name_collection(self, quick, old=None, key=None):
        groups = self.sets if quick else self.folders
        name, ok = QInputDialog.getText(self, "Набор" if quick else "Папка", "Название", text=old or "")
        name = name.strip()
        if not ok or not name or name == old:
            return
        if name in groups:
            QMessageBox.warning(self, "Библиотека", "Это название уже используется.")
            return
        if old:
            groups[name] = groups.pop(old)
        else:
            groups[name] = [None]*(COLUMNS*ROWS) if quick else ([key] if key else [])
        self.refresh_collections(quick, name)

    def refresh_collections(self, quick, name=None):
        if quick:
            self.combo.blockSignals(True)
            self.combo.clear()
            self.combo.addItems(self.sets)
            self.combo.setCurrentText(name or next(iter(self.sets)))
            self.combo.blockSignals(False)
            self.update_set()
        else:
            self.folder_search.clear()
            self.update_nav("personal:" + name if name else "all")
