"""Trace reachable map definitions and imports before packing or editing."""

from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path
import re
import hashlib
import sqlite3
import shutil
from contextlib import closing
from tempfile import TemporaryDirectory

from .db_to_map import OBJECT_KINDS, build_files
from .map_file_import import AssetChanges, asset_name, is_protected_asset, update_asset_manifest

MODELS = (".mdx", ".mdl")
IMAGES = (".blp", ".dds", ".tga")
DEFINITIONS = {"war3map." + ext for ext in OBJECT_KINDS}
INDEX = {"war3map.imp", "(listfile)", "(attributes)", "(signature)", "war3map_cleanup.log"}
RAW = re.compile(rb"(?=([A-Za-z0-9_]{4}))")
NUMBER = re.compile(rb"(?<!\w)(?:0[xX][\da-fA-F]{8}|\$[\da-fA-F]{8}|\d{9,10})(?!\w)")
SCRIPT_ID = re.compile(
    rb"(?P<left>\+[ \t]*)?"
    rb"(?:'(?P<raw>\w{4})'|FourCC\s*\(\s*['\"](?P<lua>\w{4})['\"]\s*\)|(?P<num>"
    + NUMBER.pattern + rb"))(?P<right>[ \t]*[+-])?"
)
STRINGS = re.compile(r'[\x00-\x1f"\'<>,;=|]+')


def key(name):
    return name.replace("/", "\\").replace("\\\\", "\\").casefold().strip().lstrip("\\")


@dataclass
class Plan:
    files: list[Path]
    objects: list[tuple[str, str]]
    reasons: dict[str, str]


def _numeric_id(token):
    n = int(token.replace(b"$", b"0x"), 10 if token.isdigit() else 0)
    return n.to_bytes(4, "big") if n < 2**32 else None


def _indexed_prefixes(data):
    """Keep sibling IDs for indexed spawns such as CreateUnit(p, 'zGM0' + j, ...)."""
    for match in SCRIPT_ID.finditer(data):
        if match["left"] or match["right"]:
            code = match["raw"] or match["lua"] or _numeric_id(match["num"])
            if code:
                yield code[:3]


