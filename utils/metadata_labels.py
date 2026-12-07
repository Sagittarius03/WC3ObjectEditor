"""Fallback labels for field names absent from the World Editor strings."""

BUFF_LABELS = {
    "fnam": "Название в редакторе",
    "fnsf": "Суффикс редактора",
    "ftip": "Название эффекта",
    "fube": "Описание эффекта",
    "feff": "Является эффектом",
    "frac": "Раса",
    "fart": "Иконка эффекта",
    "ftat": "Модели цели",
    "fsat": "Дополнительные модели",
    "feat": "Модели эффекта",
    "flig": "Эффект молнии",
    "fmat": "Модели снаряда",
    "fmsp": "Скорость снаряда",
    "fmac": "Дуга полёта снаряда",
    "fmho": "Самонаводящийся снаряд",
    "ftac": "Число точек крепления на цели",
    "fta0": "Точка крепления на цели",
    **{f"fta{i}": f"Точка крепления на цели {i + 1}" for i in range(1, 6)},
    "feft": "Точка крепления эффекта",
    "fspt": "Точка крепления дополнительной модели",
    "fefs": "Звук эффекта",
    "fefl": "Зацикленный звук эффекта",
    "fspd": "Детализация эффекта",
}

# WorldEditData.txt, [DoodadCategories] and [DestructibleCategories].
OBJECT_CATEGORIES = {
    "doodad": {
        "C": ("Скалы", "Cliff"), "E": ("Окружение", "Environment"),
        "O": ("Предметы", "Prop"), "S": ("Сооружения", "Structures"),
        "W": ("Вода", "Water"), "Z": ("Кинематографические", "Cinematic"),
    },
    "destructable": {
        "B": ("Мосты", "Bridge"), "D": ("Разрушаемые объекты", "Destructible"),
        "P": ("Проходимость", "Destructible"),
    },
}

OBJECT_NAMES = {
    "WESTRING_DOOD_LCC0": "Пещера в скале",
    "WESTRING_DOOD_LCC2": "Пещера в скале (вариант 2)",
    "WESTRING_DOOD_XOKT": "Королевский трон",
    "WESTRING_DOOD_XOK1": "Королевский трон (45°)",
    "WESTRING_DOOD_XOK2": "Королевский трон (135°)",
    "WESTRING_DEST_VOLCANO": "Вулкан",
}

OBJECT_PROFILE_NAMES = {
    ("buff", "BOwd"): "Сторожевая змея",
    ("ability", "Srtt"): "Модернизация танка",
    ("ability", "Stpm"): "Управление танком (мортира)",
    ("ability", "Stpr"): "Управление танком (стрелок)",
}


def object_name(value):
    value = str(value or "").strip()
    if value.upper().startswith("WESTRING_"):
        return OBJECT_NAMES.get(value.upper(), "")
    return value if value not in ("_", "-") else ""


def object_category(origin, value):
    return OBJECT_CATEGORIES.get(origin, {}).get(str(value or "").strip().upper())


def field_allows_empty(origin, field_id, source_value):
    return (origin == "unit" and field_id == "uani") or bool(source_value)


def field_label(origin, field_id, name, field, data=None):
    if origin in OBJECT_CATEGORIES:
        spatial = {
            "maxpitch": "Максимальный угол тангажа (градусы)",
            "maxroll": "Максимальный угол крена (градусы)",
            "ignoremodelclick": "Игнорировать щелчок по модели",
        }
        if field and field.casefold() in spatial:
            return spatial[field.casefold()]
    if name and not name.upper().startswith("WESTRING_"):
        return name
    if origin == "buff" and field_id in BUFF_LABELS:
        return BUFF_LABELS[field_id]
    if origin == "ability" and field == "Data" and isinstance(data, int) and 1 <= data <= 26:
        return f"Данные {chr(64 + data)}"
    return field or field_id


def is_model_field(type_code, import_type):
    return ((import_type or "").casefold() == "model"
            or (type_code or "").casefold() in {"model", "modellist"})
