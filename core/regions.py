"""Read, write and expose Warcraft III map regions to the JASS editor."""
from __future__ import annotations

from dataclasses import dataclass
import re
import struct


@dataclass
class MapRegion:
    left: float
    bottom: float
    right: float
    top: float
    name: str
    region_id: int
    weather: str = ""
    ambient_sound: str = ""
    color: tuple[int, int, int] = (255, 255, 255)
    end_byte: int = 255
    extension: tuple[int, int] = (1, 1)

    @property
    def jass_name(self) -> str:
        ascii_name = self.name.encode("ascii", "ignore").decode("ascii")
        safe = re.sub(r"[^A-Za-z0-9_]+", "_", ascii_name).strip("_")
        if not safe or safe[0].isdigit():
            safe = f"Region_{self.region_id:03d}"
        return "gg_rct_" + safe


def read_regions(data: bytes | None) -> tuple[int, list[MapRegion]]:
    if not data:
        return 5, []
    if len(data) < 8:
        raise ValueError("Файл war3map.w3r повреждён: не хватает заголовка.")
    version, count = struct.unpack_from("<II", data)
    if version not in (5, 7):
        raise ValueError(f"Версия областей карты {version} пока не поддерживается.")
    offset = 8
    result = []

    def string():
        nonlocal offset
        end = data.find(b"\0", offset)
        if end < 0:
            raise ValueError("Файл war3map.w3r содержит незавершённую строку.")
        value = data[offset:end].decode("utf-8", "replace")
        offset = end + 1
        return value

    for _ in range(count):
        fixed = 16
        if offset + fixed > len(data):
            raise ValueError("Файл war3map.w3r обрезан внутри области.")
        left, bottom, right, top = struct.unpack_from("<4f", data, offset)
        offset += fixed
        name = string()
        if offset + 8 > len(data):
            raise ValueError("Файл war3map.w3r обрезан внутри области.")
        region_id = struct.unpack_from("<I", data, offset)[0]
        offset += 4
        weather = data[offset:offset+4].decode("ascii", "replace").replace("\0", "")
        offset += 4
        ambient = string()
        if offset + 4 > len(data):
            raise ValueError("Файл war3map.w3r обрезан внутри области.")
        blue, green, red, end_byte = data[offset:offset+4]
        offset += 4
        extension = (1, 1)
        if version >= 7:
            if offset + 8 > len(data):
                raise ValueError("Файл war3map.w3r v7 обрезан внутри области.")
            extension = struct.unpack_from("<II", data, offset)
            offset += 8
        result.append(MapRegion(left, bottom, right, top, name, region_id,
                                weather, ambient, (red, green, blue), end_byte, extension))
    if offset != len(data):
        raise ValueError("Файл war3map.w3r содержит неизвестные данные в конце.")
    return version, result


def write_regions(regions: list[MapRegion], version: int = 5) -> bytes:
    if version not in (5, 7):
        version = 5
    result = bytearray(struct.pack("<II", version, len(regions)))
    for region in regions:
        result.extend(struct.pack("<4f", region.left, region.bottom,
                                  region.right, region.top))
        result.extend(region.name.encode("utf-8") + b"\0")
        result.extend(struct.pack("<I", region.region_id))
        weather = region.weather.encode("ascii", "ignore")[:4].ljust(4, b"\0")
        result.extend(weather)
        result.extend(region.ambient_sound.encode("utf-8") + b"\0")
        red, green, blue = (max(0, min(255, int(c))) for c in region.color)
        result.extend(bytes((blue, green, red, max(0, min(255, int(region.end_byte))))))
        if version >= 7:
            result.extend(struct.pack("<II", *region.extension))
    return bytes(result)


_REGION_FUNCTION = "Evial_Initialize_Map_Regions"


def region_jass_symbols(regions: list[MapRegion]) -> dict[int, str]:
    used = set()
    result = {}
    for region in sorted(regions, key=lambda item: item.region_id):
        base = region.jass_name
        symbol = base if base.casefold() not in used else f"{base}_{region.region_id:03d}"
        used.add(symbol.casefold())
        result[region.region_id] = symbol
    return result


