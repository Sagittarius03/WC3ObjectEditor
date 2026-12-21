"""Generate Evial's 4x3 command cards and matching Warcraft III object records."""
from contextlib import ExitStack
from pathlib import Path
import sqlite3
import hashlib

from core.mpq import open_mpyq_archive
from core.db_to_map import build_files

KEYS = "QWERASDFZXCV"
ORDERS = "absorb acidbomb acolyteharvest ambush animatedead antimagicshell banish barkskin blizzard breathoffire carrionswarm chainlightning".split()
TILES = "Lrok cGc1 Alvd Bdrh Bdsd Ygsb cQc1 cWc2 Lgrd Ysqd Idki cNc1 cGc2 Zsan Qcbp Zdrg".split()
CATEGORIES = [
    ("Ландшафт", "Earthquake"), ("Стены", "Stone"), ("Ворота", "Castle"),
    ("Фауна", "Sheep"), ("Флора", "Treant"), ("Муза", "Flute"),
    ("Здания", "Farm"), ("Лагерь", "Peasant"), ("Аниматор", "Dizzy"),
    ("Эффекты", "StarFall"),
]
ANIMALS = "nder ndog npig nshe necr nrac npng nsea nech nfro nsno ncrb nhmc nrat nskk ndwm".split()
SOUNDS = [
    ("Овца", "Sheep", "Sheep"), ("Сова", "SnowOwl", "Owl"),
    ("Лягушка", "Frog", "Frog"), ("Тюлень", "Seal", "Seal"),
    ("Пингвин", "Penguin", "Penguin"), ("Цыплёнок", "EasterChicken", "Chicken"),
    ("Свинья", "Pig", "Pig"), ("Крыса", "Rat", "Rat"),
]
EFFECTS = [
    ("Исцеление", "HolyBolt", r"Human\HolyBolt\HolyBoltSpecialArt"),
    ("Воскрешение", "Resurrection", r"Human\Resurrect\ResurrectTarget"),
    ("Небесный свет", "DivineIntervention", r"Human\DivineShield\DivineShieldTarget"),
    ("Огненный столб", "FireBolt", r"Human\FlameStrike\FlameStrike1"),
    ("Огненный щит", "ImmolationOn", r"NightElf\Immolation\ImmolationTarget"),
    ("Молнии", "LightningShield", r"Orc\LightningShield\LightningShieldTarget"),
    ("Ледяная броня", "FrostArmor", r"Undead\FrostArmor\FrostArmorTarget"),
    ("Телепортация", "MassTeleport", r"Human\MassTeleport\MassTeleportTarget"),
    ("Волшебный огонь", "FaerieFire", r"NightElf\FaerieFire\FaerieFireTarget"),
    ("Боевой дух", "BloodLust", r"Orc\Bloodlust\BloodlustTarget"),
    ("Омоложение", "Rejuvenation", r"NightElf\Rejuvenation\RejuvenationTarget"),
    ("Проклятие", "Curse", r"Undead\Curse\CurseTarget"),
]
ANIMS = [
    ("Покой", "stand"), ("Ходьба", "walk"), ("Атака", "attack"), ("Заклинание", "spell"),
    ("Смерть", "death"), ("Рождение", "birth"), ("Победа", "stand victory"),
    ("Работа", "stand work"), ("Ранение", "stand hit"), ("Канал", "spell channel"),
    ("Альтернативная стойка", "stand alternate"), ("Сброс", "reset"),
]


