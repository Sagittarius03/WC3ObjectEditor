"""Classic 256 px minimap and lobby markers, in playable-area coordinates."""
from __future__ import annotations

import struct

from PIL import Image, ImageDraw

from .loading_screen import _blp1_jpeg
from .terrain import TILE_SIZE

# ARGB, serialized as BGRA in war3map.mmp.
_COLORS = (0xffff0303, 0xff0042ff, 0xff1ce6b9, 0xff540081, 0xfffffc01, 0xfffe8a0e,
           0xff20c000, 0xffe55bb0, 0xff959697, 0xff7ebff1, 0xff106246, 0xff4e2a04)


def playable_rect(terrain, margins):
    left, right, bottom, top = margins
    width, height = terrain.width-1, terrain.height-1
    if left + right >= width or bottom + top >= height:
        return 0, 0, width, height
    return left, top, width-right, height-bottom


def decoration_color(db, kind, raw):
    prefix = "b" if kind == "destructable" else "d"

    def value(key):
        try:
            return int(float(db.effective_value(kind, raw, prefix + key)))
        except (TypeError, ValueError, OverflowError):
            return 0

    if not value("smm"):
        return None
    if value("umm" if prefix == "b" else "umc"):
        return tuple(max(0, min(255, value("mm" + c))) for c in "rgb")
    return (32, 80, 24)


def decoration_overlay(terrain, entries, color_for):
    """Cache one transparent layer for both the live minimap and the BLP."""
    scale = min(4, max(1, 1024 // max(terrain.width-1, terrain.height-1)))
    image = Image.new("RGBA", ((terrain.width-1)*scale, (terrain.height-1)*scale))
    draw = ImageDraw.Draw(image)
    colors = {}
    for e in entries:
        if not e.raw[37] or not e.raw[36] & 3:
            continue
        raw = e.rawcode
        if raw not in colors:
            colors[raw] = color_for(e)
        if colors[raw] is not None:
            x, y = e.xy
            x = round((x-terrain.x) * scale/TILE_SIZE)
            y = image.height-round((y-terrain.y) * scale/TILE_SIZE)
            radius = max(0, round(.36 * scale * e.scale))
            draw.rectangle((x-radius, y-radius, x+radius, y+radius), fill=colors[raw])
    return image


def minimap_blp(terrain, margins, rgb, overlay):
    """Use current W3E data, independently of zoom, UI overlays and queued jobs."""
    width, height = terrain.width-1, terrain.height-1
    bounds = playable_rect(terrain, margins)
    base = Image.frombytes("RGB", (width, height), rgb).crop(bounds)
    scale = overlay.width // width
    objects = overlay.crop(tuple(v * scale for v in bounds))
    base = base.resize(objects.size, Image.Resampling.NEAREST)
    base.paste(objects, mask=objects)
    return _blp1_jpeg(base.resize((256, 256), Image.Resampling.LANCZOS),
                      quality=90, mipmaps=False)


def minimap_icons(terrain, margins, units, db):
    left, top, right, bottom = playable_rect(terrain, margins)
    icons = []
    types = {}
    for e in units:
        raw = e.rawcode
        if raw == "sloc":
            if not 0 <= e.owner < len(_COLORS):
                continue
            icon, color = 2, _COLORS[e.owner]
        else:
            if raw not in types:
                abilities = str(db.effective_value("unit", raw, "uabi") or "").split(",")
                if raw == "ngol" or "Agld" in abilities:
                    types[raw] = 0
                elif str(db.effective_value("unit", raw, "unbm")) in ("1", "1.0"):
                    types[raw] = 1
                else:
                    types[raw] = None
            icon, color = types[raw], 0xffffffff
            if icon is None or (icon == 1 and e.owner != 15):
                continue
        x, y = e.xy
        x = (x-terrain.x)/TILE_SIZE-left
        y = (y-terrain.y)/TILE_SIZE-(terrain.height-1-bottom)
        if 0 <= x <= right-left and 0 <= y <= bottom-top:
            col = min(255, int(256*x/(right-left)))
            row = min(255, 256-int(256*y/(bottom-top)))
            icons.append(struct.pack("<4I", icon, col, row, color))
    return struct.pack("<II", 0, len(icons)) + b"".join(icons)
