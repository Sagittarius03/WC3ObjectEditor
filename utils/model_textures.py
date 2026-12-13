"""Edit texture slots while preserving the rest of an MDX or MDL model."""
from dataclasses import dataclass
import re
import struct


_SLOT_SIZE = 268
_TOKEN = re.compile(rb'//[^\r\n]*|/\*[\s\S]*?\*/|"[^"\r\n]*"|[A-Za-z_][A-Za-z_0-9]*|[0-9]+|[{}]')


def _encoding(data):
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return "cp1251"
    return "utf-8"


@dataclass(frozen=True)
class TextureSlot:
    path: str
    replaceable_id: int = 0


class ModelTextureData:
    def __init__(self, data: bytes):
        self.data = data
        self.binary = data.startswith(b"MDLX")
        self.slots: list[TextureSlot] = []
        self._images = []
        self._close = self._count = None
        self._start = self._end = len(data)
        self._encoding = "utf-8"
        if self.binary:
            self._read_mdx()
        else:
            self._encoding = _encoding(data)
            self._read_mdl()

    def _read_mdx(self):
        offset = 4
        while offset < len(self.data):
            if offset + 8 > len(self.data):
                raise ValueError("Повреждён заголовок блока MDX.")
            name, size = struct.unpack_from("<4sI", self.data, offset)
            end = offset + 8 + size
            if end > len(self.data):
                raise ValueError("Повреждён размер блока MDX.")
            if name == b"TEXS":
                if self._start != len(self.data) or size % _SLOT_SIZE:
                    raise ValueError("Повреждён блок текстур MDX.")
                self._start, self._end = offset, end
                for pos in range(offset + 8, end, _SLOT_SIZE):
                    ident, field, _flags = struct.unpack_from("<I260sI", self.data, pos)
                    path = field.partition(b"\0")[0]
                    encoding = _encoding(path)
                    if encoding != "utf-8":
                        self._encoding = encoding
                    self.slots.append(TextureSlot(path.decode(encoding), ident))
            offset = end

    def _read_mdl(self):
        tokens = [m for m in _TOKEN.finditer(self.data) if not m[0].startswith(b"/")]
        depth = 0
        for index, token in enumerate(tokens):
            symbol = token[0]
            if symbol == b"Textures" and depth == 0:
                self._read_mdl_block(tokens, index)
                return
            depth += (symbol == b"{") - (symbol == b"}")
        if not any(token[0] in (b"Model", b"Version") for token in tokens):
            raise ValueError("Некорректный файл MDL.")

    def _read_mdl_block(self, tokens, start):
        if start + 2 >= len(tokens) or tokens[start + 2][0] != b"{":
            raise ValueError("Некорректный заголовок Textures в MDL.")
        self._count = tokens[start + 1].span()
        index = start + 3
        while index < len(tokens) and tokens[index][0] == b"Bitmap":
            if index + 1 >= len(tokens) or tokens[index + 1][0] != b"{":
                break
            index += 2
            image = None
            ident = 0
            path = ""
            while index < len(tokens) and tokens[index][0] != b"}":
                token = tokens[index][0]
                if token == b"Image" and index + 1 < len(tokens):
                    value = tokens[index + 1]
                    if value[0].startswith(b'"'):
                        image = value.span()
                        path = value[0][1:-1].decode(self._encoding)
                        index += 1
                elif token == b"ReplaceableId" and index + 1 < len(tokens):
                    ident = int(tokens[index + 1][0])
                    index += 1
                index += 1
            if index >= len(tokens):
                raise ValueError("Некорректная запись Bitmap в MDL.")
            self.slots.append(TextureSlot(path, ident))
            self._images.append(image or (tokens[index].start(), tokens[index].start()))
            index += 1
        if index >= len(tokens) or tokens[index][0] != b"}":
            raise ValueError("Не найден конец блока Textures в MDL.")
        count_start, count_end = self._count
        if int(self.data[count_start:count_end]) != len(self.slots):
            raise ValueError("Число текстур в MDL не совпадает с заголовком.")
        self._close = tokens[index].start()

    def render(self, paths: list[str]) -> bytes:
        """Preserve original slot indices, even when a texture path is cleared."""
        if len(paths) < len(self.slots):
            raise ValueError("Нельзя сдвигать номера текстур в материалах модели.")
        if paths == [slot.path for slot in self.slots]:
            return self.data
        encoded_paths = []
        for index, path in enumerate(paths):
            if index < len(self.slots) and path == self.slots[index].path:
                encoded_paths.append(None)
                continue
            path = path.strip().replace("/", "\\")
            if any(ord(char) < 32 or char in ':*?"<>|' for char in path) or (
                    path.startswith("\\") or ".." in path.split("\\")):
                raise ValueError("Введите относительный путь текстуры внутри карты или игры.")
            try:
                encoded = path.encode(self._encoding)
            except UnicodeEncodeError as exc:
                raise ValueError("Путь нельзя записать в исходной кодировке модели.") from exc
            if self.binary and len(encoded) >= 260:
                raise ValueError("Путь MDX должен занимать не более 259 байт.")
            encoded_paths.append(encoded)
        return self._write_mdx(encoded_paths) if self.binary else self._write_mdl(encoded_paths)

    def _write_mdx(self, paths):
        chunk = bytearray()
        for index, path in enumerate(paths):
            if index < len(self.slots):
                pos = self._start + 8 + index * _SLOT_SIZE
                slot = self.data[pos:pos + _SLOT_SIZE]
                chunk.extend(slot if path is None else
                             slot[:4] + path.ljust(260, b"\0") + slot[-4:])
            else:
                chunk.extend(struct.pack("<I260sI", 0, path, 0))
        return (self.data[:self._start] + struct.pack("<4sI", b"TEXS", len(chunk))
                + chunk + self.data[self._end:])

    def _write_mdl(self, paths):
        new = paths[len(self.slots):]
        newline = b"\r\n" if b"\r\n" in self.data else b"\n"
        entries = b"".join(b'\tBitmap { Image "' + path + b'", }' + newline for path in new)
        if self._close is None:
            return (self.data + newline + f"Textures {len(paths)} {{".encode()
                    + newline + entries + b"}" + newline)
        edits = [(start, end, (b'Image "' + path + b'", ' if start == end
                              else b'"' + path + b'"'))
                 for (start, end), path in zip(self._images, paths) if path is not None]
        if new:
            edits.extend([(*self._count, str(len(paths)).encode()),
                          (self._close, self._close, newline + entries)])
        result = []
        offset = 0
        for start, end, value in sorted(edits):
            result.extend((self.data[offset:start], value))
            offset = end
        result.append(self.data[offset:])
        return b"".join(result)
