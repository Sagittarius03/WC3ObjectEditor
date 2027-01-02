# import_objects.py
"""
import_objects.py — импорт объектов из другой карты.

Сценарий:
    from import_objects import ImportSource, ObjectImporter, ImportItem

    with ImportSource("donor.w3x", temp_dir=Path("_donor_work")) as src:
        importer = ObjectImporter(src, target_db)
        # 1) что можно импортировать
        objects = importer.list_source_objects("unit")
        # 2) сформировать план
        items = [ImportItem(kind="unit", object_id="h002")]
        plan = importer.analyze(items)
        # 3) пользователь в UI разрешает конфликты:
        for c in plan.conflicts:
            ...
            c_item = plan.item_for(c.kind, c.object_id)
            c_item.strategy = ImportStrategy.RENAME
            c_item.target_id = c.suggested_id
        # 4) применить
        result = importer.apply(plan, on_progress=lambda i, n, oid: ...)

Стратегии при конфликте ID (когда target уже содержит объект с таким id):
  RENAME           — импортировать под новым id (авто-подсказка или вручную)
  OVERWRITE_FIELDS — merge-new: добавить только отсутствующие поля в target
  FULL_REPLACE     — снести target (если это кастом) и импортировать заново
  SKIP             — пропустить конфликтующий объект

Обработка origin:
  • Если origin донора существует в target (SLK или map_object) —
    сохраняем связь (origin_id сохраняется, поля = прямые overrides).
  • Иначе — уплощаем: origin_id = корневой стандарт, поля = вся
    цепочка source (ребёнок поверх родителя).

Зависимости НЕ тянутся автоматически — только явно выбранные объекты.
В analyze() собираются потенциальные «висячие» ссылки (DanglingRef):
поля-ссылки, которые после импорта будут указывать на отсутствующие id.
"""
from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from importers.init_db import init_db
from core.mpq import MPQ
import core.map_to_db as map_to_db
from core.object_db import (
    ObjectDB, ObjectRow, EDITABLE_KINDS,
    _kind_for_ref, KIND_LABELS,
)


# ──────────────────────── модели ────────────────────────

class ImportStrategy(str, Enum):
    RENAME = "rename"
    OVERWRITE_FIELDS = "overwrite_fields"
    FULL_REPLACE = "full_replace"
    SKIP = "skip"


STRATEGY_LABELS = {
    ImportStrategy.RENAME: "Импортировать как новый ID",
    ImportStrategy.OVERWRITE_FIELDS: "Объединить (merge-new)",
    ImportStrategy.FULL_REPLACE: "Полная замена",
    ImportStrategy.SKIP: "Пропустить",
}


@dataclass
class Conflict:
    kind: str
    object_id: str
    reason: str                 # 'id_taken'
    source_row: ObjectRow
    target_row: ObjectRow
    suggested_id: str = ""
    suggested_strategy: ImportStrategy = ImportStrategy.RENAME

    @property
    def summary(self) -> str:
        tgt_state = ("кастомный" if self.target_row.is_custom
                     else ("модифицированный стандарт"
                           if self.target_row.is_modified
                           else "стандарт (SLK)"))
        return (f"{KIND_LABELS.get(self.kind, self.kind)} "
                f"'{self.object_id}': ID уже занят в target ({tgt_state})")


@dataclass
class DanglingRef:
    kind: str               # kind объекта, у которого проблемы
    object_id: str
    field_id: str           # '(origin)' или реальный field_id
    missing_id: str
    missing_kind: str

    @property
    def summary(self) -> str:
        return (f"{self.object_id}: {self.field_id} → "
                f"{self.missing_kind}/{self.missing_id} отсутствует")


@dataclass
class ImportItem:
    kind: str
    object_id: str
    strategy: ImportStrategy = ImportStrategy.RENAME
    target_id: str = ""       # для RENAME: под каким id импортировать
    # (для OVERWRITE_FIELDS можно игнорировать)
    selected_fields: list[str] | None = None  # задел на будущее


@dataclass
class ImportPlan:
    items: list[ImportItem] = field(default_factory=list)
    conflicts: list[Conflict] = field(default_factory=list)
    dangling_refs: list[DanglingRef] = field(default_factory=list)

    def item_for(self, kind: str, object_id: str) -> ImportItem | None:
        for it in self.items:
            if it.kind == kind and it.object_id == object_id:
                return it
        return None

    def conflict_for(self, kind: str, object_id: str) -> Conflict | None:
        for c in self.conflicts:
            if c.kind == kind and c.object_id == object_id:
                return c
        return None