class Catalog:
    def __init__(self, db, archives):
        self.db, self.archives = db, archives
        self.pages = {}
        self.records = []
        self.icons = set()
        self.units = 0
        self.abilities = 0

    def exists(self, path):
        return any(archive.get_hash_table_entry(path) for archive in self.archives)

    def icon(self, name):
        path = name if "\\" in name else "ReplaceableTextures\\CommandButtons\\BTN" + name + ".blp"
        if not self.exists(path):
            raise ValueError(path)
        self.icons.add(path)
        return path

    def object(self, kind, code, base, folder, fields):
        path = "Палетка/" + folder
        self.db.execute("INSERT OR IGNORE INTO map_folder(kind,path) VALUES (?,?)", (kind, path))
        pk = self.db.execute("INSERT INTO map_object(kind,object_id,origin_id,is_custom,folder_path) "
                             "VALUES(?,?,?,1,?)", (kind, code, base, path)).lastrowid
        for order, (field, value) in enumerate(fields.items()):
            pointer = int(field[-1]) if field.startswith("Ncl") else 0
            level = int(bool(pointer) or field in "aare aran amcs acdn atar atp1 aub1".split()) if kind == "ability" else 1
            typ = 3 if isinstance(value, str) else (1 if field == "usca" else 2) if isinstance(value, float) else 0
            self.db.execute("INSERT INTO map_object_field(object_pk,field_id,value_type,level,pointer,"
                            "value_int,value_real,value_text,field_flags,ord) VALUES(?,?,?,?,?,?,?,?,0,?)",
                            (pk, field, typ, level, pointer, value if typ == 0 else None,
                             value if typ in (1, 2) else None, value if typ == 3 else None, order))

    def model(self, source):
        for table in ("unit", "doodad", "destructable"):
            row = self.db.execute(f"SELECT Name,file FROM {table} WHERE object_id=?", (source,)).fetchone()
            if row:
                name, path = row
                path = path.removesuffix(".mdl")
                for suffix in ("", "0", "1"):
                    if self.exists(path + suffix + ".mdx"):
                        return name, path + suffix + ".mdx"
        raise ValueError(source)

    def prop(self, source, label, icon, group, scale=1., pathing=""):
        title, path = self.model(source)
        code = f"zp{self.units:02X}"
        self.units += 1
        if pathing and not self.exists(pathing):
            raise ValueError(pathing)
        self.object("unit", code, "hhou", group, dict(
            unam=label or title, utip=label or title, umdl=path, uico=self.icon(icon), usca=float(scale),
            uabi="", upat=pathing, uaen=0, ufoo=0, ufma=0, ucol=0., uubs="", ushb="", uhpm=500,
            usid=0, usin=0, uhom=1, ubld=1, ugol=0, ulum=0, upgr="", usnd="", uspa=""))
        return code

    def button(self, page, slot, title, icon, op, param=0, text="", target=0, radius=0, hint=""):
        assert 0 <= slot < 12 and (page, slot) not in self.pages
        code = f"Z{self.abilities:03X}"
        self.abilities += 1
        self.pages[page, slot] = code
        key = KEYS[slot]
        if not hint:
            hint = ["Открыть раздел", "Выберите своего юнита", "Укажите точку на карте"][target]
        fields = dict(anam=title, aher=0, alev=1, arac="other", aart=self.icon(icon), abpx=slot % 4,
                      abpy=slot // 4, ahky=key, atp1=f"{title}  |cffffcc00[{key}]|r", aub1=hint,
                      Ncl1=0., Ncl2=target, Ncl3=3 if target==2 else 1, Ncl4=0., Ncl5=0,
                      Ncl6=ORDERS[slot], aran=99999., aare=float(radius), acdn=0., amcs=0,
                      atar="ground,air,structure,ward,vulnerable,invulnerable" if target==1 else "",
                      acat="", aeat="", atat="", areq="", aefs="")
        self.object("ability", code, "ANcl", f"Страница {page:02}", fields)
        if isinstance(param, str):
            param = "'" + param + "'"
        text = text.replace("\\", "\\\\")
        self.records.append(f"    call Entry({page*12+slot}, '{code}', {op}, {param}, \"{text}\")")

    def navigation(self, page, prev=None, nxt=None, parent=0):
        if prev is not None:
            self.button(page, 8, "Предыдущая страница", "Replay-SpeedDown", 1, prev)
        if nxt is not None:
            self.button(page, 9, "Следующая страница", "Replay-SpeedUp", 1, nxt)
        self.button(page, 10, "Повернуть на 45°", "Replay-Loop", 2, hint="Повернуть следующие объекты")
        self.button(page, 11, "Назад", "Cancel", 1, parent)

    def listing(self, base, rows, parent=0):
        for i, row in enumerate(rows):
            page = base+i//8
            if i%8==0:
                self.navigation(page, page-1 if i else None, page+1 if i+8<len(rows) else None, parent)
            self.button(page, i%8, **row)

    def build(self):
        for slot, (name, icon) in enumerate(CATEGORIES):
            self.button(0, slot, name, icon, 1, (slot+1)*10)
        self.button(0, 10, "Удалить объект", "Cancel", 3, target=1, hint="Только свои объекты палетки")
        self.button(0, 11, "Снять эффект", "DispelMagic", 4, target=1)
        self.button(110,8,"Открыть палетку","SpellBookBLS",15,hint="Выбрать личную палетку • /palette")
        modified = self.db.execute("UPDATE map_object_field SET value_text=value_text||? WHERE field_id='uabi' "
                        "AND object_pk=(SELECT pk FROM map_object WHERE kind='unit' AND object_id='h00F')",
                        (","+self.pages[110,8],))
        if modified.rowcount != 1:
            raise ValueError("В Evial отсутствует список способностей h00F.")
        self.object("unit", "zPal", "hatw", "Управление", dict(
            unam="Палетка", umdl=self.model("LOam")[1], uico=self.icon("SpellBookBLS"),
            uaen=0, uabi="Avul", ucol=0., upat="", uubs="", ushb="", ufoo=0, ufma=0, uhom=1,
            usid=0, usin=0, uspe=1, upgr="", usnd="", umpm=0, umpi=0, ubld=1))
        for i, size in enumerate([1,3,5]):
            start = 11 + i*3
            self.button(10, i, f"Кисть {size}", "Earthquake", 1, start)
            modes = [("Поднять на 16", "up", "Earthquake"), ("Опустить на 16", "down", "Impale"),
                     ("Суша", "land", "BootsOfSpeed"), ("Плавание", "water", "SummonWaterElemental"),
                     ("Запретить проход", "block", "Stop")]
            rows = [dict(title=label, icon=icon, op=5, param=size, text=mode, target=2,
                         radius=size*(128 if mode in ("up","down") else 64),
                         hint="Изменить высоту" if mode in ("up","down") else "Изменить только проходимость")
                    for label, mode, icon in modes]
            for j, tile in enumerate(TILES):
                rows.append(dict(title=f"Почва {j+1} • {tile}", icon="NatureTouchGrow", op=6,
                                 param=tile, text=str(size), target=2, radius=64*size))
            self.listing(start, rows, 10)
        self.navigation(10)
        def place(title, icon, code, op=7):
            return dict(title=title, icon=icon, op=op, param=code, target=2, radius=64)
        walls = []
        for prefix, label in [("LTw","Камень"), ("ZTw","Руины"), ("YSw","Город")]:
            for i, direction in enumerate(["З–В","СВ–ЮЗ","С–Ю","СЗ–ЮВ"]):
                title = label+" • "+direction
                code = self.prop(prefix+str(i), title, "Stone", "Стены",
                                 pathing=f"PathTextures\\StoneWall{i+1}Path.tga")
                walls.append(place(title,"Stone",code))
        self.listing(20,walls)
        gates = self.db.execute("SELECT m.object_id,f.value_text FROM map_object m JOIN map_object_field f "
                                "ON m.pk=f.object_pk WHERE m.folder_path='Строители/Ворота' "
                                "AND f.field_id='unam' AND m.object_id LIKE 'gt%' ORDER BY m.object_id").fetchall()
        if len(gates)!=12:
            raise ValueError("Нужны 12 типов ворот Evial.")
        self.listing(30,[place(title,"Castle",code,8) for code,title in gates])
        fauna, muses = [], []
        for raw in ANIMALS:
            name, icon = self.db.execute("SELECT Name,Art FROM unit WHERE object_id=?", (raw,)).fetchone()
            if not icon or not self.exists(icon):
                icon = "Sheep"
            fauna.append(place(name,icon,raw))
            code = self.prop(raw,"Муза • "+name,icon,"Муза",.55)
            muses.append(place(name,icon,code,9))
        self.listing(40,fauna)
        self.listing(61,muses,60)
        for i,(name,folder,file) in enumerate(SOUNDS):
            path = f"Units\\Critters\\{folder}\\{file}What1.wav"
            if not self.exists(path):
                raise ValueError(path)
            self.button(60,i,"Голос • "+name,"Flute",10,61,path,hint="Выбрать голос и перейти к животным")
        self.navigation(60)
        for page, group, entries in [
            (50,"Флора","APbs CPbs CPms CPlp CPct YPbs ZPfw LPcr LPwh LTlt ATtr YTct NTtw ZTtw BPtw ZPtw"),
            (70,"Здания","ncb0 ncb5 ncb9 ncbf ntav nmrk YOfn YOst hhou nefm npgf LSwm ngwr hlum nfr2 YOks YOws AOks YSll YObw YObs YSco YScd YScs"),
            (80,"Лагерь","nten ntn2 nct1 ntnt LOam LOwp NOfp NOfg LObz LOh1 LOo1 LOch LOhc LOwb DOtc YOec"),
        ]:
            rows = []
            for raw in entries.split():
                title = self.model(raw)[0]
                if raw.startswith("ncb"):
                    title += " " + str(len(rows)+1)
                if raw=="LOwp":
                    title="Стойка с оружием"
                icon = {50:"Treant",70:"Farm",80:"Peasant"}[page]
                if raw in ("NOfp","NOfg","LObz"):
                    icon="ImmolationOn"
                if raw.startswith("n") or raw.startswith("h"):
                    art=self.db.execute("SELECT Art FROM unit WHERE object_id=?", (raw,)).fetchone()[0]
                    if art and self.exists(art):
                        icon=art
                code = self.prop(raw,title,icon,group)
                rows.append(place(title,icon,code))
            self.listing(page,rows)
        self.listing(90,[dict(title=name,icon="Dizzy",op=11,text=anim,target=1) for name,anim in ANIMS])
        for i,(label,point) in enumerate([("На земле",""),("Голова","head"),("Корпус","chest"),
                      ("Основание","origin"),("Оружие","weapon"),("Левая рука","hand,left"),
                      ("Правая рука","hand,right"),("Над головой","overhead")]):
            self.button(100,i,label,"StarFall",12,101 if i==0 else 103,point)
        self.button(100,8,"Снять с юнита","DispelMagic",4,target=1)
        self.button(100,9,"Убрать с земли","DispelMagic",13,target=2,radius=160)
        self.navigation(100)
        for base,target in [(101,2),(103,1)]:
            rows=[]
            for name,icon,path in EFFECTS:
                model="Abilities\\Spells\\"+path+".mdx"
                if not self.exists(model):
                    raise ValueError(model)
                rows.append(dict(title=name,icon=icon,op=14,text=model,target=target,radius=64))
            self.listing(base,rows,100)