def analyze(db, root, keep_files=(), keep_objects=(), *, remove_files=True, remove_objects=True):
    root = Path(root)
    files = {}
    roots = set()
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    exclusions = (
        {r[0] for r in db.execute("SELECT path FROM cleanup_whitelist")}
        if "cleanup_whitelist" in tables
        else set()
    )
    whitelist = {key(name) for name in exclusions}
    if not root.is_dir():
        raise ValueError("Каталог карты не найден")

    for p in root.rglob("*"):
        if p.is_symlink():
            raise ValueError(f"Ссылка в каталоге карты: {p}")
        if not p.is_file():
            continue
        name = key(asset_name(p, root))
        if name in files:
            raise ValueError(f"Дублирующийся путь в карте: {name}")
        files[name] = p
        if (
            is_protected_asset(p, root)
            or name in whitelist
            or name in INDEX
            or name == "evialterrainrules.json"
            or name.startswith(
                (
                    "war3map",
                    "scripts\\war3map.",
                    "terrainart\\",
                    "environment\\",
                    "replaceabletextures\\team",
                    "ui\\",
                    "fonts\\",
                )
            )
            and not name.startswith("war3mapimported\\")
            or name.startswith("war3mapimported\\wc3objecteditor\\")
            or p.suffix.lower() in (".slk", ".j", ".lua", ".fdf", ".toc", ".ai")
            or name.startswith(("units\\", "doodads\\"))
            and name.endswith(".txt")
        ):
            roots.add(name)
    # The DB supersedes the exported object files. Never use the import
    # directory or previous cleanup reports as evidence of usage.
    rows = list(db.execute("SELECT pk,kind,object_id,origin_id,is_custom FROM map_object"))
    fields = defaultdict(list)
    custom = set()
    base = set()
    for pk, kind, oid, origin, is_custom in rows:
        protected = f"object:{kind}:{oid}" in exclusions
        # Retained objects must seed the search, including their transitive assets.
        (custom if remove_objects and is_custom and not protected else base).add((kind, oid))
        if origin:
            fields[oid].append(origin)
    for oid, value, number in db.execute("""SELECT o.object_id,f.value_text,f.value_int
        FROM map_object o JOIN map_object_field f ON f.object_pk=o.pk"""):
        if value:
            fields[oid].append(str(value))
        if number:
            fields[oid].append(str(number))
    if "map_reference_edge" in tables:
        for src, dst in db.execute("SELECT source_id,target_id FROM map_reference_edge"):
            fields[src].append(dst)
    for kind in OBJECT_KINDS.values():
        if kind in tables:
            cur = db.execute(f'SELECT * FROM "{kind}"')
            idx = [c[0].lower() for c in cur.description].index("object_id")
            for row in cur:
                fields[row[idx]].extend(v for v in row if isinstance(v, str) and v)
    ids = {oid.encode(): oid for oid in fields if oid}
    ids.update({oid.encode(): oid for _, oid in custom})
    indexed = defaultdict(list)
    for _, oid in custom:
        indexed[oid.encode()[:3]].append(oid)
    from .map_to_db import parse_wts

    strings = parse_wts(files["war3map.wts"].read_bytes()) if "war3map.wts" in files else {}
    pending = deque()
    reached = set()
    reasons = {}
    aliases = defaultdict(set)
    variants = defaultdict(set)
    for name, p in files.items():
        leaf = name.rsplit("\\", 1)[-1]
        aliases[leaf].add(name)
        ext = p.suffix.lower()
        if ext in MODELS + IMAGES:
            stem = leaf[: -len(ext)]
            for suffix in ("", *(MODELS if ext in MODELS else IMAGES)):
                aliases[stem + suffix].add(name)
            if ext in MODELS and stem[-1:].isdigit():
                variants[stem.rstrip("0123456789")].add(name)

    def mark(name, source):
        if name in reasons or name not in files:
            return
        reasons[name] = source
        pending.append(name)
        leaf = name.rsplit("\\", 1)[-1]
        # Warcraft loads a model's companion portrait by convention.
        if name.endswith(MODELS) and not leaf[:-4].endswith("_portrait"):
            for ext in MODELS:
                mark(name[:-4] + "_portrait" + ext, name)
        if leaf.startswith(("btn", "pas", "atc")):
            for disabled in aliases.get("dis" + leaf, ()):
                mark(disabled, name)

    def visit(oid):
        if oid and oid not in reached:
            reached.add(oid)
            pending.append((oid,))

    def scan(data, source, binary=False):
        for ref in re.findall(rb"TRIGSTR_(\d{1,10})", data):
            value = strings.pop(int(ref), None)
            if value:
                pending.append((source, value))
        if binary:
            for m in RAW.finditer(data):
                visit(ids.get(m[1]))
        else:
            for token in re.findall(rb"[a-zA-Z0-9_]+", data):
                visit(ids.get(token))
                if token.startswith(b"gg_"):
                    for part in token.split(b"_"):
                        visit(ids.get(part))
        if not binary or source.endswith((".wct", ".wtg")):
            for m in NUMBER.finditer(data):
                visit(ids.get(_numeric_id(m[0])))
        if indexed and source.endswith((".j", ".lua", ".ai", ".wct", ".wtg", ".pld")):
            for prefix in _indexed_prefixes(data):
                for oid in indexed.pop(prefix, ()):
                    visit(oid)
        try:
            text = data.decode("utf8")
        except UnicodeError:
            text = data.decode("cp1251", "replace")
        for token in STRINGS.split(text):
            path = key(token)
            if not path:
                continue
            leaf = path.rsplit("\\", 1)[-1]
            candidates = aliases.get(leaf, ())
            stem = leaf[:-4] if leaf.endswith(MODELS) else leaf
            for name in variants.get(stem, ()):
                mark(name, source)
            # Resolve explicit folders before falling back to a unique basename.
            exact = [n for n in candidates if n.rpartition("\\")[0] == path.rpartition("\\")[0]]
            if path in files:
                mark(path, source)
            else:
                for name in exact or candidates:
                    mark(name, source)
            # Binary strings may have a printable prefix before the first byte.
            if not candidates and "." in leaf:
                for part in re.split(r"[\s()]+", leaf):
                    for name in aliases.get(part, ()):
                        mark(name, source)
        for prefix in re.findall(r'"([^"\n]+)"\s*(?:\+|\.\.)', text):
            if len(key(prefix)) >= 3:
                for name in files:
                    if name.startswith(key(prefix)) or name.rsplit("\\", 1)[-1].startswith(key(prefix)):
                        mark(name, source)

    # Terrain.slk stores the directory and filename in different cells.
    terrain_table = files.get("terrainart\\terrain.slk")
    terrain_file = files.get("war3map.w3e")
    if terrain_table and terrain_file:
        from .terrain import Terrain, read_tile_catalog

        palette = Terrain(terrain_file.read_bytes()).tiles
        catalog = read_tile_catalog(terrain_table.read_bytes())
        used_tiles = {key(catalog[t][1]) for t in palette if t in catalog}
        for _, path, _ in catalog.values():
            if key(path) in used_tiles:
                mark(key(path), "war3map.w3e")
            elif key(path) not in whitelist:
                roots.discard(key(path))
    if not remove_files:
        roots.update(files)
    for name in sorted(roots):
        mark(name, "системный файл или исключение")
    for p in keep_files:
        mark(key(asset_name(p, root)), "оставлен вручную")
    for _, oid in base | set(keep_objects):
        visit(oid)
    for table in {"map_info", "map_random_position", "map_upgrade", "map_tech"} & tables:
        for row in db.execute(f"SELECT * FROM {table}"):
            scan("\n".join(v for v in row if isinstance(v, str)).encode(), "map_info")
    while pending:
        node = pending.popleft()
        if isinstance(node, tuple):
            oid = node[0]
            scan((node[1] if len(node) == 2 else "\n".join(fields[oid])).encode(), oid)
            continue
        if node in INDEX | DEFINITIONS | {
            "terrainart\\terrain.slk",
            "war3map.wts",
            "war3map.wpm",
            "war3map.shd",
        } or node.startswith("war3map.db"):
            continue
        p = files[node]
        ext = p.suffix.lower()
        if ext in IMAGES + (".png", ".jpg", ".wav", ".mp3", ".ogg", ".flac", ".webp"):
            continue
        data = p.read_bytes()
        if ext in (".j", ".lua"):
            data = re.sub(rb"(?m)^\s*(?://|--)[^\r\n]*", b"", data)
        if ext in MODELS:
            from utils.model_textures import ModelTextureData

            try:
                for slot in ModelTextureData(data).slots:
                    if slot.path:
                        scan(slot.path.encode(), node)
            except (ValueError, UnicodeError):
                # Older, non-standard models may still expose literal paths.
                pass
        if ext == ".mdx":
            # Read null-terminated texture paths and attachment model paths,
            # avoiding binary geometry as a source of rawcodes.
            data = b"\n".join(
                re.findall(rb"[^\x00-\x1f]{1,260}\.(?:blp|dds|tga|mdx|mdl)\x00", data, re.I)
            )
        scan(data, node, b"\0" in data and ext != ".mdx")
    return Plan(
        sorted(files[n] for n in files.keys() - reasons.keys()),
        sorted((k, i) for k, i in custom if i not in reached),
        reasons,
    )


