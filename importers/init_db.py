# init_db.py
"""
init_db.py — схема и миграция БД wc3_metadata.db.

Версия схемы:
  v3: удалена map_string; TRIGSTR_* резолвится при импорте.
  v4: map_object получила folder_path, created_at, updated_at;
      добавлена map_folder (пустые виртуальные папки).
  v5: добавлены field_choice (варианты значений полей)
      и editor_spec (как рисовать редактор по type_code).
  v6: добавлены map_notes (заметки к карте)
      и cleanup_whitelist (белый список очистки мусора).
  v7: добавлен справочник effect_field_metadata из MPQ игры.
"""
import argparse
import sqlite3

DB_PATH = "wc3_metadata.db"
RESET = True
SCHEMA_VERSION = 7

CATEGORIES = [
    ("data", "Данные"), ("art", "Графика"), ("sound", "Звук"),
    ("stats", "Характеристики"), ("combat", "Бой"),
    ("tech", "Дерево технологий"), ("text", "Текст"),
    ("movement", "Движение"), ("pathing", "Проходимость"),
    ("faction", "Фракция"), ("editor", "Редактор"),
]

TYPES = [
    ("abilCode", "Способность"), ("attackBits", "Биты атаки"),
    ("bool", "Логическое (0/1)"), ("channelType", "Тип канала"),
    ("char", "Символ"), ("deathType", "Тип смерти"),
    ("destructableCode", "Разрушаемый объект"), ("difficulty", "Сложность"),
    ("int", "Целое число"), ("itemCode", "Предмет"),
    ("leaderBoard", "Таблица лидеров"), ("real", "Вещественное число"),
    ("string", "Строка"), ("stringList", "Список строк"),
    ("teamColor", "Цвет команды"), ("unitCode", "Юнит"),
    ("unitList", "Список юнитов"), ("unreal", "Неотрицательное вещественное"),
    ("upgradeCode", "Улучшение"), ("version", "Версия"),
    ("versionFlags", "Флаги версии"),
    ("model", "model"), ("icon", "icon"),
    ("unitClass", "unitClass"), ("techList", "techList"),
    ("regenType", "regenType"), ("targetList", "targetList"),
    ("attackType", "attackType"), ("weaponType", "weaponType"),
    ("moveType", "moveType"), ("defenseType", "defenseType"),
    ("pathingTexture", "pathingTexture"), ("upgradeList", "upgradeList"),
    ("attributeType", "attributeType"), ("abilityList", "abilityList"),
    ("heroAbilityList", "heroAbilityList"), ("itemList", "itemList"),
    ("doodadCategory", "doodadCategory"), ("tilesetList", "tilesetList"),
    ("soundLabel", "soundLabel"), ("unitRace", "unitRace"),
    ("modelList", "modelList"), ("intList", "intList"),
    ("orderString", "orderString"), ("morphFlags", "morphFlags"),
    ("detectionType", "detectionType"), ("stackFlags", "stackFlags"),
    ("interactionFlags", "interactionFlags"), ("fullFlags", "fullFlags"),
    ("silenceFlags", "silenceFlags"), ("pickFlags", "pickFlags"),
    ("channelFlags", "channelFlags"),
    ("destructableCategory", "destructableCategory"),
    ("texture", "texture"), ("armorType", "armorType"),
    ("shadowTexture", "shadowTexture"), ("defenseTable", "defenseTable"),
    ("unrealList", "unrealList"), ("attackTable", "attackTable"),
    ("itemClass", "itemClass"),
    ("pathingListPrevent", "pathingListPrevent"),
    ("pathingListRequire", "pathingListRequire"),
    ("aiBuffer", "aiBuffer"), ("uberSplat", "uberSplat"),
    ("shadowImage", "shadowImage"), ("unitSound", "unitSound"),
    ("combatSound", "combatSound"), ("upgradeClass", "upgradeClass"),
    ("upgradeEffect", "upgradeEffect"),
    ("lightningEffect", "lightningEffect"), ("spellDetail", "spellDetail"),
    ("lightningList", "lightningList"), ("buffList", "buffList"),
    ("effectList", "effectList"), ("defenseTypeInt", "defenseTypeInt"),
]


