"""Scripted squads. Preview and JASS share a clock, without running game code."""

import re
from dataclasses import dataclass, field

ACTIONS = {
    "recruit": "Собрать отряд",
    "wait": "Ждать",
    "move": "Идти к точке",
    "attack": "Атаковать",
    "patrol": "Патрулировать",
    "stop": "Остановиться",
    "guard": "Охранять позицию",
    "retreat": "Отступить",
    "signal": "Передать событие",
}
FIELDS = {
    "recruit": {"squad", "player", "unit", "count", "x", "y"},
    "wait": {"ms"},
    "move": {"squad", "x", "y"},
    "attack": {"squad", "x", "y"},
    "patrol": {"squad", "x", "y"},
    "stop": {"squad"},
    "guard": {"squad"},
    "retreat": {"squad"},
    "signal": {"trigger"},
}


class StepError(ValueError):
    def __init__(self, row, reason):
        self.row = row
        super().__init__(f"Команда {row + 1}. {reason}")


@dataclass
class Plan:
    declarations: list[str] = field(default_factory=list)
    events: dict[int, list[str]] = field(default_factory=dict)
    cleanup: list[str] = field(default_factory=list)
    # (time in ms, action, subject, explanation)
    trace: list[tuple[int, str, str, str]] = field(default_factory=list)
    origins: list[tuple[str, int]] = field(default_factory=list)


def validate_step(step, row):
    def require(condition, reason):
        if not condition:
            raise StepError(row, reason)

    require(isinstance(step, dict), "Ожидается команда.")
    kind = step.get("action")
    require(isinstance(kind, str) and kind in FIELDS, "Неизвестное действие.")
    require(step.keys() == FIELDS[kind] | {"action"}, "Проверьте набор параметров.")
    if "squad" in step:
        name = step["squad"]
        require(
            isinstance(name, str)
            and name.strip() == name
            and name.isprintable()
            and 0 < len(name) <= 64,
            "Укажите название отряда до 64 символов.",
        )
    for key, low, high, label in [
        ("x", -100000, 100000, "X"),
        ("y", -100000, 100000, "Y"),
        ("player", 1, 12, "Игрок"),
        ("count", 1, 100, "Число бойцов"),
        ("ms", 1, 86400000, "Пауза, мс"),
    ]:
        if key in step:
            require(
                type(step[key]) is int and low <= step[key] <= high,
                f"{label} · целое число от {low} до {high}.",
            )
    if kind == "recruit":
        require(
            isinstance(step["unit"], str) and re.fullmatch("[a-zA-Z0-9]{4}", step["unit"]),
            "ID юнита · 4 латинские буквы или цифры.",
        )
    if kind == "signal":
        require(
            isinstance(step["trigger"], str)
            and re.fullmatch("gg_trg_[a-zA-Z0-9_]+", step["trigger"]),
            "Укажите переменную триггера gg_trg_….",
        )


def parameters(step):
    kind = step["action"]
    if kind == "wait":
        return f"{step['ms'] / 1000:g} с"
    if kind == "signal":
        return step["trigger"]
    if kind == "stop":
        return "Прервать текущий приказ"
    if kind == "guard":
        return "Удерживать текущую позицию"
    if kind == "retreat":
        return "Вернуться к месту первого сбора"
    point = f"({step['x']}, {step['y']})"
    if kind == "recruit":
        return f"Игрок {step['player']} · {step['count']} × {step['unit']} · {point}"
    return point


def plan_steps(steps, triggers=None):
    """Group names are labels only. Only generated identifiers enter the script."""
    if not isinstance(steps, list):
        raise ValueError("Нужен список команд ИИ.")
    result = Plan()
    squads = {}
    now = 0
    for row, step in enumerate(steps):
        validate_step(step, row)
        kind = step["action"]
        name = step.get("squad", "")
        key = name.casefold()
        details = parameters(step)
        code = result.events.setdefault(now, [])
        at = now
        if kind == "wait":
            now += step["ms"]
            if now > 86400000:
                raise StepError(row, "Суммарное ожидание превышает сутки.")
            result.events.setdefault(now, [])
            details += f" · далее на {now / 1000:g} с"
        elif kind == "signal":
            trigger = step["trigger"]
            if triggers is not None and trigger not in triggers:
                raise StepError(row, f"Триггер {trigger} отсутствует в карте.")
            code.append(f"call ConditionalTriggerExecute({trigger})")
        elif kind == "recruit":
            if key not in squads:
                if not squads:
                    result.declarations.append("local integer evRecruit = 0")
                handle = f"evSquad{len(squads) + 1}"
                squads[key] = (handle, step)
                result.declarations.append(f"local group {handle} = null")
                code.append(f"set {handle} = CreateGroup()")
                result.cleanup.extend([f"call DestroyGroup({handle})", f"set {handle} = null"])
            handle, origin = squads[key]
            if step["player"] != origin["player"]:
                raise StepError(row, f"Отряд «{name}» уже принадлежит игроку {origin['player']}.")
            unit = (
                f"CreateUnit(Player({step['player'] - 1}), '{step['unit']}', "
                f"{step['x']}.0, {step['y']}.0, 270.0)"
            )
            code.extend(
                [
                    "set evRecruit = 0",
                    "loop",
                    f"exitwhen evRecruit >= {step['count']}",
                    f"call GroupAddUnit({handle}, {unit})",
                    "set evRecruit = evRecruit + 1",
                    "endloop",
                ]
            )
        else:
            if key not in squads:
                raise StepError(row, f"Сначала соберите отряд «{name}».")
            handle, origin = squads[key]
            if kind == "stop":
                code.append(f'call GroupImmediateOrder({handle}, "stop")')
            elif kind == "guard":
                code.append(f'call GroupImmediateOrder({handle}, "holdposition")')
            else:
                point = origin if kind == "retreat" else step
                order = "move" if kind == "retreat" else kind
                x, y = point["x"], point["y"]
                code.append(f'call GroupPointOrder({handle}, "{order}", {x}.0, {y}.0)')
                if kind == "retreat":
                    details += f" · ({x}, {y})"
        result.trace.append((at, ACTIONS[kind], name, details))
        result.origins.append(("step", row))
    return result