def apply(db, root, plan, trash):
    root = Path(root)
    trash.mkdir(parents=True, exist_ok=True)
    if db.in_transaction:
        raise ValueError("Сначала завершите редактирование объекта.")
    if plan.objects:
        with closing(sqlite3.connect(trash / "objects.sqlite")) as backup:
            db.backup(backup)
    imp = root / "war3map.imp"
    old = imp.read_bytes() if imp.exists() else None
    if old is not None:
        (trash / "war3map.imp").write_bytes(old)
    moved = []
    changes = AssetChanges(removed=tuple(asset_name(p, root) for p in plan.files))
    try:
        with db:
            for kind, oid in plan.objects:
                params = (kind, oid)
                db.execute(
                    """DELETE FROM map_object_field WHERE object_pk IN
                    (SELECT pk FROM map_object WHERE kind=? AND object_id=? AND is_custom=1)""",
                    params,
                )
                db.execute("DELETE FROM map_object WHERE kind=? AND object_id=? AND is_custom=1", params)
                for table in ("map_reference_edge", "map_asset_edge"):
                    if db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (table,)).fetchone():
                        db.execute(f"DELETE FROM {table} WHERE source_kind=? AND source_id=?", params)
            for p in plan.files:
                dst = trash / "files" / p.relative_to(root)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(p, dst)
                moved.append((p, dst))
            if moved:
                update_asset_manifest(root, changes, trash / "manifest.tmp")
    except Exception:
        for p, dst in reversed(moved):
            shutil.move(dst, p)
        if old is None:
            imp.unlink(missing_ok=True)
        else:
            imp.write_bytes(old)
        raise
    return changes


def clean_release(root, source_db, *, remove_files=True, remove_objects=False):
    """Clean a staged copy. Legacy callers asking for cleanup only remove files."""
    if not (remove_files or remove_objects):
        return 0, 0
    path = root / "war3map.db"
    if not path.exists():
        with closing(sqlite3.connect(source_db)) as src, closing(sqlite3.connect(path)) as dst:
            src.backup(dst)
    with TemporaryDirectory(dir=root.parent) as temp, closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        plan = analyze(db, root, remove_files=remove_files, remove_objects=remove_objects)
        apply(db, root, plan, Path(temp))
        affected = {kind for kind, _ in plan.objects}
        if affected:
            build_files(path, root, only={ext for ext, k in OBJECT_KINDS.items() if k in affected})
            with db:
                for ext, kind in OBJECT_KINDS.items():
                    if kind in affected:
                        file = root / f"war3map.{ext}"
                        digest = hashlib.sha256(file.read_bytes()).hexdigest() if file.exists() else ""
                        db.execute(
                            "INSERT OR REPLACE INTO map_config(key,value) VALUES (?,?)",
                            ("_hash_" + file.name, digest),
                        )
        return len(plan.objects), len(plan.files)