SCHEMA = r"""
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS category (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS type (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS metadata (
    pk                INTEGER PRIMARY KEY AUTOINCREMENT,
    origin            TEXT NOT NULL,
    origin_file       TEXT NOT NULL,
    id_code           TEXT NOT NULL,
    field             TEXT NOT NULL,
    slk               TEXT,
    section           TEXT,
    sort              TEXT,
    display_name      TEXT,
    display_name_raw  TEXT,
    category_id       INTEGER REFERENCES category(id),
    type_id           INTEGER REFERENCES type(id),
    index_val         INTEGER,
    string_ext        INTEGER,
    min_val           REAL,
    max_val_raw       TEXT,
    max_val           REAL,
    data              INTEGER,
    repeat_val        INTEGER,
    append_index      INTEGER,
    effect_index      INTEGER,
    can_be_empty      INTEGER,
    case_sens         INTEGER,
    force_non_neg     INTEGER,
    in_beta           INTEGER,
    use_building      INTEGER,
    use_creep         INTEGER,
    use_hero          INTEGER,
    use_item          INTEGER,
    use_unit          INTEGER,
    version           INTEGER,
    change_flags      TEXT,
    effect_type       TEXT,
    import_type       TEXT,
    not_specific      TEXT,
    use_specific      TEXT
);

CREATE INDEX IF NOT EXISTS idx_meta_origin  ON metadata(origin);
CREATE INDEX IF NOT EXISTS idx_meta_id_code ON metadata(id_code);
CREATE INDEX IF NOT EXISTS idx_meta_field   ON metadata(field);
CREATE INDEX IF NOT EXISTS idx_meta_cat     ON metadata(category_id);
CREATE INDEX IF NOT EXISTS idx_meta_type    ON metadata(type_id);
CREATE INDEX IF NOT EXISTS idx_meta_import  ON metadata(import_type);

CREATE TABLE IF NOT EXISTS effect_field_metadata (
    effect_code TEXT NOT NULL,
    effect_id TEXT NOT NULL,
    data_type TEXT NOT NULL,
    comment TEXT,
    display_name TEXT,
    type_code TEXT,
    min_val REAL,
    max_val REAL,
    force_non_neg INTEGER,
    version INTEGER,
    string_ext INTEGER,
    case_sens INTEGER,
    can_be_empty INTEGER,
    import_type TEXT,
    origin_file TEXT,
    origin_mpq TEXT,
    raw_json TEXT,
    PRIMARY KEY (effect_code, data_type)
);

CREATE VIEW IF NOT EXISTS metadata_full AS
SELECT m.*,
       c.code AS category_code, c.name AS category_name,
       t.code AS type_code,     t.name AS type_name
FROM metadata m
LEFT JOIN category c ON c.id = m.category_id
LEFT JOIN type     t ON t.id = m.type_id;

CREATE TABLE IF NOT EXISTS map_info (
    pk                        INTEGER PRIMARY KEY CHECK (pk = 1),
    imported_at               TEXT DEFAULT (datetime('now')),
    exported_at               TEXT,
    format_version            INTEGER,
    saves                     INTEGER,
    editor_version            INTEGER,
    game_major                INTEGER,
    game_minor                INTEGER,
    game_patch                INTEGER,
    game_build                INTEGER,
    name                      TEXT,
    author                    TEXT,
    description               TEXT,
    recommended_players       TEXT,
    camera_bounds             TEXT,
    unplayable                TEXT,
    width                     INTEGER,
    height                    INTEGER,
    flags                     INTEGER,
    tileset                   TEXT,
    loading_screen_background INTEGER,
    loading_screen_path       TEXT,
    loading_screen_text       TEXT,
    loading_screen_title      TEXT,
    loading_screen_subtitle   TEXT,
    game_data_set             INTEGER,
    prologue_path             TEXT,
    prologue_text             TEXT,
    prologue_title            TEXT,
    prologue_subtitle         TEXT,
    fog                       TEXT,
    weather                   TEXT,
    sound_environment         TEXT,
    light_environment         TEXT,
    water_tint                TEXT,
    script_language           INTEGER,
    supported_modes           INTEGER,
    game_data_version         INTEGER
);

CREATE TABLE IF NOT EXISTS map_player (
    pk            INTEGER PRIMARY KEY AUTOINCREMENT,
    player_index  INTEGER NOT NULL UNIQUE,
    internal      INTEGER,
    player_type   INTEGER,
    race          INTEGER,
    fixed_start   INTEGER,
    name          TEXT,
    start_x       REAL,
    start_y       REAL,
    ally_low      INTEGER,
    ally_high     INTEGER,
    enemy_low     INTEGER,
    enemy_high    INTEGER
);

CREATE TABLE IF NOT EXISTS map_force (
    pk           INTEGER PRIMARY KEY AUTOINCREMENT,
    force_index  INTEGER NOT NULL UNIQUE,
    flags        INTEGER,
    player_mask  INTEGER,
    name         TEXT
);

CREATE TABLE IF NOT EXISTS map_upgrade (
    pk           INTEGER PRIMARY KEY AUTOINCREMENT,
    player_mask  INTEGER,
    id           TEXT,
    level        INTEGER,
    available    INTEGER
);

CREATE TABLE IF NOT EXISTS map_tech (
    pk           INTEGER PRIMARY KEY AUTOINCREMENT,
    player_mask  INTEGER,
    id           TEXT
);

CREATE TABLE IF NOT EXISTS map_random_table (
    pk            INTEGER PRIMARY KEY AUTOINCREMENT,
    kind          TEXT NOT NULL CHECK (kind IN ('unit','item')),
    table_number  INTEGER,
    name          TEXT
);

CREATE TABLE IF NOT EXISTS map_random_position (
    pk                INTEGER PRIMARY KEY AUTOINCREMENT,
    table_pk          INTEGER NOT NULL REFERENCES map_random_table(pk) ON DELETE CASCADE,
    position_number   INTEGER
);

CREATE TABLE IF NOT EXISTS map_object (
    pk          INTEGER PRIMARY KEY AUTOINCREMENT,
    kind        TEXT    NOT NULL,
    object_id   TEXT    NOT NULL,
    origin_id   TEXT,
    is_custom   INTEGER NOT NULL DEFAULT 0,
    folder_path TEXT,
    created_at  TEXT DEFAULT (datetime('now')),
    updated_at  TEXT DEFAULT (datetime('now')),
    UNIQUE (kind, object_id, is_custom)
);
CREATE INDEX IF NOT EXISTS idx_mo_kind    ON map_object(kind);
CREATE INDEX IF NOT EXISTS idx_mo_origin  ON map_object(kind, origin_id);
CREATE INDEX IF NOT EXISTS idx_mo_folder  ON map_object(kind, folder_path);

CREATE TABLE IF NOT EXISTS map_object_field (
    pk          INTEGER PRIMARY KEY AUTOINCREMENT,
    object_pk   INTEGER NOT NULL REFERENCES map_object(pk) ON DELETE CASCADE,
    field_id    TEXT    NOT NULL,
    value_type  INTEGER NOT NULL,
    level       INTEGER NOT NULL DEFAULT 1,
    pointer     INTEGER NOT NULL DEFAULT 0,
    value_int   INTEGER,
    value_real  REAL,
    value_text  TEXT,
    field_flags INTEGER NOT NULL DEFAULT 0,
    ord         INTEGER NOT NULL DEFAULT 0,
    UNIQUE (object_pk, field_id, level, pointer, ord)
);
CREATE INDEX IF NOT EXISTS idx_mof_obj   ON map_object_field(object_pk);
CREATE INDEX IF NOT EXISTS idx_mof_field ON map_object_field(field_id);

CREATE TABLE IF NOT EXISTS map_folder (
    pk          INTEGER PRIMARY KEY AUTOINCREMENT,
    kind        TEXT    NOT NULL,
    path        TEXT    NOT NULL,
    created_at  TEXT DEFAULT (datetime('now')),
    UNIQUE (kind, path)
);
CREATE INDEX IF NOT EXISTS idx_mf_kind ON map_folder(kind);

CREATE TABLE IF NOT EXISTS map_config (
    key   TEXT PRIMARY KEY,
    value TEXT
);

-- v5: варианты значений полей (read-only справочник, заполняется fill_choices.py)
CREATE TABLE IF NOT EXISTS field_choice (
    pk          INTEGER PRIMARY KEY AUTOINCREMENT,
    kind        TEXT    NOT NULL,
    field_id    TEXT    NOT NULL,
    value       TEXT    NOT NULL,
    label       TEXT    NOT NULL,
    sort_order  INTEGER DEFAULT 0,
    source      TEXT,
    UNIQUE (kind, field_id, value)
);
CREATE INDEX IF NOT EXISTS idx_fc_lookup ON field_choice(kind, field_id);
CREATE INDEX IF NOT EXISTS idx_fc_source ON field_choice(source);

-- v5: как рисовать редактор для type_code
CREATE TABLE IF NOT EXISTS editor_spec (
    type_code     TEXT PRIMARY KEY,
    editor_kind   TEXT NOT NULL,
    multi_value   INTEGER NOT NULL DEFAULT 0,
    value_sep     TEXT DEFAULT ',',
    ref_kind      TEXT,
    choices_mode  TEXT,
    notes         TEXT
);

-- v6: заметки к карте (одна запись на карту)
CREATE TABLE IF NOT EXISTS map_notes (
    pk          INTEGER PRIMARY KEY CHECK (pk = 1),
    content     TEXT,
    updated_at  TEXT DEFAULT (datetime('now'))
);

-- v6: белый список очистки мусора
CREATE TABLE IF NOT EXISTS cleanup_whitelist (
    pk          INTEGER PRIMARY KEY AUTOINCREMENT,
    path        TEXT NOT NULL UNIQUE,
    added_at    TEXT DEFAULT (datetime('now')),
    note        TEXT
);

CREATE VIEW IF NOT EXISTS map_object_full AS
SELECT o.pk AS object_pk, o.kind, o.object_id, o.origin_id, o.is_custom,
       o.folder_path, o.created_at, o.updated_at,
       f.field_id, f.value_type, f.level, f.pointer,
       f.value_int, f.value_real, f.value_text, f.field_flags, f.ord,
       m.display_name, m.field AS meta_field,
       c.code AS category_code, t.code AS type_code
FROM map_object o
LEFT JOIN map_object_field f ON f.object_pk = o.pk
LEFT JOIN metadata m ON m.origin = o.kind AND m.id_code = f.field_id
LEFT JOIN category c ON c.id = m.category_id
LEFT JOIN type     t ON t.id = m.type_id;
"""


