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
    # Full HD is twelve visible fragments stored in nine BLPs: eight main
    # tiles and four short strips packed into the ninth texture.
    "FHD": ("LS_FHD.mdx", 4, 3),
}
PRESET_OUTPUT_SIZE = {
    "512": (512, 512), "1024": (1024, 768),
    "HD": (1280, 720), "FHD": (1920, 1080),
}

LOADING_DIR = r"war3mapImported\WC3ObjectEditor\LoadingScreen"
_GENERATED_NAMES = {
    name.casefold() for name in (
        *(spec[0] for spec in PRESETS.values()), "layout.json", "source.png",
        "LoadingScreen512x512.blp",
        *(f"LoadingScreen{corner}.blp" for corner in ("TL", "TR", "BL", "BR")),
        *(f"LoadingScreen_{i}.blp" for i in range(9)),
    )
}


def is_generated_loading_asset(name):
    folder, _, filename = name.replace("/", "\\").casefold().rpartition("\\")
    return folder == LOADING_DIR.casefold() and filename in _GENERATED_NAMES


def _generated_imports(root):
    """Include stale imports, even when the last file was already deleted."""
    from .map_file_import import _import_key
    from .release_optimizer import read_import_table
    manifest = root / "war3map.imp"
    if not manifest.is_file():
        return set()
    return {key for flags, name in read_import_table(manifest)[1]
            if is_generated_loading_asset(key := _import_key(flags, name))}


def has_loading_assets(root):
    root = Path(root)
    folder = root.joinpath(*LOADING_DIR.split("\\"))
    try:
        if folder.is_dir() and any(p.name.casefold() in _GENERATED_NAMES and p.is_file()
                                   for p in folder.iterdir()):
            return True
        return bool(_generated_imports(root))
    except (OSError, ValueError):
        # A damaged manifest must not prevent opening the map properties.
        return False


def remove_loading_assets(root, model_name, *, custom=False, keep=()):
    """Remove only the old screen and its unshared imports, updating IMP atomically."""
    from utils.model_textures import ModelTextureData
    from .map_file_import import asset_name, is_protected_asset, remove_assets

    root = Path(root).resolve()

    def key(name):
        return name.replace("/", "\\").casefold()

    model_key = key(model_name or "")
    folder, _, filename = model_key.rpartition("\\")
    private = folder == LOADING_DIR.casefold()
    generated = (folder in (LOADING_DIR.casefold(), "war3mapimported")
                 and filename in {v[0].casefold() for v in PRESETS.values()})
    if not generated and not custom:
        return ()
    files = {key(asset_name(p, root)): p for p in root.rglob("*")
             if p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(root)}
    if not filename.endswith((".mdx", ".mdl")):
        model_key = ""
    model = files.get(model_key)
    candidates = {model_key}
    if model:
        try:
            textures = ModelTextureData(model.read_bytes()).slots
        except ValueError:
            textures = ()
        for slot in textures:
            name = key(slot.path)
            if slot.replaceable_id or not name.endswith((".blp", ".tga", ".dds")):
                continue
            if generated:
                if name.rpartition("\\")[0] != folder:
                    continue
                try:
                    _tile_name(slot.path.replace("\\", "/").rsplit("/", 1)[-1])
                except ValueError:
                    continue
            candidates.add(name)
    if private:
        candidates.update(folder + "\\" + n for n in ("source.png", "layout.json"))
    candidates.intersection_update(files)
    if custom:
        # Earlier saves could detach the screen before deleting its files, or
        # leave only IMP entries. Never delete the entire directory by pattern.
        candidates.update(n for n in files if is_generated_loading_asset(n))
        candidates.update(_generated_imports(root))
    protected = {key(n) for n in keep if n}
    if any(n.endswith((".mdx", ".mdl")) for n in candidates & protected):
        return ()
    candidates.difference_update(protected)
    if not candidates:
        return ()
    # Preserve paths used by other imports, object data and literal script references.
    # The source W3I, manifest and editor DB intentionally still describe the old screen.
    for name, path in files.items():
        if name in candidates or path.suffix.lower() not in {
                ".mdx", ".mdl", ".j", ".lua", ".txt", ".fdf", ".slk", ".wts", ".wct",
                ".w3u", ".w3b", ".w3t", ".w3d", ".w3a", ".w3h", ".w3q"}:
            continue
        data = path.read_bytes().lower().replace(b"/", b"\\").replace(b"\\\\", b"\\")
        for candidate in tuple(candidates):
            ref = candidate.encode("utf-8")
            if ref in data or (ref.endswith(b".mdx") and ref[:-1] + b"l" in data):
                if candidate.endswith((".mdx", ".mdl")):
                    return ()
                candidates.discard(candidate)
    paths = [files[n] for n in sorted(candidates) if n in files and not is_protected_asset(files[n], root)]
    removed = tuple(asset_name(p, root) for p in paths) + tuple(sorted(candidates - files.keys()))
    if removed:
        remove_assets(root, paths, removed)
        directory = root.joinpath(*LOADING_DIR.split("\\"))
        if directory.resolve().is_relative_to(root):
            try:
                directory.rmdir()
            except OSError:
                pass  # Missing, shared or unrelated files remain.
    return removed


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


