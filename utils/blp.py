"""
blp.py — декодер BLP1 / BLP2 в RGBA + тестовый просмотрщик.
"""
from __future__ import annotations

import io
import struct
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

VERBOSE = False

@dataclass
class BLPDecoded:
    width: int
    height: int
    rgba: bytes  # RGBA8888


def _dxt1_decode(data: bytes, w: int, h: int) -> bytes:
    try:
        from texture2ddecoder import decode_bc1
        out = decode_bc1(data, w, h)
        raw = out.tobytes() if hasattr(out, "tobytes") else bytes(out)
        if len(raw) == w * h * 4:
            # texture2ddecoder returns BGRA bytes; the rest of this module
            # exposes RGBA.
            arr = np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 4)
            return arr[:, :, [2, 1, 0, 3]].copy().tobytes()
    except Exception:
        pass

    out = bytearray(w * h * 4)
    bw, bh = (w + 3) // 4, (h + 3) // 4
    off = 0
    for by in range(bh):
        for bx in range(bw):
            c0, c1, bits = struct.unpack_from("<HHI", data, off)
            off += 8
            r0 = ((c0 >> 11) & 0x1F) << 3
            g0 = ((c0 >> 5) & 0x3F) << 2
            b0 = (c0 & 0x1F) << 3
            r1 = ((c1 >> 11) & 0x1F) << 3
            g1 = ((c1 >> 5) & 0x3F) << 2
            b1 = (c1 & 0x1F) << 3
            if c0 > c1:
                r2 = (2 * r0 + r1) // 3; g2 = (2 * g0 + g1) // 3; b2 = (2 * b0 + b1) // 3
                r3 = (r0 + 2 * r1) // 3; g3 = (g0 + 2 * g1) // 3; b3 = (b0 + 2 * b1) // 3
                a2 = a3 = 255
            else:
                r2 = (r0 + r1) // 2; g2 = (g0 + g1) // 2; b2 = (b0 + b1) // 2
                r3 = g3 = b3 = 0; a3 = 0; a2 = 255
            pal = [(r0, g0, b0, 255), (r1, g1, b1, 255),
                   (r2, g2, b2, a2), (r3, g3, b3, a3)]
            for py in range(4):
                for px in range(4):
                    idx = (bits >> (2 * (4 * py + px))) & 3
                    x, y = bx * 4 + px, by * 4 + py
                    if x < w and y < h:
                        o = (y * w + x) * 4
                        r, g, b, a = pal[idx]
                        out[o:o + 4] = bytes((r, g, b, a))
    return bytes(out)


def _dxt3_decode(data: bytes, w: int, h: int) -> bytes:
    try:
        from texture2ddecoder import decode_bc2
        out = decode_bc2(data, w, h)
        raw = out.tobytes() if hasattr(out, "tobytes") else bytes(out)
        if len(raw) == w * h * 4:
            arr = np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 4)
            return arr[:, :, [2, 1, 0, 3]].copy().tobytes()
    except Exception:
        pass

    out = bytearray(w * h * 4)
    bw, bh = (w + 3) // 4, (h + 3) // 4
    off = 0
    for by in range(bh):
        for bx in range(bw):
            alpha_bits = struct.unpack_from("<Q", data, off)[0]
            c0, c1, bits = struct.unpack_from("<HHI", data, off + 8)
            off += 16
            r0 = ((c0 >> 11) & 0x1F) << 3
            g0 = ((c0 >> 5) & 0x3F) << 2
            b0 = (c0 & 0x1F) << 3
            r1 = ((c1 >> 11) & 0x1F) << 3
            g1 = ((c1 >> 5) & 0x3F) << 2
            b1 = (c1 & 0x1F) << 3
            if c0 > c1:
                r2 = (2 * r0 + r1) // 3; g2 = (2 * g0 + g1) // 3; b2 = (2 * b0 + b1) // 3
                r3 = (r0 + 2 * r1) // 3; g3 = (g0 + 2 * g1) // 3; b3 = (b0 + 2 * b1) // 3
            else:
                r2 = (r0 + r1) // 2; g2 = (g0 + g1) // 2; b2 = (b0 + b1) // 2
                r3 = g3 = b3 = 0
            pal = [(r0, g0, b0), (r1, g1, b1), (r2, g2, b2), (r3, g3, b3)]
            for py in range(4):
                for px in range(4):
                    idx = (bits >> (2 * (4 * py + px))) & 3
                    a = ((alpha_bits >> (4 * (4 * py + px))) & 0xF) * 17
                    x, y = bx * 4 + px, by * 4 + py
                    if x < w and y < h:
                        o = (y * w + x) * 4
                        r, g, b = pal[idx]
                        out[o:o + 4] = bytes((r, g, b, a))
    return bytes(out)


