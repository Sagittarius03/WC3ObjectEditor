"""Portable campaign outline and timed orders, independent of the map archive."""

import json
import os
import re
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from uuid import uuid4

from core.scene_timeline import schedule


@dataclass
class Chapter:
    title: str
    path: Path | None = None
    waves: list = field(default_factory=list)
    heroes: dict[str, str] = field(default_factory=dict)
    condition: str = ""
    destination: str = ""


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

    def validate(self):
        if (
            not all(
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
            "version": 1,
            "campaign": asdict(campaign or Campaign()),
            "missions": [
                {
                    "title": c.title,
                    "path": relative(c.path),
                    "waves": c.waves,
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
        and data.get("version") == 1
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
            result.append(
                Chapter(
                    name, path.parent / p if p else None, waves, heroes, flag, target
                )
            )
        else:
            if result:
                try:
                    campaign = Campaign(**data.get("campaign", {}))
                except TypeError as exc:
                    raise ValueError("Неизвестный формат параметров кампании.") from exc
                campaign.validate()
                return (result, campaign) if with_campaign else result
    raise ValueError("Неверный формат проекта кампании.")


def orders(waves):
    events = defaultdict(list)
    for index, row in enumerate(waves, 1):
        try:
            at, player, raw, count, x, y, command, tx, ty = row
            at, player, count, x, y, tx, ty = map(
                int, (at, player, count, x, y, tx, ty)
            )
            if not (
                0 <= at <= 86400000
                and 1 <= player <= 12
                and 1 <= count <= 100
                and max(map(abs, (x, y, tx, ty))) <= 100000
                and command in ("attack", "move", "patrol")
                and re.fullmatch("[A-Za-z0-9]{4}", raw)
            ):
                raise ValueError
        except (ValueError, TypeError):
            raise ValueError(
                f"Волна {index}. Проверьте время в мс, игрока 1–12, ID юнита, количество 1–100, приказ и координаты."
            ) from None
        unit = f"CreateUnit(Player({player - 1}), '{raw}', {x}.0, {y}.0, 270.0)"
        events[at].extend(
            [f'call IssuePointOrder({unit}, "{command}", {tx}.0, {ty}.0)'] * count
        )
    return schedule(events)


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
