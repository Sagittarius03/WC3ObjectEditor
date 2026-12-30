"""Lossless, geoset-local compaction of classic Warcraft III geometry."""

from dataclasses import dataclass
import struct

from .loading_screen import _mdx_chunks


def _u32(data, start):
    return struct.unpack_from("<I", data, start)[0]


def _array(tag, data, stride=1):
    return struct.pack("<4sI", tag, len(data) // stride) + data


@dataclass
class Mesh:
    streams: list[tuple[bytes, int]]
    types: bytes
    counts: list[int]
    indices: list[int]
    metadata: bytes

    @property
    def vertices(self):
        return len(self.streams[0][0]) // 12

    def vertex(self, index):
        return tuple(data[index * stride:(index + 1) * stride]
                     for data, stride in self.streams)

    @classmethod
    def read(cls, data):
        pos = 4

        def read(tag, stride):
            nonlocal pos
            if data[pos:pos + 4] != tag:
                raise ValueError(f"MDX: ожидался блок {tag!r}")
            size = _u32(data, pos + 4) * stride
            pos += 8 + size
            if pos > len(data):
                raise ValueError("MDX: обрезанный массив")
            return data[pos - size:pos]

        vertices = read(b"VRTX", 12)
        normals = read(b"NRMS", 12)
        types = read(b"PTYP", 4)
        counts = [n for n, in struct.iter_unpack("<I", read(b"PCNT", 4))]
        indices = [i for i, in struct.iter_unpack("<H", read(b"PVTX", 2))]
        groups = read(b"GNDX", 1)
        start = pos
        read(b"MTGC", 4)
        read(b"MATS", 4)
        # Material/selection fields, bounds and per-sequence bounds.
        pos += 12 + 28
        pos += 4 + 28 * _u32(data, pos)
        if data[pos:pos + 4] != b"UVAS":
            raise ValueError("MDX: нет UVAS")
        uv_count = _u32(data, pos + 4)
        pos += 8
        metadata = data[start:pos]
        streams = [(vertices, 12), (normals, 12), (groups, 1)]
        streams.extend((read(b"UVBS", 8), 8) for _ in range(uv_count))
        n = len(vertices) // 12
        if (pos != len(data) or n > 65536 or any(len(b) != n * s for b, s in streams)
                or len(types) != len(counts) * 4 or sum(counts) != len(indices)
                or any(c % 3 for c in counts) or max(indices, default=-1) >= n
                or any(t != 4 for t, in struct.iter_unpack("<I", types))):
            raise ValueError("MDX: неподдерживаемая топология или повреждённые индексы")
        return cls(streams, types, counts, indices, metadata)

    def encode(self, vertices, indices, counts):
        def stream(tag, number):
            data, stride = self.streams[number]
            return _array(tag, b"".join(data[i * stride:(i+1) * stride] for i in vertices), stride)

        body = b"".join((
            stream(b"VRTX", 0), stream(b"NRMS", 1), _array(b"PTYP", self.types, 4),
            _array(b"PCNT", struct.pack(f"<{len(counts)}I", *counts), 4),
            _array(b"PVTX", struct.pack(f"<{len(indices)}H", *indices), 2),
            stream(b"GNDX", 2), self.metadata,
            *(stream(b"UVBS", i) for i in range(3, len(self.streams)))))
        return struct.pack("<I", len(body) + 4) + body

    def compact(self, *, weld, degenerate, reduction):
        used = set(self.indices)
        unique = {}
        # Index within this geoset only. Byte equality includes ALL UV sets,
        # normals and matrix group, so seams and skinning are preserved.
        remap = {i: unique.setdefault(self.vertex(i), i) if weld else i
                 for i in sorted(used)}
        indices = []
        counts = []
        start = 0
        for count in self.counts:
            part = [remap[i] for i in self.indices[start:start + count]]
            start += count
            if degenerate:
                filtered = []
                for a, b, c in zip(part[::3], part[1::3], part[2::3]):
                    if a != b and a != c and b != c:
                        filtered.extend((a, b, c))
                # Never remove a whole primitive group or shift geoset IDs.
                if filtered:
                    part = filtered
            if reduction and len(part) >= 12 and len(self.counts) == 1:
                from .mesh_reduction import simplify
                part = simplify(self.streams, part, reduction)
            counts.append(len(part))
            indices.extend(part)
        keep = sorted(set(indices))
        if not keep or (len(keep) == self.vertices and len(indices) == len(self.indices)):
            return None
        order = {old: new for new, old in enumerate(keep)}
        mapped = [order[i] for i in indices]
        result = self.encode(keep, mapped, counts)
        check = Mesh.read(result)
        if (check.indices != mapped or check.counts != counts or self.metadata != check.metadata
                or any(self.vertex(i) != check.vertex(j) for j, i in enumerate(keep))):
            raise ValueError("MDX: не прошла проверка вершин")
        return result, self.vertices - len(keep), (len(self.indices) - len(indices)) // 3


def _meshes(block):
    pos = 0
    while pos < len(block):
        size = _u32(block, pos)
        if size < 4 or pos + size > len(block):
            raise ValueError("MDX: повреждён GEOS")
        data = block[pos:pos + size]
        yield data, Mesh.read(data)
        pos += size


def optimize_mdx(data, *, weld=True, degenerate=True, reduction=0, threshold=2000):
    chunks = _mdx_chunks(data)
    if [v for k, v in chunks if k == b"VERS"] != [struct.pack("<I", 800)]:
        raise ValueError("Поддерживается только классический MDX 800")
    meshes = [mesh for k, b in chunks if k == b"GEOS" for mesh in _meshes(b)]
    triangles = sum(len(mesh.indices) // 3 for _, mesh in meshes)
    vertices = sum(mesh.vertices for _, mesh in meshes)
    stats = dict(vertices=vertices, triangles=triangles, geosets=len(meshes),
                 vertices_removed=0, triangles_removed=0)
    if len([1 for k, _ in chunks if k == b"GEOS"]) > 1:
        raise ValueError("MDX: несколько блоков GEOS")
    blocks = []
    for original, mesh in meshes:
        candidate = mesh.compact(weld=weld, degenerate=degenerate,
                                 reduction=reduction if triangles >= threshold else 0)
        if candidate is None:
            blocks.append(original)
            continue
        block, removed_vertices, removed_triangles = candidate
        stats["vertices_removed"] += removed_vertices
        stats["triangles_removed"] += removed_triangles
        blocks.append(block)
    if not stats["vertices_removed"] and not stats["triangles_removed"]:
        return data, stats
    payload = b"".join(blocks)
    result = b"MDLX" + b"".join(_array(k, payload if k == b"GEOS" else b) for k, b in chunks)
    if len(result) >= len(data) or len(_mdx_chunks(result)) != len(chunks):
        raise ValueError("MDX: не прошла проверка блоков")
    return result, stats
