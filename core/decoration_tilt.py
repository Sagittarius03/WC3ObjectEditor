"""Classic DOO has yaw only. Materialize fixed pitch/roll as shared object types."""
from itertools import product
import math
import string

from core.terrain import Placements

FIELDS = {"doodad": ("dmap", "dmar"), "destructable": ("bmap", "bmar")}
FOLDER = "Наклоны"


def normalized(value):
    # The UI works in tenths of a degree. Use one key for +180 and -180.
    return (round(value*10) + 1800) % 3600 / 10 - 180


def fixed_angle(raw):
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return 0.
    return normalized(-math.degrees(value)) if math.isfinite(value) and value < 0 else 0.


def radians(angles):
    # Positive limits in WC3 mean slope alignment. Encode a negative turn
    # through its equivalent positive rotation before setting the fixed flag.
    return tuple(-math.radians(deg % 360) for deg in angles)


def angles_for(db, kind, raw):
    return tuple(fixed_angle(db.effective_value(kind, raw, f)) for f in FIELDS[kind])


def variants(db):
    """Never substitute a type whose other properties have been edited by hand."""
    rows = db._db.execute(
        "SELECT pk,kind,object_id,origin_id FROM map_object "
        "JOIN map_config ON key='terrain.tilt.' || pk AND value=kind "
        "WHERE kind IN ('doodad','destructable') AND is_custom=1 ORDER BY pk")
    for pk,kind,raw,source in rows:
        fields = db._overrides_rows(pk)
        if len(fields) != 2 or {r[0] for r in fields} != set(FIELDS[kind]):
            continue
        if any(r[1] != 2 or r[3] or r[5] is None or not -math.tau-.00001 <= r[5] <= 0
               for r in fields):
            continue
        values = {r[0]:fixed_angle(r[5]) for r in fields}
        yield kind, raw, source, tuple(values[f] for f in FIELDS[kind])


class TiltPlan:
    """Stage DOO changes separately, then commit definitions with the terrain files."""
    def __init__(self, db, decorations, kind_for):
        self.db = db
        self.created = []
        self.replaced = {}
        self.decorations = decorations
        if not any(e.tilt is not None for e in decorations.entries):
            return
        self.decorations = Placements(decorations.encode(), False)
        parents, by_angle = {}, {}
        for kind, raw, source, angles in variants(db):
            parents[kind, raw] = source
            by_angle.setdefault((kind, source, angles), raw)
        ids = self._ids()
        defaults = {}
        for entry, result in zip(decorations.entries, self.decorations.entries):
            if entry.tilt is None:
                continue
            kind = kind_for(entry)
            source = parents.get((kind, entry.rawcode), entry.rawcode)
            if (kind, source) not in defaults:
                if not db.get_object(kind, source):
                    raise ValueError(f"Исходный объект {source} не найден.")
                defaults[kind, source] = angles_for(db,kind,source)
            angles = tuple(normalized(v) for v in entry.tilt)
            key = kind, source, angles
            if angles == defaults[kind, source]:
                target = source
            elif key in by_angle:
                target = by_angle[key]
            else:
                target = next(ids, None)
                if target is None:
                    raise ValueError("Нет свободных ID для наклонов.")
                self.created.append((kind,source,target,angles))
                by_angle[key] = target
            if target != entry.rawcode:
                result.raw[:4] = target.encode("ascii")
                self.replaced[f"0:{entry.id}:{entry.rawcode}"] = f"0:{entry.id}:{target}"

    def _ids(self):
        used = {row[0] for row in self.db._db.execute("SELECT object_id FROM map_object")}
        for tail in product(string.digits+string.ascii_uppercase, repeat=3):
            raw = "T"+"".join(tail)
            if raw not in used and all(self.db.validate_id(k,raw)[0] for k in FIELDS):
                yield raw

    def write(self):
        """Caller owns the SQLite transaction, including player-start updates."""
        db = self.db
        for kind,source,target,angles in self.created:
            folder = f"{FOLDER}/{source}"
            db._db.execute("INSERT OR IGNORE INTO map_folder(kind,path) VALUES (?,?)",(kind,folder))
            pk = db._db.execute(
                "INSERT INTO map_object(kind,object_id,origin_id,is_custom,folder_path) "
                "VALUES(?,?,?,1,?)", (kind,target,source,folder)).lastrowid
            # Stable across user renames and folder moves. A deleted PK is never recycled.
            db._db.execute("INSERT INTO map_config(key,value) VALUES(?,?)",
                           (f"terrain.tilt.{pk}", kind))
            for field, value in zip(FIELDS[kind], radians(angles)):
                level = 0 if kind == "doodad" else 1
                # Match a custom parent's level so W3D flattening replaces its field.
                for parent in db._get_chain(kind,source):
                    existing = db._db.execute(
                        "SELECT f.level FROM map_object_field f JOIN map_object o ON o.pk=f.object_pk "
                        "WHERE o.kind=? AND o.object_id=? AND f.field_id=? AND f.pointer=0 "
                        "ORDER BY f.level DESC LIMIT 1",(kind,parent,field)).fetchone()
                    if existing:
                        level = existing[0]
                        break
                db._insert_field(pk, field, 2, level=level, value_real=value)
            db._rebuild_reference_edges_for_object(kind,target,commit=False)
            db._rebuild_asset_edges_for_object(kind,target,commit=False)
