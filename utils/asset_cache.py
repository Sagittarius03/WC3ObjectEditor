"""Disk data shared between map sessions and resource readers."""
import hashlib
import io
import os
from pathlib import Path
import struct
from tempfile import NamedTemporaryFile

from PIL import Image
from utils.blp import decode_blp


CACHE_ROOT = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".cache") / "WC3ObjectEditor" / "assets-v1"


def file_stamp(path):
    try:
        stat = path.stat()
        return path, stat.st_size, stat.st_mtime_ns
    except OSError:
        return None


def archive_cache(path):
    stamp = file_stamp(path)
    if stamp is None:
        return None
    key = hashlib.sha256(str(stamp).encode("utf-8")).hexdigest()[:24]
    return CACHE_ROOT / "mpq" / key


def cache_entry(directory, key):
    return directory / key[:2] / key[2:]


def read_entry(path):
    if path is not None:
        try:
            return path.read_bytes()
        except OSError:
            pass
    return None


def write_entry(path, data):
    if path is None:
        return
    temp = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete=False) as file:
            temp = Path(file.name)
            file.write(data)
        temp.replace(path)
        temp = None
    except OSError:
        pass
    finally:
        if temp is not None:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass


def prepared_icon(data):
    """Keep enough pixels for the resource browser and the object explorer."""
    key = hashlib.blake2b(data, digest_size=16).hexdigest()
    path = cache_entry(CACHE_ROOT / "bitmaps-128", key)
    cached = read_entry(path)
    if cached and len(cached) >= 2:
        width, height = cached[:2]
        if 0 < width <= 128 and 0 < height <= 128 and len(cached) == 2 + width * height * 4:
            return width, height, cached[2:]
    if data[:3] == b"BLP":
        decoded = decode_blp(data)
        image = Image.frombytes("RGBA", (decoded.width, decoded.height), decoded.rgba)
    else:
        with Image.open(io.BytesIO(data)) as source:
            image = source.convert("RGBA")
    image.thumbnail((128, 128), Image.Resampling.LANCZOS)
    width, height = image.size
    rgba = image.tobytes()
    write_entry(path, struct.pack("BB", width, height) + rgba)
    return width, height, rgba