@dataclass
class ImportResult:
    imported: list[tuple[str, str, str]] = field(default_factory=list)   # (kind, src, dst)
    merged: list[tuple[str, str, int]] = field(default_factory=list)     # (kind, id, n_fields)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    failed: list[tuple[str, str, str]] = field(default_factory=list)     # (kind, id, err)


# ──────────────────────── донор ────────────────────────

class ImportSource:
    """
    Временная БД карты-донора.
    Если в карте есть war3map.db — используем его. Иначе создаём временную
    БД и импортируем из w3i/w3u/… (тот же путь, что MapSession).
    """

    def __init__(self, map_path: str | Path, *,
                 work_dir: str | Path | None = None):
        self.map_path = Path(map_path).resolve()
        if not self.map_path.is_file():
            raise FileNotFoundError(f"Карта-донор не найдена: {self.map_path}")
        self.work_dir = (Path(work_dir).resolve() if work_dir
                         else Path(tempfile.mkdtemp(prefix="import_src_")))
        self._owns_work = work_dir is None
        self.db_path = self.work_dir / "war3map.db"
        self._db: ObjectDB | None = None
        self._log_lines: list[str] = []

    def _log(self, msg: str) -> None:
        self._log_lines.append(msg)
        print(f"[import_src] {msg}")

    def __enter__(self) -> "ImportSource":
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self._log(f"Открываю донора: {self.map_path}")
        self._log(f"Рабочая папка: {self.work_dir}")

        # 1) Пробуем извлечь готовую war3map.db
        with MPQ(self.map_path) as mpq:
            p = mpq.extract("war3map.db", self.work_dir)
        if p and Path(p).is_file():
            self._log(f"war3map.db извлечён: {p}")
        else:
            self._log("war3map.db в карте нет — импортирую из w3u/…")
            init_db(str(self.db_path), reset=True)
            map_to_db.import_map(self.map_path, self.db_path,
                                 self.work_dir, verbose=False)
            self._log("Импорт завершён")

        self._db = ObjectDB(self.db_path)
        self._db.connect()
        return self

    def __exit__(self, *exc) -> None:
        if self._db is not None:
            self._db.close()
            self._db = None
        if self._owns_work:
            shutil.rmtree(self.work_dir, ignore_errors=True)

    @property
    def db(self) -> ObjectDB:
        if self._db is None:
            raise RuntimeError("ImportSource не открыт")
        return self._db


# ──────────────────────── импортёр ────────────────────────

