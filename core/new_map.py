"""Empty classic TFT scenario, with a single editable player start."""
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory

from core.mpq_writer import write_mpq
from core.terrain import Placements
from core.map_to_db import WtsResolver, parse_w3i
from core.scenario import update_scenario_script

# Terrain.slk and CliffTypes.slk identifiers. Last column is the starting tile.
LANDSCAPES = {
    "L": ("Лордерон • лето", "Ldrt Ldro Ldrg Lrok Lgrs Lgrd", "CLdiCLgr", "Lgrs"),
    "F": ("Лордерон • осень", "Fdrt Fdro Fdrg Frok Fgrs Fgrd", "CFdiCFgr", "Fgrs"),
    "W": ("Лордерон • зима", "Wdrt Wdro Wsng Wrok Wgrs Wsnw", "CWgrCWsn", "Wsnw"),
    "A": ("Ясеневый лес", "Adrt Adrd Agrs Arck Agrd Avin Adrg Alvd", "CAgrCAdi", "Agrs"),
    "B": ("Степи", "Bdrt Bdrh Bdrr Bdrg Bdsr Bdsd Bflr Bgrr", "CBdeCBgr", "Bdrt"),
    "C": ("Осквернённый лес", "Cdrt Cdrd Cpos Crck Cvin Cgrs Clvg", "CCgrCCdi", "Cgrs"),
    "N": ("Нордскол", "Ndrt Ndrd Nrck Ngrs Nice Nsnw Nsnr", "CNdiCNsn", "Nsnw"),
    "Y": ("Город", "Ydrt Ydtr Yblm Ybtl Ysqd Yrtl Ygsb Yhdg Ywmb", "CYdiCYsq", "Ydrt"),
    "V": ("Деревня", "Vdrt Vdrr Vcrp Vcbp Vstp Vgrs Vrck Vgrt", "CVdiCVgr", "Vgrt"),
    "Q": ("Деревня • осень", "Qdrt Qdrr Qcrp Qcbp Qstp Qgrs Qrck Qgrt", "CQdiCQgr", "Qgrt"),
    "X": ("Даларан", "Xdrt Xdtr Xblm Xbtl Xsqd Xrtl Xgsb Xhdg Xwmb", "CXdiCXsq", "Xdrt"),
    "D": ("Подземелье", "Ddrt Dbrk Drds Dlvc Dlav Ddkr Dgrs Dsqd", "CDdiCDsq", "Ddrt"),
    "G": ("Подземный мир", "Gdrt Gbrk Grds Glvc Glav Gdkr Ggrs Gsqd", "CGdiCGsq", "Gdrt"),
    "Z": ("Затонувшие руины", "Zdrt Zdtr Zdrg Zbks Zsan Zbkl Ztil Zgrs Zvin", "CZdiCZlb", "Zdrt"),
    "I": ("Ледяная корона", "Idrt Idtr Idki Ibkb Irbk Itbk Iice Ibsq Isnw", "CIsnCIrb", "Isnw"),
    "O": ("Запределье", "Odrt Odtr Osmb Ofst Olgb Orok Ofsl Oaby", "COdiCOrd", "Odrt"),
    "K": ("Чёрная цитадель", "Kdrt Kfsl Kdtr Kfst Ksmb Klgb Ksqt Kdkt", "CKdiCKdt", "Kdrt"),
    "J": ("Руины Даларана", "Jdrt Jdtr Jblm Jbtl Jsqd Jrtl Jgsb Jhdg Jwmb", "CJdiCJsq", "Jdrt"),
}
SIZES = tuple(range(32, 257, 32))