TRIGGERS = r"""
CREATE TRIGGER IF NOT EXISTS trg_mo_field_ins
AFTER INSERT ON map_object_field
BEGIN
    UPDATE map_object SET updated_at = datetime('now') WHERE pk = NEW.object_pk;
END;
CREATE TRIGGER IF NOT EXISTS trg_mo_field_upd
AFTER UPDATE ON map_object_field
BEGIN
    UPDATE map_object SET updated_at = datetime('now') WHERE pk = NEW.object_pk;
END;
CREATE TRIGGER IF NOT EXISTS trg_mo_field_del
AFTER DELETE ON map_object_field
BEGIN
    UPDATE map_object SET updated_at = datetime('now') WHERE pk = OLD.object_pk;
END;
"""


DROP_SQL = """
DROP VIEW  IF EXISTS map_object_full;
DROP VIEW  IF EXISTS metadata_full;
DROP TRIGGER IF EXISTS trg_mo_field_ins;
DROP TRIGGER IF EXISTS trg_mo_field_upd;
DROP TRIGGER IF EXISTS trg_mo_field_del;
DROP TABLE IF EXISTS field_choice;
DROP TABLE IF EXISTS editor_spec;
DROP TABLE IF EXISTS map_notes;
DROP TABLE IF EXISTS cleanup_whitelist;
DROP TABLE IF EXISTS map_folder;
DROP TABLE IF EXISTS map_object_field;
DROP TABLE IF EXISTS map_object;
DROP TABLE IF EXISTS map_string;
DROP TABLE IF EXISTS map_random_position;
DROP TABLE IF EXISTS map_random_table;
DROP TABLE IF EXISTS map_tech;
DROP TABLE IF EXISTS map_upgrade;
DROP TABLE IF EXISTS map_force;
DROP TABLE IF EXISTS map_player;
DROP TABLE IF EXISTS map_info;
DROP TABLE IF EXISTS map_config;
DROP TABLE IF EXISTS metadata;
DROP TABLE IF EXISTS effect_field_metadata;
DROP TABLE IF EXISTS category;
DROP TABLE IF EXISTS type;
"""


