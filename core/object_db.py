# object_db.py
"""
object_db.py — работа с объектами карты.
...
"""
from __future__ import annotations
import os
import re
import json
import math
import sqlite3
from dataclasses import dataclass, replace
from pathlib import Path
from utils.metadata_labels import (
    OBJECT_PROFILE_NAMES, field_label, is_model_field,
    object_category, object_name,
)

VERBOSE = os.environ.get("MPQ_VERBOSE") == "1"

EDITABLE_KINDS = ["unit", "item", "destructable", "doodad",
                  "ability", "buff", "upgrade"]

LEVELED_KINDS = {"ability", "doodad", "upgrade"}

KIND_LABELS = {
    "unit": "Юнит", "item": "Предмет", "destructable": "Разрушаемый",
    "doodad": "Декорация", "ability": "Способность", "buff": "Эффект",
    "upgrade": "Улучшение",
}

NAME_FIELDS = {
    "unit": ["unam", "Name"], "item": ["unam", "iName", "Name"],
    "destructable": ["bnam", "Name"], "doodad": ["dnam", "Name"],
    "ability": ["anam", "Name"], "buff": ["ftip", "fnam", "Name"],
    "upgrade": ["gnam", "Name"],
}

ICON_FIELDS = {
    "unit": ["uico", "iico", "Art"], "item": ["iico", "Art"],
    "destructable": ["bico", "Art"], "doodad": ["dico", "Art"],
    "ability": ["aart", "Art"], "buff": ["fart", "Art"],
    "upgrade": ["gar1", "Art"],
}

SUFFIX_FIELDS = {
    "unit": ["unsf", "EditorSuffix"], "item": ["unsf", "isuf", "EditorSuffix"],
    "destructable": ["bsuf", "EditorSuffix"], "doodad": ["dsuf", "EditorSuffix"],
    "ability": ["ansf", "EditorSuffix"], "buff": ["fnsf", "fsuf", "EditorSuffix"],
    "upgrade": ["gsuf", "EditorSuffix"],
}

DEFAULT_ICON = "ReplaceableTextures\\CommandButtons\\BTNRegeneration.blp"

GROUP_FIELDS = {
    "unit": "urac", "item": "icla", "destructable": "bcat",
    "doodad": "dcat", "ability": "arac", "buff": "frac", "upgrade": "grac",
}

GROUP_LABELS = {
    "human": "Альянс", "orc": "Орда", "nightelf": "Ночные эльфы",
    "undead": "Нежить", "naga": "Нага", "creeps": "Крипы",
    "critters": "Животные", "demon": "Демоны", "other": "Другое",
    "Permanent": "Постоянные", "Charged": "Имеющие заряды",
    "Powerup": "Усиливающие", "Purchasable": "Подлежащие продаже",
    "Artifact": "Артефакты", "Campaign": "Для кампании",
    "Miscellaneous": "Разные", "": "Другое",
}

RACE_ALIASES = {
    "urac": ["race", "urac"], "arac": ["race", "arac"],
    "frac": ["race", "frac"], "grac": ["race", "grac"],
    "icla": ["class", "icla"], "bcat": ["category", "bcat"],
    "dcat": ["category", "dcat"],
    "ucam": ["campaign", "ucam", "is_campaign"],
    "aher": ["ishero", "aher", "hero", "is_hero"],
    "ubdg": ["isbldg", "isbuilding", "ubdg", "building", "is_bldg"],
    "uspe": ["isspecial", "uspe", "special", "is_special"],
}

_INT_TYPES = {"int", "bool", "char", "version", "versionFlags",
              "leaderBoard", "teamColor", "deathType", "channelType",
              "attackBits", "difficulty"}
_REAL_TYPES = {"real"}
_UNREAL_TYPES = {"unreal"}

_BASE36_DIGITS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def _encode_base36(n: int, width: int) -> str:
    """n → строка base-36 длины width (старшие нули). '' если не влезает."""
    if n < 0 or n >= 36 ** width:
        return ""
    out = []
    for _ in range(width):
        out.append(_BASE36_DIGITS[n % 36])
        n //= 36
    return "".join(reversed(out))

def _type_to_wc3_vt(type_code: str | None) -> int:
    if not type_code:
        return 3
    if type_code in _INT_TYPES:
        return 0
    if type_code in _REAL_TYPES:
        return 1
    if type_code in _UNREAL_TYPES:
        return 2
    return 3


def _vt_to_type(vt: int) -> str:
    return {0: "int", 1: "real", 2: "unreal", 3: "string"}.get(vt, "string")


def _normalize_folder(path: str | None) -> str | None:
    if not path:
        return None
    parts = [p.strip() for p in str(path).replace("\\", "/").split("/") if p.strip()]
    return "/".join(parts) if parts else None


_OBJ_ID_RE = re.compile(r"[A-Za-z0-9_]{4}")


def _is_valid_object_id(s: str) -> tuple[bool, str]:
    if not s:
        return False, "пустой ID"
    if len(s) != 4:
        return False, "ID должен быть ровно 4 символа"
    if not _OBJ_ID_RE.fullmatch(s):
        return False, "ID может содержать только A-Z, a-z, 0-9, _"
    return True, ""


def _kind_for_ref(type_code: str) -> str | None:
    return {"unitCode": "unit", "abilCode": "ability", "itemCode": "item",
            "upgradeCode": "upgrade",
            "destructableCode": "destructable", "unitList": "unit",
            "abilityList": "ability", "heroAbilityList": "ability",
            "buffList": "buff", "upgradeList": "upgrade",
            "itemList": "item", "techList": "tech"}.get(type_code)


@dataclass
class FieldMeta:
    field_id: str
    field_name: str = ""
    display_name: str = ""
    category: str = ""
    category_id_int: int = 999
    sort_key: str = ""
    type_code: str = "string"
    import_type: str | None = None
    min_val: float | None = None
    max_val: float | None = None
    can_be_empty: bool = True
    slk_empty: bool | None = None
    repeat_val: int | None = None
    append_index: int | str | None = None
    slk: str | None = None
    use_specific: str | None = None
    origin: str = ""
    use_unit: bool = False
    use_hero: bool = False
    use_building: bool = False
    use_creep: bool = False
    use_item: bool = False
    origin_file: str = ""
    id_code: str = ""
    component_index: int | None = None

    @property
    def is_icon(self) -> bool:
        return self.import_type == "Image"

    @property
    def is_model(self) -> bool:
        return is_model_field(self.type_code, self.import_type)

    @property
    def has_use_flags(self) -> bool:
        return (self.use_unit or self.use_hero or self.use_building
                or self.use_creep or self.use_item)

    @property
    def is_leveled(self) -> bool:
        return bool(self.repeat_val and self.repeat_val > 1)

    def use_labels(self) -> list[str]:
        out = []
        if self.use_unit: out.append("unit")
        if self.use_hero: out.append("hero")
        if self.use_building: out.append("building")
        if self.use_creep: out.append("creep")
        if self.use_item: out.append("item")
        return out


@dataclass
class FieldValue:
    field_id: str
    value: object
    source: str
    value_type: int
    level: int = 1
    pointer: int = 0
    meta: FieldMeta | None = None
    is_orphan: bool = False

    @property
    def is_modified(self) -> bool:
        return self.source == "modified"


@dataclass
class ObjectRow:
    kind: str
    object_id: str
    origin_id: str | None
    is_custom: bool
    is_modified: bool
    folder_path: str | None
    created_at: str | None
    updated_at: str | None
    display_name: str
    icon_path: str = DEFAULT_ICON
    group_key: str = "Другое"
    editor_suffix: str = ""

    @property
    def label(self) -> str:
        return f"{self.display_name} ({self.object_id})"

    @property
    def search_text(self) -> str:
        parts = [self.display_name, self.object_id]
        if self.editor_suffix:
            parts.append(self.editor_suffix)
        return " ".join(parts).lower().replace("ё", "е")


