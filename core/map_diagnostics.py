"""Read-only map checks. Results carry navigation targets, never repair instructions."""
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
import re
import sqlite3
import struct
import tempfile

import numpy as np
from PIL import Image, ImageDraw

from core import jass_diagnostics, map_cleanup
from core.object_db import ObjectDB, EDITABLE_KINDS
from core.regions import read_regions
from core.terrain import FILES, Terrain, Pathing, Placements
from core.trigger_project import decode


@dataclass(frozen=True)
class Issue:
    severity: str
    category: str
    location: str
    message: str
    target: tuple = ()


def unclosed_color(text):
    active = False
    for match in re.finditer(r"\|\||\|c[0-9a-f]{8}|\|r", text, re.I):
        if match[0] != "||":
            active = match[0][1].lower() == "c"
    return active


def triangles(data):
    """Count indices in classic MDX GEOS chunks, excluding incidental PVTX strings."""
    if not data.startswith(b"MDLX"):
        return 0
    offset, total = 4, 0
    while offset+8 <= len(data):
        tag, size = struct.unpack_from("<4sI", data, offset)
        start, end = offset+8, offset+8+size
        if end > len(data):
            break
        offset = end
        if tag != b"GEOS":
            continue
        while start+4 <= end:
            length, = struct.unpack_from("<I", data, start)
            if length < 4 or start+length > end:
                break
            pos = data.find(b"PVTX",start+4,start+length)
            if pos >= 0 and pos+8 <= start+length:
                count, = struct.unpack_from("<I", data, pos+4)
                if pos+8+count*2 <= start+length:
                    total += count//3
            start += length
    return total


def object_checks(db, stop):
    abilities = {}
    for kind in EDITABLE_KINDS:
        for obj in db.list_custom(kind)+db.list_modified_standard(kind):
            if stop.is_set():
                return
            oid = obj.object_id
            target = ("object", kind, oid)
            for field, missing in db.find_dangling_refs(kind, oid):
                meta = db.get_metadata(kind, field)
                if meta and meta.type_code == "techList" and any(
                        db.get_object(k, missing) for k in ("unit", "upgrade", "ability")):
                    continue
                yield Issue("Ошибка","Связи",obj.label,f"{field} · не найден {missing}",target)
            if kind not in ("unit","upgrade","ability"):
                continue
            requires = {"unit":"ureq","upgrade":"greq","ability":"areq"}[kind]
            if oid in str(db.effective_value(kind,oid,requires) or "").replace(" ","").split(","):
                yield Issue("Ошибка","Технологии",obj.label,"Объект требует сам себя",target)
            if kind != "unit":
                continue
            occupied = {}
            for raw in dict.fromkeys(s.strip() for s in str(db.effective_value(kind,oid,"uabi") or "").split(",")):
                if len(raw) != 4:
                    continue
                if raw not in abilities:
                    abilities[raw] = tuple(db.effective_value("ability",raw,f)
                                           for f in ("abpx","abpy","ahky","aart"))
                x,y,hotkey,icon = abilities[raw]
                if not icon or icon in ("_", "-"):
                    continue
                for category, value in (("Кнопки", f"{x}, {y}" if str(x) in ("0","1","2","3") and str(y) in ("0","1","2") else ""),
                                        ("Клавиши", str(hotkey or "").strip().upper())):
                    if not value or value in ("_", "-"):
                        continue
                    key = category,value
                    if key in occupied:
                        yield Issue("Проверить",category,obj.label,
                                    f"{occupied[key]} и {raw} · {value}",target)
                    occupied[key] = raw
    for kind, oid, field, text in db._db.execute(
            "SELECT o.kind,o.object_id,f.field_id,f.value_text FROM map_object o "
            "JOIN map_object_field f ON f.object_pk=o.pk WHERE f.value_text LIKE '%|c%'"):
        if unclosed_color(text):
            yield Issue("Проверить","Описание",oid,f"{field} · цвет не закрыт кодом |r",("object",kind,oid))


