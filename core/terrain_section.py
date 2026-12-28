"""Portable rectangular samples. Coordinates are relative to the south-west corner."""
from dataclasses import dataclass
from struct import pack, pack_into, iter_unpack
import math
import re
import numpy as np
from core.terrain import Terrain, Pathing, Placements, Placement


def vertices(t):
    return np.frombuffer(t.points, np.uint8).reshape(t.height, t.width, 7)


def cells(p):
    return np.frombuffer(p.cells, np.uint8).reshape(p.height, p.width)


@dataclass
class Section:
    terrain: Terrain
    path: Pathing
    objects: list

    @classmethod
    def capture(cls, t, p, entries, x, y, w, h):
        if min(x, y) < 0 or min(w, h) < 1 or x+w >= t.width or y+h >= t.height:
            raise ValueError("Выберите прямоугольник внутри карты.")
        ground = Terrain(t.encode())
        ground.width, ground.height = w+1, h+1
        ground.x = ground.y = 0
        ground.points = bytearray(vertices(t)[y:y+h+1, x:x+w+1].tobytes())
        path = Pathing(pack("<4sIII", b"MP3W", 0, w*4, h*4) +
                       cells(p)[y*4:(y+h)*4, x*4:(x+w)*4].tobytes(), ground)
        objects = []
        for obj in entries:
            px, py = obj.xy
            dx, dy = px-t.x-128*x, py-t.y-128*y
            if obj.rawcode != "sloc" and 0 <= dx < w*128 and 0 <= dy < h*128:
                copy = Placement(obj.raw.copy(), obj.unit_file, obj.tilt)
                copy.set_transform(dx, dy, obj.z, obj.angle)
                objects.append(copy)
        return cls(ground, path, objects)

    def encode(self):
        chunks = [self.terrain.encode(), self.path.encode()]
        for unit in (False, True):
            records = [e.raw for e in self.objects if e.unit_file == unit]
            chunks.append(pack("<4sIII", b"W3do", 8, 11, len(records))+b"".join(records))
        angles = [e.tilt for e in self.objects if not e.unit_file]
        if any(v is not None for v in angles):
            chunks.append(b"".join(pack("<hh", *(round(d*10) for d in v)) if v is not None
                                   else pack("<hh", 32767, 32767) for v in angles))
        return (b"W3S2" if len(chunks)==5 else b"W3S1")+b"".join(pack("<I", len(data))+data for data in chunks)

    @classmethod
    def decode(cls, data):
        error = "Некорректный файл участка."
        if data[:4] not in (b"W3S1",b"W3S2"):
            raise ValueError(error)
        chunks = []
        offset = 4
        for index in range(5 if data[:4]==b"W3S2" else 4):
            n = int.from_bytes(data[offset:offset+4], "little")
            offset += 4
            if not (4 if index==4 else 16) <= n <= len(data)-offset:
                raise ValueError(error)
            chunks.append(data[offset:offset+n])
            offset += n
        t = Terrain(chunks[0])
        if (offset != len(data) or max(t.width, t.height) > 1025 or len(t.cliffs)>16 or
                any(not re.fullmatch("[a-zA-Z0-9_]{4}", raw) for raw in t.tiles) or
                any(not re.fullmatch(b"[a-zA-Z0-9_]{4}", raw) for raw in t.cliffs)):
            raise ValueError(error)
        objects = []
        for unit, raw in enumerate(chunks[2:4]):
            entries = Placements(raw, bool(unit))
            if entries.tail:
                raise ValueError(error)
            for e in entries.entries:
                x, y = e.xy
                if (not re.fullmatch("[A-Za-z0-9_]{4}", e.rawcode) or
                        e.rawcode == "sloc" or not 0 <= x < (t.width-1)*128 or
                        not 0 <= y < (t.height-1)*128 or not 0 <= e.owner <= 27 or
                        not all(math.isfinite(v) for v in [e.angle, e.z, *e.scales])):
                    raise ValueError(error)
                if e.unit_file and any(not re.fullmatch(b"[A-Za-z0-9_]{4}", code)
                                       for _, code in e.unit_list()[0]):
                    raise ValueError(error)
                objects.append(e)
        if len(chunks)==5:
            decor = [e for e in objects if not e.unit_file]
            if len(chunks[4]) != len(decor)*4:
                raise ValueError(error)
            for entry, pair in zip(decor, iter_unpack("<hh",chunks[4])):
                if pair != (32767,32767):
                    if max(map(abs,pair))>1800:
                        raise ValueError(error)
                    entry.tilt = tuple(n/10 for n in pair)
        return cls(t, Pathing(chunks[1], t), objects)

    def size(self, turns):
        w, h = self.terrain.width-1, self.terrain.height-1
        return (h, w) if turns % 2 else (w, h)

    def paste(self, terrain, path, x, y, turns, mirror, ground, paths, units, decor):
        """Stage changes on independent buffers so invalid palettes can't partially apply."""
        w, h = self.size(turns)
        if min(x, y)<0 or x+w >= terrain.width or y+h >= terrain.height:
            raise ValueError("Участок выходит за границы карты.")
        def transform(a):
            return np.rot90(a[:, ::-1] if mirror else a, -turns)

        t = Terrain(terrain.encode())
        p = Pathing(path.encode(), t)
        if ground:
            patch = transform(vertices(self.terrain)).copy()
            indices = patch[:,:,4] & 15
            for i in np.unique(indices):
                if i >= len(self.terrain.tiles):
                    raise ValueError("Неизвестное покрытие в участке.")
                slot = t.add_tile(self.terrain.tiles[i])
                patch[:,:,4][indices == i] = (patch[:,:,4][indices == i] & 240) | slot
            cliffs = patch[:,:,6] >> 4
            for i in np.unique(cliffs):
                if i >= len(self.terrain.cliffs):
                    continue  # unused cliff slot on flat ground
                code = self.terrain.cliffs[i]
                if code not in t.cliffs:
                    if len(t.cliffs)>=16:
                        raise ValueError("Недостаточно мест для текстур обрывов.")
                    t.cliffs.append(code)
                    t.custom = 1
                patch[:,:,6][cliffs == i] = (patch[:,:,6][cliffs == i] & 15) | (t.cliffs.index(code)<<4)
            dest = vertices(t)[y:y+h+1,x:x+w+1]
            # Preserve the target map's boundary bits.
            for byte, mask in ((3,64), (4,128)):
                patch[:,:,byte] = (patch[:,:,byte] & (255-mask)) | (dest[:,:,byte] & mask)
            dest[:] = patch
        if paths:
            cells(p)[y*4:(y+h)*4,x*4:(x+w)*4] = transform(cells(self.path))
        added = []
        ids = {f.unit_file: max((e.id for e in f.entries), default=-1) for f in (units, decor) if f is not None}
        for obj in self.objects:
            if obj.unit_file not in ids:
                continue
            dx, dy = obj.xy
            angle = obj.angle
            if mirror:
                dx, angle = (self.terrain.width-1)*128-dx, 180-angle
            for k in range(turns):
                dx, dy = self.size(k)[1]*128-dy, dx
                angle += 90
            px, py = t.x+x*128+dx, t.y+y*128+dy
            z = obj.z
            if not ground and not (obj.unit_file and z == 0):
                z += t.height_at(px, py)-self.terrain.height_at(*obj.xy)
            copy = Placement(obj.raw.copy(), obj.unit_file, obj.tilt)
            copy.set_transform(px, py, z, angle % 360)
            ids[obj.unit_file] += 1
            pack_into("<I", copy.raw, len(copy.raw)-4, ids[obj.unit_file])
            added.append(copy)
        return t, p, added
