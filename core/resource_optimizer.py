"""Shared MDX/BLP pipeline. Callers own the destination and never edit inputs."""

from dataclasses import asdict, dataclass
from collections import Counter, defaultdict
from contextlib import closing
from fnmatch import fnmatchcase
import hashlib
import json
import logging
from pathlib import Path
import sqlite3
import struct

from .blp_optimizer import optimize_blp
from .mdx_optimizer import optimize_mdx

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ResourceOptions:
    models: bool = False
    weld: bool = True
    degenerate: bool = True
    reduction: int = 0
    threshold: int = 2000
    textures: bool = False
    limit: int = 512
    quality: int = 0
    exclusions: str = ""
    duplicates: bool = False
    report: bool = False

    def __post_init__(self):
        if not 0 <= self.reduction <= 75 or self.threshold < 0:
            raise ValueError("Недопустимые параметры упрощения сетки")
        if self.limit not in (0, 64, 128, 256, 512, 1024, 2048) or not 0 <= self.quality <= 100:
            raise ValueError("Недопустимые параметры текстур")

    @property
    def enabled(self):
        return self.models or self.textures or self.duplicates or self.report


def key(name):
    return str(name).replace("/", "\\").casefold()


def protected(name):
    path = key(name)
    parts = path.split("\\")
    return (bool(set(parts) & {"ui", "terrainart", "replaceabletextures", "loadingscreen",
                                "commandbuttons", "commandbuttonsdisabled", "fonts"})
            or parts[-1].startswith(("war3map", "loadingscreen", "ls_", "btn", "disbtn",
                                     "pasbtn", "dispasbtn", "atcbtn", "disatcbtn")))


def placement_counts(root):
    """Static placements with a direct model override. Scripts may spawn more."""
    from .terrain import Placements
    database = root / "war3map.db"
    if not database.is_file():
        return {}
    counts = defaultdict(Counter)
    try:
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            rows = db.execute("""
                SELECT o.kind, o.object_id, f.value_text FROM map_object o
                JOIN map_object_field f ON o.pk=f.object_pk
                WHERE f.field_id IN ('dfil','bfil','umdl','ifil') AND f.value_text IS NOT NULL""")
            models = {}
            for kind, oid, value in rows:
                path = key(value.strip().strip('"')).replace("\\\\", "\\")
                if path.endswith(".mdl"):
                    path = path[:-4] + ".mdx"
                elif not path.endswith(".mdx"):
                    path += ".mdx"
                models[kind in ("unit", "item"), oid] = path
        for name, units in (("war3map.doo", False), ("war3mapUnits.doo", True)):
            path = root / name
            if not path.is_file():
                continue
            for entry in Placements(path.read_bytes(), units).entries:
                model = models.get((units, entry.rawcode))
                if model:
                    x, y = struct.unpack_from("<2f", entry.raw, 8)
                    counts[model][x // 2048, y // 2048] += 1
    except (OSError, sqlite3.Error, ValueError, struct.error):
        logger.debug("Cannot read placement statistics", exc_info=True)
    return {model: (sum(grid.values()), max(grid.values())) for model, grid in counts.items()}


class ResourceOptimizer:
    def __init__(self, options, log=None, protected_paths=()):
        self.options = options
        self.log = log or logger.info
        self.protected = {key(path) for path in protected_paths}
        self.patterns = [key(s.strip()) for s in options.exclusions.split(";") if s.strip()]
        self.records = []
        self.seen = {}
        self.preview = None

    def excluded(self, name):
        path = key(name)
        basename = path.rpartition("\\")[2]
        return (protected(name) or path in self.protected
                or any(pat in (path, basename) or fnmatchcase(path, pat) or fnmatchcase(basename, pat)
                       for pat in self.patterns))

    def process(self, name, data):
        opt = self.options
        suffix = Path(name).suffix.lower()
        if not opt.enabled or suffix not in (".mdx", ".blp"):
            return data
        row = dict(path=str(name), before=len(data), after=len(data))
        self.records.append(row)
        if self.excluded(name):
            row["excluded"] = True
            return data
        result = data
        try:
            if suffix == ".mdx" and (opt.models or opt.report):
                candidate, stats = optimize_mdx(data, weld=opt.weld, degenerate=opt.degenerate,
                                                reduction=opt.reduction if opt.models else 0,
                                                threshold=opt.threshold)
                if opt.models:
                    result = candidate
                else:
                    stats["vertices_removed"] = stats["triangles_removed"] = 0
                row.update(stats)
            elif suffix == ".blp" and opt.textures:
                result, stats = optimize_blp(data, limit=opt.limit, quality=opt.quality)
                row.update(stats)
        except (ValueError, IndexError, OverflowError, OSError, struct.error) as exc:
            row["skipped"] = str(exc)
            self.log(f"{name} — пропущен: {exc}")
            return data
        if opt.duplicates:
            digest = hashlib.sha256(result).digest()
            original = self.seen.setdefault((suffix, digest), str(name))
            if original != str(name):
                row["duplicate_of"] = original
        row["after"] = len(result)
        if self.preview and data != result:
            # Extracted archives may disappear before the user opens the comparison.
            (Path(self.preview.name) / str(len(self.records) - 1)).write_bytes(data)
        return result

    def run(self, root, *, analyze=False):
        root = Path(root).resolve()
        if not self.options.enabled:
            return
        counts = placement_counts(root) if self.options.report or analyze else {}
        for path in root.rglob("*"):
            if (path.suffix.lower() not in (".blp", ".mdx") or not path.is_file()
                    or path.is_symlink() or not path.resolve().is_relative_to(root)):
                continue
            source = path.read_bytes()
            result = self.process(path.relative_to(root).as_posix(), source)
            row = self.records[-1]
            if "triangles" in row and counts:
                count, peak = counts.get(key(row["path"]), (0, 0))
                row.update(placements=count, peak_16x16=peak,
                           peak_triangles=peak * row["triangles"])
            if not analyze and result != source:
                path.write_bytes(result)
        self.log(self.summary())

    def summary(self):
        changed = [r for r in self.records if r["before"] > r["after"]]
        models = sum(r["path"].lower().endswith(".mdx") for r in changed)
        saved = sum(r["before"] - r["after"] for r in changed)
        vertices = sum(r.get("vertices_removed", 0) for r in changed)
        triangles = sum(r.get("triangles_removed", 0) for r in changed)
        skipped = sum("skipped" in r for r in self.records)
        duplicates = sum("duplicate_of" in r for r in self.records)
        return (f"Изменено MDX: {models}, BLP: {len(changed)-models}. "
                f"Убрано вершин: {vertices}, треугольников: {triangles}. "
                f"Экономия до упаковки: {saved / 1048576:.2f} МиБ. "
                f"Дублей: {duplicates}. Пропущено с ошибками: {skipped}.")

    def save_report(self, target):
        target = Path(target)
        for i in range(10000):
            path = target if not i else target.with_name(f"{target.stem}-{i}{target.suffix}")
            try:
                with path.open("x", encoding="utf-8") as out:
                    json.dump(dict(options=asdict(self.options), summary=self.summary(),
                                   files=self.records), out, indent=2, ensure_ascii=False)
                return path
            except FileExistsError:
                continue
        raise FileExistsError(target)
