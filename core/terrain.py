"""Classic Warcraft III terrain, pathing and placement data."""
from __future__ import annotations

from dataclasses import dataclass
import math
import re
import struct

from core.trigger_project import FUNCTION, decode

TILE_SIZE = 128
PATH_WALK, PATH_FLY, PATH_BUILD = 2, 4, 8
PATH_FLOAT, PATH_AMPHIBIOUS = 64, 128
RAMP, BLIGHT, WATER = 0x10, 0x20, 0x40
FILES = ("war3map.w3e", "war3map.wpm", "war3map.doo", "war3mapUnits.doo")


class _Reader:
    def __init__(self, raw, pos=0):
        self.raw = raw
        self.pos = pos

    def take(self, size):
        end = self.pos + size
        if size < 0 or end > len(self.raw):
            raise ValueError("Данные карты обрываются внутри записи.")
        piece = self.raw[self.pos:end]
        self.pos = end
        return piece

    def u32(self):
        return struct.unpack("<I", self.take(4))[0]

    def count(self, min_size):
        value = self.u32()
        if value > (len(self.raw) - self.pos) // min_size:
            raise ValueError("Некорректное число записей карты.")
        return value

    def finish(self):
        if self.pos != len(self.raw):
            raise ValueError("Формат содержит неподдерживаемые данные.")


def _rawcode(value):
    if not re.fullmatch(r"[A-Za-z0-9_]{4}", value):
        raise ValueError("ID должен содержать четыре латинских символа или цифры.")
    return value.encode("ascii")


