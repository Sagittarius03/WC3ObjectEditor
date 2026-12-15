"""Deferred model hover and cached field decorations."""

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QApplication

from ui.model_preview import ModelPreview

SYMBOLS = {
    "gold": "ResourceGold",
    "lumber": "ResourceLumber",
    "wood": "ResourceLumber",
    "food": "BTNFarm",
    "mana": "BTNPotionBlueBig",
    "armor": "BTNHumanArmorUpOne",
    "damage": "BTNSteelMelee",
    "speed": "BTNBootsOfSpeed",
    "hitpoints": "BTNPotionGreenSmall",
    "strength": "BTNGauntletsOfOgrePower",
    "agility": "BTNSlippersOfAgility",
    "intelligence": "BTNMantleOfIntelligence",
}


def field_icon(cache, fv, value_column):
    if cache is None:
        return
    meta = fv.meta
    if value_column:
        path = str(fv.value or "").split(",")[0].strip()
        if path and (
            (meta and (meta.is_icon or meta.type_code in ("icon", "iconList")))
            or path.lower().endswith((".blp", ".dds", ".tga"))
            or "commandbuttons" in path.lower()
        ):
            return cache.get(path)
    elif meta:
        field = str(meta.field_name).lower()
        for keyword, icon in SYMBOLS.items():
            if keyword in field:
                if icon.startswith("Resource"):
                    return cache.get("UI\\Feedback\\Resources\\" + icon + ".blp")
                return cache.get("ReplaceableTextures\\CommandButtons\\" + icon + ".blp")


class HoverPreview(QObject):
    def __init__(self, view, owner):
        super().__init__(view)
        self.view, self.owner = view, owner
        self.popup = None
        self.path = ""
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.show_preview)
        view.setMouseTracking(True)
        view.viewport().installEventFilter(self)
        view.verticalScrollBar().valueChanged.connect(self.clear)
        view.model().modelReset.connect(self.clear)

    def clear(self, *_):
        self.path = ""
        self.timer.stop()
        if self.popup and self.popup.isVisible():
            self.popup.hide()
            self.popup.clear()

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Leave, QEvent.Hide, QEvent.MouseButtonPress):
            self.clear()
        elif event.type() == QEvent.ToolTip and self.path:
            return True
        elif event.type() == QEvent.MouseMove:
            index = self.view.indexAt(event.position().toPoint())
            fv = (
                getattr(self.view.model().mapToSource(index).internalPointer(), "fv", None)
                if index.isValid()
                else None
            )
            path = str(fv.value or "").split(",")[0].strip() if fv else ""
            if not (path.lower().endswith((".mdl", ".mdx")) or (fv and fv.meta and fv.meta.is_model)):
                path = ""
            if path != self.path:
                self.clear()
                self.path = path
                if path:
                    self.timer.start(380)
        return False

    def show_preview(self):
        session = self.owner.session
        if not session or not self.path or not self.view.isVisible():
            return
        if self.popup is None or self.root != session.extracted_dir:
            if self.popup:
                self.popup.deleteLater()
            self.root = session.extracted_dir
            self.popup = ModelPreview(
                self.root, self.owner._terrain_archives(), self.view, snapshot_only=True, orbit=True
            )
            self.popup.setWindowFlags(Qt.ToolTip | Qt.FramelessWindowHint)
            self.popup.setAttribute(Qt.WA_TransparentForMouseEvents)
            self.popup.setAttribute(Qt.WA_ShowWithoutActivating)
            self.popup.resize(320, 280)
        pos = QCursor.pos()
        bounds = (QApplication.screenAt(pos) or self.view.screen()).availableGeometry()
        x = pos.x() + 18 if pos.x() + 338 <= bounds.right() else pos.x() - 338
        self.popup.move(max(bounds.left(), x), min(pos.y(), bounds.bottom() - 280))
        self.popup.show()
        self.popup.load(self.path)
