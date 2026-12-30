"""Conservative BLP1 processing for imported model textures."""

from io import BytesIO
import struct

import numpy as np
from PIL import Image

from utils.blp import _decode_blp1, _mip_dimensions
from .loading_screen import _blp1_jpeg


def _levels(data):
    offsets = struct.unpack_from("<16I", data, 28)
    sizes = struct.unpack_from("<16I", data, 92)
    compression = struct.unpack_from("<I", data, 4)[0]
    end = 160 + struct.unpack_from("<I", data, 156)[0] if compression == 0 else 156 + 1024
    levels = []
    for i, (offset, size) in enumerate(zip(offsets, sizes)):
        if offset == size == 0:
            continue
        if i != len(levels) or offset < end or not size or offset + size > len(data):
            raise ValueError("BLP: некорректная таблица mip-уровней")
        levels.append((offset, size))
        end = offset + size
    if not levels:
        raise ValueError("BLP: нет изображения")
    return levels


def _drop_levels(data, levels, skip):
    # Keep palette/shared JPEG header and all remaining encoded pixels verbatim.
    out = bytearray(data[:levels[0][0]])
    struct.pack_into("<2I", out, 12, *_mip_dimensions(data, skip))
    out[28:156] = bytes(128)
    if len(levels) == skip + 1:
        struct.pack_into("<I", out, 24, 0)
    for level, (offset, size) in enumerate(levels[skip:]):
        struct.pack_into("<I", out, 28 + 4 * level, len(out))
        struct.pack_into("<I", out, 92 + 4 * level, size)
        out.extend(data[offset:offset + size])
    result = bytes(out)
    _levels(result)
    for i in range(len(levels) - skip):
        if _decode_blp1(data, i + skip, model_texture=True) != _decode_blp1(result, i, model_texture=True):
            raise ValueError("BLP: изменились пиксели mip-уровня")
    return result


def optimize_blp(data, *, limit=512, quality=0):
    if len(data) < 160 or data[:4] != b"BLP1":
        raise ValueError("Поддерживается только BLP1")
    compression, depth = struct.unpack_from("<II", data, 4)
    if compression not in (0, 1):
        raise ValueError("Неизвестное сжатие BLP1")
    w, h = _mip_dimensions(data, 0)
    levels = _levels(data)
    result = data
    stats = {"width": w, "height": h, "resized": False, "reencoded": False}
    skip = 0
    while limit and max(_mip_dimensions(data, skip)) > limit:
        skip += 1
    if skip and skip < len(levels):
        result = _drop_levels(data, levels, skip)
        stats["resized"] = True
    elif quality and compression == 0 and depth in (0, 8):
        decoded = _decode_blp1(data, 0, model_texture=True)
        # JPEG is lossy even in the fourth channel. Never recompress a mask,
        # team colour or semitransparent effect. Mip promotion above is safe.
        if decoded.rgba[3::4] == b"\xff" * (w * h):
            for i in range(1, len(levels)):
                mip = _decode_blp1(data, i, model_texture=True)
                if mip.rgba[3::4] != b"\xff" * (mip.width * mip.height):
                    return data, stats
            image = Image.frombytes("RGBA", (w, h), decoded.rgba)
            if skip:
                image = image.resize(_mip_dimensions(data, skip), Image.Resampling.LANCZOS)
            candidate = bytearray(_blp1_jpeg(image, quality=quality, use_alpha=True,
                                             mipmaps=len(levels) > 1))
            struct.pack_into("<I", candidate, 8, depth)
            candidate = bytes(candidate)
            if len(candidate) < len(data):
                # Our writer emits a complete JPEG per level. Do not apply the
                # same lossy quantization twice on extraction followed by release.
                if not skip and levels[0][0] == 160 and data[160:162] == b"\xff\xd8":
                    with Image.open(BytesIO(data[160:])) as old, Image.open(BytesIO(candidate[160:])) as new:
                        if old.quantization == new.quantization:
                            return data, stats
                for i in range(len(_levels(candidate))):
                    check = _decode_blp1(candidate, i, model_texture=True)
                    if check.rgba[3::4] != b"\xff" * (check.width * check.height):
                        raise ValueError("BLP: изменилась прозрачность")
                original = np.asarray(image, dtype=np.int16)
                after = _decode_blp1(candidate, 0, model_texture=True)
                pixels = np.frombuffer(after.rgba, np.uint8).reshape(original.shape)
                if np.abs(pixels - original).mean() <= 6:
                    result = candidate
                    stats.update(resized=bool(skip), reencoded=True)
    if len(result) >= len(data):
        if skip:
            stats["limit_skipped"] = True
        return data, stats
    stats["width_after"], stats["height_after"] = _mip_dimensions(result, 0)
    return result, stats