class Terrain:
    def __init__(self, raw):
        r = _Reader(raw)
        if r.take(4) != b"W3E!" or r.u32() != 11:
            raise ValueError("Поддерживается классический ландшафт W3E версии 11.")
        self.main = r.take(1)
        self.custom = r.u32()
        self.tiles = [r.take(4).decode("ascii") for _ in range(r.count(4))]
        self.cliffs = [r.take(4) for _ in range(r.count(4))]
        self.width, self.height, self.x, self.y = struct.unpack("<IIff", r.take(16))
        if not 1 <= len(self.tiles) <= 16 or self.width < 2 or self.height < 2:
            raise ValueError("Некорректные размеры ландшафта или палитры.")
        self.points = bytearray(r.take(self.width * self.height * 7))
        r.finish()

    def encode(self):
        return b"".join((b"W3E!", struct.pack("<I", 11), self.main,
                         struct.pack("<II", self.custom, len(self.tiles)),
                         *[x.encode("ascii") for x in self.tiles],
                         struct.pack("<I", len(self.cliffs)), *self.cliffs,
                         struct.pack("<IIff", self.width, self.height, self.x, self.y),
                         self.points))

    def offset(self, x, y):
        return (y * self.width + x) * 7

    def tile(self, x, y):
        return self.points[self.offset(x, y) + 4] & 15

    def set_tile(self, x, y, texture):
        p = self.offset(x, y) + 4
        if self.points[p] & 15 != texture:
            self.points[p] = self.points[p] & 240 | texture
            self.points[p + 1] &= 224  # remove variations belonging to the old tile

    def set_flag(self, x, y, mask, enabled):
        """Set a W3E vertex flag without disturbing texture or other flags."""
        p = self.offset(x, y) + 4
        if enabled:
            self.points[p] |= mask
        else:
            self.points[p] &= ~mask

    def set_height(self, x, y, delta):
        p = self.offset(x, y)
        height = struct.unpack_from("<h", self.points, p)[0]
        struct.pack_into("<h", self.points, p, max(0, min(16383, height + delta)))

    def paint_blight(self, pathing, x, y, enabled):
        """W3E stores vertices. Warcraft loads blight from the finer WPM grid."""
        self.set_flag(x, y, BLIGHT, enabled)
        # Each vertex owns the nearest two pathing cells on each side.
        for row in range(max(0, 4*y-2), min(pathing.height, 4*y+2)):
            start = row * pathing.width
            for col in range(max(0, 4*x-2), min(pathing.width, 4*x+2)):
                i = start + col
                if enabled:
                    pathing.cells[i] |= BLIGHT
                else:
                    pathing.cells[i] &= ~BLIGHT

    def recover_missing_blight(self, pathing):
        """Repair the legacy vertex-only brush. Leave custom WPM masks alone."""
        if any(cell & BLIGHT for cell in pathing.cells):
            return
        for i, flags in enumerate(self.points[4::7]):
            if flags & BLIGHT:
                self.paint_blight(pathing, i % self.width, i // self.width, True)

    def elevation(self, x, y):
        """Return both W3E height components, without folding a cliff into Z."""
        p = self.offset(x, y)
        return struct.unpack_from("<H", self.points, p)[0], self.points[p+6] & 15

    def _tile_relief(self, x, y):
        p = self.offset(x, y)
        north = p + self.width * 7
        corners = (p, p+7, north, north+7)
        cliff = any((self.points[v+6] & 15) != (self.points[p+6] & 15) for v in corners[1:])
        flags = self.points[p+4] | self.points[p+11] | self.points[north+4] | self.points[north+11]
        return cliff, bool(flags & RAMP), bool(flags & WATER)

    def flatten(self, vertices, target, pathing, *, water_offset, tile_flags, margins, stroke=None):
        """Level a brush dab to the original stroke's raw height and cliff layer."""
        height, layer = target
        absolute = height + (layer - 2) * 512
        if stroke is None:
            stroke = {}
        affected = set()
        left, right, bottom, top = margins
        for x, y in vertices:
            p = self.offset(x, y)
            flags = self.points[p+4] & ~RAMP
            if flags & WATER:
                water = struct.unpack_from("<H", self.points, p+2)[0] & 0x3fff
                if water + water_offset * 4 * TILE_SIZE <= absolute:
                    flags &= ~WATER
            if self.elevation(x, y) == target and self.points[p+4] == flags:
                continue
            # Each vertex belongs to up to four tiles. Capture their original
            # state before changing any corner, even for a single-vertex dab.
            for ty in (y-1, y):
                for tx in (x-1, x):
                    if left <= tx < self.width-1-right and bottom <= ty < self.height-1-top:
                        if (tx, ty) not in stroke:
                            stroke[tx, ty] = self._tile_relief(tx, ty), pathing.tile_bytes(tx, ty)
                        affected.add((tx, ty))
            struct.pack_into("<H", self.points, p, height)
            self.points[p+6] = (self.points[p+6] & 0xf0) | layer
            self.points[p+4] = flags

        for x, y in affected:
            old, original = stroke[x, y]
            new = self._tile_relief(x, y)
            texture = self.tile(x, y)
            restrictions = tile_flags[texture] if texture < len(tile_flags) else 0
            pathing.update_relief(x, y, old, new, restrictions, original)

    def height_at(self, x, y):
        """Sample the same two triangles per tile that the viewport renders."""
        gx = max(0., min(self.width - 1., (x - self.x) / TILE_SIZE))
        gy = max(0., min(self.height - 1., (y - self.y) / TILE_SIZE))
        cx, cy = min(int(gx), self.width - 2), min(int(gy), self.height - 2)
        dx, dy = gx - cx, gy - cy

        def vertex_height(ix, iy):
            p = self.offset(ix, iy)
            height = struct.unpack_from("<H", self.points, p)[0]
            return (height - 8192 + ((self.points[p + 6] & 15) - 2) * 512) / 4

        if not dx and not dy:
            return vertex_height(cx, cy)
        se, nw = vertex_height(cx + 1, cy), vertex_height(cx, cy + 1)
        if dx + dy <= 1:
            return vertex_height(cx, cy) * (1 - dx - dy) + se * dx + nw * dy
        return vertex_height(cx + 1, cy + 1) * (dx + dy - 1) + se * (1 - dy) + nw * (1 - dx)

    def set_water(self, x, y, enabled, *, surface_offset=-.7):
        p = self.offset(x, y)
        self.points[p + 4] = self.points[p + 4] & ~64
        if enabled:
            self.points[p + 4] |= 64
            ground = struct.unpack_from("<h", self.points, p)[0]
            old = struct.unpack_from("<H", self.points, p + 2)[0]
            level = (self.points[p+6] & 15) - 2
            struct.pack_into("<H", self.points, p + 2,
                             (old & 0xC000) | min(0x3FFF, max(0, ground + level * 512 + round(122 - surface_offset * 512))))

    def add_tile(self, rawcode):
        _rawcode(rawcode)
        if rawcode in self.tiles:
            return self.tiles.index(rawcode)
        if len(self.tiles) == 16:
            raise ValueError("В карте уже используются все 16 мест для покрытий.")
        self.custom = 1
        self.tiles.append(rawcode)
        return len(self.tiles) - 1

    def replace_slot(self, index, rawcode):
        _rawcode(rawcode)
        if rawcode in self.tiles and self.tiles[index] != rawcode:
            other = self.tiles.index(rawcode)
            self.tiles[other], self.tiles[index] = self.tiles[index], self.tiles[other]
        else:
            self.tiles[index] = rawcode
        self.custom = 1


class Pathing:
    def __init__(self, raw, terrain):
        r = _Reader(raw)
        if r.take(4) != b"MP3W" or r.u32() != 0:
            raise ValueError("Поддерживается классическая карта проходимости WPM.")
        self.width, self.height = struct.unpack("<II", r.take(8))
        if (self.width, self.height) != ((terrain.width - 1) * 4, (terrain.height - 1) * 4):
            raise ValueError("Размер сетки проходимости не соответствует ландшафту.")
        self.cells = bytearray(r.take(self.width * self.height))
        r.finish()

    def encode(self):
        return struct.pack("<4sIII", b"MP3W", 0, self.width, self.height) + self.cells

    def tile_bytes(self, x, y):
        return b"".join(self.cells[row*self.width+4*x:row*self.width+4*x+4]
                        for row in range(4*y, 4*y+4))

    def update_relief(self, x, y, old, new, restrictions, original):
        """Update terrain-owned WPM masks only, leaving other painted cells alone."""
        was_cliff, was_ramp, was_water = old
        cliff, ramp, water = new
        wall = PATH_WALK | PATH_BUILD | PATH_FLOAT | PATH_AMPHIBIOUS
        # Re-evaluate from the start of the stroke. A transient cliff at the
        # leading edge of the brush must not overwrite hand-painted pathing.
        result = bytearray(original)
        if cliff and not ramp and (not was_cliff or was_ramp):
            for i, value in enumerate(original):
                result[i] = value | wall
        elif not (cliff or ramp or water):
            for i, value in enumerate(original):
                mask = value & ~(PATH_FLY | BLIGHT)
                bank = (was_cliff or was_ramp) and mask == wall
                pond = was_water and mask in (PATH_BUILD, PATH_WALK | PATH_BUILD)
                if bank or pond:
                    result[i] = (value & (PATH_FLY | BLIGHT)) | PATH_FLOAT | restrictions
        for row in range(4):
            start = (4*y+row)*self.width + 4*x
            self.cells[start:start+4] = result[4*row:4*row+4]

    def set_tile(self, x, y, flags, blocked):
        if not 0 <= x < self.width // 4 or not 0 <= y < self.height // 4:
            return
        for yy in range(y * 4, y * 4 + 4):
            p = yy * self.width + x * 4
            for idx in range(p, p + 4):
                self.cells[idx] = (self.cells[idx] | flags if blocked else self.cells[idx] & ~flags)


@dataclass
class Placement:
    raw: bytearray
    unit_file: bool
    tilt: tuple[float, float] | None = None  # staged degrees until map apply

    @property
    def rawcode(self):
        return bytes(self.raw[:4]).decode("ascii", errors="replace")

    @property
    def xy(self):
        return struct.unpack_from("<ff", self.raw, 8)

    @property
    def angle(self):
        return math.degrees(struct.unpack_from("<f", self.raw, 20)[0])

    @angle.setter
    def angle(self, value):
        struct.pack_into("<f", self.raw, 20, math.radians(value))

    @property
    def z(self):
        return struct.unpack_from("<f", self.raw, 16)[0]

    @property
    def variation(self):
        return struct.unpack_from("<i", self.raw, 4)[0]

    @variation.setter
    def variation(self, value):
        struct.pack_into("<i", self.raw, 4, int(value))

    @property
    def scale(self):
        return struct.unpack_from("<f", self.raw, 24)[0]

    @property
    def scales(self):
        return struct.unpack_from("<3f", self.raw, 24)

    @scales.setter
    def scales(self, value):
        struct.pack_into("<3f", self.raw, 24, *value)

    def _unit_stats_offset(self):
        offset = 59
        for _ in range(struct.unpack_from("<I", self.raw, 55)[0]):
            offset += 4 + 8 * struct.unpack_from("<I", self.raw, offset)[0]
        return offset

    def drop_settings(self):
        offset = 51 if self.unit_file else 38
        table, count = struct.unpack_from("<iI", self.raw, offset)
        offset += 8
        groups = []
        for _ in range(count):
            size, = struct.unpack_from("<I", self.raw, offset)
            offset += 4
            groups.append(list(struct.iter_unpack("<4si", self.raw[offset:offset+size*8])))
            offset += size*8
        return table, groups, offset

    def set_drops(self, table, groups):
        end = self.drop_settings()[2]
        data = bytearray(struct.pack("<iI", table, len(groups)))
        for group in groups:
            data.extend(struct.pack("<I", len(group)))
            for item, chance in group:
                data.extend(struct.pack("<4si", item, chance))
        self.raw[51 if self.unit_file else 38:end] = data

    def unit_list(self, abilities=False):
        start = self._unit_stats_offset()+24
        if abilities:
            start += 4+8*struct.unpack_from("<I", self.raw, start)[0]
        fmt = "<4sii" if abilities else "<i4s"
        end = start+4+struct.calcsize(fmt)*struct.unpack_from("<I", self.raw, start)[0]
        return list(struct.iter_unpack(fmt, self.raw[start+4:end])), start, end

    def set_unit_row(self, key, value, abilities=False):
        rows, start, end = self.unit_list(abilities)
        rows = [row for row in rows if row[0] != key]
        if value is not None:
            rows.append((key,*value))
        fmt = "<4sii" if abilities else "<i4s"
        self.raw[start:end] = struct.pack("<I",len(rows))+b"".join(
            struct.pack(fmt,*row) for row in rows)

    def quick_properties(self, kind):
        if kind == "destructable":
            return {"life": ("Прочность, %", 0, 255, self.raw[37])}
        if kind != "unit":
            return {}
        base = self._unit_stats_offset()
        fields = {"hp": ("Здоровье, % (−1 по умолчанию)", -1, 100, 43),
                  "mana": ("Мана (−1 по умолчанию)", -1, 1000000, 47)}
        if self.rawcode[0].isupper():
            for i, (key, label) in enumerate((("level", "Уровень"), ("str", "Сила"),
                                              ("agi", "Ловкость"), ("int", "Разум"))):
                fields[key] = (label, int(i == 0), 1000000, base+8+4*i)
        return {key: (label, lo, hi, struct.unpack_from("<i", self.raw, offset)[0])
                for key, (label, lo, hi, offset) in fields.items()}

    def set_quick_property(self, key, value):
        if key == "life":
            self.raw[37] = value
            return
        offset = {"hp": 43, "mana": 47}.get(key)
        if offset is None:
            offset = self._unit_stats_offset()+8+4*("level","str","agi","int").index(key)
        struct.pack_into("<i", self.raw, offset, value)

    def set_transform(self, x, y, z, angle):
        struct.pack_into("<4f", self.raw, 8, x, y, z, math.radians(angle))

    @property
    def owner(self):
        return struct.unpack_from("<i", self.raw, 37)[0] if self.unit_file else 15

    @owner.setter
    def owner(self, value):
        if self.unit_file:
            struct.pack_into("<i", self.raw, 37, value)

    @property
    def id(self):
        return struct.unpack_from("<I", self.raw, len(self.raw) - 4)[0]

    def move(self, x, y, z, angle, scale, owner):
        struct.pack_into("<7f", self.raw, 8, x, y, z, math.radians(angle), scale, scale, scale)
        if self.unit_file:
            struct.pack_into("<i", self.raw, 37, owner)


class Placements:
    def __init__(self, raw, unit_file):
        r = _Reader(raw)
        self.unit_file = unit_file
        self.header = r.take(12)
        if self.header != struct.pack("<4sII", b"W3do", 8, 11):
            raise ValueError("Размещение поддерживается в классическом формате DOO 8/11.")
        self.entries = []
        for _ in range(r.count(40)):
            start = r.pos
            r.take(55 if unit_file else 42)
            for _ in range(r.count(4)):  # dropped-item sets
                r.take(8 * r.count(8))
            if unit_file:
                r.take(24)  # gold, acquisition range, hero level and attributes
                r.take(8 * r.count(8))  # inventory
                r.take(12 * r.count(12))  # ability modifications
                random = r.u32()
                if random == 0:
                    r.take(4)
                elif random == 1:
                    r.take(8)
                elif random == 2:
                    r.take(8 * r.count(8))
                else:
                    raise ValueError("Неподдерживаемый режим случайного объекта.")
                r.take(8)  # custom color and waygate region
            r.take(4)
            self.entries.append(Placement(bytearray(raw[start:r.pos]), unit_file))
        self.tail = raw[r.pos:]
        if unit_file:
            r.finish()

    def encode(self):
        return b"".join((self.header, struct.pack("<I", len(self.entries)),
                         *(entry.raw for entry in self.entries), self.tail))

    def add(self, rawcode, x, y, z, angle, scale, owner):
        index = max((entry.id for entry in self.entries), default=-1) + 1
        entry = self.create(rawcode,x,y,z,angle,scale,owner,self.unit_file,index)
        self.entries.append(entry)
        return entry

    @staticmethod
    def create(rawcode, x, y, z, angle, scale, owner, unit_file, index):
        start = struct.pack("<4si7f", _rawcode(rawcode), 0, x, y, z, math.radians(angle),
                            scale, scale, scale)
        if unit_file:
            tail = struct.pack("<Bi2B4i", 2, owner, 0, 0, -1, -1, -1, 0)
            tail += struct.pack("<if10i", 12500, -1., 1, 0, 0, 0, 0, 0, 0, 0, -1, -1)
        else:
            tail = struct.pack("<BBiI", 2, 100, -1, 0)
        entry = Placement(bytearray(start + tail + struct.pack("<I", index)), unit_file)
        return entry


def read_tile_catalog(raw):
    """Read the needed columns of Warcraft III's Terrain.slk."""
    rows = {}
    x = y = 1
    for line in decode(raw).splitlines():
        if not line.startswith("C;"):
            continue
        value = None
        for match in re.finditer(r';([XY])(\d+)|;K("(?:[^"]|"")*"|[^;]+)', line):
            axis, index, content = match.groups()
            if axis == "X":
                x = int(index)
            elif axis == "Y":
                y = int(index)
            elif content:
                value = content.strip('"')
        if value is not None:
            rows.setdefault(y, {})[x] = value
    result = {}
    for row in rows.values():
        rawcode, directory, filename = (row.get(i, "") for i in (1, 3, 4))
        if re.fullmatch(r"[A-Za-z0-9_]{4}", rawcode) and directory and filename:
            relative = (directory + "/" + filename).replace("\\", "/")
            if any(piece in ("", ".", "..") or ":" in piece for piece in relative.split("/")):
                continue
            flags = sum(flag for column, flag in ((7, PATH_BUILD), (9, PATH_WALK), (10, PATH_FLY))
                        if row.get(column) == "0")
            result[rawcode] = (row.get(5, rawcode), relative + ("" if filename.lower().endswith(".blp") else ".blp"), flags)
    return result


def update_player_positions(raw, positions):
    """Patch only the two floats per player, preserving WTS references and extensions."""
    from core.map_to_db import parse_w3i, WtsResolver
    if not raw:
        raise ValueError("Для установки старта требуются настройки игроков war3map.w3i.")
    offsets = {}
    parse_w3i(raw, WtsResolver({}), start_offsets=offsets)
    result = bytearray(raw)
    for player, xy in positions.items():
        if player not in offsets:
            raise ValueError(f"В сценарии нет игрока {player + 1}.")
        struct.pack_into("<ff", result, offsets[player], *xy)
    return bytes(result)


def update_start_locations(script, positions):
    """Synchronize numeric start locations in the map's generated JASS config."""
    if not script or not positions:
        return script
    text = decode(script)
    config = next((function for function in FUNCTION.finditer(text) if function[1] == "config"), None)
    if config is None:
        return script
    mappings = re.findall(r"(?m)^[ \t]*call\s+(?:Set|Force)PlayerStartLocation\s*\(\s*Player\s*\(\s*(\d+)\s*\)\s*,\s*(\d+)\s*\)",
                          text)
    by_slot = {int(slot): positions[int(player)] for player, slot in mappings if int(player) in positions}
    claimed = {int(slot) for _, slot in mappings}
    mapped = {int(player) for player, _ in mappings}
    for player, xy in positions.items():
        if player not in mapped and player not in claimed:
            by_slot[player] = xy
    numbers = r"[+-]?[ \t]*(?:\d+(?:\.\d*)?|\.\d+)"

    def replace(match):
        position = by_slot.get(int(match[2]))
        if position is None:
            return match[0]
        x, y = position
        return f"{match[1]}{match[2]}, {x:.4f}, {y:.4f})"

    updated = re.sub(rf"(?m)^([ \t]*call[ \t]+DefineStartLocation[ \t]*\([ \t]*)(\d+)[ \t]*,"
                     rf"[ \t]*{numbers}[ \t]*,[ \t]*{numbers}[ \t]*\)", replace, config[0])
    # A registered player may have no placed start yet. Restore missing
    # definitions only in generated configs with a known slot assignment.
    defined = set(map(int, re.findall(
        r"(?m)^[ \t]*call\s+DefineStartLocation\s*\(\s*(\d+)\s*,", updated)))
    missing = (set(by_slot) & claimed) - defined
    if missing and not re.search(r"(?m)^[ \t]*call\s+DefineStartLocation\s*\(\s*(?![\d\s])", updated):
        anchor = re.search(r"(?m)^[ \t]*call[ \t]+(?:DefineStartLocation|InitCustomPlayerSlots|"
                           r"(?:Set|Force)PlayerStartLocation)[ \t]*\(", updated)
        if anchor:
            lines = "".join(f"    call DefineStartLocation({i}, {by_slot[i][0]:.4f}, {by_slot[i][1]:.4f})\n"
                            for i in sorted(missing))
            updated = updated[:anchor.start()] + lines + updated[anchor.start():]
    if updated == config[0]:
        return script
    return (text[:config.start()] + updated + text[config.end():]).encode("utf-8")