def generate(source, output, game):
    if source.resolve() == (output/"war3map.db").resolve():
        raise ValueError("Для сборки палетки нужна отдельная папка.")
    output.mkdir(parents=True,exist_ok=True)
    dst=output/"war3map.db"
    with ExitStack() as stack:
        original=stack.enter_context(sqlite3.connect(f"file:{source}?mode=ro",uri=True))
        db=stack.enter_context(sqlite3.connect(dst))
        original.backup(db)
        cat=Catalog(db,[stack.enter_context(open_mpyq_archive(p)) for p in game.glob("*.mpq")])
        cat.build()
        for graph in ("reference","asset"):
            db.execute(f"DELETE FROM map_{graph}_edge")
            db.execute(f"DELETE FROM map_{graph}_graph_state")
        db.commit()
        print(cat.abilities,cat.units+1,len(cat.icons))
    written = build_files(dst,output,only={"w3a","w3u"})
    with sqlite3.connect(dst) as conn:
        for path in written:
            conn.execute("INSERT OR REPLACE INTO map_config(key,value) VALUES(?,?)",
                         ("_hash_"+path.name, hashlib.sha256(path.read_bytes()).hexdigest()))
    return "\n".join(cat.records)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="База Evial до добавления палетки")
    parser.add_argument("output", type=Path, help="Новая папка для результатов")
    parser.add_argument("game", type=Path, help="Каталог с игровыми MPQ")
    args = parser.parse_args()
    if args.output.exists() and any(args.output.iterdir()):
        parser.error("Выберите пустую папку")
    entries = generate(args.source, args.output, args.game)
    template = Path(__file__).with_name("EvialPalette.j").read_text(encoding="utf-8")
    (args.output / "EvialPalette.j").write_text(template.replace("    // GENERATED ENTRIES", entries), encoding="utf-8")
