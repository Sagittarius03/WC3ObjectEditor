"""Portable campaign outline and timed orders, independent of the map archive."""

import json
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from uuid import uuid4

from core.scene_timeline import schedule
from core.ai_script import plan_steps


@dataclass
class Chapter:
    title: str
    path: Path | None = None
    waves: list = field(default_factory=list)
    heroes: dict[str, str] = field(default_factory=dict)
    condition: str = ""
    destination: str = ""
    steps: list[dict] = field(default_factory=list)
    ai_start_ms: int | None = None
    member: str = ""


@dataclass
class Campaign:
    title: str = "Новая кампания"
    author: str = ""
    description: str = ""
    difficulty: str = "Обычная"
    cache_id: str = field(default_factory=lambda: uuid4().hex[:16])
    automatic: bool = True
    locked: bool = False
    variables: dict[str, str] = field(default_factory=dict)

    container: str = ""
    shared: str = ""
    compact: bool = False

    def validate(self):
        if (
            not isinstance(self.shared,str) or "\0" in self.shared or type(self.compact)!=bool or
            not isinstance(self.container,str) or "\0" in self.container or not all(
                isinstance(s, str) and "\0" not in s
                for s in (
                    self.title,
                    self.author,
                    self.description,
                    self.difficulty,
                    self.cache_id,
                )
            )
            or not re.fullmatch("[a-f0-9]{16}", self.cache_id)
            or type(self.automatic) is not bool
            or type(self.locked) is not bool
            or not isinstance(self.variables, dict)
            or not all(
                re.fullmatch("udg_[A-Za-z0-9_]+", k) and v in ("boolean", "integer")
                for k, v in self.variables.items()
            )
            or not self.title.strip()
            or len(self.title.encode()) > 108
        ):
            raise ValueError(
                "Проверьте параметры кампании и название (до 108 байт UTF-8)."
            )


def project_version(chapters):
    if any(c.ai_start_ms is not None for c in chapters):
        return 3
    return 2 if any(c.steps for c in chapters) else 1


def dump_project(chapters, folder, campaign=None):
    def relative(path):
        if path is None:
            return None
        try:
            return Path(os.path.relpath(path, folder)).as_posix()
        except ValueError:
            return str(path)

    return json.dumps(
        {
            # Earlier versions must not silently discard automatic AI launch.
            "version": project_version(chapters),
            "campaign": {**asdict(campaign or Campaign()), **({"shared":relative(campaign.shared)} if campaign and campaign.shared else {}), **({"container":relative(campaign.container)} if campaign and campaign.container else {})},
            "missions": [
                {
                    **({"member": c.member} if c.member else {}),
                    "title": c.title,
                    "path": relative(c.path),
                    "waves": c.waves,
                    **({"steps": c.steps} if c.steps else {}),
                    **({"ai_start_ms": c.ai_start_ms} if c.ai_start_ms is not None else {}),
                    "heroes": c.heroes,
                    "condition": c.condition,
                    "destination": c.destination,
                }
                for c in chapters
            ],
        },
        ensure_ascii=False,
        indent=2,
    )


def load_project(path, *, with_campaign=False):
    data = json.loads(path.read_text(encoding="utf8"))
    result = []
    if (
        isinstance(data, dict)
        and data.get("version") in (1, 2, 3)
        and isinstance(data.get("missions"), list)
    ):
        for i, row in enumerate(data["missions"]):
            if not isinstance(row, dict):
                break
            name, p, waves = row.get("title"), row.get("path"), row.get("waves")
            if (
                not isinstance(name, str)
                or not name.strip()
                or not isinstance(waves, list)
            ):
                break
            if not all(
                isinstance(w, list)
                and len(w) == 9
                and all(isinstance(x, str) for x in w)
                for w in waves
            ):
                break
            if i == 0:
                if p is not None:
                    break
            elif (
                not isinstance(p, str)
                or "\0" in p
                or Path(p).suffix.lower() not in (".w3x", ".w3m")
            ):
                break
            heroes = row.get("heroes", {})
            if not isinstance(heroes, dict) or not all(
                k.strip() and isinstance(v, str) and v for k, v in heroes.items()
            ):
                break
            flag, target = row.get("condition", ""), row.get("destination", "")
            if (
                not isinstance(flag, str)
                or not isinstance(target, str)
                or bool(flag) != bool(target)
            ):
                break
            steps = row.get("steps", [])
            delay = row.get("ai_start_ms")
            if delay is not None and (not i or data["version"] != 3 or type(delay) is not int
                                      or not 0 <= delay <= 86400000):
                raise ValueError(f"«{name}» · недопустимый запуск ИИ главы.")
            if steps and data["version"] < 2:
                raise ValueError("Сценарий отрядов требует проекта версии 2.")
            try:
                plan_steps(steps)
            except ValueError as exc:
                raise ValueError(f"«{name}» · {exc}") from exc
            result.append(
                Chapter(
                    name, path.parent / p if p else None, waves, heroes, flag, target, steps, delay, row.get("member","")
                )
            )
        else:
            if result:
                try:
                    campaign = Campaign(**data.get("campaign", {}))
                except TypeError as exc:
                    raise ValueError("Неизвестный формат параметров кампании.") from exc
                campaign.validate()
                if campaign.shared:
                    campaign.shared=str((path.parent/campaign.shared).resolve())
                if campaign.container:
                    campaign.container=str((path.parent/campaign.container).resolve())
                return (result, campaign) if with_campaign else result
    raise ValueError("Неверный формат проекта кампании.")


