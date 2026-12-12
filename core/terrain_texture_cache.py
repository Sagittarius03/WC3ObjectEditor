"""Bounded cache for decoded terrain atlases and water textures."""

from collections import OrderedDict
from hashlib import sha256
from threading import Lock

from utils.blp import BLPDecoded, decode_blp

_MAX_BYTES = 64 * 1024 * 1024
_textures: OrderedDict[bytes, BLPDecoded] = OrderedDict()
_size = 0
_lock = Lock()


def decode_terrain_texture(payload: bytes) -> BLPDecoded:
    global _size
    key = sha256(payload).digest()
    with _lock:
        cached = _textures.get(key)
        if cached is not None:
            _textures.move_to_end(key)
            return cached

    image = decode_blp(payload)
    size = len(image.rgba)
    if size > _MAX_BYTES:
        return image
    with _lock:
        if key in _textures:
            _textures.move_to_end(key)
            return _textures[key]
        while _size + size > _MAX_BYTES:
            _, discarded = _textures.popitem(last=False)
            _size -= len(discarded.rgba)
        _textures[key] = image
        _size += size
    return image