def _ensure_map_folder(db: sqlite3.Connection) -> None:
    db.execute("""
        CREATE TABLE IF NOT EXISTS map_folder (
            pk          INTEGER PRIMARY KEY AUTOINCREMENT,
            kind        TEXT    NOT NULL,
            path        TEXT    NOT NULL,
            created_at  TEXT DEFAULT (datetime('now')),
            UNIQUE (kind, path)
        )
    """)
    db.execute("CREATE INDEX IF NOT EXISTS idx_mf_kind ON map_folder(kind)")


def _migrate_to_v4(db: sqlite3.Connection) -> None:
    mo_cols = {r[1] for r in db.execute("PRAGMA table_info(map_object)")}
    if "folder_path" not in mo_cols:
        db.execute("ALTER TABLE map_object ADD COLUMN folder_path TEXT")
    if "created_at" not in mo_cols:
        db.execute("ALTER TABLE map_object ADD COLUMN created_at TEXT")
    if "updated_at" not in mo_cols:
        db.execute("ALTER TABLE map_object ADD COLUMN updated_at TEXT")
    db.execute("UPDATE map_object SET created_at = datetime('now') "
               "WHERE created_at IS NULL")
    db.execute("UPDATE map_object SET updated_at = datetime('now') "
               "WHERE updated_at IS NULL")
    db.executescript(TRIGGERS)
    _ensure_map_folder(db)


