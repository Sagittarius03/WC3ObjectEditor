"""Small vector icons shared by the trigger workspace and its block picker."""
from functools import lru_cache

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap


# 20-unit grid, rounded strokes. Shape as well as color identifies each block.
GROUP_ICONS = ("event", "condition", "action", "function")
_PATHS = {
    "camera": ("#77ccff", "M2 5h10v10H2zM12 9l6-4v10l-6-4"),
    "scene": ("#78d5c6", "M2 8h16v10H2zM2 8L1 5l16-4 1 3zM6 4l3 2M12 3l2 2M8 11l5 2-5 2z"),
    "move": ("#82e2ba", "M2 15h4l7-9M8 6h6v6M5 15a2 2 0 1 1-4 0 2 2 0 1 1 4 0"),
    "pin": ("#ffa876", "M10 18Q4 11 4 8a6 6 0 1 1 12 0q0 3-6 10M12 8a2 2 0 1 1-4 0 2 2 0 1 1 4 0"),
    "wave": ("#c4a8ff", "M2 8v4M6 4v12M10 2v16M14 6v8M18 8v4"),
    "redo": ("#b4d6ff", "M13 3l5 5-5 5M18 8H8a5 5 0 0 0 0 10"),
    "up": ("#a6dafa", "M10 17V3M4 9l6-6 6 6"),
    "down": ("#a6dafa", "M10 3v14M4 11l6 6 6-6"),
    "pack": ("#ffc15c", "M2 6l8-4 8 4v9l-8 4-8-4zM2 6l8 4 8-4M10 10v9M6 4l8 4"),
    "rewind": ("#8fc9ff", "M3 3v14M16 4L6 10l10 6z"),
    "event": ("#ff8880", "M4 18V3M4 4Q7 1 11 4T18 4L16 8L18 11Q14 13 11 11T4 11Z"),
    "condition": ("#73dcb4", "M10 1.5L18.5 10 10 18.5 1.5 10Z M6.5 10l2.4 2.5 4.7-5"),
    "action": ("#ffc15c", "M11.5 2L4 11h5l-1 7 8-10h-5.5Z"),
    "function": ("#b9a5ff", "M15 3Q10 1 9 7L7 14Q6 18 2 16M5 8h8M12 12l5 5M17 12l-5 5"),
    "blocks": ("#76c4ff", "M2 2h6v6H2zM12 2h6v6h-6zM2 12h6v6H2zM12 15h6M15 12v6"),
    "visual": ("#83c8ff", "M2 2h6v6H2zM12 2h6v6h-6zM2 12h6v6H2zM12 12h6v6h-6z"),
    "branch": ("#baa0ff", "M10 2v5M5 16V9q0-2 2-2h6q2 0 2 2v7M2 13l3 3 3-3M12 13l3 3 3-3"),
    "loop": ("#7acafa", "M2 9V7q0-3 3-3h11l-3-3M16 4l-3 3M18 11v2q0 3-3 3H4l3 3M4 16l3-3"),
    "folder": ("#edbc6a", "M2 16V4h6l2 2h8v10zM2 8h16"),
    "folder_add": ("#edbc6a", "M9 16H2V4h6l2 2h8v4M2 8h16M11 14h7M14.5 10.5v7"),
    "jass": ("#82bcff", "M6 5l-5 5 5 5M14 5l5 5-5 5M12 3L8 17"),
    "vjass": ("#c09aff", "M6 5l-5 5 5 5M14 5l5 5-5 5M7 8l3 6 3-6"),
    "map": ("#86d3bb", "M2 5l5-2 6 2 5-2v12l-5 2-6-2-5 2zM7 3v12M13 5v12"),
    "comment": ("#9faec0", "M2 3h16v11H9l-5 4v-4H2zM6 7h8M6 10h5"),
    "variable": ("#78d9d2", "M6 3H3v14h3M14 3h3v14h-3M7 7l6 6M13 7l-6 6"),
    "timer": ("#7bcffb", "M17 11a7 7 0 1 1-14 0 7 7 0 0 1 14 0M10 7v4l3 2M8 1h4M10 1v3"),
    "unit": ("#a5c6ef", "M13.5 6a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0M3 17q0-5 7-5t7 5z"),
    "message": ("#91d7eb", "M2 4h16v12H2zM2 5l8 6 8-6"),
    "game": ("#efbf71", "M3 3h14v14H3zM3 7h14M7 7v10M10 10h4M10 13h2"),
    "check": ("#72d6a5", "M3 10l5 5 9-10"),
    "compile": ("#302313", "M3 3h12l2 2v12H3zM6 3v5h7V3M6 17v-6h8v6"),
    "save": ("#93c6fd", "M3 3h12l2 2v12H3zM6 3v5h7V3M6 17v-6h8v6"),
    "close": ("#c3cbd8", "M5 5l10 10M15 5L5 15"),
    "settings": ("#bbc6d3", "M2 5h4m4 0h8M2 15h9m4 0h3M6 3h4v4H6zM11 13h4v4h-4z"),
    "search": ("#97c9ff", "M14 8a6 6 0 1 1-12 0 6 6 0 0 1 12 0M12.5 12.5L18 18"),
    "cleanup": ("#78d5c6", "M17 2l-7 8M8 8l5 4-4 5H2l2-6zM4 11l5 4M13 17h5"),
    "report": ("#b8c4d6", "M4 2h8l4 4v12H4zM11 2v5h5M7 10h6M7 14h4"),
    "keyboard": ("#b8c4d6", "M1 4h18v12H1zM4 8h.2M8 8h.2M12 8h.2M16 8h.2M6 12h8"),
    "pause": ("#a1a7b1", "M5 4h3v12H5zM12 4h3v12h-3z"),
    "play": ("#79d99c", "M5 3l12 7-12 7z"),
    # Иконки сверачивания/развертывания (добавлены для водоносности)
    "collapse": ("#a1a7b1", "M9 4v16M15 4v16"),
    "expand": ("#a1a7b1", "M2 10l2.4 5 5.6-4.3L18 13M2 9h16q5 0 5 5v3"),
    # Иконка водоносности (добавлена для кнопки сворачивания всех)
    "water_yield": ("#79d99c", "M13.5 6a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0M2 8h16M3 10v4"),
    "edit": ("#95c8f5", "M3 13L14 2l4 4L7 17l-5 1zM11 5l4 4"),
    "add": ("#79d99c", "M3 10h14M10 3v14"),
    "delete": ("#f18d87", "M3 5h14M7 5V2h6v3M5 5l1 13h8l1-13M9 9v5M12 9v5"),
    "copy": ("#a9cafa", "M7 7h10v11H7zM4 13H2V2h10v2"),
    "paste": ("#abc3e0", "M6 4H3v14h14V4h-3M7 2h6v4H7zM7 10h6M7 14h4"),
    "undo": ("#82d6d0", "M7 3L2 8l5 5M2 8h10q5 0 5 5v3"),
    "favorite": ("#f4c363", "M10 2l2.4 5 5.6.7-4.1 4 .9 5.6-4.8-2.7-4.8 2.7.9-5.6-4.1-4L7.6 7Z"),
    "import": ("#84c1ff", "M10 2v10M6 8l4 4 4-4M3 12v5h14v-5"),
    "open": ("#89bfff", "M9 4H3v13h13v-6M12 2h6v6M18 2l-9 9"),
    "warning": ("#ef9c76", "M10 2l9 16H1zM10 8v4M10 15v.2"),
}