def create_map(path, title, landscape, width, height):
    path = Path(path)
    title = title.strip()
    name = title.encode()
    if not title or len(name) > 108 or any(ord(c) < 32 for c in title):
        raise ValueError("Введите название длиной до 108 байт UTF-8.")
    if width not in SIZES or height not in SIZES or landscape not in LANDSCAPES:
        raise ValueError("Недопустимый размер или ландшафт.")
    _, tiles, cliffs, base = LANDSCAPES[landscape]
    palette = tiles.split()
    theme = landscape.encode()
    x, y = width * 64, height * 64
    a, b = x - 1024, y - 1024
    bounds = (-a, -b, a, b, -a, b, a, -b)
    flags = 0x62
    info = (pack("<3I", 25, 1, 6059) + name + bytes(4)
            + pack("<8f4i3I", *bounds, 8, 8, 8, 8, width-16, height-16, flags)
            + theme + pack("<i", -1) + bytes(37) + theme + b"\xff"*4
            + pack("<5I", 1, 0, 1, 0, 1) + b"Player 1\0"
            + pack("<ffIIIII", 0, 0, 0, 0, 1, 0, 1) + b"Force 1\0" + bytes(16))
    ground = (pack("<4sIcII", b"W3E!", 11, theme, 0, len(palette))
              + "".join(palette).encode() + pack("<I", 2) + cliffs.encode()
              + pack("<IIff", width+1, height+1, -x, -y)
              + pack("<HHBBB", 8192, 8192, palette.index(base), 0, 2) * ((width+1)*(height+1)))
    empty = pack("<4sIII", b"W3do", 8, 11, 0)
    units = Placements(empty, True)
    units.add("sloc", 0, 0, 0, 0, 1, 0)
    escaped = title.replace("\\", "\\\\").replace('"', '\\"')
    script = f'''globals
endglobals

function InitGlobals takes nothing returns nothing
endfunction

function InitCustomTriggers takes nothing returns nothing
endfunction

function RunInitializationTriggers takes nothing returns nothing
endfunction

function main takes nothing returns nothing
    call SetCameraBounds({", ".join(str(float(v)) for v in bounds)})
    call SetDayNightModels("Environment\\\\DNC\\\\DNCLordaeron\\\\DNCLordaeronTerrain\\\\DNCLordaeronTerrain.mdl","Environment\\\\DNC\\\\DNCLordaeron\\\\DNCLordaeronUnit\\\\DNCLordaeronUnit.mdl")
    call InitBlizzard()
    call InitGlobals()
    call InitCustomTriggers()
    call RunInitializationTriggers()
endfunction

function InitCustomPlayerSlots takes nothing returns nothing
endfunction

function config takes nothing returns nothing
    call SetMapName("{escaped}")
    call SetMapDescription("")
    call SetPlayers(1)
    call InitCustomPlayerSlots()
endfunction
'''
    script = update_scenario_script(script.encode(), parse_w3i(info, WtsResolver({})))
    if not script:
        raise ValueError("Не удалось настроить стартовые позиции.")
    cells = bytes(width*height*16)
    files = {"war3map.w3i": info, "war3map.w3e": ground, "war3map.doo": empty+bytes(8),
             "war3mapUnits.doo": units.encode(), "war3map.shd": cells, "war3map.j": script,
             "war3map.wtg": pack("<4sIII", b"WTG!", 7, 1, 1) + "Карта".encode() + b"\0"
                            + pack("<4I", 0, 2, 0, 0),
             "war3map.wct": pack("<IBII", 1, 0, 0, 0),
             "war3map.wpm": pack("<4sIII", b"MP3W", 0, width*4, height*4) + cells}
    with TemporaryDirectory(dir=path.parent) as folder:
        root = Path(folder)
        for key, data in files.items():
            (root/key).write_bytes(data)
        archive = write_mpq([(key, root/key) for key in files], root/"payload.mpq")
        header = b"HM3W"+bytes(4)+name+b"\0"+pack("<II", flags, 1)
        output = root/"new.w3x"
        output.write_bytes(header.ljust(512, b"\0")+archive.read_bytes())
        # Publish only complete files, without replacing an existing map.
        path.hardlink_to(output)