class ObjectImporter:
    """Планирует и применяет импорт объектов из source в target."""

    def __init__(self, source: ImportSource, target_db: ObjectDB,
                 log=print):
        self.source = source
        self.target = target_db
        self._log = log

    # ── список того, что можно импортировать ──

    def list_source_objects(self, kind: str, *,
                            only_custom: bool = True) -> list[ObjectRow]:
        """
        only_custom=True  — только кастомные (is_custom=1) объекты донора.
        only_custom=False — плюс модифицированные стандарты.
        """
        if only_custom:
            return self.source.db.list_custom(kind)
        return (self.source.db.list_modified_standard(kind)
                + self.source.db.list_custom(kind))

    def list_source_active_kinds(self) -> list[str]:
        """Kinds, у которых в доноре есть кастомные объекты."""
        result = []
        for kind in EDITABLE_KINDS:
            if self.source.db.list_custom(kind):
                result.append(kind)
        return result

    # ── анализ ──

    def analyze(self, items: list[ImportItem]) -> ImportPlan:
        """
        Строит план: конфликты по ID и потенциальные висячие ссылки.
        Целевые id для проверки ref'ов = target_id (для RENAME) иначе
        object_id.
        """
        plan = ImportPlan(items=list(items))

        # Куда «положатся» объекты после импорта (для проверки ссылок).
        target_ids: set[tuple[str, str]] = set()
        for item in items:
            tgt_id = (item.target_id if item.strategy == ImportStrategy.RENAME
                      and item.target_id else item.object_id)
            target_ids.add((item.kind, tgt_id))

        for item in items:
            src_row = self.source.db.get_object(item.kind, item.object_id)
            if not src_row:
                continue

            # Конфликт по ID (только для RENAME/OVERWRITE/FULL — не для SKIP).
            tgt_row = self.target.get_object(item.kind, item.object_id)
            if tgt_row and item.strategy != ImportStrategy.SKIP:
                # Предлагаем RENAME по умолчанию (сохраняет оба объекта).
                prefix = item.object_id[:2] or "X"
                try:
                    suggested = self.target.suggest_id(
                        item.kind, source_id=item.object_id)  # ← было prefix=prefix
                except Exception:
                    suggested = ""
                plan.conflicts.append(Conflict(
                    kind=item.kind,
                    object_id=item.object_id,
                    reason="id_taken",
                    source_row=src_row,
                    target_row=tgt_row,
                    suggested_id=suggested,
                    suggested_strategy=ImportStrategy.RENAME,
                ))

            # Потенциальные висячие ссылки: поля-коды, origin.
            self._collect_dangling(item, target_ids, plan)

        return plan

    def _collect_dangling(self, item: ImportItem,
                          target_ids: set[tuple[str, str]],
                          plan: ImportPlan) -> None:
        src_db = self.source.db
        # 1) Поля-ссылки из metadata (type_code ∈ RAWCODE/LIST).
        for m in src_db.list_metadata(item.kind):
            ref_kind = _kind_for_ref(m.type_code)
            if not ref_kind:
                continue
            val = src_db.effective_value(item.kind, item.object_id,
                                         m.field_id)
            if not val:
                continue
            for ref in str(val).split(","):
                ref = ref.strip()
                if len(ref) != 4:
                    continue
                if self.target._origin_exists(ref_kind, ref):
                    continue
                if (ref_kind, ref) in target_ids:
                    continue
                plan.dangling_refs.append(DanglingRef(
                    kind=item.kind, object_id=item.object_id,
                    field_id=m.field_id,
                    missing_id=ref, missing_kind=ref_kind,
                ))

        # 2) origin, если он кастомный и отсутствует в target/plan.
        row = src_db.get_object(item.kind, item.object_id)
        assert row is not None
        src_origin = row.origin_id
        if src_origin and src_origin != item.object_id:
            if not self.target._origin_exists(item.kind, src_origin):
                if (item.kind, src_origin) not in target_ids:
                    plan.dangling_refs.append(DanglingRef(
                        kind=item.kind, object_id=item.object_id,
                        field_id="(origin)",
                        missing_id=src_origin,
                        missing_kind=item.kind,
                    ))

    # ── применение ──

    def apply(self, plan: ImportPlan, on_progress=None) -> ImportResult:
        """
        Применяет план.
        on_progress(i, total, item) вызывается перед каждым объектом.
        """
        result = ImportResult()
        total = len(plan.items)

        for idx, item in enumerate(plan.items):
            if on_progress is not None:
                try:
                    on_progress(idx + 1, total, item)
                except Exception:
                    pass

            try:
                self._apply_item(item, plan, result)
            except Exception as e:
                result.failed.append((item.kind, item.object_id, str(e)))
                self._log(f"[FAIL] {item.kind}/{item.object_id}: {e}")

        self._log(
            f"Импорт завершён: импортировано={len(result.imported)}, "
            f"объединено={len(result.merged)}, "
            f"пропущено={len(result.skipped)}, "
            f"ошибок={len(result.failed)}"
        )
        return result

    def _apply_item(self, item: ImportItem, plan: ImportPlan,
                    result: ImportResult) -> None:
        conflict = plan.conflict_for(item.kind, item.object_id)

        # SKIP — раньше всего.
        if item.strategy == ImportStrategy.SKIP:
            result.skipped.append((item.kind, item.object_id))
            return

        # Нет конфликта — простой импорт.
        if conflict is None:
            target_id = item.object_id
            self.target.copy_from(self.source.db, item.kind,
                                  item.object_id, target_id)
            result.imported.append((item.kind, item.object_id, target_id))
            self._log(f"  + {item.kind}/{item.object_id} → {target_id}")
            return

        # RENAME.
        if item.strategy == ImportStrategy.RENAME:
            target_id = item.target_id or conflict.suggested_id
            if not target_id:
                raise ValueError("Не задан target_id для RENAME")
            self.target.copy_from(self.source.db, item.kind,
                                  item.object_id, target_id)
            result.imported.append((item.kind, item.object_id, target_id))
            self._log(f"  + {item.kind}/{item.object_id} → {target_id} (rename)")
            return

        # OVERWRITE_FIELDS — merge-new поверх существующего target.
        if item.strategy == ImportStrategy.OVERWRITE_FIELDS:
            n = self.target.overwrite_overrides_from(
                self.source.db, item.kind, item.object_id,
                item.object_id, only_new=True)
            result.merged.append((item.kind, item.object_id, n))
            self._log(f"  ~ {item.kind}/{item.object_id}: merge +{n} полей")
            return

        # FULL_REPLACE — снести target и импортировать заново.
        if item.strategy == ImportStrategy.FULL_REPLACE:
            tgt = conflict.target_row
            if tgt.is_custom:
                self.target.delete_object(item.kind, item.object_id)
            elif tgt.is_modified:
                self.target.reset_to_standard(item.kind, item.object_id)
            # Если target — SLK-only (is_modified=False) — это странный случай:
            # значит, get_object вернул стандарт, а карта его не модифицировала.
            # Тогда "replace" бессмыслен — сделаем merge-new.
            if self.target.get_object(item.kind, item.object_id):
                n = self.target.overwrite_overrides_from(
                    self.source.db, item.kind, item.object_id,
                    item.object_id, only_new=False)
                result.merged.append((item.kind, item.object_id, n))
                self._log(f"  ~ {item.kind}/{item.object_id}: full-replace "
                          f"(SLK-only, overwrite {n} полей)")
            else:
                self.target.copy_from(self.source.db, item.kind,
                                      item.object_id, item.object_id)
                result.imported.append((item.kind, item.object_id,
                                        item.object_id))
                self._log(f"  ! {item.kind}/{item.object_id}: full-replace")
            return

        raise ValueError(f"Неизвестная стратегия: {item.strategy}")


