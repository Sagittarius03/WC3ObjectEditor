"""Portable campaign outline and timed orders, independent of the map archive."""

import json
import os
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from core.scene_timeline import schedule


@dataclass
class Chapter:
    title: str
    path: Path | None = None
    waves: list = field(default_factory=list)


def dump_project(chapters, folder):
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
            "missions": [
                {"title": c.title, "path": relative(c.path), "waves": c.waves}
                for c in chapters
            ],
        },
        ensure_ascii=False,
        indent=2,
    )


def load_project(path):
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
            result.append(Chapter(name, path.parent / p if p else None, waves))
        else:
            if result:
                return result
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