def sync_region_globals(script: bytes, regions: list[MapRegion]) -> bytes:
    """Keep generated gg_rct globals and their initialization in war3map.j."""
    if not script:
        return script
    bom = script.startswith(b"\xef\xbb\xbf")
    try:
        text = script.decode("utf-8-sig")
        encoding = "utf-8"
    except UnicodeDecodeError:
        text = script.decode("cp1251", "replace")
        encoding = "cp1251"
    globals_match = re.search(r"(?ims)^\s*globals\b(.*?)^\s*endglobals\b", text)
    main_match = re.search(r"(?ims)^\s*function\s+main\s+takes\s+nothing\s+returns\s+nothing\s*.*?^\s*endfunction\b", text)
    if regions and (not globals_match or not main_match):
        raise ValueError("Не удалось найти globals и main в war3map.j для регистрации областей.")
    names = region_jass_symbols(regions)
    symbols = [(region, names[region.region_id])
               for region in sorted(regions, key=lambda item: item.region_id)]
    # Replace the generated section, including the standard editor's region
    # initializer, so bounds and environmental effects cannot be initialized twice.
    text = re.sub(r"(?ims)^\s*// Evial generated region globals begin\s*.*?"
                  r"^\s*// Evial generated region globals end\s*\n?", "", text)
    text = re.sub(r"(?ims)^\s*function\s+InitRegions\s+takes\s+nothing\s+returns\s+nothing.*?"
                  r"^\s*endfunction\s*\n?", "", text)
    text = re.sub(r"(?ims)^\s*function\s+" + _REGION_FUNCTION +
                  r"\s+takes\s+nothing\s+returns\s+nothing.*?^\s*endfunction\s*\n?", "", text)
    text = re.sub(r"(?im)^\s*call\s+(?:InitRegions|" + _REGION_FUNCTION +
                  r")\s*\(\s*\)\s*\n?", "", text)
    if globals_match:
        globals_match = re.search(r"(?ims)^\s*globals\b.*?^\s*endglobals\b", text)
        globals_body_start, globals_body_end = globals_match.start(0), globals_match.end(0)
        body = text[globals_body_start:globals_body_end]
        body = re.sub(r"(?im)^\s*rect\s+gg_rct_[A-Za-z0-9_]+\s*=\s*null\s*\n?", "", body)
        if regions:
            declarations = "\n".join(f"    rect {symbol} = null" for _, symbol in symbols)
            generated_globals = ("    // Evial generated region globals begin\n" + declarations
                                 + "\n    // Evial generated region globals end\n")
            body = re.sub(r"(?im)^\s*endglobals\b", generated_globals + "endglobals", body, count=1)
        text = text[:globals_body_start] + body + text[globals_body_end:]

    if regions:
        has_weather = any(region.weather for region, _ in symbols)
        sets = []
        for region, symbol in symbols:
            sets.append(f"    set {symbol} = Rect({region.left:.6f}, {region.bottom:.6f}, "
                        f"{region.right:.6f}, {region.top:.6f})")
            if region.weather:
                rawcode = region.weather.encode("ascii", "ignore")[:4].ljust(4, b"\0").decode("ascii").rstrip("\0")
                if len(rawcode) == 4:
                    sets.extend((f"    set evialRegionWeather = AddWeatherEffect({symbol}, '{rawcode}')",
                                 "    call EnableWeatherEffect(evialRegionWeather, true)"))
            sound = region.ambient_sound.strip()
            if re.fullmatch(r"gg_snd_[A-Za-z0-9_]+", sound) and re.search(
                    rf"(?im)^\s*sound\s+(?:array\s+)?{re.escape(sound)}\b", text):
                cx, cy = (region.left+region.right)/2, (region.bottom+region.top)/2
                sets.extend((f"    call SetSoundPosition({sound}, {cx:.6f}, {cy:.6f}, 0.)",
                             f"    call RegisterStackedSound({sound}, true, "
                             f"{region.right-region.left:.6f}, {region.top-region.bottom:.6f})"))
        function = (f"function {_REGION_FUNCTION} takes nothing returns nothing\n"
                    + ("    local weathereffect evialRegionWeather\n" if has_weather else "")
                    + "\n".join(sets) + "\nendfunction\n\n")
        main_match = re.search(r"(?ims)^\s*function\s+main\s+takes\s+nothing\s+returns\s+nothing\s*.*?^\s*endfunction\b", text)
        text = text[:main_match.start()] + function + text[main_match.start():]
        main_match = re.search(r"(?ims)^\s*function\s+main\s+takes\s+nothing\s+returns\s+nothing\s*.*?^\s*endfunction\b", text)
        main = main_match.group(0)
        init_call = f"    call {_REGION_FUNCTION}()"
        anchor = re.search(r"(?im)^\s*call\s+InitSounds\s*\(\s*\)\s*$", main)
        if anchor is None:
            anchor = re.search(r"(?im)^\s*call\s+InitGlobals\s*\(\s*\)\s*$", main)
        if anchor:
            main = main[:anchor.end()] + "\n" + init_call + main[anchor.end():]
        else:
            main = re.sub(r"(?im)(^\s*function\s+main[^\n]*\n)",
                          r"\1" + init_call + "\n", main, count=1)
        text = text[:main_match.start()] + main + text[main_match.end():]
    result = text.encode(encoding, "replace")
    return b"\xef\xbb\xbf" + result if bom else result