@lru_cache(maxsize=None)
def icon(key):
    color, path = _PATHS[key]
    result = QIcon()
    for size in (16, 20, 24, 32, 40, 48):
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 20 20">'
               f'<path d="{path}" fill="none" stroke="{color}" stroke-width="1.8" '
               'stroke-linecap="round" stroke-linejoin="round"/></svg>')
        pixmap = QPixmap()
        if pixmap.loadFromData(svg.encode(), "SVG"):
            result.addPixmap(pixmap)
    return result


def tool_icon(button, key):
    button.setIcon(icon(key))
    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)


def block_icon(kind, name="", category=""):
    if name.startswith("IfThenElse"):
        return icon("branch")
    if name.startswith(("ForLoop", "ForGroup", "ForForce", "Enum", "ForEach")):
        return icon("loop")
    if name in ("DisplayTextToForce", "DisplayTimedTextToForce"):
        return icon("message")
    if name == "MapInitializationEvent":
        return icon("map")
    if "Timer" in name:
        return icon("timer")
    if "Variable" in name:
        return icon("variable")
    if kind == 2:
        key = {"TC_UNIT": "unit", "TC_HERO": "unit", "TC_PLAYER": "unit", "TC_GAME": "game",
               "TC_MELEE": "game", "TC_CUSTOM": "jass", "TC_COMMENT": "comment",
               "TC_REGION": "map", "TC_TRIGGER": "visual", "TC_WAIT": "timer"}.get(category)
        if key:
            return icon(key)
    return icon(GROUP_ICONS[kind])