def _dxt5_decode(data: bytes, w: int, h: int) -> bytes:
    try:
        from texture2ddecoder import decode_bc3
        out = decode_bc3(data, w, h)
        raw = out.tobytes() if hasattr(out, "tobytes") else bytes(out)
        if len(raw) == w * h * 4:
            arr = np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 4)
            return arr[:, :, [2, 1, 0, 3]].copy().tobytes()
    except Exception:
        pass

    out = bytearray(w * h * 4)
    bw, bh = (w + 3) // 4, (h + 3) // 4
    off = 0
    for by in range(bh):
        for bx in range(bw):
            a0, a1 = data[off], data[off + 1]
            abits = int.from_bytes(data[off + 2:off + 8], "little")
            c0, c1, bits = struct.unpack_from("<HHI", data, off + 8)
            off += 16

            alpha_pal = [a0, a1]
            if a0 > a1:
                for i in range(1, 7):
                    alpha_pal.append(((7 - i) * a0 + i * a1) // 7)
            else:
                for i in range(1, 5):
                    alpha_pal.append(((5 - i) * a0 + i * a1) // 5)
                alpha_pal += [0, 255]

            r0 = ((c0 >> 11) & 0x1F) << 3
            g0 = ((c0 >> 5) & 0x3F) << 2
            b0 = (c0 & 0x1F) << 3
            r1 = ((c1 >> 11) & 0x1F) << 3
            g1 = ((c1 >> 5) & 0x3F) << 2
            b1 = (c1 & 0x1F) << 3
            if c0 > c1:
                r2 = (2 * r0 + r1) // 3; g2 = (2 * g0 + g1) // 3; b2 = (2 * b0 + b1) // 3
                r3 = (r0 + 2 * r1) // 3; g3 = (g0 + 2 * g1) // 3; b3 = (b0 + 2 * b1) // 3
            else:
                r2 = (r0 + r1) // 2; g2 = (g0 + g1) // 2; b2 = (b0 + b1) // 2
                r3 = g3 = b3 = 0
            pal = [(r0, g0, b0), (r1, g1, b1), (r2, g2, b2), (r3, g3, b3)]

            for py in range(4):
                for px in range(4):
                    idx = (bits >> (2 * (4 * py + px))) & 3
                    ai = (abits >> (3 * (4 * py + px))) & 7
                    a = alpha_pal[ai]
                    x, y = bx * 4 + px, by * 4 + py
                    if x < w and y < h:
                        o = (y * w + x) * 4
                        r, g, b = pal[idx]
                        out[o:o + 4] = bytes((r, g, b, a))
    return bytes(out)


def _apply_alpha(rgba: np.ndarray, alpha_bytes: bytes,
                 w: int, h: int, depth: int) -> None:
    px = w * h
    if depth == 8:
        if len(alpha_bytes) < px:
            raise ValueError("Truncated BLP alpha channel")
        rgba[:, 3] = np.frombuffer(alpha_bytes[:px], dtype=np.uint8)
    elif depth == 4:
        need = (px + 1) // 2
        if len(alpha_bytes) < need:
            raise ValueError("Truncated BLP alpha channel")
        packed = np.frombuffer(alpha_bytes[:need], dtype=np.uint8)
        a = np.empty(px, dtype=np.uint8)
        a[0::2] = (packed & 0x0F) * 17
        a[1::2] = ((packed >> 4) & 0x0F) * 17
        rgba[:, 3] = a
    elif depth == 1:
        need = (px + 7) // 8
        if len(alpha_bytes) < need:
            raise ValueError("Truncated BLP alpha channel")
        packed = np.frombuffer(alpha_bytes[:need], dtype=np.uint8)
        bits = np.unpackbits(packed, bitorder="little")[:px]
        rgba[:, 3] = bits * 255


def _palette_to_rgba(pal_bgra: bytes, idx: bytes,
                     w: int, h: int) -> np.ndarray:
    arr     = np.frombuffer(idx, dtype=np.uint8)
    pal_arr = np.frombuffer(pal_bgra, dtype=np.uint8).reshape(256, 4)
    px = w * h
    rgba = np.empty((px, 4), dtype=np.uint8)
    rgba[:, :3] = pal_arr[arr][:, [2, 1, 0]]
    rgba[:, 3]  = 255
    return rgba


def _print_rgba_stats(rgba: np.ndarray, tag: str) -> None:
    if not VERBOSE: return
    print(f"  [{tag}] R: {rgba[:,0].min()}..{rgba[:,0].max()}")
    print(f"  [{tag}] G: {rgba[:,1].min()}..{rgba[:,1].max()}")
    print(f"  [{tag}] B: {rgba[:,2].min()}..{rgba[:,2].max()}")
    print(f"  [{tag}] A: {rgba[:,3].min()}..{rgba[:,3].max()}  "
          f"mean={rgba[:,3].mean():.1f}")


def _decode_blp1(data: bytes, level: int = 0, *, model_texture: bool = False) -> BLPDecoded:
    if len(data) < 0x9C:
        raise ValueError("BLP1: файл слишком короткий")

    compression = struct.unpack_from("<I", data, 4)[0]
    width, height = _mip_dimensions(data, level)
    offsets     = struct.unpack_from("<16I", data, 0x1C)
    sizes       = struct.unpack_from("<16I", data, 0x5C)

    off0, size0 = offsets[level], sizes[level]
    _validate_mip(data, off0, size0, 0x9C)
    px    = width * height

    if VERBOSE:
        print(f"[BLP1] {width}x{height}  compression={compression}  "
              f"off0={off0}  size0={size0}  px={px}  extra={size0 - px}")

    if compression == 0:
        shared_size = struct.unpack_from("<I", data, 0x9C)[0]
        first_mip = min(offset for offset, size in zip(offsets, sizes)
                        if size and 0xA0 <= offset <= len(data) - size)
        available = first_mip - 0xA0
        if shared_size > available:
            raise ValueError("Invalid BLP1 JPEG header size")
        # Blizzard archives can pad the shared header before the first mip.
        # Other producers declare two bytes fewer than they actually write.
        # Later mip offsets must never be used to calculate the shared size.
        shared = data[0xA0:0xA0 + shared_size]
        alternate_shared = data[0xA0:first_mip] if available == shared_size + 2 else b""
        chunk = data[off0:off0 + size0]

        def _try(cand: bytes, label: str):
            eoi = cand.rfind(b"\xff\xd9")
            jpeg_size = (eoi + 2) if eoi >= 0 else len(cand)
            jpeg_data = cand[:jpeg_size]
            tail = cand[jpeg_size:]
            try:
                im = Image.open(io.BytesIO(jpeg_data))
                im.load()
                if VERBOSE:
                    print(f"    [{label}] OK  jpeg_size={jpeg_size}  tail={len(tail)}")
                return im, tail
            except Exception as e:
                if VERBOSE:
                    print(f"    [{label}] fail: {e}")
                return None, b""

        img, tail = _try(chunk, "chunk")
        if img is None and alternate_shared:
            img, tail = _try(alternate_shared + chunk, "shared+2+chunk")
        if img is None and shared:
            img, tail = _try(shared + chunk, "shared+chunk")
        if img is None:
            jpeg_start = None
            for i in range(0x9C, off0 + 1):
                if data[i:i + 2] == b"\xff\xd8":
                    jpeg_start = i
                    break
            if jpeg_start is not None:
                img, tail = _try(data[jpeg_start:off0 + size0],
                                 f"SOI@{jpeg_start:#x}")

        if img is None:
            raise ValueError("BLP1: JPEG не распознан.")

        depth = struct.unpack_from("<I", data, 8)[0]
        if img.mode == "CMYK":
            # Pillow exposes ink amounts. BLP1 stores four independent BGRA channels.
            rgba = 255 - np.array(img, dtype=np.uint8)
            rgba[..., [0, 2]] = rgba[..., [2, 0]].copy()
            if depth == 0 and not model_texture:
                rgba[..., 3] = 255
            if img.size != (width, height):
                rgba = np.array(Image.fromarray(rgba).resize((width, height), Image.Resampling.LANCZOS))
        else:
            if img.size != (width, height):
                img = img.resize((width, height), Image.Resampling.LANCZOS)
            rgba = np.array(img.convert("RGBA"), dtype=np.uint8)
            # The generated BLP JPEGs use libjpeg's RGB mode (Adobe transform
            # 0) to store raw BGR components as Warcraft expects. Pillow returns
            # those samples as RGB, so swap them back for previews.
            if img.info.get("adobe_transform") == 0:
                rgba[..., [0, 2]] = rgba[..., [2, 0]].copy()
            if depth in (1, 4, 8) and len(tail) >= (px * depth + 7) // 8:
                _apply_alpha(rgba.reshape(-1, 4), tail, width, height, depth)

        return BLPDecoded(width, height, rgba.tobytes())

    if compression == 1:
        rgba = _decode_palette(data, offsets, off0, size0, 0x9C, width, height)

        alpha_extra = size0 - px
        if alpha_extra > 0:
            a_start = off0 + px
            depth = struct.unpack_from("<I", data, 8)[0]
            if depth not in (1, 4, 8):
                depth = next((bits for bits in (8, 4, 1)
                              if alpha_extra >= (px * bits + 7) // 8), 0)
            if depth:
                _apply_alpha(rgba, data[a_start:off0 + size0], width, height, depth)

        return BLPDecoded(width, height, rgba.tobytes())

    raise ValueError(f"BLP1: неизвестная компрессия {compression}")


def _decode_blp2(data: bytes, level: int = 0) -> BLPDecoded:
    if len(data) < 0x94:
        raise ValueError("BLP2: файл слишком короткий")

    encoding       = data[8]
    alpha_depth    = data[9]
    alpha_encoding = data[10]
    width, height = _mip_dimensions(data, level)
    offsets        = struct.unpack_from("<16I", data, 0x14)
    sizes          = struct.unpack_from("<16I", data, 0x54)

    off0, size0 = offsets[level], sizes[level]
    _validate_mip(data, off0, size0, 0x94)
    px    = width * height

    if VERBOSE:
        print(f"[BLP2] {width}x{height} encoding={encoding}")

    if encoding == 1:
        rgba = _decode_palette(data, offsets, off0, size0, 0x94, width, height)
        if alpha_depth in (1, 4, 8):
            _apply_alpha(rgba, data[off0 + px:off0 + size0], width, height, alpha_depth)
        return BLPDecoded(width, height, rgba.tobytes())

    if encoding == 2:
        blob  = data[off0:off0 + size0]
        block_bytes = 8 if alpha_encoding == 0 else 16
        if size0 < ((width + 3) // 4) * ((height + 3) // 4) * block_bytes:
            raise ValueError("Truncated BLP2 DXT mipmap")
        if alpha_encoding == 0:
            rgba = _dxt1_decode(blob, width, height)
        elif alpha_encoding == 7:
            rgba = _dxt5_decode(blob, width, height)
        elif alpha_encoding == 1:
            rgba = _dxt3_decode(blob, width, height)
        else:
            raise ValueError(
                f"BLP2: неизвестная alpha encoding {alpha_encoding}")
        return BLPDecoded(width, height, rgba)

    if encoding == 3:
        blob = data[off0:off0 + px * 4]
        if size0 < px * 4:
            raise ValueError("BLP2: недостаточно данных BGRA")
        arr = np.frombuffer(blob, dtype=np.uint8).reshape(height, width, 4)
        rgba = arr[:, :, [2, 1, 0, 3]].copy()
        return BLPDecoded(width, height, rgba.tobytes())

    raise ValueError(f"BLP2: неизвестная кодировка {encoding}")


def _mip_dimensions(data: bytes, level: int) -> tuple[int, int]:
    width, height = struct.unpack_from("<2I", data, 0x0C)
    if not width or not height or width * height > 16_777_216:
        raise ValueError("Invalid BLP dimensions")
    return max(1, width >> level), max(1, height >> level)


def _validate_mip(data: bytes, offset: int, size: int, header_size: int) -> None:
    if offset < header_size or not size or offset + size > len(data):
        raise ValueError("Invalid BLP mipmap range")


def _decode_palette(data, offsets, offset, size, start, width, height):
    pixels = width * height
    if size < pixels:
        raise ValueError("Truncated BLP palette indices")
    end = min(min(o for o in offsets if o >= start), start + 1024)
    palette = data[start:end]
    indices = data[offset:offset + pixels]
    if end - start < (max(indices) + 1) * 4:
        raise ValueError("Truncated BLP palette")
    return _palette_to_rgba(palette.ljust(1024, b"\0"), indices, width, height)


def decode_blp(data: bytes, *, model_texture: bool = False) -> BLPDecoded:
    magic = data[:4]
    if magic not in (b"BLP1", b"BLP2", b"BLP0"):
        raise ValueError(f"Не BLP-файл (magic={magic!r})")

    if magic == b"BLP0":
        raise ValueError("BLP0 is unsupported")
    if len(data) < 0x94:
        raise ValueError("Truncated BLP header")
    _mip_dimensions(data, 0)
    decoder = _decode_blp1 if magic == b"BLP1" else _decode_blp2
    table = 0x1C if magic == b"BLP1" else 0x14
    if len(data) < table + 128:
        raise ValueError("Truncated BLP header")
    offsets = struct.unpack_from("<16I", data, table)
    sizes = struct.unpack_from("<16I", data, table + 64)
    # Pillow's BLP1 JPEG loader converts through RGB and discards embedded alpha.
    if magic == b"BLP2" and data[8] != 1:
        try:
            _validate_mip(data, offsets[0], sizes[0], table + 128)
            with Image.open(io.BytesIO(data)) as image:
                rgba = image.convert("RGBA")
                return BLPDecoded(*rgba.size, rgba.tobytes())
        except (OSError, ValueError, NotImplementedError, struct.error):
            pass
    first_error = None
    for level, (offset, size) in enumerate(zip(offsets, sizes)):
        if offset and size:
            try:
                if magic == b"BLP1":
                    return decoder(data, level, model_texture=model_texture)
                return decoder(data, level)
            except (OSError, ValueError, struct.error) as error:
                if first_error is None:
                    first_error = error
    raise ValueError("No readable BLP mipmap") from first_error


def decode_blp_file(path: str | Path) -> BLPDecoded:
    with open(path, "rb") as f:
        return decode_blp(f.read())


def blp_to_png(src: str | Path, dst: str | Path) -> None:
    d = decode_blp_file(src)
    Image.frombytes("RGBA", (d.width, d.height), d.rgba).save(dst)


def _pixmap_from_decoded(d: BLPDecoded):
    from PySide6.QtGui import QPixmap
    img = Image.frombytes("RGBA", (d.width, d.height), d.rgba)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    pm = QPixmap()
    pm.loadFromData(buf.getvalue(), "PNG")
    return pm


def _show(paths: list[str]) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPainter, QPixmap, QColor
    from PySide6.QtWidgets import (
        QApplication, QLabel, QMainWindow, QSizePolicy,
    )

    global VERBOSE
    VERBOSE = True

    app = QApplication.instance() or QApplication(sys.argv)
    windows: list[QMainWindow] = []

    for path in paths:
        try:
            d = decode_blp_file(path)
        except Exception as e:
            print(f"ОШИБКА {path}: {e}")
            continue

        rgba = np.frombuffer(d.rgba, dtype=np.uint8).reshape(d.height, d.width, 4)
        _print_rgba_stats(rgba.reshape(-1, 4), "final")
        print(f"OK  {path}  —  {d.width}×{d.height}")

        icon_pm = _pixmap_from_decoded(d)

        scale = max(1, min(8, 512 // max(d.width, d.height, 1)))
        cw, ch = d.width * scale, d.height * scale

        checker = QPixmap(cw, ch)
        checker.fill(QColor(0, 0, 0, 0))
        p = QPainter(checker)
        cell = 8
        light = QColor(200, 200, 200)
        dark  = QColor(140, 140, 140)
        for yy in range(0, ch, cell):
            for xx in range(0, cw, cell):
                c = light if ((xx // cell + yy // cell) & 1) == 0 else dark
                p.fillRect(xx, yy, cell, cell, c)
        p.drawPixmap(0, 0, cw, ch, icon_pm)
        p.end()

        win = QMainWindow()
        win.setWindowTitle(f"{path}  —  {d.width}×{d.height}")
        label = QLabel()
        label.setAlignment(Qt.AlignCenter)
        label.setPixmap(checker)
        label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        win.setCentralWidget(label)
        win.resize(max(240, cw), max(200, ch))
        win.show()
        win.raise_()
        win.activateWindow()
        windows.append(win)

    if not windows:
        print("Не удалось открыть ни одного файла.")
        return

    app.exec()


def _main() -> None:
    if len(sys.argv) < 2:
        print("Использование: python blp.py <file.blp> [<file2.blp> ...]")
        sys.exit(1)
    _show(sys.argv[1:])


if __name__ == "__main__":
    _main()