class ObjectDB:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path).resolve()
        if not self.db_path.is_file():
            raise FileNotFoundError(f"БД не найдена: {self.db_path}")
        self._db: sqlite3.Connection | None = None
        self._slk_cols: dict[str, dict[str, str]] = {}
        self._meta_cache: dict[tuple[str, str], FieldMeta] = {}
        self._meta_by_kind: dict[str, list[FieldMeta]] = {}
        self._meta_entries_by_kind: dict[str, list[FieldMeta]] = {}
        self._base_display_names: dict[tuple[str, str], str] = {}
        self._slk_table_exists: dict[str, bool] = {}
        self._choices_cache: dict[tuple[str, str], list[tuple[str, str]]] = {}
        self._spec_cache: dict[str, dict | None] = {}
        self._enabled_field_roles: dict[tuple[str, str, str], set[str]] = {}

    def connect(self) -> None:
        if self._db is not None:
            return
        self._db = sqlite3.connect(str(self.db_path))
        self._db.execute("PRAGMA foreign_keys = ON")
        self._load_caches()
        self._ensure_reference_graph()
        self._ensure_asset_graph()

    def close(self) -> None:
        if self._db is not None:
            self._db.close()
            self._db = None
            self._choices_cache.clear()
            self._spec_cache.clear()

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, *exc):
        self.close()

    def commit(self) -> None:
        if self._db is not None:
            self._db.commit()

    def revision(self):
        """Changes made by this connection and commits from other connections."""
        self.connect()
        return (self._db.total_changes, self._db.in_transaction,
                self._db.execute("PRAGMA data_version").fetchone()[0])

    def _ensure_compatible_schema(self) -> None:
        if self._db is None:
            return
        try:
            mo_cols = {r[1].lower() for r in self._db.execute(
                'PRAGMA table_info("map_object")').fetchall()}
        except sqlite3.Error:
            mo_cols = set()
        for col in ("folder_path", "created_at", "updated_at"):
            if col not in mo_cols:
                try:
                    self._db.execute(f'ALTER TABLE map_object ADD COLUMN {col} TEXT')
                except sqlite3.Error:
                    pass
        try:
            self._db.execute(
                "UPDATE map_object SET created_at = datetime('now') "
                "WHERE created_at IS NULL")
            self._db.execute(
                "UPDATE map_object SET updated_at = datetime('now') "
                "WHERE updated_at IS NULL")
            self._db.execute("""CREATE TABLE IF NOT EXISTS map_folder (
                pk INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL,
                path TEXT NOT NULL, created_at TEXT DEFAULT (datetime('now')),
                UNIQUE (kind, path))""")
            self._db.execute("""CREATE TABLE IF NOT EXISTS editor_field_visibility (
                kind TEXT NOT NULL, field_id TEXT NOT NULL,
                hidden INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT DEFAULT (datetime('now')),
                PRIMARY KEY (kind, field_id))""")
            self._db.execute("""CREATE TABLE IF NOT EXISTS editor_field_override (
                kind TEXT NOT NULL, field_id TEXT NOT NULL,
                hidden INTEGER NOT NULL DEFAULT 0,
                display_name TEXT, editor_kind TEXT, choices_json TEXT,
                updated_at TEXT DEFAULT (datetime('now')),
                PRIMARY KEY (kind, field_id))""")
            self._db.execute("""CREATE TABLE IF NOT EXISTS editor_field_enabled (
                kind TEXT NOT NULL, source_origin TEXT NOT NULL,
                field_id TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
                roles_json TEXT,
                updated_at TEXT DEFAULT (datetime('now')),
                PRIMARY KEY (kind, source_origin, field_id))""")
            if "allow_empty" not in {row[1] for row in self._db.execute("PRAGMA table_info(editor_field_override)")}:
                self._db.execute("ALTER TABLE editor_field_override ADD COLUMN allow_empty INTEGER")
            enabled_cols = {row[1] for row in self._db.execute(
                "PRAGMA table_info(editor_field_enabled)").fetchall()}
            if "roles_json" not in enabled_cols:
                self._db.execute("ALTER TABLE editor_field_enabled ADD COLUMN roles_json TEXT")
            self._db.execute("""CREATE TABLE IF NOT EXISTS editor_validation_rule (
                pk INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL, rule_json TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT DEFAULT (datetime('now')))""")
            self._db.execute("DROP TABLE IF EXISTS editor_metric")
            self._db.execute(
                "INSERT OR IGNORE INTO editor_field_override(kind,field_id,hidden) "
                "SELECT kind,field_id,hidden FROM editor_field_visibility WHERE hidden=1")
            self._db.execute(
                "UPDATE map_object SET object_id = origin_id "
                "WHERE (object_id IS NULL OR object_id = '') "
                "AND origin_id IS NOT NULL AND origin_id <> ''")
            self._db.execute(
                "DELETE FROM map_object "
                "WHERE object_id IS NULL OR object_id = ''")
        except sqlite3.Error:
            pass
        self._db.commit()

    def is_field_hidden(self, kind: str, field_id: str) -> bool:
        if self._db is None:
            return False
        row = self._db.execute(
            "SELECT hidden FROM editor_field_override WHERE kind=? AND field_id=?",
            (kind, field_id)).fetchone()
        return bool(row and row[0])

    def hidden_fields(self, kind: str) -> list[tuple[str, str]]:
        if self._db is None:
            return []
        rows = self._db.execute(
            "SELECT field_id FROM editor_field_override "
            "WHERE kind=? AND hidden=1 ORDER BY field_id", (kind,)).fetchall()
        result = []
        for (field_id,) in rows:
            meta = self.get_metadata(kind, field_id)
            label = (meta.display_name if meta else field_id) or field_id
            result.append((field_id, label))
        return result

    def set_field_hidden(self, kind: str, field_id: str, hidden: bool) -> None:
        if self._db is None:
            return
        if hidden:
            self._db.execute(
                "INSERT INTO editor_field_override(kind,field_id,hidden) "
                "VALUES (?, ?, 1) ON CONFLICT(kind,field_id) DO UPDATE SET "
                "hidden=1,updated_at=datetime('now')", (kind, field_id))
        else:
            self._db.execute(
                "UPDATE editor_field_override SET hidden=0,updated_at=datetime('now') "
                "WHERE kind=? AND field_id=?",
                (kind, field_id))
        self._db.commit()

    def set_field_override(self, kind: str, field_id: str,
                           display_name: str | None,
                           editor_kind: str | None,
                           choices_json: str | None = None, *, allow_empty=None) -> None:
        if self._db is None:
            return
        display_name = display_name.strip() if display_name and display_name.strip() else None
        editor_kind = editor_kind.strip() if editor_kind and editor_kind.strip() else None
        self._db.execute(
            "INSERT INTO editor_field_override(kind,field_id,display_name,editor_kind,choices_json,allow_empty) "
            "VALUES (?,?,?,?,?,?) ON CONFLICT(kind,field_id) DO UPDATE SET "
            "display_name=excluded.display_name,editor_kind=excluded.editor_kind, "
            "choices_json=excluded.choices_json,allow_empty=coalesce(excluded.allow_empty,allow_empty),updated_at=datetime('now')",
            (kind, field_id, display_name, editor_kind, choices_json, allow_empty))
        if allow_empty is not None and (meta := self.get_metadata(kind, field_id)):
            meta.can_be_empty = bool(allow_empty) and field_id not in NAME_FIELDS.get(kind, ())
        self._db.commit()
        self._apply_field_override_cache(kind, field_id, display_name)
        self._choices_cache.pop((kind, field_id), None)

    def list_field_overrides(self, kind: str | None = None) -> list[dict]:
        if self._db is None:
            return []
        sql = ("SELECT kind,field_id,hidden,display_name,editor_kind,choices_json,allow_empty,updated_at "
               "FROM editor_field_override")
        params = ()
        if kind:
            sql += " WHERE kind=?"
            params = (kind,)
        sql += " ORDER BY kind,field_id"
        columns = ("kind", "field_id", "hidden", "display_name", "editor_kind",
                   "choices_json", "allow_empty", "updated_at")
        return [dict(zip(columns, row)) for row in self._db.execute(sql, params).fetchall()]

    def list_validation_rules(self) -> list[dict]:
        if self._db is None:
            return []
        rows = self._db.execute(
            "SELECT pk,name,rule_json,enabled,updated_at "
            "FROM editor_validation_rule ORDER BY pk").fetchall()
        result = []
        for pk, name, rule_json, enabled, updated_at in rows:
            try:
                rule = json.loads(rule_json)
            except (TypeError, ValueError):
                rule = {}
            result.append({"pk": pk, "name": name, "rule": rule,
                           "enabled": bool(enabled), "updated_at": updated_at})
        return result

    def save_validation_rule(self, name: str, rule: dict, pk: int | None = None) -> int:
        encoded = json.dumps(rule, ensure_ascii=False)
        if pk is None:
            cur = self._db.execute(
                "INSERT INTO editor_validation_rule(name,rule_json,enabled) VALUES (?,?,1)",
                (name, encoded))
            pk = cur.lastrowid
        else:
            self._db.execute(
                "UPDATE editor_validation_rule SET name=?,rule_json=?,updated_at=datetime('now') "
                "WHERE pk=?", (name, encoded, pk))
        self._db.commit()
        return int(pk)

    def delete_validation_rule(self, pk: int) -> None:
        self._db.execute("DELETE FROM editor_validation_rule WHERE pk=?", (pk,))
        self._db.commit()

    def get_field_override(self, kind: str, field_id: str) -> dict:
        if self._db is None:
            return {}
        row = self._db.execute(
            "SELECT display_name,editor_kind,choices_json,hidden "
            "FROM editor_field_override WHERE kind=? AND field_id=?",
            (kind, field_id)).fetchone()
        if not row:
            return {}
        return {"display_name": row[0], "editor_kind": row[1],
                "choices_json": row[2], "hidden": bool(row[3])}

    def _apply_field_override_cache(self, kind, field_id, display_name):
        meta = self._meta_cache.get((kind, field_id))
        if meta is not None:
            meta.display_name = display_name or self._base_display_names.get(
                (kind, field_id), meta.field_name or field_id)

    def get_field_editor_kind(self, kind: str, field_id: str,
                              type_code: str | None = None) -> str | None:
        if self._db is not None:
            row = self._db.execute(
                "SELECT editor_kind FROM editor_field_override "
                "WHERE kind=? AND field_id=?", (kind, field_id)).fetchone()
            if row and row[0]:
                return row[0]
        spec = self.get_editor_spec(type_code or "") or {}
        return spec.get("editor_kind")

    @staticmethod
    def _reference_metadata(kind: str, metadata: list[FieldMeta]):
        return [(m, _kind_for_ref(m.type_code)) for m in metadata
                if _kind_for_ref(m.type_code)]

    def _ensure_reference_graph(self) -> None:
        if self._db is None:
            return
        self._db.execute("""CREATE TABLE IF NOT EXISTS map_reference_edge (
            source_kind TEXT NOT NULL, source_id TEXT NOT NULL,
            field_id TEXT NOT NULL, level INTEGER NOT NULL DEFAULT 1,
            pointer INTEGER NOT NULL DEFAULT 0,
            target_kind TEXT NOT NULL, target_id TEXT NOT NULL,
            PRIMARY KEY (source_kind, source_id, field_id, level, pointer,
                        target_kind, target_id))""")
        self._db.execute("CREATE INDEX IF NOT EXISTS idx_map_reference_target "
                         "ON map_reference_edge(target_kind, target_id)")
        self._db.execute("""CREATE TABLE IF NOT EXISTS map_reference_graph_state (
            pk INTEGER PRIMARY KEY CHECK(pk=1), initialized INTEGER NOT NULL,
            version INTEGER NOT NULL DEFAULT 1)""")
        columns = {row[1] for row in self._db.execute(
            "PRAGMA table_info(map_reference_graph_state)").fetchall()}
        if "version" not in columns:
            self._db.execute(
                "ALTER TABLE map_reference_graph_state ADD COLUMN version INTEGER NOT NULL DEFAULT 1")
        state = self._db.execute(
            "SELECT initialized,version FROM map_reference_graph_state WHERE pk=1").fetchone()
        if not state or not state[0] or state[1] < 3:
            self.rebuild_reference_graph()

    def rebuild_reference_graph(self) -> int:
        """Полностью перестроить индекс игровых ссылок из эффективных значений."""
        if self._db is None:
            return 0
        edges = []
        for source_kind in EDITABLE_KINDS:
            refs = self._reference_metadata(source_kind, self.list_metadata(source_kind))
            if not refs:
                continue
            source_ids = {o.object_id for o in self.list_all(source_kind)}
            max_level = max([1] + [int(m.repeat_val or 1) for m, _ in refs])
            for level in range(1, max_level + 1):
                values = self.bulk_effective_values(
                    source_kind, [m.field_id for m, _ in refs], level=level)
                for source_id, fields in values.items():
                    if source_id not in source_ids:
                        continue
                    for meta, target_kind in refs:
                        if level > int(meta.repeat_val or 1):
                            continue
                        raw = fields.get(meta.field_id)
                        if raw is None:
                            continue
                        for pointer, target_id in enumerate(
                                re.split(r"[,;|\r\n]+", str(raw))):
                            target_id = target_id.strip()
                            if len(target_id) == 4:
                                target_kinds = (EDITABLE_KINDS if target_kind == "tech"
                                                else [target_kind])
                                for resolved_kind in target_kinds:
                                    if self.get_object(resolved_kind, target_id):
                                        edges.append((source_kind, source_id, meta.field_id,
                                                      level, pointer, resolved_kind, target_id))
        self._db.execute("DELETE FROM map_reference_edge")
        self._db.executemany(
            "INSERT OR IGNORE INTO map_reference_edge "
            "(source_kind,source_id,field_id,level,pointer,target_kind,target_id) "
            "VALUES (?,?,?,?,?,?,?)", edges)
        self._db.execute(
            "INSERT OR REPLACE INTO map_reference_graph_state(pk,initialized) "
            "VALUES (1,1)")
        self._db.execute("UPDATE map_reference_graph_state SET version=3 WHERE pk=1")
        self._db.commit()
        return len(edges)

    def _rebuild_reference_edges_for_object(self, kind: str, object_id: str, *, commit=True) -> None:
        if self._db is None:
            return
        self._db.execute(
            "DELETE FROM map_reference_edge WHERE source_kind=? AND source_id=?",
            (kind, object_id))
        refs = self._reference_metadata(kind, self.list_metadata(kind))
        if not refs or self.get_object(kind, object_id) is None:
            if commit:
                self._db.commit()
            return
        for meta, target_kind in refs:
            levels = max(1, int(meta.repeat_val or 1))
            for level in range(1, levels + 1):
                value = self.effective_value(kind, object_id, meta.field_id, level=level)
                if value is None:
                    continue
                for pointer, target_id in enumerate(
                        re.split(r"[,;|\r\n]+", str(value))):
                    target_id = target_id.strip()
                    if len(target_id) == 4:
                        target_kinds = (EDITABLE_KINDS if target_kind == "tech"
                                        else [target_kind])
                        for resolved_kind in target_kinds:
                            if not self.get_object(resolved_kind, target_id):
                                continue
                            self._db.execute(
                                "INSERT OR IGNORE INTO map_reference_edge "
                                "(source_kind,source_id,field_id,level,pointer,target_kind,target_id) "
                                "VALUES (?,?,?,?,?,?,?)",
                                (kind, object_id, meta.field_id, level, pointer,
                                 resolved_kind, target_id))
        if commit:
            self._db.commit()

    def incoming_references(self, target_kind: str, target_id: str) -> list[tuple]:
        if self._db is None:
            return []
        return self._db.execute(
            "SELECT source_kind,source_id,field_id,level,pointer "
            "FROM map_reference_edge WHERE target_kind=? AND target_id=? "
            "ORDER BY source_kind,source_id,field_id,level,pointer",
            (target_kind, target_id)).fetchall()

    def reference_edges(self) -> list[tuple]:
        if self._db is None:
            return []
        return self._db.execute(
            "SELECT source_kind,source_id,field_id,target_kind,target_id "
            "FROM map_reference_edge ORDER BY source_kind,source_id,field_id"
        ).fetchall()

    @staticmethod
    def _asset_metadata(metadata: list[FieldMeta]):
        result = []
        for meta in metadata:
            asset_type = "model" if meta.is_model else (meta.import_type or "").strip().lower()
            if asset_type in ("image", "model", "sound"):
                result.append((meta, asset_type))
        return result

    @staticmethod
    def _asset_key(path: str) -> str:
        return "/".join(part for part in str(path).replace("\\", "/").strip().split("/") if part).casefold()

    @staticmethod
    def _asset_paths(value, asset_type):
        return re.split(r"[,;\r\n]+" if asset_type == "model" else r"[;\r\n]+", str(value))

    def preview_model_paths(self, objects):
        """Resolve the first applicable model for each object in tree order."""
        by_kind = {}
        for obj in objects:
            by_kind.setdefault(obj.kind, []).append(obj.object_id)
        primary = {"unit": "umdl", "item": "ifil", "destructable": "bfil",
                   "doodad": "dfil", "ability": "atat",
                   "buff": "ftat"}
        result = {}
        for kind, ids in by_kind.items():
            fields = sorted((m for m in self.list_metadata(kind) if m.is_model),
                            key=lambda meta: (meta.field_id != primary.get(kind), meta.field_id))
            for oid in ids:
                # Single-value model fields can be stored at level 0 even
                # for objects whose other fields have levels or variations.
                values = (
                    self.effective_value(kind, oid, meta.field_id,
                                         level=1 if meta.repeat_val else None)
                    for meta in fields
                )
                paths = (part.strip().strip('"') for value in values if value
                         for part in self._asset_paths(value, "model"))
                chosen = next((p for p in paths if p.lower().endswith((".mdl", ".mdx"))
                               or (p.casefold() not in ("", "_", "-", "none")
                                   and not Path(p).suffix)), "")
                if chosen:
                    result[kind, oid] = chosen
        return result

    def preview_object_scale(self, kind, object_id) -> float:
        def positive(field_id, default):
            try:
                value = float(self.effective_value(kind, object_id, field_id))
                if math.isfinite(value) and value > 0:
                    return value
            except (ValueError, TypeError):
                pass
            return default

        if kind == "destructable":
            lower = positive("bmis", 1.0)
            upper = positive("bmas", 1.0)
            return max(min(lower, upper), min(1.0, max(lower, upper)))
        field = {"unit": "usca", "item": "isca", "doodad": "ddes"}.get(kind)
        return positive(field, 1.0) if field else 1.0

    def _ensure_asset_graph(self) -> None:
        if self._db is None:
            return
        self._db.execute("""CREATE TABLE IF NOT EXISTS map_asset_edge (
            source_kind TEXT NOT NULL, source_id TEXT NOT NULL,
            field_id TEXT NOT NULL, level INTEGER NOT NULL DEFAULT 1,
            asset_type TEXT NOT NULL, asset_path TEXT NOT NULL,
            asset_key TEXT NOT NULL,
            PRIMARY KEY (source_kind,source_id,field_id,level,asset_key))""")
        self._db.execute("CREATE INDEX IF NOT EXISTS idx_map_asset_key "
                         "ON map_asset_edge(asset_key)")
        self._db.execute("""CREATE TABLE IF NOT EXISTS map_asset_graph_state (
            pk INTEGER PRIMARY KEY CHECK(pk=1), initialized INTEGER NOT NULL)""")
        state = self._db.execute(
            "SELECT initialized FROM map_asset_graph_state WHERE pk=1").fetchone()
        if not state or state[0] < 2:
            self.rebuild_asset_graph()

    def rebuild_asset_graph(self) -> int:
        if self._db is None:
            return 0
        edges = []
        for kind in EDITABLE_KINDS:
            assets = self._asset_metadata(self.list_metadata(kind))
            if not assets:
                continue
            ids = {obj.object_id for obj in self.list_all(kind)}
            max_level = max([1] + [int(meta.repeat_val or 1) for meta, _ in assets])
            for level in range(1, max_level + 1):
                values = self.bulk_effective_values(
                    kind, [meta.field_id for meta, _ in assets], level=level)
                for object_id, fields in values.items():
                    if object_id not in ids:
                        continue
                    for meta, asset_type in assets:
                        if level > int(meta.repeat_val or 1):
                            continue
                        value = fields.get(meta.field_id)
                        if value is None:
                            continue
                        for path in self._asset_paths(value, asset_type):
                            path = path.strip().strip('"')
                            key = self._asset_key(path)
                            if path and key:
                                edges.append((kind, object_id, meta.field_id,
                                              level, asset_type, path, key))
        self._db.execute("DELETE FROM map_asset_edge")
        self._db.executemany(
            "INSERT OR IGNORE INTO map_asset_edge "
            "(source_kind,source_id,field_id,level,asset_type,asset_path,asset_key) "
            "VALUES (?,?,?,?,?,?,?)", edges)
        self._db.execute(
            "INSERT OR REPLACE INTO map_asset_graph_state(pk,initialized) VALUES (1,2)")
        self._db.commit()
        return len(edges)

    def _rebuild_asset_edges_for_object(self, kind: str, object_id: str, *, commit=True) -> None:
        if self._db is None:
            return
        self._db.execute(
            "DELETE FROM map_asset_edge WHERE source_kind=? AND source_id=?",
            (kind, object_id))
        assets = self._asset_metadata(self.list_metadata(kind))
        if not assets or self.get_object(kind, object_id) is None:
            if commit:
                self._db.commit()
            return
        for meta, asset_type in assets:
            for level in range(1, max(1, int(meta.repeat_val or 1)) + 1):
                value = self.effective_value(kind, object_id, meta.field_id, level=level)
                if value is None:
                    continue
                for path in self._asset_paths(value, asset_type):
                    path = path.strip().strip('"')
                    key = self._asset_key(path)
                    if path and key:
                        self._db.execute(
                            "INSERT OR IGNORE INTO map_asset_edge "
                            "(source_kind,source_id,field_id,level,asset_type,asset_path,asset_key) "
                            "VALUES (?,?,?,?,?,?,?)",
                            (kind, object_id, meta.field_id, level, asset_type, path, key))
        if commit:
            self._db.commit()

    def objects_using_asset(self, path: str) -> list[tuple]:
        if self._db is None:
            return []
        key = self._asset_key(path)
        if not key:
            return []
        return self._db.execute(
            "SELECT source_kind,source_id,field_id,level,asset_type,asset_path "
            "FROM map_asset_edge WHERE asset_key=? "
            "ORDER BY source_kind,source_id,field_id,level", (key,)).fetchall()

    @staticmethod
    def _fallback_type_for(id_code: str, field_name: str) -> str:
        fid = (id_code or "").lower()
        fn = (field_name or "").lower()

        if fid.endswith(("ico", "art")) or fn in ("art", "icon"):
            return "icon"

        if fid.endswith(("mdl", "fil")) or fn in ("file", "animprops", "model"):
            return "model"

        if fid.endswith("abi") or fn in ("abilcode", "abilities", "abilitylist"):
            return "abilityList"
        if fn in ("train", "researches", "techtree", "builds", "trains",
                  "dependencyor", "requires", "requirement"):
            return "techList"

        if fid.endswith(("hpm", "mpm", "def", "spd", "arm", "dmg",
                          "min", "max", "lev", "lvl")):
            return "int"
        if fn in ("hp", "mp", "defense", "speed", "level", "gold",
                  "lumber", "cost", "damage"):
            return "int"

        if fid.endswith(("rng", "dur", "reg", "rat")):
            return "real"
        if fn in ("range", "duration", "cooldown", "regen"):
            return "real"

        if fid.endswith(("her", "bdg", "spc", "cam", "hid")):
            return "bool"
        if fn in ("ishero", "isbldg", "isspecial", "iscampaign"):
            return "bool"

        return "string"

    def _load_caches(self) -> None:
        self._ensure_compatible_schema()
        self._buff_display = None
        self._slk_cols.clear()
        self._meta_cache.clear()
        self._meta_by_kind.clear()
        self._meta_entries_by_kind.clear()
        self._base_display_names.clear()
        self._slk_table_exists.clear()
        self._choices_cache.clear()
        self._spec_cache.clear()
        self._enabled_field_roles.clear()
        for kind in EDITABLE_KINDS:
            has = self._db.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='table' AND name=?", (kind,)).fetchone() is not None
            self._slk_table_exists[kind] = has
            cols: dict[str, str] = {}
            if has:
                try:
                    for r in self._db.execute(
                            f'PRAGMA table_info("{kind}")').fetchall():
                        cols[r[1].lower()] = r[1]
                except sqlite3.Error:
                    pass
            self._slk_cols[kind] = cols

            if kind == "item":
                where_sql = ("(m.origin = 'item' "
                             " OR (m.origin = 'unit' "
                             "     AND COALESCE(m.use_item, 0) = 1))")
                params: tuple = ()
            else:
                where_sql = "m.origin = ?"
                params = (kind,)

            try:
                meta_rows = self._db.execute(f"""
                    SELECT m.id_code, m.field, m.display_name, c.code, t.code,
                           m.import_type, m.min_val, m.max_val, m.can_be_empty,
                           m.repeat_val, m.append_index, m.slk, m.use_specific,
                           m.origin,
                           COALESCE(m.use_unit, 0), COALESCE(m.use_hero, 0),
                           COALESCE(m.use_building, 0), COALESCE(m.use_creep, 0),
                           COALESCE(m.use_item, 0), COALESCE(m.origin_file, ''),
                           m.sort, COALESCE(m.category_id, 999), m.data, m.index_val
                    FROM metadata m
                    LEFT JOIN category c ON c.id = m.category_id
                    LEFT JOIN type     t ON t.id = m.type_id
                    WHERE {where_sql}
                    ORDER BY m.pk
                """, params).fetchall()
            except sqlite3.Error as e:
                if VERBOSE:
                    print(f"[meta-load] {kind}: {e}")
                meta_rows = []

            best_by_id: dict[str, FieldMeta] = {}
            null_types = 0
            for (id_code, field_name, dn, cat, typ, imp, minv, maxv, cbe,
                 rep, app, slk, use_spec, origin, uu, uh, ub, uc, ui, ofile,
                 sort, cat_id, data, index) in meta_rows:
                if not id_code or not field_name:
                    continue
                if typ is None:
                    null_types += 1
                    typ = self._fallback_type_for(id_code, field_name)
                fm = FieldMeta(
                    field_id=id_code, field_name=field_name,
                    display_name=field_label(origin, id_code, dn, field_name, data),
                    category=cat or "",
                    category_id_int=int(cat_id) if cat_id is not None else 999,
                    sort_key=(sort or "").strip(),
                    type_code=typ or "string",
                    import_type=imp, min_val=minv, max_val=maxv,
                    can_be_empty=id_code not in NAME_FIELDS.get(kind, ()),
                    slk_empty=None if cbe is None else bool(cbe), repeat_val=rep,
                    append_index=app, slk=slk,
                    use_specific=(use_spec or None),
                    origin=(origin or ""),
                    use_unit=bool(uu), use_hero=bool(uh),
                    use_building=bool(ub), use_creep=bool(uc),
                    use_item=bool(ui),
                    origin_file=ofile or "", id_code=id_code,
                    component_index=(index if origin == "ability"
                                     and field_name.casefold().endswith("buttonpos")
                                     and index in (0, 1) else None),
                )
                best_by_id[id_code] = fm

            if null_types and VERBOSE:
                print(f"[cache] {kind}: {null_types} полей с NULL type_id "
                      f"— использован fallback по имени")

            if kind in LEVELED_KINDS and cols:
                cols_lower = set(cols.keys())
                for fid, fm in list(best_by_id.items()):
                    if fm.repeat_val and fm.repeat_val > 1:
                        continue
                    fn = fm.field_name or ""
                    if not fn:
                        continue
                    if fn.lower() in cols_lower:
                        continue
                    if fn[-1:].isdigit() and len(fn) > 1:
                        continue
                    levels_found = 0
                    for lv in range(1, 10):
                        if f"{fn}{lv}".lower() in cols_lower:
                            levels_found = lv
                        else:
                            break
                    if levels_found >= 2:
                        fm.repeat_val = levels_found

            self._meta_entries_by_kind[kind] = list(best_by_id.values())
            self._meta_by_kind[kind] = list(best_by_id.values())
            for fid, fm in best_by_id.items():
                self._base_display_names[(kind, fid)] = fm.display_name or fm.field_name or fid
                self._meta_cache[(kind, fid)] = fm
            try:
                overrides = self._db.execute(
                    "SELECT field_id,display_name FROM editor_field_override "
                    "WHERE kind=? AND display_name IS NOT NULL", (kind,)).fetchall()
            except sqlite3.Error:
                overrides = []
            for fid, display_name in overrides:
                if fid in best_by_id and display_name:
                    best_by_id[fid].display_name = display_name

        # Add fields from other object classes only when the user enables them.
        try:
            enabled = self._db.execute(
                "SELECT kind,source_origin,field_id,roles_json FROM editor_field_enabled "
                "WHERE enabled=1 ORDER BY kind,source_origin,field_id").fetchall()
        except sqlite3.Error:
            enabled = []
        for kind, source_origin, field_id, roles_json in enabled:
            source_meta = self._meta_cache.get((source_origin, field_id))
            if not source_meta or (kind, field_id) in self._meta_cache:
                continue
            try:
                roles = set(json.loads(roles_json or "[]"))
            except (TypeError, ValueError):
                roles = set()
            meta = replace(
                source_meta,
                use_unit="unit" in roles,
                use_hero="hero" in roles,
                use_building="building" in roles,
                use_creep="creep" in roles,
                use_item="item" in roles)
            self._meta_by_kind.setdefault(kind, []).append(meta)
            self._meta_cache[(kind, field_id)] = meta
            override = self.get_field_override(kind, field_id)
            if override.get("display_name"):
                meta.display_name = override["display_name"]

        for kind, fid, allowed in self._db.execute(
                "SELECT kind,field_id,allow_empty FROM editor_field_override WHERE allow_empty IS NOT NULL"):
            if (meta := self._meta_cache.get((kind, fid))):
                meta.can_be_empty = bool(allowed) and fid not in NAME_FIELDS.get(kind, ())

        try:
            for kind, source_origin, field_id, roles_json in self._db.execute(
                    "SELECT kind,source_origin,field_id,roles_json FROM editor_field_enabled "
                    "WHERE enabled=1").fetchall():
                try:
                    roles = set(json.loads(roles_json or "[]"))
                except (TypeError, ValueError):
                    roles = set()
                self._enabled_field_roles[(kind, source_origin, field_id)] = roles
        except sqlite3.Error:
            pass

    def metadata_fields_from_other_kinds(self, kind: str) -> list[tuple[str, str, str]]:
        """Return (origin, field_id, label) candidates for the selected kind."""
        if self._db is None:
            return []
        existing = {m.field_id for m in self.list_metadata(kind)}
        rows = self._db.execute(
            "SELECT origin,id_code,field,display_name,use_unit,use_hero,"
            "use_building,use_creep,use_item FROM metadata "
            "ORDER BY origin,id_code,field").fetchall()
        found = {}
        for origin, field_id, field_name, display_name, use_unit, use_hero, use_building, use_creep, use_item in rows:
            if not field_id:
                continue
            if field_id in existing and origin != kind:
                continue
            if origin == kind and field_id in existing:
                if kind != "unit":
                    continue
            label = display_name or field_name or field_id
            found.setdefault((origin, field_id), label)
        return [(origin, field_id, label)
                for (origin, field_id), label in found.items()]

    def enabled_metadata_fields(self, kind: str) -> set[tuple[str, str]]:
        return set(self.enabled_metadata_field_roles(kind))

    def enabled_metadata_field_roles(self, kind: str) -> dict[tuple[str, str], set[str]]:
        if self._db is None:
            return {}
        rows = self._db.execute(
            "SELECT source_origin,field_id,roles_json FROM editor_field_enabled "
            "WHERE kind=? AND enabled=1", (kind,)).fetchall()
        result = {}
        for origin, field_id, encoded in rows:
            try:
                roles = set(json.loads(encoded or "[]"))
            except (TypeError, ValueError):
                roles = set()
            result[(origin, field_id)] = roles
        return result

    def list_effect_field_metadata(self) -> list[tuple]:
        if self._db is None:
            return []
        try:
            return self._db.execute(
                "SELECT effect_code,effect_id,data_type,comment,display_name,"
                "type_code,min_val,max_val,origin_mpq "
                "FROM effect_field_metadata ORDER BY effect_id,effect_code,data_type"
            ).fetchall()
        except sqlite3.Error:
            return []

    def set_metadata_field_enabled(self, kind: str, source_origin: str,
                                   field_id: str, enabled: bool) -> None:
        current = self.enabled_metadata_field_roles(kind)
        desired = dict(current)
        key = (source_origin, field_id)
        if enabled:
            desired[key] = ({"unit", "hero", "building", "creep"}
                            if kind == "unit" else {kind})
        else:
            desired.pop(key, None)
        self.set_enabled_metadata_field_roles(kind, desired)

    def set_enabled_metadata_fields(self, kind: str,
                                    desired: set[tuple[str, str]]) -> None:
        roles = ({"unit", "hero", "building", "creep"}
                 if kind == "unit" else {kind})
        self.set_enabled_metadata_field_roles(
            kind, {key: roles for key in desired})

    def set_enabled_metadata_field_roles(
            self, kind: str,
            desired: dict[tuple[str, str], set[str]]) -> None:
        if self._db is None:
            return
        current = self.enabled_metadata_field_roles(kind)
        desired = {key: set(roles) for key, roles in desired.items() if roles}
        self._db.executemany(
            "DELETE FROM editor_field_enabled WHERE kind=? AND source_origin=? "
            "AND field_id=?",
            [(kind, origin, field_id) for origin, field_id in current.keys() - desired.keys()])
        self._db.executemany(
            "INSERT INTO editor_field_enabled(kind,source_origin,field_id,enabled,roles_json) "
            "VALUES (?,?,?,1,?) ON CONFLICT(kind,source_origin,field_id) "
            "DO UPDATE SET enabled=1,roles_json=excluded.roles_json,updated_at=datetime('now')",
            [(kind, origin, field_id,
              json.dumps(sorted(desired[(origin, field_id)])))
             for origin, field_id in desired])
        self._db.commit()
        self._load_caches()
        self.rebuild_reference_graph()
        self.rebuild_asset_graph()

    def get_metadata(self, kind: str, field_id: str) -> FieldMeta | None:
        return self._meta_cache.get((kind, field_id))

    def list_metadata(self, kind: str) -> list[FieldMeta]:
        return list(self._meta_by_kind.get(kind, []))

    def metadata_by_category(self, kind: str) -> dict[str, list[FieldMeta]]:
        result: dict[str, list[FieldMeta]] = {}
        for m in self._meta_by_kind.get(kind, []):
            result.setdefault(m.category or "other", []).append(m)
        return result

    def get_field_choices(self, kind: str, field_id: str) -> list[tuple[str, str]]:
        key = (kind, field_id)
        if key in self._choices_cache:
            return self._choices_cache[key]
        if self._db is None:
            return []
        try:
            rows = self._db.execute(
                "SELECT value, label FROM field_choice "
                "WHERE kind=? AND field_id=? "
                "ORDER BY sort_order, value",
                (kind, field_id)).fetchall()
        except sqlite3.Error:
            rows = []
        result = [(str(r[0]), str(r[1])) for r in rows]
        override = self.get_field_override(kind, field_id).get("choices_json")
        if override:
            try:
                data = json.loads(override)
                added = [(str(item["value"]), str(item.get("label", item["value"])))
                         for item in data if isinstance(item, dict) and "value" in item]
                by_value = {value: label for value, label in result}
                by_value.update(added)
                result = [(value, by_value[value]) for value, _ in result]
                result.extend((value, label) for value, label in added
                              if value not in {v for v, _ in rows})
            except (TypeError, ValueError, KeyError):
                pass
        self._choices_cache[key] = result
        return result

    def get_editor_spec(self, type_code: str) -> dict | None:
        if not type_code:
            return None
        if type_code in self._spec_cache:
            return self._spec_cache[type_code]
        if self._db is None:
            return None
        try:
            row = self._db.execute(
                "SELECT editor_kind, multi_value, value_sep, ref_kind, "
                "choices_mode, notes FROM editor_spec WHERE type_code=?",
                (type_code,)).fetchone()
        except sqlite3.Error:
            row = None
        if not row:
            self._spec_cache[type_code] = None
            return None
        spec = {
            "editor_kind": row[0],
            "multi_value": bool(row[1]),
            "value_sep": row[2] or ",",
            "ref_kind": row[3] or "",
            "choices_mode": row[4],
            "notes": row[5],
        }
        self._spec_cache[type_code] = spec
        return spec

    @staticmethod
    def _parse_slot(id_code: str, repeat: int | None) -> int:
        if not repeat or repeat <= 1 or not id_code:
            return 0
        if id_code[-1].isdigit():
            return int(id_code[-1])
        return 0

    @staticmethod
    def _append_char(meta: FieldMeta) -> str:
        if not meta.append_index:
            return ""
        try:
            ai = int(meta.append_index)
            if 32 <= ai <= 126:
                return chr(ai)
        except (ValueError, TypeError):
            pass
        s = str(meta.append_index).strip()
        if len(s) == 1 and s.isalpha():
            return s
        return ""

    def _slk_col_candidates(self, meta: FieldMeta, level: int) -> list[str]:
        fn = meta.field_name or meta.field_id
        fid = meta.field_id
        cands: list[str] = []
        slot = self._parse_slot(fid, meta.repeat_val)
        append_char = self._append_char(meta)
        has_append_in_field = bool(append_char and fn.endswith(append_char))
        eff_append = "" if has_append_in_field else append_char

        # DoodadData stores each variation as a zero-padded column
        # (vertR01..vertR10), while the metadata field is vertR and the
        # object field id is dvr1. Resolve the actual variation column first.
        if (meta.slk or "").lower() == "doodaddata" and meta.is_leveled:
            cands.append(f"{fn}{level:02d}")

        if meta.is_leveled:
            if eff_append:
                cands.append(f"{fn}{eff_append}{level}")
                if slot > 0:
                    cands.append(f"{fn}{eff_append}{slot}{level}")
            if slot > 0:
                cands.append(f"{fn}{slot}{level}")
            cands.append(f"{fn}{level}")
            if fn and fn[-1].isdigit() and len(fn) > 1:
                cands.append(fn[:-1] + str(level))
        if fn not in cands:
            cands.append(fn)
        if eff_append and f"{fn}{eff_append}" not in cands:
            cands.append(f"{fn}{eff_append}")
        if meta.id_code and meta.id_code.lower() != fn.lower():
            if meta.id_code not in cands:
                cands.append(meta.id_code)
        return cands

    def _slk_value_by_level(self, meta: FieldMeta, slk: dict, level: int):
        if not slk:
            return None
        for col in self._slk_col_candidates(meta, level):
            key = col.lower()
            if key in slk:
                v = slk[key]
                if v is not None and v != "":
                    if meta.component_index is not None and key != meta.field_id.lower():
                        components = str(v).split(",")
                        index = meta.component_index
                        if index < len(components):
                            return components[index].strip() or None
                        return None
                    return v
        return None

    def _slk_column_for(self, kind: str, meta: FieldMeta, level: int = 1) -> str | None:
        cols = self._slk_cols.get(kind, {})
        if not cols:
            return None
        for col in self._slk_col_candidates(meta, level):
            key = col.lower()
            if key in cols:
                return cols[key]
        return None

    def _slk_value_legacy(self, kind: str, field_id: str, slk: dict, meta=None):
        if not slk:
            return None
        fid_low = field_id.lower()
        if fid_low in slk:
            v = slk[fid_low]
            if v is not None and v != "":
                return v
        # The preloaded list path works from raw table rows. Metadata field
        # names (for example Bufftip/Buffart) must be resolved here too,
        # otherwise buffs/effects lose their localized names and icons.
        meta = meta or self.get_metadata(kind, field_id)
        if meta is not None and meta.field_name:
            key = meta.field_name.lower()
            if key in slk:
                value = slk[key]
                if value is not None and value != "":
                    return value
        aliases: list[str] = []
        if field_id in RACE_ALIASES:
            aliases += RACE_ALIASES[field_id]
        if field_id in NAME_FIELDS.get(kind, []):
            aliases += ["Name", "name"]
        if field_id in SUFFIX_FIELDS.get(kind, []):
            aliases += ["EditorSuffix", "editorsuffix"]
        if field_id in ICON_FIELDS.get(kind, []):
            aliases += ["Art", "art"]
        for a in aliases:
            a_low = a.lower()
            if a_low in slk:
                v = slk[a_low]
                if v is not None and v != "":
                    return v
        return None

    def _slk_exists_with_id(self, kind: str, object_id: str) -> bool:
        if not self._slk_table_exists.get(kind):
            return False
        try:
            return self._db.execute(
                f'SELECT 1 FROM "{kind}" WHERE "object_id"=? LIMIT 1',
                (object_id,)).fetchone() is not None
        except sqlite3.Error:
            return False

    def _origin_exists(self, kind: str, object_id: str) -> bool:
        if not object_id:
            return False
        if self._slk_exists_with_id(kind, object_id):
            return True
        try:
            return self._db.execute(
                "SELECT 1 FROM map_object WHERE kind=? AND object_id=? LIMIT 1",
                (kind, object_id)).fetchone() is not None
        except sqlite3.Error:
            return False

    def _slk_row(self, kind: str, object_id: str, level: int = 1) -> dict:
        if not self._slk_table_exists.get(kind):
            return {}
        cols = self._slk_cols.get(kind, {})
        if not cols:
            return {}
        actual = list(cols.values())
        quoted = ", ".join(f'"{c}"' for c in actual)
        try:
            row = self._db.execute(
                f'SELECT {quoted} FROM "{kind}" '
                f'WHERE "object_id"=? AND "_level"=? LIMIT 1',
                (object_id, level)).fetchone()
        except sqlite3.Error:
            return {}
        if not row:
            return {}
        result: dict = {}
        for i, col in enumerate(actual):
            v = row[i]
            if v is not None and v != "":
                result[col.lower()] = v
        return result

    def _object_pk(self, kind: str, object_id: str) -> int | None:
        row = self._db.execute(
            "SELECT pk FROM map_object WHERE kind=? AND object_id=? "
            "ORDER BY is_custom DESC LIMIT 1",
            (kind, object_id)).fetchone()
        return row[0] if row else None

    def _overrides_rows(self, object_pk: int) -> list[tuple]:
        return self._db.execute(
            "SELECT field_id, value_type, level, pointer, "
            "value_int, value_real, value_text "
            "FROM map_object_field WHERE object_pk=?",
            (object_pk,)).fetchall()

    def _get_chain(self, kind: str, object_id: str) -> list[str]:
        chain, seen, current = [object_id], {object_id}, object_id
        while True:
            row = self._db.execute(
                "SELECT origin_id FROM map_object WHERE kind=? AND object_id=? "
                "ORDER BY is_custom DESC LIMIT 1",
                (kind, current)).fetchone()
            if not row or not row[0] or row[0] == current or row[0] in seen:
                break
            seen.add(row[0])
            chain.append(row[0])
            current = row[0]
        return chain

    @staticmethod
    def _truthy(v) -> bool:
        if v is None:
            return False
        return str(v).strip().lower() in ("1", "true", "yes", "y", "on")

    def _object_use_roles(self, kind: str, object_id: str) -> set[str]:
        if kind == "unit":
            roles: set[str] = set()
            if object_id and object_id[0].isupper():
                roles.add("use_hero")
            if self._truthy(self.effective_value("unit", object_id, "ubdg")):
                roles.add("use_building")
            urac = self.effective_value("unit", object_id, "urac")
            if urac is not None and str(urac).strip().lower() in ("creeps", "critters"):
                roles.add("use_creep")
            roles.add("use_unit")
            return roles
        if kind == "item":
            return {"use_item"}
        if kind == "ability":
            if self._truthy(self.effective_value("ability", object_id, "aher")):
                return {"use_hero"}
            return {"use_unit"}
        return set()

    def _default_level_for(self, kind: str) -> int:
        if kind in LEVELED_KINDS:
            return 0
        return 1

    def _level_cap(self, kind: str, object_id: str) -> int | None:
        """
        Максимальный уровень для leveled-полей.

        ability   → alev   (нет fallback — берём repeat_val из metadata)
        upgrade   → glvl   (fallback: 1, если не выставлено/невалидно)
        doodad    → dvar   (fallback: 1, если не выставлено/невалидно)
        Остальные — без cap (используется repeat_val из metadata).
        """
        if kind == "ability":
            v = self.effective_value("ability", object_id, "alev")
            fallback: int | None = None
        elif kind == "upgrade":
            v = self.effective_value("upgrade", object_id, "glvl")
            fallback = 1
        elif kind == "doodad":
            v = self.effective_value("doodad", object_id, "dvar")
            fallback = 1
        else:
            return None
        try:
            n = int(v)
        except (TypeError, ValueError):
            return fallback
        if n < 1:
            return fallback
        return n

    def _passes_filters(self, meta: FieldMeta, chain: list[str], object_roles: set[str],
                        kind: str | None = None) -> bool:
        if meta.use_specific:
            allowed = {x.strip() for x in meta.use_specific.split(",") if x.strip()}
            if allowed and not (allowed & set(chain)):
                return False
        roles_override = (self._enabled_field_roles.get(
            (kind, meta.origin, meta.field_id)) if kind else None)
        explicitly_enabled = roles_override is not None
        if explicitly_enabled and kind == "unit" and object_roles and roles_override:
            special_roles = {"use_hero", "use_building", "use_creep"}
            matches_role = any(
                (role == "unit" and "use_unit" in object_roles
                 and not (special_roles & object_roles))
                or (role != "unit" and "use_" + role in object_roles)
                for role in roles_override)
            if not matches_role:
                return False
        if object_roles and meta.has_use_flags and not explicitly_enabled:
            meta_roles = set()
            if meta.use_unit: meta_roles.add("use_unit")
            if meta.use_hero: meta_roles.add("use_hero")
            if meta.use_building: meta_roles.add("use_building")
            if meta.use_creep: meta_roles.add("use_creep")
            if meta.use_item: meta_roles.add("use_item")
            if not (meta_roles & object_roles):
                return False
        return True

    def list_object_fields_bulk(self, kind, object_id, include_empty=False):
        chain = self._get_chain(kind, object_id)

        ov_by_fl: dict[tuple[str, int], list[tuple]] = {}
        for cid in reversed(chain):
            pk = self._object_pk(kind, cid)
            if pk is None:
                continue
            rows = self._overrides_rows(pk)
            if kind == "doodad":
                # Older editor builds persisted this synthetic tint on many
                # doodads. It is not a game-data default and overrides the
                # real DoodadData color (often 255/255/255).
                tint_fields = {"dvr1": "r", "dvg1": "g", "dvb1": "b"}
                tint_values: dict[tuple[int, int], dict[str, float]] = {}
                for fid, vt, lv, pt, vi, vr, _vx in rows:
                    channel = tint_fields.get(fid.lower())
                    if channel is not None:
                        value = vr if vt in (1, 2) else vi
                        if value is not None:
                            tint_values.setdefault((lv, pt), {})[channel] = value
                bad_tint_keys = {
                    key for key, colors in tint_values.items()
                    if colors.get("r") == 100
                    and colors.get("g") == 120
                    and colors.get("b") == 100
                }
                if bad_tint_keys:
                    rows = [
                        row for row in rows
                        if not (row[0].lower() in tint_fields
                                and (row[2], row[3]) in bad_tint_keys)
                    ]
            for fid, vt, lv, pt, vi, vr, vx in rows:
                val = vx if vt == 3 else (vr if vt in (1, 2) else vi)
                lst = ov_by_fl.setdefault((fid, lv), [])
                lst[:] = [(p, v, t) for (p, v, t) in lst if p != pt]
                lst.append((pt, val, vt))

        if kind == "doodad":
            tint_fields = {"dvr1": "r", "dvg1": "g", "dvb1": "b"}
            colors: dict[tuple[int, int], dict[str, float]] = {}
            for (fid, lv), values in ov_by_fl.items():
                channel = tint_fields.get(fid.lower())
                if channel is None:
                    continue
                for pt, value, _vt in values:
                    colors.setdefault((lv, pt), {})[channel] = value
            bad_tint_keys = {
                key for key, rgb in colors.items()
                if rgb.get("r") == 100
                and rgb.get("g") == 120
                and rgb.get("b") == 100
            }
            if bad_tint_keys:
                for key in list(ov_by_fl):
                    if key[0].lower() in tint_fields:
                        ov_by_fl[key] = [
                            entry for entry in ov_by_fl[key]
                            if (key[1], entry[0]) not in bad_tint_keys
                        ]
                        if not ov_by_fl[key]:
                            del ov_by_fl[key]

        slk_lv1: dict = {}
        for cid in reversed(chain):
            row = self._slk_row(kind, cid, 1) or {}
            if row:
                slk_lv1 = row
                break
        if not slk_lv1:
            slk_lv1 = self._slk_row(kind, object_id, 1) or {}
        slk_by_level: dict[int, dict] = {1: slk_lv1}

        def slk_for(level: int) -> dict:
            if level in slk_by_level:
                return slk_by_level[level]
            row: dict = {}
            if level != 1:
                for cid in reversed(chain):
                    row = self._slk_row(kind, cid, level) or {}
                    if row:
                        break
            if not row:
                row = slk_lv1
            slk_by_level[level] = row
            return row

        object_roles = self._object_use_roles(kind, object_id)
        cap = self._level_cap(kind, object_id)
        default_lv = self._default_level_for(kind)

        def max_level(meta: FieldMeta) -> int:
            rv = meta.repeat_val or 1
            if rv <= 1:
                return 1
            if cap is not None:
                result = min(cap, rv)
            else:
                result = rv
            # Safety: не терять данные из overrides выше cap.
            # Если glvl/dvar уменьшили, но в БД остались записи уровней
            # выше — показываем их, чтобы пользователь видел свои данные.
            for lv in range(result + 1, rv + 1):
                if (meta.field_id, lv) in ov_by_fl:
                    result = lv
            return result

        result: list[FieldValue] = []

        for meta in self._meta_by_kind.get(kind, []):
            if not self._passes_filters(meta, chain, object_roles, kind):
                continue

            if meta.is_leveled:
                for level in range(1, max_level(meta) + 1):
                    pts = ov_by_fl.get((meta.field_id, level), [])
                    if pts:
                        for pt, ov_val, vt in sorted(pts, key=lambda x: x[0]):
                            result.append(FieldValue(
                                field_id=meta.field_id, value=ov_val,
                                source="modified", value_type=vt,
                                level=level, pointer=pt, meta=meta))
                        continue
                    sval = self._slk_value_by_level(meta, slk_for(level), level)
                    if sval is not None:
                        result.append(FieldValue(
                            field_id=meta.field_id, value=sval,
                            source="standard",
                            value_type=_type_to_wc3_vt(meta.type_code),
                            level=level, pointer=0, meta=meta))
                        continue
                    if include_empty:
                        result.append(FieldValue(
                            field_id=meta.field_id, value=None,
                            source="empty",
                            value_type=_type_to_wc3_vt(meta.type_code),
                            level=level, pointer=0, meta=meta))
                continue

            found = False
            for cand_lv in (0, 1):
                pts = ov_by_fl.get((meta.field_id, cand_lv), [])
                if not pts:
                    continue
                for pt, ov_val, vt in sorted(pts, key=lambda x: x[0]):
                    result.append(FieldValue(
                        field_id=meta.field_id, value=ov_val,
                        source="modified", value_type=vt,
                        level=cand_lv, pointer=pt, meta=meta))
                found = True
                break
            if found:
                continue

            sval = self._slk_value_by_level(meta, slk_for(1), 1)
            if sval is not None:
                field = FieldValue(
                    field_id=meta.field_id, value=sval,
                    source="standard",
                    value_type=_type_to_wc3_vt(meta.type_code),
                    level=default_lv, pointer=0, meta=meta)
                result.append(field)
                continue
            if include_empty:
                field = FieldValue(
                    field_id=meta.field_id, value=None, source="empty",
                    value_type=_type_to_wc3_vt(meta.type_code),
                    level=default_lv, pointer=0, meta=meta)
                result.append(field)

        # Upgrade Art (gar1) is stored as a comma-separated list in the
        # profile text files. Expose one icon field per upgrade level.
        if kind == "upgrade":
            result = [fv for fv in result if fv.field_id.lower() != "gar1"]
            art_meta = self.get_metadata(kind, "gar1")
            art = self.effective_value(kind, object_id, "gar1")
            if art is None:
                art = self.effective_value(kind, object_id, "Art")
            art_parts = [part.strip() for part in str(art or "").split(",")]
            count_value = self.effective_value(kind, object_id, "Requirescount")
            try:
                level_count = int(count_value)
            except (TypeError, ValueError):
                level_count = len(art_parts)
            level_count = max(1, min(level_count, 10))
            legacy_points = (ov_by_fl.get(("gar1", 0), [])
                            or ov_by_fl.get(("gar1", 1), []))
            legacy_parts = []
            if legacy_points:
                legacy_parts = [p.strip() for p in str(
                    sorted(legacy_points, key=lambda x: x[0])[0][1] or "").split(",")]
            for level in range(1, level_count + 1):
                points = ov_by_fl.get(("gar1", level), [])
                if points:
                    for pt, ov_val, vt in sorted(points, key=lambda x: x[0]):
                        value = ov_val
                        parts = [p.strip() for p in str(ov_val or "").split(",")]
                        if len(parts) > 1:
                            value = parts[level - 1] if len(parts) >= level else ""
                        result.append(FieldValue("gar1", value, "modified", vt,
                                                 level, pt, art_meta))
                    continue
                # Older editor builds stored all icons in a single override.
                if len(legacy_parts) > 1:
                    value = legacy_parts[level - 1] if len(legacy_parts) >= level else ""
                    pt, _ov_val, vt = sorted(legacy_points, key=lambda x: x[0])[0]
                    result.append(FieldValue("gar1", value, "modified", vt,
                                             level, pt, art_meta))
                    continue
                value = art_parts[level - 1] if len(art_parts) >= level else ""
                if value or include_empty:
                    result.append(FieldValue(
                        "gar1", value or None, "standard" if value else "empty",
                        _type_to_wc3_vt(art_meta.type_code if art_meta else None),
                        level, 0, art_meta))

        result.sort(key=lambda fv: (
            (fv.meta.category_id_int if fv.meta else 999),
            (fv.meta.sort_key if fv.meta else ""),
            (fv.meta.field_id if fv.meta else ""),
            fv.level, fv.pointer,
        ))
        return result

    def effective_value(self, kind: str, object_id: str, field_id: str,
                        level: int | None = None, pointer: int = 0,
                        _seen=None):
        if _seen is None:
            _seen = set()
        if object_id in _seen:
            return None
        _seen.add(object_id)

        object_pk = self._object_pk(kind, object_id)
        if object_pk is not None:
            if level is None:
                row = self._db.execute(
                    "SELECT value_type, value_int, value_real, value_text "
                    "FROM map_object_field WHERE object_pk=? AND field_id=? "
                    "AND pointer=? ORDER BY level DESC LIMIT 1",
                    (object_pk, field_id, pointer)).fetchone()
            else:
                row = self._db.execute(
                    "SELECT value_type, value_int, value_real, value_text "
                    "FROM map_object_field WHERE object_pk=? AND field_id=? "
                    "AND level=? AND pointer=? LIMIT 1",
                    (object_pk, field_id, level, pointer)).fetchone()
            if row:
                vt, vi, vr, vx = row
                return vx if vt == 3 else (vr if vt in (1, 2) else vi)

        meta = self.get_metadata(kind, field_id)
        slk = self._slk_row(kind, object_id, 1) or {}
        if meta is not None:
            if slk:
                v = self._slk_value_by_level(meta, slk, level or 1)
                if v is not None:
                    return v
        # Profile TXT values can be absent from SLK metadata fields (e.g.
        # upgrade Art and Requirescount), while still present in the base
        # object's imported table row.
        value = slk.get(field_id.lower())
        if value is None and meta is not None and meta.component_index is None:
            value = slk.get((meta.field_name or "").lower())
        if value is not None:
            return value

        origin = self._db.execute(
            "SELECT origin_id FROM map_object WHERE kind=? AND object_id=? "
            "ORDER BY is_custom DESC LIMIT 1",
            (kind, object_id)).fetchone()
        if origin and origin[0] and origin[0] != object_id:
            return self.effective_value(kind, origin[0], field_id, level,
                                        pointer, _seen)
        return None

    def effective_field(self, kind, object_id, field_id, level=None, pointer=0):
        object_pk = self._object_pk(kind, object_id)
        if object_pk is not None:
            if level is None:
                row = self._db.execute(
                    "SELECT value_type, value_int, value_real, value_text "
                    "FROM map_object_field WHERE object_pk=? AND field_id=? "
                    "AND pointer=? ORDER BY level DESC LIMIT 1",
                    (object_pk, field_id, pointer)).fetchone()
            else:
                row = self._db.execute(
                    "SELECT value_type, value_int, value_real, value_text "
                    "FROM map_object_field WHERE object_pk=? AND field_id=? "
                    "AND level=? AND pointer=? LIMIT 1",
                    (object_pk, field_id, level, pointer)).fetchone()
            if row:
                vt, vi, vr, vx = row
                val = vx if vt == 3 else (vr if vt in (1, 2) else vi)
                return FieldValue(field_id, val, "modified", vt,
                                  level or 1, pointer)
        val = self.effective_value(kind, object_id, field_id, level, pointer)
        if val is None:
            return None
        meta = self.get_metadata(kind, field_id)
        vt = _type_to_wc3_vt(meta.type_code if meta else None)
        return FieldValue(field_id, val, "standard", vt, level or 1, pointer)

    def _name_from_preloaded(self, kind, oid, slk, overrides,
                             fallback_slk=None):
        for fid in NAME_FIELDS.get(kind, []):
            if fid in overrides:
                v = overrides[fid][0]
                if name := object_name(v):
                    return name
            v = self._slk_value_legacy(kind, fid, slk)
            if name := object_name(v):
                return name
        if name := object_name(slk.get("name")):
            return name
        if name := OBJECT_PROFILE_NAMES.get((kind, oid)):
            return name
        if kind == "ability":
            tip = object_name(slk.get("tip") or slk.get("tip1"))
            if tip:
                tip = re.sub(r"\s*\(\|c[0-9a-fA-F]{8}.\|r\)$", "", tip)
                return tip
            comment = object_name(slk.get("comments"))
            if match := re.fullmatch(r"\(All \+ (\d+)\)", comment):
                return f"Все характеристики +{match[1]}"
            base = self._ability_base(oid, slk)
            if name := object_name(base.get("name")):
                return name
        if kind in ("buff", "ability", "doodad", "destructable"):
            if name := object_name(slk.get("comment") or slk.get("comments")):
                return name
        # Some effect rows are keyed by their owning ability ID. Their
        # buff-specific text is stored in buff, while the editor name lives
        # in AbilityData; use it as a list-label fallback.
        if kind == "buff" and fallback_slk:
            v = str(fallback_slk.get("name") or "").strip()
            if v:
                return v
        for fid in SUFFIX_FIELDS.get(kind, []):
            if fid in overrides:
                v = overrides[fid][0]
                if v is not None and str(v).strip():
                    return f"{oid} ({v})"
        return oid

    def _icon_from_preloaded(self, kind, slk, overrides, fallback_slk=None):
        for fid in ICON_FIELDS.get(kind, []):
            if fid in overrides:
                v = overrides[fid][0]
                if v:
                    v = str(v).split(",", 1)[0].strip()
                    return str(v)
            v = self._slk_value_legacy(kind, fid, slk)
            if v:
                v = str(v).split(",", 1)[0].strip()
                return str(v)
        if "art" in slk:
            v = slk["art"]
            if v:
                v = str(v).split(",", 1)[0].strip()
                return str(v)
        if kind in ("buff", "ability") and fallback_slk:
            v = str(fallback_slk.get("art") or "").split(",", 1)[0].strip()
            if v:
                return v
        fid = GROUP_FIELDS.get(kind)
        category = overrides.get(fid)
        category_value = category[0] if category else self._slk_value_legacy(kind, fid, slk) if fid else None
        return self._category_icon(kind, category_value)

    def _ability_base(self, object_id, profile):
        code = str(profile.get("code") or "").strip()
        return self._slk_row("ability", code) if code and code != object_id else {}

    def _suffix_from_preloaded(self, kind, slk, overrides):
        for fid in SUFFIX_FIELDS.get(kind, []):
            if fid in overrides:
                v = overrides[fid][0]
                if v:
                    return str(v)
            v = self._slk_value_legacy(kind, fid, slk)
            if v:
                return str(v)
        if "editorsuffix" in slk:
            return str(slk["editorsuffix"])
        return ""

    def _group_from_preloaded(self, kind, oid, slk, overrides, folder_path):
        if folder_path:
            return folder_path

        def get_val(fid):
            if fid in overrides:
                v = overrides[fid][0]
                if v is not None and v != "":
                    return str(v).strip()
            v = self._slk_value_legacy(kind, fid, slk)
            return str(v).strip() if v is not None and v != "" else None

        def is_true(val):
            if val is None:
                return False
            return str(val).strip().lower() in ("1", "true", "yes", "y", "on")

        if kind == "unit":
            race = get_val("urac")
            race_lbl = (GROUP_LABELS.get(race, GROUP_LABELS.get(race.lower(), race))
                        if race else "Другое")
            if not race_lbl:
                race_lbl = "Другое"
            campaign = "Кампания" if is_true(get_val("ucam")) else "Сражения"
            if oid and oid[0].isupper():
                cat = "Герои"
            elif is_true(get_val("ubdg")):
                cat = "Здания"
            elif is_true(get_val("uspe")):
                cat = "Особые"
            else:
                cat = "Войска"
            return f"{race_lbl}/{campaign}/{cat}"
        elif kind == "item":
            cls = get_val("icla")
            cls_lbl = (GROUP_LABELS.get(cls, GROUP_LABELS.get(cls.lower(), cls))
                       if cls else "Разные")
            return f"Предметы/{cls_lbl}"
        elif kind == "ability" and is_true(get_val("aite")):
            return "Предметы"
        else:
            gfield = GROUP_FIELDS.get(kind)
            if gfield:
                v = get_val(gfield)
                if v:
                    category = object_category(kind, v)
                    return category[0] if category else GROUP_LABELS.get(v, GROUP_LABELS.get(v.lower(), v))
        return "Другое"

    def _display_name(self, kind: str, object_id: str) -> str:
        for field_id in NAME_FIELDS.get(kind, []):
            v = self.effective_value(kind, object_id, field_id)
            if name := object_name(v):
                return name
        if name := OBJECT_PROFILE_NAMES.get((kind, object_id)):
            return name
        if kind in ("buff", "ability", "doodad", "destructable"):
            base_id = self._get_chain(kind, object_id)[-1]
            name = self._name_from_preloaded(kind, base_id, self._slk_row(kind, base_id), {})
            if name != base_id:
                return name
        if kind == "buff":
            for field_id in ("anam", "Name"):
                v = self.effective_value("ability", object_id, field_id)
                if v is not None and str(v).strip():
                    return str(v).strip()
        for field_id in SUFFIX_FIELDS.get(kind, []):
            v = self.effective_value(kind, object_id, field_id)
            if v is not None and str(v).strip():
                return f"{object_id} ({v})"
        return object_id

    def _buff_ability_display(self):
        """Reuse an owning ability's artwork when its references agree."""
        if self._buff_display is not None:
            return self._buff_display
        cols = self._slk_cols.get("ability", {})
        available = [key for key in cols if key in ("name", "art")
                     or re.fullmatch(r"(?:buffid|efctid)\d*", key)]
        result = {}
        linked = {}
        if available and self._slk_table_exists.get("ability"):
            query_columns = ", ".join(f'"{cols[key]}"' for key in available)
            rows = self._db.execute(
                f'SELECT object_id, _level, {query_columns} FROM ability ORDER BY _level, object_id')
            own_art = {}
            for oid, level, *values in rows:
                fields = dict(zip(available, values))
                icon = str(fields.get("art") or "").split(",", 1)[0].strip()
                if level == 1:
                    name = fields.get("name")
                    result[oid] = {"name": name, "art": icon}
                    own_art[oid] = icon
                icon = icon or own_art.get(oid)
                if not icon or icon in ("_", "-"):
                    continue
                for key, field in fields.items():
                    if key.startswith(("buffid", "efctid")) and field:
                        for buff in re.split(r"[,;\s]+", str(field)):
                            if len(buff) == 4:
                                linked.setdefault(buff, {})[self._asset_key(icon)] = icon
            for oid, icons in linked.items():
                if len(icons) == 1:
                    fallback = result.setdefault(oid, {})
                    if not fallback.get("art"):
                        fallback["art"] = next(iter(icons.values()))
        self._buff_display = result
        return result

    def _icon(self, kind: str, object_id: str) -> str:
        for fid in ICON_FIELDS.get(kind, []):
            v = (self.effective_value(kind, object_id, fid, level=1)
                 if kind == "upgrade" else
                 self.effective_value(kind, object_id, fid))
            if v:
                value = str(v).strip()
                value = value.split(",", 1)[0].strip()
                return value
        if kind == "buff":
            for fid in ("aart", "Art"):
                v = self.effective_value("ability", object_id, fid)
                if v:
                    return str(v).split(",", 1)[0].strip()
            for base_id in self._get_chain(kind, object_id):
                art = self._buff_ability_display().get(base_id, {}).get("art")
                if art:
                    return art
        if kind == "ability":
            base_id = self._get_chain(kind, object_id)[-1]
            art = self._ability_base(base_id, self._slk_row(kind, base_id)).get("art")
            if art:
                return str(art).split(",", 1)[0].strip()
        fid = GROUP_FIELDS.get(kind)
        category = self.effective_value(kind, object_id, fid) if kind in ("doodad", "destructable") else None
        return self._category_icon(kind, category)

    @staticmethod
    def _category_icon(kind, value):
        category = object_category(kind, value)
        return (f"ReplaceableTextures\\WorldEditUI\\Doodad-{category[1]}.blp"
                if category else DEFAULT_ICON)

    def _editor_suffix(self, kind: str, object_id: str) -> str:
        for fid in SUFFIX_FIELDS.get(kind, []):
            v = self.effective_value(kind, object_id, fid)
            if v:
                return str(v)
        return ""

    def _group_key(self, kind, object_id, folder_path):
        if folder_path:
            return folder_path

        def get_val(fid):
            v = self.effective_value(kind, object_id, fid)
            return str(v).strip() if v is not None else None

        def is_true(val):
            if val is None:
                return False
            return str(val).strip().lower() in ("1", "true", "yes", "y", "on")

        if kind == "unit":
            race = get_val("urac")
            race_lbl = (GROUP_LABELS.get(race, GROUP_LABELS.get(race.lower(), race))
                        if race else "Другое")
            if not race_lbl:
                race_lbl = "Другое"
            campaign = "Кампания" if is_true(get_val("ucam")) else "Сражения"
            if object_id and object_id[0].isupper():
                cat = "Герои"
            elif is_true(get_val("ubdg")):
                cat = "Здания"
            elif is_true(get_val("uspe")):
                cat = "Особые"
            else:
                cat = "Войска"
            return f"{race_lbl}/{campaign}/{cat}"
        elif kind == "item":
            cls = get_val("icla")
            cls_lbl = (GROUP_LABELS.get(cls, GROUP_LABELS.get(cls.lower(), cls))
                       if cls else "Разные")
            return f"Предметы/{cls_lbl}"
        elif kind == "ability" and is_true(get_val("aite")):
            return "Предметы"
        else:
            gfield = GROUP_FIELDS.get(kind)
            if gfield:
                v = get_val(gfield)
                if v:
                    category = object_category(kind, v)
                    return category[0] if category else GROUP_LABELS.get(v, GROUP_LABELS.get(v.lower(), v))
        return "Другое"

    def _row_from_mo(self, kind, oid, origin_id, is_custom, folder_path,
                     created_at, updated_at) -> ObjectRow:
        return ObjectRow(
            kind=kind, object_id=oid, origin_id=origin_id,
            is_custom=is_custom, is_modified=True,
            folder_path=folder_path, created_at=created_at,
            updated_at=updated_at,
            display_name=self._display_name(kind, oid),
            icon_path=self._icon(kind, oid),
            group_key=self._group_key(kind, oid, folder_path),
            editor_suffix=self._editor_suffix(kind, oid),
        )

    def _row_from_slk(self, kind, oid, mo: tuple | None) -> ObjectRow:
        if mo:
            origin_id, folder_path, created_at, updated_at = mo
            return self._row_from_mo(kind, oid, origin_id, False,
                                     folder_path, created_at, updated_at)
        return ObjectRow(
            kind=kind, object_id=oid, origin_id=None,
            is_custom=False, is_modified=False,
            folder_path=None, created_at=None, updated_at=None,
            display_name=self._display_name(kind, oid),
            icon_path=self._icon(kind, oid),
            group_key=self._group_key(kind, oid, None),
            editor_suffix=self._editor_suffix(kind, oid),
        )

    def get_object(self, kind: str, object_id: str) -> ObjectRow | None:
        mo = self._db.execute(
            "SELECT origin_id, is_custom, folder_path, created_at, updated_at "
            "FROM map_object WHERE kind=? AND object_id=? "
            "ORDER BY is_custom DESC LIMIT 1",
            (kind, object_id)).fetchone()
        if mo:
            origin_id, is_custom, fp, ca, ua = mo
            return self._row_from_mo(kind, object_id, origin_id,
                                     bool(is_custom), fp, ca, ua)
        if self._slk_exists_with_id(kind, object_id):
            return self._row_from_slk(kind, object_id, None)
        return None

    def list_standard(self, kind: str) -> list[ObjectRow]:
        if not self._slk_table_exists.get(kind):
            return []
        cols = self._slk_cols.get(kind, {})
        if not cols:
            return []
        actual = list(cols.values())
        quoted = ", ".join(f'"{c}"' for c in actual)
        slk_data: dict[str, dict] = {}
        try:
            for row in self._db.execute(
                    f'SELECT "object_id", {quoted} FROM "{kind}" '
                    f'WHERE "_level"=1').fetchall():
                oid = row[0]
                if not oid:
                    continue
                d = {}
                for i, col in enumerate(actual):
                    v = row[i + 1]
                    if v is not None and v != "":
                        d[col.lower()] = v
                if d:
                    slk_data[oid] = d
        except sqlite3.Error:
            return []

        ability_display = self._buff_ability_display() if kind == "buff" else {}

        mo_meta: dict[str, tuple] = {}
        mo_pks: dict[str, int] = {}
        pk_to_oid: dict[int, str] = {}
        try:
            for row in self._db.execute(
                    "SELECT pk, object_id, origin_id, folder_path, "
                    "created_at, updated_at "
                    "FROM map_object WHERE kind=? AND is_custom=0",
                    (kind,)).fetchall():
                pk, oid, origin, fp, ca, ua = row
                if not oid:
                    continue
                mo_meta[oid] = (origin, fp, ca, ua)
                mo_pks[oid] = pk
                pk_to_oid[pk] = oid
        except sqlite3.Error:
            pass

        mo_overrides: dict[str, dict] = {}
        if mo_pks:
            placeholders = ",".join("?" * len(mo_pks))
            try:
                rows = self._db.execute(
                    f"SELECT object_pk, field_id, value_type, level, "
                    f"value_int, value_real, value_text "
                    f"FROM map_object_field WHERE object_pk IN ({placeholders}) "
                    f"AND pointer=0 AND level IN (0, 1)",
                    tuple(mo_pks.values())).fetchall()
                for pk, fid, vt, lv, vi, vr, vx in rows:
                    oid = pk_to_oid.get(pk)
                    if oid is None:
                        continue
                    val = vx if vt == 3 else (vr if vt in (1, 2) else vi)
                    if (fid not in mo_overrides.get(oid, {})
                            or lv > mo_overrides[oid][fid][2]):
                        mo_overrides.setdefault(oid, {})[fid] = (val, vt, lv)
            except sqlite3.Error:
                pass
        for oid in mo_overrides:
            mo_overrides[oid] = {
                k: (v[0], v[1]) for k, v in mo_overrides[oid].items()}

        standard_ids = slk_data.keys()
        if kind == "ability" and "code" in cols:
            # Profiles also contain base templates and visual overrides.
            # Keep them available for lookups and existing map modifications.
            standard_ids = {oid for oid, row in slk_data.items()
                            if len(str(row.get("code") or "").strip()) == 4}
        all_ids = sorted(set(standard_ids) | set(mo_meta))
        result: list[ObjectRow] = []
        for oid in all_ids:
            if not oid:
                continue
            try:
                slk = slk_data.get(oid, {})
                ov = mo_overrides.get(oid, {})
                fallback_slk = ability_display.get(oid)
                if kind == "ability" and slk.get("code") != oid:
                    fallback_slk = slk_data.get(slk.get("code"))
                meta = mo_meta.get(oid)
                folder_path = meta[1] if meta else None
                result.append(ObjectRow(
                    kind=kind, object_id=oid,
                    origin_id=meta[0] if meta else None,
                    is_custom=False, is_modified=bool(meta),
                    folder_path=folder_path,
                    created_at=meta[2] if meta else None,
                    updated_at=meta[3] if meta else None,
                    display_name=self._name_from_preloaded(
                        kind, oid, slk, ov, fallback_slk),
                    icon_path=self._icon_from_preloaded(kind, slk, ov, fallback_slk),
                    group_key=self._group_from_preloaded(
                        kind, oid, slk, ov, folder_path),
                    editor_suffix=self._suffix_from_preloaded(kind, slk, ov),
                ))
            except Exception as e:
                print(f"[!] {kind}/{oid}: {e}")
                continue
        return result

    def list_custom(self, kind: str) -> list[ObjectRow]:
        rows = self._db.execute(
            "SELECT object_id, origin_id, folder_path, created_at, updated_at "
            "FROM map_object WHERE kind=? AND is_custom=1 AND object_id <> '' "
            "ORDER BY object_id", (kind,)).fetchall()
        return [self._row_from_mo(kind, r[0], r[1], True, r[2], r[3], r[4])
                for r in rows]

    def list_modified_standard(self, kind: str) -> list[ObjectRow]:
        rows = self._db.execute(
            "SELECT object_id, origin_id, folder_path, created_at, updated_at "
            "FROM map_object WHERE kind=? AND is_custom=0 AND object_id <> '' "
            "ORDER BY object_id", (kind,)).fetchall()
        return [self._row_from_mo(kind, r[0], r[1], False, r[2], r[3], r[4])
                for r in rows]

    def list_all(self, kind: str) -> list[ObjectRow]:
        return self.list_standard(kind) + self.list_custom(kind)

    def list_active_kinds(self) -> list[str]:
        result = []
        for kind in EDITABLE_KINDS:
            has_slk = False
            if self._slk_table_exists.get(kind):
                try:
                    has_slk = self._db.execute(
                        f'SELECT 1 FROM "{kind}" LIMIT 1').fetchone() is not None
                except sqlite3.Error:
                    pass
            has_mo = self._db.execute(
                "SELECT 1 FROM map_object WHERE kind=? LIMIT 1",
                (kind,)).fetchone() is not None
            if has_slk or has_mo:
                result.append(kind)
        return result

    def validate_id(self, kind: str, new_id: str) -> tuple[bool, str]:
        ok, reason = _is_valid_object_id(new_id)
        if not ok:
            return ok, reason
        if self._db.execute(
                "SELECT 1 FROM map_object WHERE kind=? AND object_id=?",
                (kind, new_id)).fetchone():
            return False, f"ID '{new_id}' уже используется в карте"
        if self._slk_exists_with_id(kind, new_id):
            return False, f"ID '{new_id}' совпадает со стандартным объектом"
        return True, ""

    def suggest_id(self, kind: str, prefix: str = "",
                   source_id: str = "") -> str:
        """Сгенерировать свободный ID.

        Приоритеты:
          1. Если задан source_id — «следующий после него»:
             h099 → h100 → h101 … h999 → hA00 → hA01 … → hZ99 → ha00 …
          2. Иначе — по подсказке prefix: prefix + 000, 001, …, 999,
             затем base-36-хвост.

        kind учитывается (UNIQUE в БД — по (kind, object_id)):
        h099 для unit и h099 для item — разные объекты, конфликта нет.
        """
        # 1) Инкремент от source_id
        if source_id:
            result = self._suggest_after(kind, source_id)
            if result:
                return result

        # 2) Генерация от prefix
        clean = re.sub(r"[^A-Za-z0-9]", "", (prefix or ""))[:4]
        if not clean:
            clean = "X"

        need = 4 - len(clean)

        if need <= 0:
            # prefix уже 4 символа — пробуем его, потом base-36-инкремент
            if self.validate_id(kind, clean)[0]:
                return clean
            for i in range(1, 36 ** 4):
                cand = self._incr_base36(clean, i)
                if cand and self.validate_id(kind, cand)[0]:
                    return cand
            raise RuntimeError("Не удалось сгенерировать свободный ID")

        # 2.1) Сначала — десятичные суффиксы 0..9…9 (need цифр)
        max_dec = 10 ** need - 1
        for n in range(max_dec + 1):
            cand = clean + str(n).zfill(need)
            if len(cand) != 4:
                continue
            if self.validate_id(kind, cand)[0]:
                return cand

        # 2.2) Затем base-36-хвост (A00, A01, …)
        for n in range(max_dec + 1, 36 ** need):
            tail = _encode_base36(n, need)
            if not tail:
                continue
            cand = clean + tail
            if len(cand) != 4:
                continue
            if self.validate_id(kind, cand)[0]:
                return cand

        raise RuntimeError("Не удалось сгенерировать свободный ID")

    def _suggest_after(self, kind: str, source_id: str) -> str | None:
        """Следующий валидный ID после source_id.

        Логика:
          • source_id = [prefix][N цифр]:
              N+1, N+2, … пока влезает в длину (h099→h100 … h999);
              при переполнении — базовая буква в старший разряд:
              h999 → hA00, hA00 → hA01, … hZ99 → ha00 (сначала A-Z,
              потом a-z). Всё в пределах 4 символов.

          • source_id оканчивается на не-цифру — перебираем base-36
            «вперёд» (h00A → h00B → … → h00Z → h010).

        Возвращает None, если не удалось (тогда сработает suggest_id(prefix)).
        """
        if not source_id or len(source_id) != 4:
            return None

        # ── case 1: оканчивается цифрами ──
        m = re.match(r"^(.*?)(\d+)$", source_id)
        if m:
            prefix = m.group(1)        # "h"
            num_str = m.group(2)       # "099"
            try:
                n = int(num_str)
            except ValueError:
                return None
            num_len = len(num_str)

            # 1.1 десятичный инкремент до переполнения
            for delta in range(1, 10 ** num_len):
                new_n = n + delta
                new_str = str(new_n)
                if len(new_str) > num_len:
                    break  # переполнение — идём в base-36
                cand = prefix + new_str.zfill(num_len)
                if len(cand) == 4 and self.validate_id(kind, cand)[0]:
                    return cand

            # 1.2 переполнение: заменяем первый разряд числовой части буквой
            # h999 → hA00, hA99 → hB00, …, hZ99 → ha00
            if num_len >= 2:
                tail_len = num_len - 1
                for letter_set in ("ABCDEFGHIJKLMNOPQRSTUVWXYZ",
                                   "abcdefghijklmnopqrstuvwxyz"):
                    for letter in letter_set:
                        for i in range(10 ** tail_len):
                            cand = prefix + letter + str(i).zfill(tail_len)
                            if len(cand) != 4:
                                continue
                            if self.validate_id(kind, cand)[0]:
                                return cand
            return None

        # ── case 2: оканчивается не-цифрой (h00A) ──
        # Пробуем base-36-инкремент по всей строке.
        for step in range(1, 1000):
            cand = self._incr_base36(source_id, step)
            if not cand:
                break
            if len(cand) == 4 and self.validate_id(kind, cand)[0]:
                return cand
        return None

    @staticmethod
    def _incr_base36(s: str, step: int) -> str:
        """s + step в base-36 (0-9A-Z). '' если не влезает в len(s)."""
        if not s or len(s) > 4 or step < 1:
            return ""
        val = 0
        for ch in s.upper():
            if ch not in _BASE36_DIGITS:
                return ""
            val = val * 36 + _BASE36_DIGITS.index(ch)
        val += step
        return _encode_base36(val, len(s))

    def _insert_field(self, object_pk: int, field_id: str, value_type: int,
                      level: int = 1, pointer: int = 0,
                      value_int=None, value_real=None, value_text=None,
                      field_flags: int = 0) -> None:
        ord_row = self._db.execute(
            "SELECT COALESCE(MAX(ord), -1) + 1 FROM map_object_field "
            "WHERE object_pk=?", (object_pk,)).fetchone()
        ord_val = ord_row[0] if ord_row else 0
        self._db.execute("""
            INSERT INTO map_object_field
            (object_pk, field_id, value_type, level, pointer,
             value_int, value_real, value_text, field_flags, ord)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (object_pk, field_id, value_type, level, pointer,
              value_int, value_real, value_text, field_flags, ord_val))

    def _coerce_value(self, kind, field_id, value, vt):
        meta = self.get_metadata(kind, field_id)
        is_bool = bool(meta and meta.type_code == "bool")
        if value is None or value == "":
            if vt == 3:
                return 3, None, None, ""
            if vt in (1, 2):
                return vt, None, 0.0, None
            return 0, 0, None, None
        if vt == 3:
            return 3, None, None, str(value)
        if vt in (1, 2):
            try:
                return vt, None, float(value), None
            except (TypeError, ValueError):
                raise ValueError(f"Не число: {value!r}")
        if is_bool:
            if isinstance(value, bool):
                return 0, int(value), None, None
            s = str(value).strip().lower()
            if s in ("1", "true", "yes", "y", "on"):
                return 0, 1, None, None
            if s in ("0", "false", "no", "n", "off", ""):
                return 0, 0, None, None
            raise ValueError(f"Не bool: {value!r}")
        try:
            return 0, int(value), None, None
        except (TypeError, ValueError):
            raise ValueError(f"Не целое: {value!r}")

    def create_object(self, kind: str, base_id: str, new_id: str,
                      folder_path: str | None = None) -> str:
        ok, reason = self.validate_id(kind, new_id)
        if not ok:
            raise ValueError(reason)
        has_slk = self._slk_exists_with_id(kind, base_id)
        has_mo = self._db.execute(
            "SELECT 1 FROM map_object WHERE kind=? AND object_id=?",
            (kind, base_id)).fetchone() is not None
        if not has_slk and not has_mo:
            raise ValueError(f"Базовый объект '{base_id}' не найден")
        folder_path = _normalize_folder(folder_path)
        self._db.execute(
            "INSERT INTO map_object "
            "(kind, object_id, origin_id, is_custom, folder_path) "
            "VALUES (?, ?, ?, 1, ?)",
            (kind, new_id, base_id, folder_path))
        if folder_path:
            try:
                self._db.execute(
                    "INSERT OR IGNORE INTO map_folder (kind, path) "
                    "VALUES (?, ?)", (kind, folder_path))
            except sqlite3.Error:
                pass
        self._db.commit()
        self._rebuild_reference_edges_for_object(kind, new_id)
        self._rebuild_asset_edges_for_object(kind, new_id)
        return new_id

    def copy_object(self, kind, source_id, new_id, folder_path=None) -> str:
        return self.create_object(kind, source_id, new_id, folder_path)

    def clone_object(self, kind: str, source_id: str, new_id: str,
                     folder_path: str | None = None) -> str:
        ok, reason = self.validate_id(kind, new_id)
        if not ok:
            raise ValueError(reason)

        src_pk = self._object_pk(kind, source_id)
        folder_path = _normalize_folder(folder_path)

        if src_pk is None:
            if not self._slk_exists_with_id(kind, source_id):
                raise ValueError(f"Объект '{source_id}' не найден")
            return self.create_object(kind, source_id, new_id, folder_path)

        row = self._db.execute(
            "SELECT origin_id FROM map_object WHERE pk=?", (src_pk,)).fetchone()
        origin_id = (row[0] if row else None) or source_id

        cur = self._db.execute(
            "INSERT INTO map_object "
            "(kind, object_id, origin_id, is_custom, folder_path) "
            "VALUES (?, ?, ?, 1, ?)",
            (kind, new_id, origin_id, folder_path))
        new_pk = cur.lastrowid

        self._db.execute(
            "INSERT INTO map_object_field "
            "(object_pk, field_id, value_type, level, pointer, "
            " value_int, value_real, value_text, field_flags, ord) "
            "SELECT ?, field_id, value_type, level, pointer, "
            "value_int, value_real, value_text, field_flags, ord "
            "FROM map_object_field WHERE object_pk=?",
            (new_pk, src_pk))

        if folder_path:
            try:
                self._db.execute(
                    "INSERT OR IGNORE INTO map_folder (kind, path) "
                    "VALUES (?, ?)", (kind, folder_path))
            except sqlite3.Error:
                pass

        self._db.commit()
        self._rebuild_reference_edges_for_object(kind, new_id)
        self._rebuild_asset_edges_for_object(kind, new_id)
        return new_id

    def delete_object(self, kind, object_id) -> bool:
        row = self._db.execute(
            "SELECT pk, is_custom FROM map_object WHERE kind=? AND object_id=? "
            "ORDER BY is_custom DESC LIMIT 1",
            (kind, object_id)).fetchone()
        if not row:
            return False
        pk, is_custom = row
        if not is_custom:
            raise ValueError("Нельзя удалить модифицированный стандарт")
        self._db.execute("DELETE FROM map_object WHERE pk=?", (pk,))
        self._db.execute(
            "DELETE FROM map_reference_edge WHERE source_kind=? AND source_id=?",
            (kind, object_id))
        self._db.execute(
            "DELETE FROM map_asset_edge WHERE source_kind=? AND source_id=?",
            (kind, object_id))
        self._db.commit()
        return True

    def reset_to_standard(self, kind, object_id) -> bool:
        row = self._db.execute(
            "SELECT pk, is_custom FROM map_object WHERE kind=? AND object_id=? "
            "ORDER BY is_custom ASC LIMIT 1",
            (kind, object_id)).fetchone()
        if not row:
            return False
        pk, is_custom = row
        if is_custom:
            raise ValueError("Нельзя сбросить кастомный объект")
        self._db.execute("DELETE FROM map_object WHERE pk=?", (pk,))
        self._db.commit()
        self._rebuild_reference_edges_for_object(kind, object_id)
        self._rebuild_asset_edges_for_object(kind, object_id)
        return True

    def rename_object(self, kind, old_id, new_id) -> str:
        if old_id == new_id:
            return old_id
        row = self._db.execute(
            "SELECT pk, is_custom FROM map_object WHERE kind=? AND object_id=? "
            "ORDER BY is_custom DESC LIMIT 1",
            (kind, old_id)).fetchone()
        if not row:
            raise ValueError(f"Объект '{old_id}' не найден")
        pk, is_custom = row
        if not is_custom:
            raise ValueError("Переименование модиф. стандарта запрещено")
        ok, reason = self.validate_id(kind, new_id)
        if not ok:
            raise ValueError(reason)
        self._db.execute("UPDATE map_object SET object_id=? WHERE pk=?",
                         (new_id, pk))
        self._db.execute(
            "UPDATE map_object SET origin_id=? "
            "WHERE kind=? AND origin_id=? AND pk<>? AND is_custom=1",
            (new_id, kind, old_id, pk))
        self._db.execute(
            "UPDATE map_reference_edge SET source_id=? "
            "WHERE source_kind=? AND source_id=?",
            (new_id, kind, old_id))
        self._db.execute(
            "UPDATE map_asset_edge SET source_id=? "
            "WHERE source_kind=? AND source_id=?",
            (new_id, kind, old_id))
        self._db.commit()
        return new_id

    def set_field(self, kind, object_id, field_id, value, *,
                  level=1, pointer=0, value_type=None) -> None:
        if value is None or isinstance(value, str) and not value.strip():
            meta = self.get_metadata(kind, field_id)
            if field_id in NAME_FIELDS.get(kind, ()) or (meta and not meta.can_be_empty):
                raise ValueError(f"Поле {field_id} не допускает пустое значение")
            value = ""
        object_pk = self._object_pk(kind, object_id)
        if object_pk is None:
            if not self._slk_exists_with_id(kind, object_id):
                raise ValueError(f"Объект '{object_id}' ({kind}) не найден")
            cur = self._db.execute(
                "INSERT INTO map_object "
                "(kind, object_id, origin_id, is_custom) "
                "VALUES (?, ?, ?, 0)",
                (kind, object_id, object_id))
            object_pk = cur.lastrowid
        meta = self.get_metadata(kind, field_id)
        if value_type is None:
            value_type = _type_to_wc3_vt(meta.type_code if meta else None)
        vt, vi, vr, vx = self._coerce_value(kind, field_id, value, value_type)
        row = self._db.execute(
            "SELECT field_flags FROM map_object_field "
            "WHERE object_pk=? AND field_id=? AND level=? AND pointer=?",
            (object_pk, field_id, level, pointer)).fetchone()
        old_flags = (row[0] or 0) if row else 0
        self._db.execute(
            "DELETE FROM map_object_field "
            "WHERE object_pk=? AND field_id=? AND level=? AND pointer=?",
            (object_pk, field_id, level, pointer))
        self._insert_field(object_pk, field_id, vt, level, pointer,
                           value_int=vi, value_real=vr, value_text=vx,
                           field_flags=old_flags)
        self._db.commit()
        meta = self.get_metadata(kind, field_id)
        if meta and _kind_for_ref(meta.type_code):
            self._rebuild_reference_edges_for_object(kind, object_id)
        if meta and self._asset_metadata([meta]):
            self._rebuild_asset_edges_for_object(kind, object_id)

    def clear_field(self, kind, object_id, field_id, *,
                    level=1, pointer=0) -> bool:
        object_pk = self._object_pk(kind, object_id)
        if object_pk is None:
            return False
        cur = self._db.execute(
            "DELETE FROM map_object_field "
            "WHERE object_pk=? AND field_id=? AND level=? AND pointer=?",
            (object_pk, field_id, level, pointer))
        self._db.commit()
        meta = self.get_metadata(kind, field_id)
        if meta and _kind_for_ref(meta.type_code):
            self._rebuild_reference_edges_for_object(kind, object_id)
        if meta and self._asset_metadata([meta]):
            self._rebuild_asset_edges_for_object(kind, object_id)
        return cur.rowcount > 0

    def is_field_modified(self, kind, object_id, field_id, level=1,
                          pointer=0) -> bool:
        object_pk = self._object_pk(kind, object_id)
        if object_pk is None:
            return False
        return self._db.execute(
            "SELECT 1 FROM map_object_field "
            "WHERE object_pk=? AND field_id=? AND level=? AND pointer=? LIMIT 1",
            (object_pk, field_id, level, pointer)).fetchone() is not None

    def set_folder(self, kind, object_id, folder_path) -> None:
        folder_path = _normalize_folder(folder_path)
        object_pk = self._object_pk(kind, object_id)
        if object_pk is None:
            if not self._slk_exists_with_id(kind, object_id):
                raise ValueError(f"Объект '{object_id}' не найден")
            self._db.execute(
                "INSERT INTO map_object "
                "(kind, object_id, origin_id, is_custom, folder_path) "
                "VALUES (?, ?, ?, 0, ?)",
                (kind, object_id, object_id, folder_path))
        else:
            self._db.execute(
                "UPDATE map_object SET folder_path=? WHERE pk=?",
                (folder_path, object_pk))
        if folder_path:
            try:
                self._db.execute(
                    "INSERT OR IGNORE INTO map_folder (kind, path) "
                    "VALUES (?, ?)", (kind, folder_path))
            except sqlite3.Error:
                pass
        self._db.commit()

    def create_folder(self, kind: str, path: str) -> bool:
        path = _normalize_folder(path)
        if not path:
            return False
        try:
            self._db.execute(
                "INSERT OR IGNORE INTO map_folder (kind, path) VALUES (?, ?)",
                (kind, path))
            self._db.commit()
            return True
        except sqlite3.Error:
            return False

    def delete_folder(self, kind: str, path: str) -> None:
        path = _normalize_folder(path)
        if not path:
            return
        self._db.execute(
            "DELETE FROM map_folder WHERE kind=? AND (path=? OR instr(path,?)=1)",
            (kind, path, path + "/"))
        self._db.execute(
            "UPDATE map_object SET folder_path=NULL "
            "WHERE kind=? AND (folder_path=? OR instr(folder_path,?)=1)",
            (kind, path, path + "/"))
        self._db.commit()

    def list_folders(self, kind: str) -> list[str]:
        paths: set[str] = set()
        try:
            for (p,) in self._db.execute(
                    "SELECT DISTINCT folder_path FROM map_object "
                    "WHERE kind=? AND folder_path IS NOT NULL "
                    "AND folder_path <> ''", (kind,)):
                paths.add(p)
        except sqlite3.Error:
            pass
        try:
            for (p,) in self._db.execute(
                    "SELECT path FROM map_folder WHERE kind=?", (kind,)):
                paths.add(p)
        except sqlite3.Error:
            pass
        return sorted(paths)

    def list_folder_tree(self, kind: str) -> dict[str, list[str]]:
        paths = self.list_folders(kind)
        tree: dict[str, list[str]] = {"": []}
        for path in paths:
            parts = path.split("/")
            for i in range(len(parts)):
                parent = "/".join(parts[:i])
                child = "/".join(parts[:i + 1])
                tree.setdefault(child, [])
                tree.setdefault(parent, [])
                if child not in tree[parent]:
                    tree[parent].append(child)
        for k in tree:
            tree[k].sort()
        return tree

    def rename_folder(self, kind: str, old_path: str, new_path: str) -> int:
        old_path = _normalize_folder(old_path)
        new_path = _normalize_folder(new_path)
        if not old_path or not new_path:
            return 0
        if new_path == old_path:
            return 0
        if new_path.casefold().startswith(old_path.casefold() + "/"):
            raise ValueError("Нельзя переместить папку внутрь себя")
        paths = self.list_folder_tree(kind)
        if new_path in paths:
            raise ValueError("Такая папка уже существует")
        with self._db:
            for table, column in (("map_folder", "path"), ("map_object", "folder_path")):
                changed = self._db.execute(
                    f"UPDATE {table} SET {column}=? || substr({column},length(?)+1) "
                    f"WHERE kind=? AND ({column}=? OR instr({column},? || '/')=1)",
                    (new_path, old_path, kind, old_path, old_path)).rowcount
        return changed

    def find_dangling_refs(self, kind, object_id) -> list[tuple[str, str]]:
        result = []
        for m in self._meta_by_kind.get(kind, []):
            ref_kind = _kind_for_ref(m.type_code)
            if not ref_kind:
                continue
            val = self.effective_value(kind, object_id, m.field_id)
            if not val:
                continue
            for ref in str(val).split(","):
                ref = ref.strip()
                if len(ref) != 4:
                    continue
                exists = (self._slk_exists_with_id(ref_kind, ref) or
                          self._db.execute(
                              "SELECT 1 FROM map_object "
                              "WHERE kind=? AND object_id=?",
                              (ref_kind, ref)).fetchone() is not None)
                if not exists:
                    result.append((m.field_id, ref))
        return result

    def bulk_effective_values(self, kind, field_ids, level=1):
        result: dict[str, dict[str, object]] = {}
        if not field_ids:
            return result
        if self._slk_table_exists.get(kind):
            actual_map: dict[str, str] = {}
            for fid in field_ids:
                meta = self.get_metadata(kind, fid)
                if meta is None:
                    continue
                actual = self._slk_column_for(kind, meta, level)
                if actual:
                    actual_map[fid] = actual
            if actual_map:
                actuals = list(actual_map.values())
                quoted = ", ".join(f'"{a}"' for a in actuals)
                try:
                    rows = self._db.execute(
                        f'SELECT "object_id", {quoted} FROM "{kind}" '
                        f'WHERE "_level"=?', (level,)).fetchall()
                except sqlite3.Error:
                    rows = []
                for row in rows:
                    oid = row[0]
                    if not oid:
                        continue
                    for i, fid in enumerate(actual_map.keys()):
                        v = row[i + 1]
                        if v is not None and v != "":
                            result.setdefault(oid, {})[fid] = v
        placeholders = ",".join("?" * len(field_ids))
        try:
            rows = self._db.execute(
                f"SELECT mo.object_id, mof.field_id, mof.value_type, "
                f"mof.value_int, mof.value_real, mof.value_text "
                f"FROM map_object_field mof "
                f"JOIN map_object mo ON mo.pk = mof.object_pk "
                f"WHERE mo.kind=? AND mof.level=? "
                f"AND mof.field_id IN ({placeholders})",
                (kind, level, *field_ids)).fetchall()
        except sqlite3.Error:
            rows = []
        for oid, fid, vt, vi, vr, vx in rows:
            val = vx if vt == 3 else (vr if vt in (1, 2) else vi)
            result.setdefault(oid, {})[fid] = val
        return result

    def list_dangling_refs_all(self, kind) -> list[tuple[str, str, str]]:
        result = []
        for obj in self.list_custom(kind) + self.list_modified_standard(kind):
            for fid, missing in self.find_dangling_refs(kind, obj.object_id):
                result.append((obj.object_id, fid, missing))
        return result

    def get_map_info(self) -> dict:
        row = self._db.execute("SELECT * FROM map_info WHERE pk=1").fetchone()
        if not row:
            return {}
        cols = [d[0] for d in self._db.execute(
            "SELECT * FROM map_info LIMIT 1").description]
        return dict(zip(cols, row))

    def get_config(self, key, default=None):
        row = self._db.execute(
            "SELECT value FROM map_config WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set_config(self, key, value) -> None:
        if value is None:
            self._db.execute("DELETE FROM map_config WHERE key=?", (key,))
        else:
            self._db.execute(
                "INSERT OR REPLACE INTO map_config (key, value) VALUES (?, ?)",
                (key, value))
        self._db.commit()

    # ═══════════════════════════════════════════════════════════
    #  ИМПОРТ ИЗ ДРУГОЙ КАРТЫ
    # ═══════════════════════════════════════════════════════════

    def copy_from(self, source_db: 'ObjectDB', kind: str, source_id: str, target_id: str) -> None:
        src_obj = source_db.get_object(kind, source_id)
        if not src_obj:
            raise ValueError(f"Источник {kind}/{source_id} не найден")

        self.create_object(kind, src_obj.origin_id or source_id, target_id,
                           folder_path=src_obj.folder_path)

        src_pk = source_db._object_pk(kind, source_id)
        dst_pk = self._object_pk(kind, target_id)

        if src_pk and dst_pk:
            rows = source_db._db.execute(
                "SELECT field_id, value_type, level, pointer, value_int, "
                "value_real, value_text, field_flags, ord "
                "FROM map_object_field WHERE object_pk=?", (src_pk,)
            ).fetchall()
            for r in rows:
                self._db.execute(
                    "INSERT INTO map_object_field (object_pk, field_id, "
                    "value_type, level, pointer, value_int, value_real, "
                    "value_text, field_flags, ord) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (dst_pk, r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8])
                )
        self._db.commit()
        self._rebuild_reference_edges_for_object(kind, target_id)
        self._rebuild_asset_edges_for_object(kind, target_id)

    def overwrite_overrides_from(self, source_db: 'ObjectDB', kind: str,
                                 source_id: str, target_id: str,
                                 only_new: bool = True) -> int:
        src_pk = source_db._object_pk(kind, source_id)
        dst_pk = self._object_pk(kind, target_id)
        if not src_pk or not dst_pk:
            return 0

        rows = source_db._db.execute(
            "SELECT field_id, value_type, level, pointer, value_int, "
            "value_real, value_text, field_flags, ord "
            "FROM map_object_field WHERE object_pk=?", (src_pk,)
        ).fetchall()

        count = 0
        for r in rows:
            fid, vt, lv, pt = r[0], r[1], r[2], r[3]
            exists = self._db.execute(
                "SELECT 1 FROM map_object_field WHERE object_pk=? "
                "AND field_id=? AND level=? AND pointer=?",
                (dst_pk, fid, lv, pt)
            ).fetchone()

            if exists and only_new:
                continue

            if exists:
                self._db.execute(
                    "UPDATE map_object_field SET value_type=?, value_int=?, "
                    "value_real=?, value_text=?, field_flags=?, ord=? "
                    "WHERE object_pk=? AND field_id=? AND level=? AND pointer=?",
                    (r[1], r[4], r[5], r[6], r[7], r[8], dst_pk, fid, lv, pt)
                )
            else:
                self._db.execute(
                    "INSERT INTO map_object_field (object_pk, field_id, "
                    "value_type, level, pointer, value_int, value_real, "
                    "value_text, field_flags, ord) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (dst_pk, fid, vt, lv, pt, r[4], r[5], r[6], r[7], r[8])
                )
            count += 1
        self._db.commit()
        self._rebuild_reference_edges_for_object(kind, target_id)
        self._rebuild_asset_edges_for_object(kind, target_id)
        return count