# ──────────────────────── сбор файлов для импорта ────────────────────────

def collect_import_files(
    source_db: 'ObjectDB', kind: str, object_id: str,
) -> set[str]:
    """
    Возвращает нормализованные пути всех активов (Model/Image/Sound),
    на которые ссылается объект в source-карте. Только import_type.
    """
    result: set[str] = set()
    for meta in source_db.list_metadata(kind):
        if meta.import_type not in ("Model", "Image", "Sound"):
            continue
        try:
            v = source_db.effective_value(kind, object_id, meta.field_id)
        except Exception:
            continue
        if v is None:
            continue
        s = str(v).strip()
        if not s:
            continue
        for part in s.split(","):
            part = part.strip()
            if len(part) < 5 or "." not in part:
                continue
            result.add(part.replace("/", "\\"))
    return result

# ──────────────────────── CLI для отладки ────────────────────────

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True, help="Карта-донор (.w3x)")
    ap.add_argument("--target-db", required=True, help="war3map.db target")
    ap.add_argument("--kind", required=True, choices=EDITABLE_KINDS)
    ap.add_argument("--id", nargs="*", default=None,
                    help="ID для импорта (по умолчанию все кастомные)")
    ap.add_argument("--strategy", default="rename",
                    choices=[s.value for s in ImportStrategy])
    ap.add_argument("--apply", action="store_true",
                    help="Реально применить план (иначе dry-run)")
    ap.add_argument("--work", default=None)
    a = ap.parse_args()

    with ImportSource(a.source, work_dir=a.work) as src, \
         ObjectDB(a.target_db) as target:
        importer = ObjectImporter(src, target)
        available = importer.list_source_objects(a.kind)
        print(f"Донор: кастомных объектов {a.kind}: {len(available)}")
        if not available:
            raise SystemExit(0)

        ids = a.id or [r.object_id for r in available]
        items = [ImportItem(kind=a.kind, object_id=oid) for oid in ids]
        plan = importer.analyze(items)

        print(f"\nКонфликты ({len(plan.conflicts)}):")
        strategy = ImportStrategy(a.strategy)
        for c in plan.conflicts:
            print(f"  {c.summary}")
            it = plan.item_for(c.kind, c.object_id)
            if it:
                it.strategy = strategy
                if strategy == ImportStrategy.RENAME:
                    it.target_id = c.suggested_id
            print(f"    → стратегия: {STRATEGY_LABELS[strategy]}"
                  f" {('→ ' + c.suggested_id) if strategy == ImportStrategy.RENAME else ''}")

        print(f"\nВисячие ссылки ({len(plan.dangling_refs)}):")
        for d in plan.dangling_refs[:30]:
            print(f"  {d.summary}")

        if not a.apply:
            print("\n(dry-run; передайте --apply чтобы применить)")
        else:
            print("\nПрименяю...")
            res = importer.apply(plan, on_progress=lambda i, n, it:
                                 print(f"  [{i}/{n}] {it.kind}/{it.object_id}"))
            print(f"\nИтог: импортировано={len(res.imported)} "
                  f"объединено={len(res.merged)} "
                  f"пропущено={len(res.skipped)} "
                  f"ошибок={len(res.failed)}")
            for kind, oid, err in res.failed:
                print(f"  FAIL {kind}/{oid}: {err}")