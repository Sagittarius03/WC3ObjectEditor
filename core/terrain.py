"""Classic Warcraft III terrain, pathing and placement data."""
from __future__ import annotations

from dataclasses import dataclass
import math
import re
import struct

from core.trigger_project import FUNCTION, TERRAIN_CALL, decode, read_wct

TILE_SIZE = 128
PATH_WALK, PATH_FLY, PATH_BUILD = 2, 4, 8
FILES = ("war3map.w3e", "war3map.wpm", "war3map.doo", "war3mapUnits.doo")
RUNTIME_MARK = "EvialTerrainPlacements"
RUNTIME_CALL = f"call {RUNTIME_MARK}()"
RUNTIME_ID = re.compile(r"(?m)^// EvialPlacement (\d+) (unit|item)$")
RUNTIME_ORIGIN = re.compile(
    r"(?m)^// EvialRuntimeOrigin (\d+) ([A-Za-z0-9_]{4}) "
    r"(-?[0-9.eE+]+) (-?[0-9.eE+]+) (-?[0-9.eE+]+) "
    r"(-?[0-9.eE+]+) (-?[0-9.eE+]+) (-?\d+)$")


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


def update_start_locations(script, positions):
    """Synchronize numeric start locations in the map's generated JASS config."""
    if not script or not positions:
        return script
    text = decode(script)
    config = next((function for function in FUNCTION.finditer(text) if function[1] == "config"), None)
    if config is None:
        return script
    mappings = re.findall(r"\bSetPlayerStartLocation\s*\(\s*Player\s*\(\s*(\d+)\s*\)\s*,\s*(\d+)\s*\)",
                          text)
    by_slot = {int(slot): positions[int(player)] for player, slot in mappings if int(player) in positions}
    numbers = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)"

    def replace(match):
        position = by_slot.get(int(match[2]))
        if position is None:
            return match[0]
        x, y = position
        return f"{match[1]}{match[2]}, {x:.4f}, {y:.4f})"

    updated = re.sub(rf"(\bcall[ \t]+DefineStartLocation[ \t]*\([ \t]*)(\d+)[ \t]*,"
                     rf"[ \t]*{numbers}[ \t]*,[ \t]*{numbers}[ \t]*\)", replace, config[0])
    if updated == config[0]:
        return script
    return (text[:config.start()] + updated + text[config.end():]).encode("utf-8")


_JASS_REAL = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)"
_UNIT_CREATION = re.compile(
    rf"(?m)^(?P<prefix>[ \t]*(?:set[ \t]+(?P<handle>\w+)[ \t]*=|call[ \t]+)"
    rf"[ \t]*CreateUnit[ \t]*\([ \t]*[^,\r\n]+,[ \t]*"
    rf"(?P<raw>'[^'\r\n]{{4}}'|0[xX][0-9A-Fa-f]{{8}})[ \t]*,[ \t]*)"
    rf"(?P<x>{_JASS_REAL})[ \t]*,[ \t]*(?P<y>{_JASS_REAL})[ \t]*,[ \t]*"
    rf"(?P<angle>{_JASS_REAL})(?P<end>[ \t]*\)(?:[ \t]*//[^\r\n]*)?)[ \t]*$")
_UNIT_CREATION_ID = re.compile(r" // EvialUnitCreation (\d+)$")
_UNIT_CREATION_TRANSFORM = re.compile(
    r"(?m)^[ \t]*call SetUnit(?:X|Y|Facing)\([^\r\n]*\) // EvialUnitTransform (\d+)\n")


def synchronize_unit_creation(text, updates, previous_positions):
    """Patch literal editor-generated CreateUnit calls while retaining trigger logic."""
    edited_ids = {after.id for _, after in updates}
    text = _UNIT_CREATION_TRANSFORM.sub(
        lambda match: "" if int(match[1]) in edited_ids else match[0], text)
    calls = {}
    tagged = {}
    for match in _UNIT_CREATION.finditer(text):
        marker = _UNIT_CREATION_ID.search(match["end"])
        if marker:
            tagged.setdefault(int(marker[1]), []).append(match)
        raw = match["raw"]
        raw = raw[1:-1] if raw.startswith("'") else bytes.fromhex(raw[2:]).decode("latin1")
        calls.setdefault(raw, []).append(match)

    edits = {}
    patched = {}
    for before, after in updates:
        matches = tagged.get(before.id, [])
        if not matches:
            for x, y in dict.fromkeys((before.xy, previous_positions.get(before.id, before.xy))):
                matches = [match for match in calls.get(before.rawcode, [])
                           if not _UNIT_CREATION_ID.search(match["end"])
                           and math.hypot(float(match["x"])-x, float(match["y"])-y) <= .12]
                if matches:
                    break
        if len(matches) != 1:
            continue
        match = matches[0]
        if match.start() in edits:
            continue
        x, y = after.xy
        angle = after.angle % 360
        tail = _UNIT_CREATION_ID.sub("", match["end"])
        replacement = (f'{match["prefix"]}{x:.6f}, {y:.6f}, {angle:.6f}{tail}'
                       f" // EvialUnitCreation {after.id}")
        handle = match["handle"]
        if handle:
            marker = f" // EvialUnitTransform {after.id}"
            if before.xy != after.xy:
                replacement += (f"\ncall SetUnitX({handle}, {x:.6f}){marker}"
                                f"\ncall SetUnitY({handle}, {y:.6f}){marker}")
            if not math.isclose(before.angle, after.angle, abs_tol=.001):
                replacement += f"\ncall SetUnitFacing({handle}, {angle:.6f}){marker}"
        edits[match.start()] = (match.end(), replacement)
        patched[after.id] = after.xy

    pieces = []
    cursor = 0
    for start, (end, replacement) in sorted(edits.items()):
        pieces.extend((text[cursor:start], replacement))
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces), patched


