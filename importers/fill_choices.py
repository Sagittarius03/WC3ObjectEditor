# fill_choices.py
"""
fill_choices.py — заполняет field_choice (варианты значений) и editor_spec.

v2-фикс:
  • VALUE_LOCALIZATION — англ. → рус. для slk_distinct значений
    (channelType, doodadCategory, ...) и FIXED_CHOICES.
  • FIELD_FIXED_OVERRIDES — жёсткая привязка конкретных id_code к типу
    (udea→deathType, ua1t→attackType, ua1w→weaponType, ...). Нужно,
    когда в WC3-SLK type поля отличается от ожидаемого.
  • FIXED_CHOICES переведены на русский полностью.
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DB_PATH = str(HERE.parent / "wc3_metadata.db")
if __package__ in (None, ""):
    sys.path.insert(0, str(HERE.parent))

from utils.metadata_labels import OBJECT_CATEGORIES


# ═══════════════════════════════════════════════════════════
#  Локализация значений SLK (англ. → рус.)
# ═══════════════════════════════════════════════════════════

VALUE_LOCALIZATION: dict[str, str] = {
    # attack / weapon / defense
    "unknown": "Неизвестно", "normal": "Обычный", "pierce": "Колющий",
    "siege": "Осадный", "spells": "Магия", "chaos": "Хаос",
    "magic": "Магический", "hero": "Герой",
    "small": "Малый", "medium": "Средний", "large": "Большой",
    "fort": "Укреплённый", "fortified": "Укреплённый",
    "divine": "Божественный", "none": "Нет",
    "instant": "Мгновенный", "artillery": "Артиллерийский",
    "aline": "Арт-линия", "missile": "Снаряд",
    "msplash": "Снаряд-сплэш", "mbounce": "Снаряд-отскок",
    "mline": "Снаряд-линия",
    # moveType
    "foot": "Пеший", "horse": "Конный", "fly": "Летающий",
    "hover": "Парящий", "float": "Плавающий", "amph": "Амфибия",
    # channelType
    "caster": "Заклинатель", "target": "Цель", "area": "Область",
    "vector": "Вектор", "immediate": "Мгновенный",
    "passive": "Пассивный", "buff": "Эффект", "aura": "Аура",
    "channel": "Канал", "no target": "Без цели",
    "target point": "Точка", "target unit": "Юнит-цель",
    "target area": "Область-цель",
    # doodad / destructable category
    "camera": "Камера", "doodad": "Декорация",
    "miscellaneous": "Разное", "terrain": "Ландшафт",
    "water": "Вода", "cliff": "Утёс", "bridge": "Мост",
    "tree": "Дерево", "wall": "Стена",
    "pathing blocker": "Блокировка пути",
    "destructable": "Разрушаемый", "item": "Предмет", "unit": "Юнит",
    # item class
    "permanent": "Постоянный", "charged": "С зарядами",
    "powerup": "Усиливающий", "purchasable": "Продаваемый",
    "artifact": "Артефакт", "campaign": "Кампания",
    # spellDetail
    "low": "Низкая", "high": "Высокая",
    # detectionType
    "flying": "Летающий", "ground": "Земля",
    "both": "Земля и воздух",
    # upgradeClass
    "melee": "Ближний бой", "ranged": "Дальний бой",
    "armor": "Броня", "economy": "Экономика",
    # attributeType
    "str": "Сила", "agi": "Ловкость", "int": "Интеллект",
    "intelligence": "Интеллект", "strength": "Сила",
    "agility": "Ловкость",
    # unitRace
    "human": "Люди", "orc": "Орки", "undead": "Нежить",
    "night elf": "Ночные эльфы", "nightelf": "Ночные эльфы",
    "naga": "Нага", "creeps": "Крипы", "critters": "Животные",
    "demon": "Демоны", "other": "Другое",
    # regenType
    "always": "Всегда", "blight": "Заражение",
    "day": "День", "night": "Ночь",
}


def _loc(value: str) -> str:
    """Локализует значение, если есть в словаре; иначе — как есть."""
    if not value:
        return value
    low = value.strip().lower()
    if low in VALUE_LOCALIZATION:
        return VALUE_LOCALIZATION[low]
    # Для «FooBar» → «Foo bar» (или хотя бы читаемо)
    return value


# ═══════════════════════════════════════════════════════════
#  Спецификации редакторов (type_code → editor_kind)
# ═══════════════════════════════════════════════════════════

EDITOR_SPECS: list[tuple] = [
    # (type_code, editor_kind, multi_value, ref_kind, choices_mode, notes)
    ("bool",             "checkbox",     0, None,          None,           None),
    ("char",             "char",         0, None,          None,           None),
    ("int",              "int_spin",     0, None,          None,           "int32"),
    ("real",             "real_spin",    0, None,          None,           None),
    ("unreal",           "real_spin",    0, None,          None,           "real>=0"),
    ("string",           "text",         0, None,          None,           "dbl=color"),
    ("stringList",       "string_list",  1, None,          None,           None),

    # не используется
    ("destructableCode", "text", 0, None, None, None),
    ("itemCode",         "text", 0, None, None, None),
    ("difficulty",       "text", 0, None, None, None),
    ("leaderBoard",      "text", 0, None, None, None),
    ("version",          "text", 0, None, None, None),

    # звуки: текст
    ("unitSound",        "text", 0, None, None, None),
    ("combatSound",      "text", 0, None, None, None),
    ("soundLabel",       "text", 0, None, None, None),
    ("aiBuffer",         "text", 0, None, None, None),
    ("orderString",      "text", 0, None, None, None),
    ("lightningEffect",  "text", 0, None, None, None),
    ("effectList",       "text", 0, None, None, None),
    ("lightningList",    "text", 0, None, None, None),
    ("upgradeEffect",    "text", 0, None, None, None),
    ("defenseTable",     "text", 0, None, None, None),
    ("attackTable",      "text", 0, None, None, None),

    # файлы
    ("model",            "model_picker", 0, None,          None, None),
    ("icon",             "icon_picker",  0, None,          None, None),
    ("pathingTexture",   "icon_picker",  0, None,          None, None),
    ("texture",          "icon_picker",  0, None,          None, None),
    ("shadowTexture",    "icon_picker",  0, None,          None, None),
    ("shadowImage",      "icon_picker",  0, None,          None, None),
    ("uberSplat",        "icon_picker",  0, None,          None, None),
    ("modelList",        "model_picker", 0, None,          None, "multi->text"),

    # object picker
    ("unitCode",         "object_picker", 0, "unit",        None, None),
    ("unitList",         "object_picker", 1, "unit",        None, None),
    ("abilCode",         "object_picker", 0, "ability",     None, None),
    ("abilityList",      "object_picker", 1, "ability",     None, None),
    ("heroAbilityList",  "object_picker", 1, "ability",     None, "hero first"),
    ("upgradeCode",      "object_picker", 0, "upgrade",     None, None),
    ("upgradeList",      "object_picker", 1, "upgrade",     None, None),
    ("buffList",         "object_picker", 1, "buff",        None, None),
    ("itemList",         "object_picker", 1, "item",        None, None),
    ("techList",         "object_picker", 1, "unit,upgrade,ability,item", None, "mixed"),

    # списки чисел
    ("intList",          "int_list",     1, None, None, None),
    ("unrealList",       "real_list",    1, None, None, None),

    # dropdown
    ("attackType",       "dropdown", 0, None, "fixed", None),
    ("armorType",        "dropdown", 0, None, "fixed", None),
    ("defenseType",      "dropdown", 0, None, "fixed", None),
    ("weaponType",       "dropdown", 0, None, "fixed", None),
    ("moveType",         "dropdown", 0, None, "fixed", None),
    ("regenType",        "dropdown", 0, None, "fixed", None),
    ("deathType",        "dropdown", 0, None, "fixed", None),
    ("versionFlags",     "dropdown", 0, None, "fixed", None),
    ("teamColor",        "dropdown", 0, None, "fixed", None),
    ("unitRace",         "dropdown", 0, None, "fixed", None),
    ("unitClass",        "flags",    1, None, "fixed", None),
    ("targetList",       "flags",    1, None, "fixed", None),
    ("tilesetList",      "flags",    1, None, "fixed", None),
    # из данных
    ("channelType",      "dropdown", 0, None, "slk_distinct", None),
    ("doodadCategory",   "dropdown", 0, None, "slk_distinct", None),
    ("destructableCategory", "dropdown", 0, None, "slk_distinct", None),
    ("itemClass",        "dropdown", 0, None, "slk_distinct", None),
    ("spellDetail",      "dropdown", 0, None, "slk_distinct", None),
    ("upgradeClass",     "dropdown", 0, None, "slk_distinct", None),
    ("detectionType",    "dropdown", 0, None, "slk_distinct", None),
    ("attributeType",    "dropdown", 0, None, "slk_distinct", None),

    # int-битмаски (текст)
    ("morphFlags",         "text", 0, None, None, None),
    ("stackFlags",         "text", 0, None, None, None),
    ("interactionFlags",   "text", 0, None, None, None),
    ("fullFlags",          "text", 0, None, None, None),
    ("silenceFlags",       "text", 0, None, None, None),
    ("pickFlags",          "text", 0, None, None, None),
    ("channelFlags",       "text", 0, None, None, None),
    ("attackBits",         "text", 0, None, None, None),
    ("pathingListPrevent", "text", 0, None, None, None),
    ("pathingListRequire", "text", 0, None, None, None),
    ("defenseTypeInt",     "int_spin", 0, None, None, "int32"),
]


# ═══════════════════════════════════════════════════════════
#  Жёсткая привязка конкретных id_code к типу
#  (на случай, если в WC3-SLK type_id указывает не на тот тип,
#   или поле вообще без type_id)
# ═══════════════════════════════════════════════════════════

FIELD_FIXED_OVERRIDES: dict[tuple[str, str], str] = {
    # Unit
    ("unit", "udea"): "deathType",
    ("unit", "ua1t"): "attackType",
    ("unit", "ua2t"): "attackType",
    ("unit", "ua1w"): "weaponType",
    ("unit", "ua2w"): "weaponType",
    ("unit", "umvt"): "moveType",
    ("unit", "urac"): "unitRace",
    ("unit", "utyp"): "unitClass",
    ("unit", "utcc"): "targetList",
    ("unit", "utco"): "targetList",
    ("unit", "utar"): "targetList",
    ("unit", "utaa"): "targetList",
    ("unit", "uabi"): "unitList",   # (по желанию)
    # Ability
    ("ability", "arac"): "unitRace",
    ("ability", "atp1"): "attackType",  # не всегда, но безопасно
    # Upgrade
    ("upgrade", "grac"): "unitRace",
    # Buff
    ("buff", "frac"): "unitRace",
}


# ═══════════════════════════════════════════════════════════
#  FIXED_CHOICES — с русскими названиями
# ═══════════════════════════════════════════════════════════

FIXED_CHOICES: dict[str, list[tuple[str, str]]] = {
    "doodadCategory": [(key, value[0]) for key, value in OBJECT_CATEGORIES["doodad"].items()],
    "destructableCategory": [(key, value[0]) for key, value in OBJECT_CATEGORIES["destructable"].items()],
    "deathType": [
        ("0", "Можно оживить, разлагается"),
        ("1", "Можно оживить, не разлагается"),
        ("2", "Нельзя оживить, разлагается"),
        ("3", "Нельзя оживить, не разлагается"),
    ],
    "versionFlags": [
        ("1", "RoC (Reign of Chaos)"),
        ("2", "TFT (The Frozen Throne)"),
        ("3", "RoC + TFT"),
    ],
    "teamColor": [
        ("0", "Игрок 1 (Красный)"),
        ("1", "Игрок 2 (Синий)"),
        ("2", "Игрок 3 (Бирюзовый)"),
        ("3", "Игрок 4 (Фиолетовый)"),
        ("4", "Игрок 5 (Жёлтый)"),
        ("5", "Игрок 6 (Оранжевый)"),
        ("6", "Игрок 7 (Зелёный)"),
        ("7", "Игрок 8 (Розовый)"),
        ("8", "Игрок 9 (Серый)"),
        ("9", "Игрок 10 (Голубой)"),
        ("10", "Игрок 11 (Тёмно-зелёный)"),
        ("11", "Игрок 12 (Коричневый)"),
        ("12", "Нейтральный враждебный"),
        ("13", "Нейтральный мирный"),
    ],
    "regenType": [
        ("none", "Нет"),
        ("always", "Всегда"),
        ("blight", "Заражение"),
        ("day", "День"),
        ("night", "Ночь"),
    ],
    "attackType": [
        ("unknown", "Неизвестно"),
        ("normal", "Обычный"),
        ("pierce", "Колющий"),
        ("siege", "Осадный"),
        ("spells", "Магия"),
        ("chaos", "Хаос"),
        ("magic", "Магический"),
        ("hero", "Герой"),
    ],
    "armorType": [
        ("normal", "Обычная"),
        ("small", "Малая"),
        ("medium", "Средняя"),
        ("large", "Большая"),
        ("fort", "Укреплённая"),
        ("hero", "Героическая"),
        ("divine", "Божественная"),
        ("none", "Нет"),
    ],
    "defenseType": [
        ("normal", "Обычная"),
        ("small", "Малая"),
        ("medium", "Средняя"),
        ("large", "Большая"),
        ("fort", "Укреплённая"),
        ("hero", "Героическая"),
        ("divine", "Божественная"),
        ("none", "Нет"),
    ],
    "weaponType": [
        ("", "Нет"),
        ("normal", "Обычное"),
        ("instant", "Мгновенное"),
        ("artillery", "Артиллерийское"),
        ("aline", "Арт-линия"),
        ("missile", "Снаряд"),
        ("msplash", "Снаряд-сплэш"),
        ("mbounce", "Снаряд-отскок"),
        ("mline", "Снаряд-линия"),
    ],
    "moveType": [
        ("", "Нет"),
        ("foot", "Пеший"),
        ("horse", "Конный"),
        ("fly", "Летающий"),
        ("hover", "Парящий"),
        ("float", "Плавающий"),
        ("amph", "Амфибия"),
    ],
    "unitRace": [
        ("human", "Люди"),
        ("orc", "Орки"),
        ("undead", "Нежить"),
        ("nightelf", "Ночные эльфы"),
        ("naga", "Нага"),
        ("creeps", "Крипы"),
        ("critters", "Животные"),
        ("demon", "Демоны"),
        ("other", "Другое"),
    ],
    "unitClass": [
        ("ancient", "Древний"),
        ("giant", "Гигант"),
        ("mechanical", "Механический"),
        ("neutral", "Нейтральный"),
        ("peon", "Рабочий"),
        ("sapper", "Подрывник"),
        ("standon", "Стоящий"),
        ("summoned", "Призванный"),
        ("tauren", "Таурен"),
        ("townhall", "Ратуша"),
        ("tree", "Дерево"),
        ("undead", "Нежить"),
        ("ward", "Вард"),
    ],
    "tilesetList": [
        ("A", "Ashenvale"), ("B", "Barrens"), ("C", "Felwood"),
        ("D", "Dungeon"), ("F", "Lordaeron Fall"), ("G", "Underground"),
        ("I", "Icecrown"), ("J", "Dalaran Ruins"), ("K", "Black Citadel"),
        ("L", "Lordaeron Summer"), ("N", "Northrend"), ("Q", "Village"),
        ("V", "Village Fall"), ("W", "Lordaeron Winter"),
        ("X", "Dalaran"), ("Z", "Sunken Ruins"),
    ],
    "targetList": [
        ("air", "Воздух"), ("enemies", "Враги"),
        ("nonancient", "Не-древние"), ("self", "Себя"),
        ("alive", "Живые"), ("friend", "Друзья"),
        ("none", "Нет"), ("structure", "Строения"),
        ("allies", "Союзники"), ("ground", "Земля"),
        ("nonhero", "Не-герои"), ("terrain", "Ландшафт"),
        ("ancient", "Древние"), ("hero", "Герои"),
        ("nonsapper", "Не-подрывники"), ("tree", "Деревья"),
        ("bridge", "Мосты"), ("invulnerable", "Неуязвимые"),
        ("notself", "Не себя"), ("vulnerable", "Уязвимые"),
        ("dead", "Мёртвые"), ("item", "Предметы"),
        ("organic", "Органика"), ("wall", "Стены"),
        ("debris", "Обломки"), ("mechanical", "Механизмы"),
        ("player", "Игрок"), ("ward", "Варды"),
        ("decoration", "Декорации"), ("neutral", "Нейтральные"),
        ("sapper", "Подрывники"),
    ],
}


# ═══════════════════════════════════════════════════════════
#  Заполнение
# ═══════════════════════════════════════════════════════════

def fill_editor_spec(db: sqlite3.Connection) -> int:
    db.execute("DELETE FROM editor_spec")
    n = 0
    for tc, kind, multi, ref, mode, notes in EDITOR_SPECS:
        db.execute(
            "INSERT OR REPLACE INTO editor_spec "
            "(type_code, editor_kind, multi_value, value_sep, "
            " ref_kind, choices_mode, notes) "
            "VALUES (?,?,?,?,?,?,?)",
            (tc, kind, int(multi), ",", ref, mode, notes),
        )
        n += 1
    return n


def _metadata_fields_for_type(db: sqlite3.Connection,
                              type_code: str
                              ) -> list[tuple[str, str, str]]:
    try:
        return db.execute("""
            SELECT DISTINCT m.origin, m.id_code, m.field
            FROM metadata m
            JOIN type t ON t.id = m.type_id
            WHERE t.code = ?
        """, (type_code,)).fetchall()
    except sqlite3.Error:
        return []


def fill_fixed_choices(db: sqlite3.Connection) -> int:
    n = 0

    # 1) по metadata.type_id
    for type_code, items in FIXED_CHOICES.items():
        for kind, field_id, _ in _metadata_fields_for_type(db, type_code):
            for i, (val, lbl) in enumerate(items):
                try:
                    db.execute(
                        "INSERT OR IGNORE INTO field_choice "
                        "(kind, field_id, value, label, sort_order, source) "
                        "VALUES (?,?,?,?,?, 'fixed')",
                        (kind, field_id, val, lbl, i),
                    )
                    n += 1
                except sqlite3.Error:
                    pass

    # 2) по FIELD_FIXED_OVERRIDES (для полей, где type_id мог быть не тот)
    for (kind, id_code), type_code in FIELD_FIXED_OVERRIDES.items():
        items = FIXED_CHOICES.get(type_code)
        if not items:
            continue
        # Проверим, есть ли вообще такое поле
        try:
            exists = db.execute(
                "SELECT 1 FROM metadata WHERE origin=? AND id_code=? LIMIT 1",
                (kind, id_code)).fetchone()
        except sqlite3.Error:
            exists = None
        if not exists:
            continue
        for i, (val, lbl) in enumerate(items):
            try:
                db.execute(
                    "INSERT OR IGNORE INTO field_choice "
                    "(kind, field_id, value, label, sort_order, source) "
                    "VALUES (?,?,?,?,?, 'fixed_override')",
                    (kind, id_code, val, lbl, i),
                )
                n += 1
            except sqlite3.Error:
                pass

    return n


def fill_slk_distinct(db: sqlite3.Connection) -> int:
    try:
        specs = db.execute("""
            SELECT DISTINCT m.origin, m.id_code, m.field, t.code
            FROM metadata m
            JOIN type t ON t.id = m.type_id
            JOIN editor_spec es ON es.type_code = t.code
            WHERE es.choices_mode = 'slk_distinct'
        """).fetchall()
    except sqlite3.Error:
        return 0

    n = 0
    for kind, field_id, slk_field, _type_code in specs:
        if not slk_field:
            continue
        try:
            cols = {r[1].lower(): r[1] for r in db.execute(
                f'PRAGMA table_info("{kind}")').fetchall()}
        except sqlite3.Error:
            continue
        actual = cols.get(slk_field.lower())
        if not actual:
            continue
        try:
            rows = db.execute(
                f'SELECT DISTINCT "{actual}" FROM "{kind}" '
                f'WHERE "{actual}" IS NOT NULL AND "{actual}" <> \'\''
            ).fetchall()
        except sqlite3.Error:
            continue
        vals = sorted({str(r[0]).strip() for r in rows
                       if r[0] and str(r[0]).strip()})
        for i, v in enumerate(vals):
            label = _loc(v)  # ← ЛОКАЛИЗАЦИЯ
            try:
                db.execute(
                    "INSERT OR IGNORE INTO field_choice "
                    "(kind, field_id, value, label, sort_order, source) "
                    "VALUES (?,?,?,?,?, 'slk_distinct')",
                    (kind, field_id, v, label, i),
                )
                n += 1
            except sqlite3.Error:
                pass
    return n


def main(db_path: str = DB_PATH) -> None:
    p = Path(db_path)
    if not p.is_file():
        print(f"[!] DB не найдена: {p}")
        return
    db = sqlite3.connect(str(p))
    db.execute("PRAGMA foreign_keys = ON")
    try:
        # These rows are derived from metadata and the rebuilt SLK tables.
        # Remove prior generated rows before refilling so choices removed by
        # a game-data update do not linger in wc3_metadata.db.
        db.execute("DELETE FROM field_choice WHERE source IN "
                   "('fixed', 'fixed_override', 'slk_distinct')")
        n_spec = fill_editor_spec(db)
        db.commit()
        n_fix = fill_fixed_choices(db)
        db.commit()
        n_skl = fill_slk_distinct(db)
        db.commit()
        total_choice = db.execute(
            "SELECT COUNT(*) FROM field_choice").fetchone()[0]
        print(f"[editor_spec] {n_spec} записей")
        print(f"[field_choice] fixed={n_fix}, slk_distinct={n_skl}, "
              f"всего={total_choice}")

        # Диагностика
        print("\n[DIAG] проверка ключевых полей:")
        for kind, fid in [("unit", "udea"), ("unit", "ua1t"),
                          ("unit", "ua1w"), ("unit", "urac"),
                          ("unit", "umvt")]:
            rows = db.execute(
                "SELECT COUNT(*) FROM field_choice WHERE kind=? AND field_id=?",
                (kind, fid)).fetchone()
            print(f"  {kind}/{fid}: {rows[0]} вариантов")
    finally:
        db.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DB_PATH)
    a = ap.parse_args()
    main(a.db)
