"""Create complete imported loading-screen assets from a source image."""
from __future__ import annotations

import struct
import sys
from pathlib import Path

from PIL import Image


PRESETS = {
    "512": ("LS_512.mdx", 1, 1),
    "1024": ("LS_1024.mdx", 2, 2),
    "HD": ("LS_HD.mdx", 3, 2),
    "FHD": ("LS_FHD.mdx", 3, 3),
}


def _resource_root() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "assets" / "loading_screen"


def _mdx_chunks(data: bytes) -> list[tuple[bytes, bytes]]:
    if not data.startswith(b"MDLX"):
        raise ValueError("Шаблон загрузочного экрана не является MDX.")
    chunks = []
    offset = 4
    while offset < len(data):
        if offset + 8 > len(data):
            raise ValueError("Повреждён заголовок MDX.")
        tag = data[offset:offset + 4]
        size = struct.unpack_from("<I", data, offset + 4)[0]
        end = offset + 8 + size
        if end > len(data):
            raise ValueError(f"Повреждён MDX-блок {tag!r}.")
        chunks.append((tag, data[offset + 8:end]))
        offset = end
    return chunks


def _texture_paths(chunks: list[tuple[bytes, bytes]]) -> list[str]:
    raw = next((body for tag, body in chunks if tag == b"TEXS"), None)
    if raw is None or len(raw) % 268:
        raise ValueError("В шаблоне MDX отсутствует корректный список текстур.")
    paths = []
    for offset in range(0, len(raw), 268):
        path = raw[offset + 4:offset + 264].split(b"\0", 1)[0]
        if not path:
            raise ValueError("В MDX найдена текстура без пути.")
        paths.append(path.decode("ascii"))
    return paths


def _blp1_jpeg(image: Image.Image) -> bytes:
    """Encode a standards-based JPEG BLP1 with its common JPEG header."""
    import io

    image = image.convert("RGB")
    width, height = image.size
    stream = io.BytesIO()
    image.save(stream, format="JPEG", quality=92, optimize=True, subsampling=0)
    jpeg = stream.getvalue()
    sos = jpeg.find(b"\xff\xda")
    if sos < 0:
        raise ValueError("Не удалось создать JPEG-текстуру.")
    shared, mip = jpeg[:sos], jpeg[sos:]
    header_size = 0xA0 + len(shared)
    header = bytearray(0xA0)
    header[:4] = b"BLP1"
    struct.pack_into("<6I", header, 4, 0, 0, width, height, 5, 1)
    struct.pack_into("<I", header, 0x1C, header_size)
    struct.pack_into("<I", header, 0x5C, len(mip))
    struct.pack_into("<I", header, 0x9C, len(shared))
    return bytes(header) + shared + mip


def _tile_name(path: str) -> tuple[str, int | None]:
    name = Path(path.replace("\\", "/")).name
    if name == "LoadingScreen512x512.blp":
        return "single", None
    stem = Path(name).stem
    if stem in {"LoadingScreenTL", "LoadingScreenTR", "LoadingScreenBL", "LoadingScreenBR"}:
        return stem[-2:], None
    if stem.startswith("LoadingScreen_"):
        try:
            return "index", int(stem.rsplit("_", 1)[1])
        except ValueError:
            pass
    raise ValueError(f"Неизвестная текстура в MDX: {path}")


def create_loading_screen_assets(image_path: str | Path, preset: str,
                                model_internal_path: str) -> dict[str, bytes]:
    """Return an MDX and every referenced BLP, keyed by MPQ internal path."""
    if preset not in PRESETS:
        raise ValueError("Неизвестный размер загрузочного экрана.")
    filename, columns, rows = PRESETS[preset]
    template_path = _resource_root() / filename
    if not template_path.is_file():
        raise FileNotFoundError(f"Не найден шаблон модели {filename}.")
    chunks = _mdx_chunks(template_path.read_bytes())
    texture_paths = _texture_paths(chunks)
    with Image.open(image_path) as opened:
        source = opened.convert("RGB")
    if source.width < columns or source.height < rows:
        raise ValueError("Изображение слишком мало для выбранной нарезки.")

    assets: dict[str, bytes] = {}
    for texture_path in texture_paths:
        kind, index = _tile_name(texture_path)
        if kind == "single":
            tile = source
        elif kind in {"TL", "TR", "BL", "BR"}:
            col = 0 if kind.endswith("L") else 1
            row = 0 if kind.startswith("T") else 1
            tile = source.crop((source.width * col // 2, source.height * row // 2,
                                source.width * (col + 1) // 2,
                                source.height * (row + 1) // 2))
        else:
            if index is None or index >= columns * rows:
                raise ValueError(f"Индекс текстуры вне диапазона: {texture_path}")
            col, row = index % columns, index // columns
            tile = source.crop((source.width * col // columns,
                                source.height * row // rows,
                                source.width * (col + 1) // columns,
                                source.height * (row + 1) // rows))
        # Templates use square material tiles. Resizing each crop separately
        # avoids the source tool's dropped-edge/padding artifacts.
        tile = tile.resize((512, 512), Image.Resampling.LANCZOS)
        assets[texture_path.replace("/", "\\")] = _blp1_jpeg(tile)

    model_path = model_internal_path.replace("/", "\\").strip("\\")
    if not model_path.lower().endswith(".mdx"):
        raise ValueError("Путь модели загрузочного экрана должен заканчиваться на .mdx.")
    if model_path.casefold() in {key.casefold() for key in assets}:
        raise ValueError("Путь модели совпадает с путём одной из текстур.")
    assets[model_path] = template_path.read_bytes()
    # Verify model references are exactly covered; this prevents silently
    # shipping an MDX with a missing slice.
    keys = {key.casefold() for key in assets}
    missing = [path for path in texture_paths if path.casefold() not in keys]
    if missing:
        raise RuntimeError(f"Для MDX не созданы текстуры: {missing}")
    return assets