def update_placement_scripts(script, wct, entries, managed, runtime_updates=(), *, previous_positions=None, surface=None):
    """Update editor placements and synchronize changed map-created units."""
    if not managed and not runtime_updates:
        original_text = decode(script)
        if (RUNTIME_MARK not in original_text and RUNTIME_CALL not in original_text
                and b"EvialTerrainPlacements" not in (wct or b"")):
            return script, wct
    text = decode(script).replace("\r\n", "\n")
    match = next((m for m in FUNCTION.finditer(text) if m[1] == "main"), None)
    if not match:
        raise ValueError("В игровом JASS отсутствует main. Размещение нельзя опубликовать.")
    text, manually_generated = re.subn(
        r"(?ms)^// BEGIN EvialTerrainPlacements\n.*?^// END EvialTerrainPlacements\n", "", text)
    compiled_placement = None if manually_generated else next(
        (function for function in FUNCTION.finditer(text) if function[1] == RUNTIME_MARK), None)
    if manually_generated:
        text = TERRAIN_CALL.sub("", text)
    text, patched = synchronize_unit_creation(text, runtime_updates, previous_positions or {})
    if compiled_placement:
        compiled_placement = next(
            (function for function in FUNCTION.finditer(text) if function[1] == RUNTIME_MARK), None)
    lines = []
    runtime_lines = []
    if runtime_updates:
        # The game builds original placements from its generated JASS, so
        # changing war3mapUnits.doo alone does not reliably update live units.
        # Match each changed original placement to the closest still-unmatched
        # unit of the same type at its original location, then apply the saved
        # properties after normal map initialization has completed.
        runtime_lines.extend((
            "set candidates = CreateGroup()",
            "set scan = CreateGroup()",
            "call GroupEnumUnitsInRect(candidates, GetWorldBounds(), null)",
        ))
        for before, after in runtime_updates:
            origin_x, origin_y = before.xy
            x, y = patched.get(after.id, before.xy)
            runtime_lines.append(
                f"// EvialRuntimeOrigin {before.id} {before.rawcode} "
                f"{origin_x:.6f} {origin_y:.6f} {before.z:.6f} {before.angle:.6f} "
                f"{before.scale:.6f} {before.owner}")
            runtime_lines.extend((
                "call GroupClear(scan)",
                "call GroupAddGroup(candidates, scan)",
                "set best = null",
                "set bestDistance = 999999999.",
                "loop",
                "set candidate = FirstOfGroup(scan)",
                "exitwhen candidate == null",
                "call GroupRemoveUnit(scan, candidate)",
                f"if GetUnitTypeId(candidate) == '{before.rawcode}' then",
                f"set dx = GetUnitX(candidate) - ({x:.4f})",
                f"set dy = GetUnitY(candidate) - ({y:.4f})",
                "set distance = dx*dx + dy*dy",
                "if distance < bestDistance then",
                "set bestDistance = distance",
                "set best = candidate",
                "endif",
                "endif",
                "endloop",
                "if best != null and bestDistance <= 4096. then",
                "call GroupRemoveUnit(candidates, best)",
            ))
            new_x, new_y = after.xy
            old_x, old_y = before.xy
            if (new_x, new_y) != (old_x, old_y):
                runtime_lines.extend((
                    f"call SetUnitX(best, {new_x:.4f})",
                    f"call SetUnitY(best, {new_y:.4f})",
                ))
            if after.z != before.z:
                offset = after.z - surface(after, *after.xy) if surface and after.z else after.z
                if abs(offset) > .001 or after.xy == before.xy:
                    runtime_lines.append(f"call SetUnitFlyHeight(best, {offset:.4f}, 0.)")
            if after.angle != before.angle:
                runtime_lines.append(f"call SetUnitFacing(best, {after.angle % 360:.4f})")
            if after.scale != before.scale:
                runtime_lines.append(
                    f"call SetUnitScale(best, {after.scale:.4f}, {after.scale:.4f}, {after.scale:.4f})")
            if after.owner != before.owner:
                runtime_lines.append(
                    f"call SetUnitOwner(best, Player({after.owner}), true)")
            runtime_lines.append("endif")
        runtime_lines.extend(("call DestroyGroup(scan)", "call DestroyGroup(candidates)"))

    by_id = {entry.id: entry for entry in entries}
    for idx, kind in sorted(managed.items()):
        entry = by_id.get(idx)
        if not entry:
            continue
        x, y = entry.xy
        lines.append(f"// EvialPlacement {idx} {kind}")
        if kind == "item":
            lines.append(f"call CreateItem('{entry.rawcode}', {x:.4f}, {y:.4f})")
        else:
            lines.append(f"set placed = CreateUnit(Player({entry.owner}), '{entry.rawcode}', {x:.4f}, {y:.4f}, {entry.angle % 360:.4f})")
            offset = entry.z - surface(entry, x, y) if surface and entry.z else 0
            if abs(offset) > .001:
                lines.append(f"call SetUnitFlyHeight(placed, {offset:.4f}, 0.)")
            if entry.scale != 1:
                lines.append(f"call SetUnitScale(placed, {entry.scale:.4f}, {entry.scale:.4f}, {entry.scale:.4f})")
    locals_ = ["local unit placed = null"]
    if runtime_updates:
        locals_.extend(("local group candidates = null",
                        "local group scan = null",
                        "local unit candidate = null", "local unit best = null",
                        "local real dx = 0.", "local real dy = 0.",
                        "local real distance = 0.", "local real bestDistance = 0."))
    body = "\n".join(locals_) + "\n" + "\n".join(runtime_lines + lines) + "\nset placed = null"
    generated = f"function {RUNTIME_MARK} takes nothing returns nothing\n{body}\nendfunction"
    run_inline = None
    if (lines or runtime_lines) and wct is None:
        run_inline = (
            "function EvialRunTerrainPlacements takes nothing returns nothing\n"
            "call DestroyTimer(GetExpiredTimer())\n"
            f"call {RUNTIME_MARK}()\n"
            "endfunction")
    if compiled_placement:
        # Keep JassHelper's initializer and timer chain around the updated function.
        replacement = "\n" + generated
        if run_inline:
            replacement += "\n" + run_inline
        text = text[:compiled_placement.start()] + replacement + text[compiled_placement.end():]
        if runtime_updates and wct is None:
            main = next((m for m in FUNCTION.finditer(text) if m[1] == "main"), None)
            if main:
                updated_main = main[0].replace(
                    RUNTIME_CALL,
                    # Run after GUI and custom trigger initialization. Some maps
                    # create/transfer their placed units in delayed init triggers.
                    "call TimerStart(CreateTimer(), 0.50, false, function EvialRunTerrainPlacements)",
                    1)
                text = text[:main.start()] + updated_main + text[main.end():]
    elif lines or runtime_lines:
        match = next(m for m in FUNCTION.finditer(text) if m[1] == "main")
        end = re.search(r"(?m)^[ \t]*endfunction\b", match[0])
        p = match.start() + end.start()
        call = ("call TimerStart(CreateTimer(), 0.50, false, function EvialRunTerrainPlacements)"
                if runtime_updates and wct is None else RUNTIME_CALL)
        text = text[:p] + call + "\n" + text[p:]
        p = re.search(r"(?m)^[ \t]*function\s+main\b", text).start()
        section = "// BEGIN EvialTerrainPlacements\n" + generated
        if run_inline:
            section += "\n" + run_inline
        section += "\n// END EvialTerrainPlacements\n"
        text = text[:p] + section + text[p:]
    if wct is None:
        return text.encode("utf-8"), None
    version, comment, header, bodies = read_wct(wct)
    if version != 1:
        raise ValueError("Исходники размещения требуют WCT версии 1.")
    # Preserve original bytes, including legacy encoding, outside our own marked section.
    header = re.sub(rb"(?ms)^// BEGIN EvialTerrainPlacements\r?\n.*?^// END EvialTerrainPlacements\r?\n?", b"", header.removesuffix(b"\0"))
    if lines or runtime_lines or compiled_placement:
        fragment = ("// BEGIN EvialTerrainPlacements\n"
                    "library EvialTerrainPlacementsSource initializer EvialScheduleTerrainPlacements\n"
                    + generated + "\nfunction EvialRunTerrainPlacements takes nothing returns nothing\n"
                    "call DestroyTimer(GetExpiredTimer())\ncall EvialTerrainPlacements()\nendfunction\n"
                    "function EvialScheduleTerrainPlacements takes nothing returns nothing\n"
                    "call TimerStart(CreateTimer(), 0.50, false, function EvialRunTerrainPlacements)\n"
                    "endfunction\nendlibrary\n// END EvialTerrainPlacements\n")
        header = header + (b"\n" if header and not header.endswith(b"\n") else b"") + fragment.encode()
    header = header + b"\0" if header else b""
    return text.encode("utf-8"), b"".join((struct.pack("<I", version), comment, b"\0",
        struct.pack("<I", len(header)), header, struct.pack("<I", len(bodies)),
        *(struct.pack("<I", len(raw)) + raw for raw in bodies)))
