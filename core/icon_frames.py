"""Warcraft icon generation, shared by the picker and batch CLI."""

from argparse import ArgumentParser
from configparser import ConfigParser
from io import BytesIO
from pathlib import Path
import re

from PIL import Image, ImageOps
from utils.blp import decode_blp
from .loading_screen import _blp1_jpeg

ROOT = Path(__file__).resolve().parents[1] / "assets" / "frames"
STYLES = {"ClassicSD": "classic", "ClassicHD2.0": "classicHD", "ReforgedHD": "reforged"}
PAIRS = {"BTN": "DISBTN", "PAS": "DISPAS", "ATC": "DISATC"}
KINDS = (*PAIRS, "ATT", "UPG", "SSH", "SSP")
FORMATS = ("BLP", "PNG", "DDS", "TGA")


def read_image(path):
    if path.suffix.lower() == ".blp":
        data = decode_blp(path.read_bytes())
        return Image.frombytes("RGBA", (data.width, data.height), data.rgba)
    with Image.open(path) as source:
        return ImageOps.exif_transpose(source).convert("RGBA")


def sources(paths):
    Image.init()
    suffixes = set(Image.registered_extensions()) | {".blp"}
    return list(
        dict.fromkeys(
            p
            for path in paths
            for p in (sorted(path.rglob("*")) if path.is_dir() else [path])
            if p.is_file() and p.suffix.lower() in suffixes
        )
    )


def basename(path):
    return re.sub(r"^(?:DIS)?(?:PASBTN|BTN|ATCBTN|PAS|ATC)", "", path.stem, flags=re.I) or "Icon"


def target(name, kind, fmt):
    if not name.strip() or re.search(r'[\\/:*?"<>|\x00-\x1f]', name):
        raise ValueError("Недопустимое имя иконки")
    folder = (
        "CommandButtonsDisabled"
        if kind.startswith("DIS")
        else "PassiveButtons"
        if kind == "PAS"
        else "CommandButtons"
    )
    prefix = {"PAS": "PASBTN", "DISPAS": "DISPASBTN"}.get(kind, kind)
    return Path("ReplaceableTextures", folder, prefix + name.strip() + "." + fmt.lower())


def render(
    image,
    kind,
    style,
    size,
    *,
    zoom=1.0,
    offset=(0.0, 0.0),
    fit=False,
    alpha=True,
    crop=0,
    border=False,
    glow=False,
    custom=None,
):
    w, h = size
    if min(size) < 1 or max(size) > 4096:
        raise ValueError("Размер должен быть от 1 до 4096")
    side = min((64, 128, 256), key=lambda s: abs(s - max(size)))
    folder = ROOT / f"{side}x{side}"
    frame = folder / style / (kind + ".png")
    x, y, bw, bh = 0, 0, w, h
    if kind not in PAIRS and kind not in PAIRS.values():
        config = ConfigParser()
        config.read(ROOT / (kind + ".ini"))
        section = config[STYLES[style] + str(side) if kind in ("ATT", "UPG") else "classic64"]
        if "path" in section:
            frame = ROOT / "misc" / section["path"]
            side = 64
        x, y, bw, bh = [
            round(int(i) * d / side)
            for i, d in zip((section["im_pos"] + "," + section["im_size"]).split(","), (w, h, w, h))
        ]
    if crop:
        image = ImageOps.crop(image, min(crop, (min(image.size) - 1) // 2))
    if not alpha:
        image = image.convert("RGB").convert("RGBA")
    ratio = (min if fit else max)(bw / image.width, bh / image.height) * zoom
    # Transform directly into the visible rectangle, even for panoramas.
    left = (bw - image.width * ratio) / 2 + offset[0] * w
    top = (bh - image.height * ratio) / 2 + offset[1] * h
    art = image.transform(
        (max(1, bw), max(1, bh)),
        Image.Transform.AFFINE,
        (1 / ratio, 0, -left / ratio, 0, 1 / ratio, -top / ratio),
        Image.Resampling.BICUBIC,
    )
    result = Image.new("RGBA", size, (0, 0, 0, 0 if alpha else 255))
    result.alpha_composite(art, (x, y))
    if custom and kind.startswith("DIS"):
        result.alpha_composite(Image.new("RGBA", size, (0, 0, 0, 119)))
    overlays = [custom or frame]
    if glow:
        overlays.append(folder / "Extra" / "Heroframe.png")
    if border:
        overlays.append(folder / "Extra" / "Blackframe_big.png")
    for path in overlays:
        result.alpha_composite(read_image(path).resize(size, Image.Resampling.LANCZOS))
    return result


def encode(image, fmt, quality=90, mipmaps=True):
    if fmt == "BLP":
        return _blp1_jpeg(
            image,
            quality=quality,
            use_alpha=image.getchannel("A").getextrema()[0] < 255,
            mipmaps=mipmaps,
        )
    stream = BytesIO()
    image.save(stream, format=fmt)
    return stream.getvalue()


def variants(path, name, kinds, style, size, fmt, *, quality=90, mipmaps=True, ready=True, **options):
    image = read_image(path)
    original = (
        ready and fmt == "BLP" and path.suffix.lower() == ".blp" and path.stem.upper().startswith("BTN")
    )
    for kind in dict.fromkeys(v for k in kinds for v in ([k, PAIRS[k]] if k in PAIRS else [k])):
        if original and kind == "BTN":
            data = path.read_bytes()
        elif original and kind == "DISBTN":
            image_off = image.copy()
            image_off.alpha_composite(Image.new("RGBA", image.size, (0, 0, 0, 119)))
            data = encode(image_off, fmt, quality, mipmaps)
        else:
            data = encode(
                render(image, kind, style, size or image.size, **options), fmt, quality, mipmaps
            )
        yield target(name, kind, fmt), data


def main():
    parser = ArgumentParser()
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--styles", nargs="+", choices=STYLES, default=["ClassicSD"])
    parser.add_argument("--frames", nargs="+", choices=KINDS, default=["BTN"])
    parser.add_argument("--sizes", nargs="+", default=["64"])
    parser.add_argument("--formats", nargs="+", choices=FORMATS, default=["BLP"])
    parser.add_argument("--quality", type=int, default=90)
    parser.add_argument("--custom", type=Path)
    args = parser.parse_args()
    for path in sources(args.paths):
        for style in args.styles:
            for value in args.sizes:
                dims = list(map(int, value.split("x"))) if value != "original" else []
                size = (dims[0], dims[-1]) if dims else None
                for fmt in args.formats:
                    for relative, data in variants(
                        path,
                        basename(path),
                        args.frames,
                        style,
                        size,
                        fmt,
                        quality=args.quality,
                        custom=args.custom,
                        ready=False,
                    ):
                        dst = args.output / style / value / relative
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        with dst.open("xb") as stream:
                            stream.write(data)


if __name__ == "__main__":
    main()