def _rewrite_texture_directory(data: bytes, directory: str) -> bytes:
    """Point all template BLP references at the generated model's own folder."""
    directory = directory.replace("/", "\\").strip("\\")
    if not directory:
        return data
    chunks = _mdx_chunks(data)
    rewritten = []
    for tag, body in chunks:
        if tag == b"TEXS":
            body = bytearray(body)
            for offset in range(0, len(body), 268):
                old_path = bytes(body[offset + 4:offset + 264]).split(b"\0", 1)[0]
                if not old_path:
                    continue
                name = old_path.decode("ascii").replace("/", "\\").rsplit("\\", 1)[-1]
                path = f"{directory}\\{name}".encode("ascii")
                if len(path) > 259:
                    raise ValueError("Путь к текстурам экрана загрузки слишком длинный.")
                body[offset + 4:offset + 264] = path.ljust(260, b"\0")
            body = bytes(body)
        rewritten.append((tag, body))
    return b"MDLX" + b"".join(tag + struct.pack("<I", len(body)) + body
                               for tag, body in rewritten)


def reconstruct_loading_screen_image(extracted_dir: str | Path,
                                     model_internal_path: str) -> Image.Image | None:
    """Rebuild the source-like preview from a generated model's embedded BLP tiles."""
    filename = Path(model_internal_path.replace("\\", "/")).name.casefold()
    preset = next((key for key, spec in PRESETS.items()
                   if spec[0].casefold() == filename), None)
    if preset is None:
        return None
    model_rel = Path(model_internal_path.replace("\\", "/"))
    model_path = Path(extracted_dir).joinpath(*model_rel.parts)
    if not model_path.is_file():
        return None
    try:
        from utils.blp import decode_blp
        paths = _texture_paths(_mdx_chunks(model_path.read_bytes()))
        tiles: dict[tuple[str, int | None], Image.Image] = {}
        for texture_path in paths:
            kind, index = _tile_name(texture_path)
            rel = Path(texture_path.replace("\\", "/"))
            texture_file = Path(extracted_dir).joinpath(*rel.parts)
            if not texture_file.is_file():
                return None
            decoded = decode_blp(texture_file.read_bytes(), model_texture=True)
            tile = Image.frombytes("RGBA", (decoded.width, decoded.height),
                                   decoded.rgba).convert("RGB")
            tiles[(kind, index)] = tile

        if preset == "512":
            return tiles.get(("single", None))

        if preset == "1024":
            tl, tr = tiles.get(("TL", None)), tiles.get(("TR", None))
            bl, br = tiles.get(("BL", None)), tiles.get(("BR", None))
            if any(tile is None for tile in (tl, tr, bl, br)):
                return None
            # Older editor-generated maps contain four stretched 512-square
            # tiles. New maps follow Warcraft's 512+256-pixel row layout.
            if bl.height == 512 and br.height == 512:
                legacy = Image.new("RGB", (1024, 1024), "black")
                legacy.paste(tl, (0, 0)); legacy.paste(tr, (512, 0))
                legacy.paste(bl, (0, 512)); legacy.paste(br, (512, 512))
                return legacy.resize(PRESET_OUTPUT_SIZE[preset], Image.Resampling.LANCZOS)
            canvas = Image.new("RGB", PRESET_OUTPUT_SIZE[preset], "black")
            canvas.paste(tl.resize((512, 512)), (0, 0))
            canvas.paste(tr.resize((512, 512)), (512, 0))
            canvas.paste(bl.resize((512, 256)), (0, 512))
            canvas.paste(br.resize((512, 256)), (512, 512))
            return canvas

        if preset == "FHD":
            # Legacy builds treated the FHD template as a 3x3 grid. Keep those
            # maps readable so the user can explicitly rebuild them in the
            # template's real 4x2 + 4-strip layout.
            band_tile = tiles.get(("index", 8))
            if band_tile is None:
                return None
            if band_tile.size == (512, 512):
                legacy = Image.new("RGB", (1536, 1536), "black")
                for index in range(9):
                    tile = tiles.get(("index", index))
                    if tile is None:
                        return None
                    legacy.paste(tile.resize((512, 512)),
                                 ((index % 3) * 512, (index // 3) * 512))
                return legacy.resize(PRESET_OUTPUT_SIZE[preset], Image.Resampling.LANCZOS)

            canvas = Image.new("RGB", PRESET_OUTPUT_SIZE[preset], "black")
            for index in range(8):
                tile = tiles.get(("index", index))
                if tile is None:
                    return None
                x = (index % 4) * 512
                y = (index // 4) * 512
                canvas.paste(tile.crop((0, 0, 384 if index % 4 == 3 else 512, 512)),
                             (x, y))
            for strip in range(4):
                y = strip * 64
                strip_width = 384 if strip == 3 else 512
                canvas.paste(band_tile.crop((0, y, strip_width, y + 56)),
                             (strip * 512, 1024))
            return canvas

        columns, rows = PRESETS[preset][1:]
        canvas = Image.new("RGB", (columns * 512, rows * 512), "black")
        for (kind, index), tile in tiles.items():
            if kind in {"TL", "TR", "BL", "BR"}:
                col = 0 if kind.endswith("L") else 1
                row = 0 if kind.startswith("T") else 1
            elif index is not None:
                col, row = index % columns, index // columns
            else:
                return None
            if col >= columns or row >= rows:
                return None
            canvas.paste(tile.resize((512, 512), Image.Resampling.LANCZOS),
                         (col * 512, row * 512))
        return canvas.resize(PRESET_OUTPUT_SIZE[preset], Image.Resampling.LANCZOS)
    except Exception:
        return None


def _restore_template_sequences(data: bytes, model_path: str) -> bytes:
    """Restore stock sequence records in generated loading-screen models.

    Older editor builds rewrote the Birth interval while leaving its animation
    tracks untouched. Restore the corresponding bundled template record so
    that already-created maps do not retain that broken interval.
    """
    filename = Path(model_path.replace("\\", "/")).name.casefold()
    template_name = next((spec[0] for spec in PRESETS.values()
                          if spec[0].casefold() == filename), None)
    if not template_name:
        return data
    template = _resource_root() / template_name
    if not template.is_file():
        return data
    template_sequences = next((body for tag, body in _mdx_chunks(template.read_bytes())
                               if tag == b"SEQS"), None)
    if template_sequences is None:
        return data
    chunks = _mdx_chunks(data)
    restored = []
    changed = False
    for tag, body in chunks:
        if tag == b"SEQS" and body != template_sequences:
            body = template_sequences
            changed = True
        restored.append((tag, body))
    if not changed:
        return data
    return b"MDLX" + b"".join(tag + struct.pack("<I", len(body)) + body
                               for tag, body in restored)


def _normalize_generated_blp(data: bytes, texture_path: str | None = None) -> bytes:
    """Repair legacy headers and migrate old generated textures to BGRA JPEG."""
    if len(data) < 160 or data[:4] != b"BLP1":
        return data
    compression = struct.unpack_from("<I", data, 4)[0]
    if compression != 0:
        return data
    offsets = struct.unpack_from("<16I", data, 0x1C)
    sizes = struct.unpack_from("<16I", data, 0x5C)
    patched = bytearray(data)
    changed = False
    if offsets[0] and sizes[0] and not any(offsets[1:]) and not any(sizes[1:]):
        if struct.unpack_from("<I", data, 0x18)[0]:
            struct.pack_into("<I", patched, 0x18, 0)
            changed = True
        # Warcraft's JPEG-BLP header stores this value two bytes short;
        # offsets still point to the actual first mip byte.
        actual_header_size = offsets[0] - 0xA0
        stored_header_size = struct.unpack_from("<I", data, 0x9C)[0]
        if actual_header_size >= 2 and stored_header_size == actual_header_size:
            struct.pack_into("<I", patched, 0x9C, actual_header_size - 2)
            changed = True
    normalized = bytes(patched) if changed else data

    # Only migrate our own generated slice names. Older versions used a
    # three-channel JPEG; Warcraft's BLP1 path expects four raw BGRA channels.
    generated_names = {
        "loadingscreenbl.blp", "loadingscreenbr.blp",
        "loadingscreentl.blp", "loadingscreentr.blp",
        "loadingscreen512x512.blp",
        *(f"loadingscreen_{index}.blp" for index in range(9)),
    }
    if (texture_path and Path(texture_path.replace("\\", "/")).name.casefold()
            in generated_names and offsets[0] and sizes[0]):
        off0 = offsets[0]
        shared = normalized[0xA0:off0]
        mip = normalized[off0:off0 + sizes[0]]
        jpeg = shared + mip
        # New files use a four-component stream. Older code also wrote an
        # Adobe-marked, but only three-component, JPEG; detect the SOF count
        # rather than relying on the APP14 marker alone.
        component_count = None
        marker_at = 0
        while marker_at + 10 < len(jpeg):
            if (jpeg[marker_at] == 0xFF
                    and jpeg[marker_at + 1] in (0xC0, 0xC1, 0xC2, 0xC3)):
                component_count = jpeg[marker_at + 9]
                break
            marker_at += 1
        if component_count != 4:
            try:
                from utils.blp import decode_blp
                decoded = decode_blp(normalized, model_texture=True)
                image = Image.frombytes("RGBA", (decoded.width, decoded.height),
                                        decoded.rgba).convert("RGB")
                return _blp1_jpeg(image)
            except Exception:
                # Keep the archive data intact when an unfamiliar legacy BLP
                # cannot be decoded; the normalizer is also used on save paths.
                pass
    return normalized


def _blp1_jpeg(image: Image.Image, *, quality=100, use_alpha=False, mipmaps=True) -> bytes:
    """Encode a Warcraft-compatible four-channel BGRA JPEG BLP1 texture."""
    import io

    alpha = (image.convert("RGBA").getchannel("A").point(lambda a: 255-a)
             if use_alpha else Image.new("L",image.size,255))
    image = image.convert("RGB")
    width, height = image.size
    red, green, blue = image.split()
    # Warcraft's loading-screen JPEG reader inverts the three colour samples
    # of four-component BLP1 JPEGs. Store complemented BGRA samples so the
    # game displays the original RGB values. The alpha sample is not inverted.
    # A normal RGB JPEG is interpreted as YCbCr and changes the colours.
    invert = Image.eval
    bgra = Image.merge("CMYK", (
        invert(blue, lambda value: 255 - value),
        invert(green, lambda value: 255 - value),
        invert(red, lambda value: 255 - value),
        alpha,
    ))

    jpeg_mips: list[bytes] = []
    mip_image = bgra
    mip_width, mip_height = width, height
    while True:
        stream = io.BytesIO()
        # Disabling optimization avoids Pillow's intermittent
        # "broken data stream when writing image" on detailed image tiles.
        mip_image.save(stream, format="JPEG", quality=quality, subsampling=0, optimize=False)
        jpeg = stream.getvalue()
        if not jpeg.startswith(b"\xff\xd8") or b"\xff\xda" not in jpeg:
            raise ValueError("Не удалось создать JPEG-текстуру BLP1.")
        jpeg_mips.append(jpeg)
        if not mipmaps or (mip_width == 1 and mip_height == 1):
            break
        mip_width = max(1, mip_width // 2)
        mip_height = max(1, mip_height // 2)
        mip_image = bgra.resize((mip_width, mip_height), Image.Resampling.LANCZOS)

    header = bytearray(0xA0)
    header[:4] = b"BLP1"
    struct.pack_into("<6I", header, 4, 0, 8 if use_alpha else 0, width, height, 5, int(mipmaps))
    offset = 0xA0
    for index, jpeg in enumerate(jpeg_mips):
        struct.pack_into("<I", header, 0x1C + index * 4, offset)
        struct.pack_into("<I", header, 0x5C + index * 4, len(jpeg))
        offset += len(jpeg)
    # No shared JPEG header: every mip stores its complete four-channel JPEG,
    # matching the encoder used by the reference LoadingScreen utility.
    struct.pack_into("<I", header, 0x9C, 0)
    return bytes(header) + b"".join(jpeg_mips)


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
    # Preserve the template's original sequence interval and animation tracks.
    template_bytes = template_path.read_bytes()
    model_path = model_internal_path.replace("/", "\\").strip("\\")
    model_directory = model_path.rpartition("\\")[0]
    template_bytes = _rewrite_texture_directory(template_bytes, model_directory)
    chunks = _mdx_chunks(template_bytes)
    texture_paths = _texture_paths(chunks)
    with Image.open(image_path) as opened:
        source = opened.convert("RGB").resize(
            PRESET_OUTPUT_SIZE[preset], Image.Resampling.LANCZOS)
    if source.width < columns or source.height < rows:
        raise ValueError("Изображение слишком мало для выбранной нарезки.")

    assets: dict[str, bytes] = {}
    for texture_path in texture_paths:
        kind, index = _tile_name(texture_path)
        if kind == "single":
            tile = source.resize((512, 512), Image.Resampling.LANCZOS)
        elif preset == "1024" and kind in {"TL", "TR", "BL", "BR"}:
            x = 512 if kind.endswith("R") else 0
            if kind.startswith("T"):
                tile = source.crop((x, 0, x + 512, 512))
            else:
                tile = source.crop((x, 512, x + 512, 768))
        elif preset == "FHD" and kind == "index" and index is not None:
            if index < 8:
                col, row = index % 4, index // 4
                width = 384 if col == 3 else 512
                tile = source.crop((col * 512, row * 512,
                                    col * 512 + width, row * 512 + 512))
                if width < 512:
                    padded = Image.new("RGB", (512, 512), "black")
                    padded.paste(tile, (0, 0))
                    tile = padded
            elif index == 8:
                tile = Image.new("RGB", (512, 256), "black")
                for strip in range(4):
                    y = strip * 64
                    width = 384 if strip == 3 else 512
                    fragment = source.crop((strip * 512, 1024,
                                            strip * 512 + width, 1080))
                    tile.paste(fragment, (0, y))
            else:
                raise ValueError(f"Индекс текстуры вне диапазона: {texture_path}")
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
        # These templates contain non-square visible regions. Their UVs expose
        # only 512x256 pixels for the 1024 bottom tiles and four 512x56 bands
        # inside the FHD final tile; stretching those crops to square distorts
        # the screen and puts the lower fragments in the wrong places.
        if preset == "1024" and kind in {"BL", "BR"}:
            tile = tile.resize((512, 256), Image.Resampling.LANCZOS)
        elif preset == "FHD" and kind == "index" and index == 8:
            tile = tile.resize((512, 256), Image.Resampling.LANCZOS)
        else:
            tile = tile.resize((512, 512), Image.Resampling.LANCZOS)
        assets[texture_path.replace("/", "\\")] = _blp1_jpeg(tile)

    if not model_path.lower().endswith(".mdx"):
        raise ValueError("Путь модели загрузочного экрана должен заканчиваться на .mdx.")
    if model_path.casefold() in {key.casefold() for key in assets}:
        raise ValueError("Путь модели совпадает с путём одной из текстур.")
    assets[model_path] = template_bytes
    # Verify model references are exactly covered; this prevents silently
    # shipping an MDX with a missing slice.
    keys = {key.casefold() for key in assets}
    missing = [path for path in texture_paths if path.casefold() not in keys]
    if missing:
        raise RuntimeError(f"Для MDX не созданы текстуры: {missing}")
    return assets