def resource_checks(db, root, assets, stop):
    inventory = set(assets.game_inventory(stop))
    local = {f.relative_to(root).as_posix().casefold():f for f in root.rglob("*")
             if f.is_file() and not f.is_symlink()}
    inventory.update(local)
    if not assets.archives:
        yield Issue("Сведения","Ресурсы","Архивы Warcraft III",
                    "Архивы не подключены. Проверяются только импортированные пути.")
    checked = set()
    for kind,oid,field,typ,path in db._db.execute(
            "SELECT DISTINCT a.source_kind,a.source_id,a.field_id,a.asset_type,a.asset_path "
            "FROM map_asset_edge a JOIN map_object o ON o.kind=a.source_kind AND o.object_id=a.source_id"):
        if stop.is_set():
            return
        value = path.strip().strip('"').replace("\\","/").casefold()
        if value in ("","_","-","none","0") or ".." in value.split("/") or ":" in value or value.startswith("/"):
            continue
        if field in ("ushb","ushu") and "/" not in value and "." not in value:
            # Building shadow names are identifiers, not standalone texture paths.
            continue
        model = typ == "model"
        stem = str(PurePosixPath(value).with_suffix(""))
        options = {value,stem+".mdx",stem+".mdl"} if model else {value,stem+".blp"}
        if model and kind in ("doodad","destructable"):
            options.add(stem+"0.mdx")
        if "/" not in value:
            options.update("war3mapimported/"+n for n in list(options))
        if options & inventory or (not assets.archives and not value.startswith("war3mapimported/")):
            continue
        if value not in checked:
            checked.add(value)
            try:
                if model:
                    assets.model(value,stop)
                elif not assets.texture(value,(None,None,None),stop):
                    raise FileNotFoundError
            except (OSError,ValueError):
                yield Issue("Проверить","Модели" if model else "Текстуры",oid,
                            f"{field} · не найден {path}",("object",kind,oid))
    for name, file in local.items():
        if stop.is_set():
            return
        if name.endswith(".mdx"):
            count = triangles(file.read_bytes())
            if count > 10000:
                yield Issue("Сведения","Геометрия",file.name,f"{count:,} треугольников",("file",file))


def region_checks(root):
    if not (root/"war3map.w3r").exists():
        return
    regions = read_regions((root/"war3map.w3r").read_bytes())[1]
    if not regions:
        return
    t = Terrain((root/FILES[0]).read_bytes())
    wpm = Pathing((root/FILES[1]).read_bytes(),t)
    units = Placements((root/FILES[3]).read_bytes(),True)
    walk = np.frombuffer(wpm.cells,np.uint8).reshape(wpm.height,wpm.width) & 2 == 0
    image = Image.fromarray(walk.astype(np.uint8))
    def cell(x,y):
        return int((x-t.x)//32),int((y-t.y)//32)
    starts = [cell(*p.xy) for p in units.entries if p.rawcode == "sloc"]
    valid = False
    for x,y in starts:
        if 0 <= x < wpm.width and 0 <= y < wpm.height and walk[y,x]:
            valid = True
            if image.getpixel((x,y)) == 1:
                ImageDraw.floodfill(image,(x,y),2)
    if not valid:
        yield Issue("Сведения","Проходимость","Стартовые позиции","Нет доступной точки старта для проверки областей")
        return
    reached = np.asarray(image)
    for r in regions:
        x,y = cell(r.left,r.bottom)
        u,v = cell(r.right,r.top)
        if not (reached[max(0,y):max(0,v+1),max(0,x):max(0,u+1)] == 2).any():
            yield Issue("Проверить","Проходимость",r.name,
                        "Нет пешего пути от старта по WPM без учёта мостов и телепортов",
                        ("terrain",(r.left+r.right)/2,(r.bottom+r.top)/2))


def script_checks(root, libraries):
    path = root/"war3map.j"
    if not path.is_file():
        return
    source = decode(path.read_bytes())
    functions, variables = jass_diagnostics.symbols(source)
    strict = len(libraries) == 2 and all(p and Path(p).is_file() for p in libraries)
    for p in libraries:
        if p and Path(p).is_file():
            funcs, values = jass_diagnostics.symbols(decode(Path(p).read_bytes()))
            functions.update(funcs)
            variables.update(values)
    errors = jass_diagnostics.check_source(source,"jass")
    errors += jass_diagnostics.check_types(source,functions,variables,strict=strict)
    for line, message in sorted(set(errors)):
        if message.endswith(" exitwhen."):
            continue
        yield Issue("Проверить","JASS",f"war3map.j · {line}",message,("script",line))


def scan(db_path, root, assets, libraries, stop, progress):
    # Work on a private snapshot so schema maintenance and analysis cannot edit the map.
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"analysis.db"
        src = sqlite3.connect(Path(db_path).resolve().as_uri()+"?mode=ro",uri=True)
        dst = sqlite3.connect(path)
        try:
            src.backup(dst)
        finally:
            src.close()
            dst.close()
        db = ObjectDB(path)
        try:
            db.connect()
            def unused():
                plan = map_cleanup.analyze(db._db,root,remove_objects=False)
                for file in plan.files:
                    yield Issue("Сведения","Импорт",str(file.relative_to(root)),
                                "Прямых ссылок не найдено. Возможна динамическая загрузка",("file",file))
            for title, check in (
                ("Объекты",lambda:object_checks(db,stop)),
                ("Скрипт",lambda:script_checks(root,libraries)),
                ("Проходимость",lambda:region_checks(root)),
                ("Модели и текстуры",lambda:resource_checks(db,root,assets,stop)),
                ("Использование файлов",unused),
            ):
                if stop.is_set():
                    return
                progress(title)
                try:
                    for result in check():
                        if stop.is_set():
                            return
                        yield result
                except Exception as exc:
                    yield Issue("Сбой проверки",title,"",str(exc))
        finally:
            db.close()