def _migrate_to_v5(db: sqlite3.Connection) -> None:
    db.execute("""
        CREATE TABLE IF NOT EXISTS field_choice (
            pk          INTEGER PRIMARY KEY AUTOINCREMENT,
            kind        TEXT    NOT NULL,
            field_id    TEXT    NOT NULL,
            value       TEXT    NOT NULL,
            label       TEXT    NOT NULL,
            sort_order  INTEGER DEFAULT 0,
            source      TEXT,
            UNIQUE (kind, field_id, value)
        )
    """)
    db.execute("CREATE INDEX IF NOT EXISTS idx_fc_lookup ON field_choice(kind, field_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_fc_source ON field_choice(source)")
    db.execute("""
        CREATE TABLE IF NOT EXISTS editor_spec (
            type_code     TEXT PRIMARY KEY,
            editor_kind   TEXT NOT NULL,
            multi_value   INTEGER NOT NULL DEFAULT 0,
            value_sep     TEXT DEFAULT ',',
            ref_kind      TEXT,
            choices_mode  TEXT,
            notes         TEXT
        )
    """)


def _migrate_to_v6(db: sqlite3.Connection) -> None:
    db.execute("""
        CREATE TABLE IF NOT EXISTS map_notes (
            pk          INTEGER PRIMARY KEY CHECK (pk = 1),
            content     TEXT,
            updated_at  TEXT DEFAULT (datetime('now'))
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS cleanup_whitelist (
            pk          INTEGER PRIMARY KEY AUTOINCREMENT,
            path        TEXT NOT NULL UNIQUE,
            added_at    TEXT DEFAULT (datetime('now')),
            note        TEXT
        )
    """)


def _ensure_metadata_index(db: sqlite3.Connection) -> None:
    db.execute("CREATE INDEX IF NOT EXISTS idx_meta_import ON metadata(import_type)")


def init_db(db_path: str = DB_PATH,
            reset: bool = RESET,
            allow_auto_migrate: bool = True) -> None:
    db = sqlite3.connect(db_path)
    current_version = db.execute("PRAGMA user_version").fetchone()[0]
    has_tables = db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='map_info'"
    ).fetchone() is not None

    if has_tables and current_version < SCHEMA_VERSION:
        if not allow_auto_migrate:
            db.close()
            raise RuntimeError(
                f"Схема устарела: v{current_version} < v{SCHEMA_VERSION}.")
        print(f"[init_db] миграция схемы v{current_version} → v{SCHEMA_VERSION}")
        if current_version < 4:
            _migrate_to_v4(db)
        if current_version < 5:
            _migrate_to_v5(db)
        if current_version < 6:
            _migrate_to_v6(db)
        db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        reset = False

    if reset or not has_tables:
        db.executescript(DROP_SQL)
        db.executescript(SCHEMA)
        db.executescript(TRIGGERS)

    _ensure_map_folder(db)
    _migrate_to_v5(db)
    _migrate_to_v6(db)

    for code, name in CATEGORIES:
        db.execute("INSERT OR IGNORE INTO category(code,name) VALUES (?,?)",
                   (code, name))
    for code, name in TYPES:
        db.execute("INSERT OR IGNORE INTO type(code,name) VALUES (?,?)",
                   (code, name))

    _ensure_metadata_index(db)
    db.execute("""CREATE TABLE IF NOT EXISTS effect_field_metadata (
        effect_code TEXT NOT NULL, effect_id TEXT NOT NULL,
        data_type TEXT NOT NULL, comment TEXT, display_name TEXT,
        type_code TEXT, min_val REAL, max_val REAL, force_non_neg INTEGER,
        version INTEGER, string_ext INTEGER, case_sens INTEGER,
        can_be_empty INTEGER, import_type TEXT, origin_file TEXT,
        origin_mpq TEXT, raw_json TEXT,
        PRIMARY KEY (effect_code, data_type))""")
    db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    db.commit()

    n_cat = db.execute("SELECT COUNT(*) FROM category").fetchone()[0]
    n_type = db.execute("SELECT COUNT(*) FROM type").fetchone()[0]
    db.close()
    print(f"Готово: {db_path}  (schema v{SCHEMA_VERSION})")
    print(f"  category: {n_cat}")
    print(f"  type    : {n_type}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DB_PATH)
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--no-reset", action="store_true")
    a = ap.parse_args()
    reset = True if a.reset else (False if a.no_reset else RESET)
    init_db(a.db, reset)
