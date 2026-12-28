"""Vector symbols for built-in tools. Object portraits still come from map/game data."""
from functools import lru_cache
from PySide6.QtGui import QIcon, QPixmap

_SYMBOLS = {
    "Привал": ("#ffb662", "M6 26l20-4M6 22l20 4M15 20C6 20 7 12 12 9c-1 4 2 5 2 5 4-4 3-8 1-11 14 10 9 17 4 17"),
    "Лесная поляна": ("#89d991", "M11 4L4 15h4l-5 8h16l-5-8h4zM11 23v5M20 20h9l-4-6h3l-5-8-4 6M23 20v5"),
    "Каменная гряда": ("#bbbeff", "M2 24L12 7l5 8 4-6 9 15zM9 13l4 2 2-3M17 15l5 9M7 27h17"),
    "Пост снабжения": ("#efbc7a", "M4 11l12-6 12 6v12l-12 6-12-6zM4 11l12 6 12-6M16 17v12M10 8l12 6v6"),
    "Смешанный лес": ("#6ae3b4", "M10 3L3 14h4l-5 8h16l-5-8h4zM10 22v6M21 19c10 0 8-13 1-13-2 0-3 1-4 2M22 17v10"),
    "Цветущий луг": ("#ff99bb", "M15 13c-11 5-12-6-4-5-1-7 10-7 8 0 8-2 8 10-3 5M15 13v14M15 24Q5 25 5 17q6 0 10 7M16 22l6-5"),
    "Каменистый склон": ("#92c9ff", "M3 24L14 5l6 12 4-6 5 10M10 12l4 2 3-2M3 24h13M12 24l4-6h5"),
    "Грибная поляна": ("#d9a0ff", "M4 16C4 1 26 1 26 16zM12 16l-2 10h9l-2-10M10 12h1M15 9h1M20 12h1"),
}


@lru_cache(maxsize=16)
def preset_symbol(name, brush):
    if name not in _SYMBOLS:
        return None
    color, path = _SYMBOLS[name]
    badge = ('<circle cx="25" cy="25" r="7" fill="#183b3c"/>'
             '<path d="M21 28l1-4 6-5 2 2-5 6z" fill="#77eed2"/>') if brush else ""
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96" viewBox="0 0 32 32">
        <rect width="32" height="32" rx="5" fill="{color}" fill-opacity=".1"/>
        <path d="{path}" stroke="{color}" fill="none" stroke-width="1.8"
              stroke-linecap="round" stroke-linejoin="round"/>{badge}</svg>"""
    pixmap = QPixmap()
    pixmap.loadFromData(svg.encode(), "SVG")
    return QIcon(pixmap)