def wave_error(row):
    """Return the first invalid cell using the same limits as JASS generation."""
    if not isinstance(row, (list, tuple)) or len(row) != 9:
        return 0, "Ожидается девять полей."
    limits = (
        (0, 86400000, "Старт, мс"),
        (1, 12, "Игрок"),
        None,
        (1, 100, "Количество"),
        (-100000, 100000, "X"),
        (-100000, 100000, "Y"),
        None,
        (-100000, 100000, "Цель X"),
        (-100000, 100000, "Цель Y"),
    )
    for col, (value, limit) in enumerate(zip(row, limits, strict=True)):
        if col == 2:
            if not isinstance(value, str) or not re.fullmatch("[A-Za-z0-9]{4}", value):
                return col, "ID юнита должен содержать 4 латинские буквы или цифры."
        elif col == 6:
            if value not in ("attack", "move", "patrol"):
                return col, "Выберите приказ атаки, движения или патруля."
        else:
            low, high, label = limit
            try:
                if low <= int(value) <= high:
                    continue
            except (ValueError, TypeError, OverflowError):
                pass
            return col, f"{label} · целое число от {low} до {high}."
    return None


def ai_plan(waves, steps=None, triggers=None):
    plan = plan_steps([] if steps is None else steps, triggers)
    for index, row in enumerate(waves, 1):
        error = wave_error(row)
        if error:
            raise ValueError(f"Волна {index}. {error[1]}")
        at, player, raw, count, x, y, command, tx, ty = row
        at, player, count, x, y, tx, ty = map(int, (at, player, count, x, y, tx, ty))
        unit = f"CreateUnit(Player({player - 1}), '{raw}', {x}.0, {y}.0, 270.0)"
        plan.events.setdefault(at, []).extend(
            [f'call IssuePointOrder({unit}, "{command}", {tx}.0, {ty}.0)'] * count
        )
        label = {"attack": "атака", "move": "марш", "patrol": "патруль"}[command]
        plan.trace.append((at, f"Волна {index}", f"Игрок {player}",
                           f"{count} × {raw} · {label} · ({x}, {y}) → ({tx}, {ty})"))
        plan.origins.append(("wave", index - 1))
    sequence = sorted(range(len(plan.trace)), key=lambda i: plan.trace[i][0])
    plan.trace = [plan.trace[i] for i in sequence]
    plan.origins = [plan.origins[i] for i in sequence]
    return plan


def order_body(plan):
    return "\n".join(filter(None, [schedule(plan.events), *plan.cleanup]))


def orders(waves, steps=None, triggers=None):
    plan = ai_plan(waves, steps, triggers)
    return "\n".join([*plan.declarations, order_body(plan)])


def transition(chapters, index):
    if not 0 < index < len(chapters):
        raise ValueError("Выберите главу.")
    lines = []
    if index + 1 < len(chapters):
        name = chapters[index + 1].path.name
        if not re.fullmatch(r"[\w .()-]+\.w3[xm]", name, re.IGNORECASE):
            raise ValueError("Проверьте имя файла следующей карты.")
        if sum(c.path.name.casefold() == name.casefold() for c in chapters[1:]) != 1:
            raise ValueError("Имена файлов глав должны быть уникальны.")
        lines.append(f'call SetNextLevelBJ("{name}")')
    lines.append("call CustomVictoryBJ(Player(0), true, true)")
    return "\n".join(lines)
