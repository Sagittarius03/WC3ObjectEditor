"""Immutable snapshots for army comparison and basic attack trials."""

from __future__ import annotations

from dataclasses import dataclass
from heapq import heapify, heappop, heappush, heapreplace
from math import ceil, floor, isfinite
from random import Random

from core.game_settings import MISC, Profile


def number(value, default=0):
    try:
        n = float(value)
        return n if isfinite(n) else default
    except (ValueError, TypeError):
        return default


def rules(db, root, defaults=()):
    cursor = db._db.execute("SELECT * FROM misc WHERE object_id='Misc'")
    result = {
        col[0].lower(): str(v).split("//")[0].strip()
        for col, v in zip(cursor.description, cursor.fetchone() or ())
        if v is not None
    }
    path = root / MISC
    for raw in (*defaults, path.read_bytes() if path.exists() else b""):
        result.update(
            {
                k: v
                for (section, k), v in Profile(raw).values.items()
                if section == "misc"
            }
        )
    return result


@dataclass(frozen=True)
class Entry:
    oid: str
    count: int = 1
    level: int = 1
    summoned: bool = False
    price: int = 0
    batch: int = 1
    learn: bool = False

    def __post_init__(self):
        if (
            not isinstance(self.oid, str)
            or len(self.oid) != 4
            or any(
                type(n) is not int or not 1 <= n <= 9999
                for n in (self.count, self.batch, self.level)
            )
            or type(self.price) is not int
            or not 0 <= self.price <= 1000000
            or type(self.summoned) is not bool
            or type(self.learn) is not bool
        ):
            raise ValueError("Некорректные параметры отряда")
        if self.hero and self.count != 1:
            raise ValueError("Каждый герой занимает отдельную строку")

    @property
    def hero(self):
        return self.oid[0].isupper()


@dataclass(frozen=True)
class Attack:
    base: int
    dice: int
    sides: int
    period: float
    kind: str
    targets: frozenset
    reach: int

    @property
    def low(self):
        return self.base + self.dice

    @property
    def high(self):
        return self.base + self.dice * self.sides


@dataclass(frozen=True)
class Unit:
    entry: Entry
    name: str
    icon: str
    building: bool
    target: str
    hp: int
    mana: int
    armor: float
    defense: str
    gold: int
    wood: int
    seconds: int
    food: int
    attacks: tuple[Attack, ...]
    skills: tuple[str, ...]
    attributes: tuple[int, ...]


def max_level(config):
    return max(1, min(9999, int(number(config.get("maxherolevel"), 10))))


def skill_plan(db, abilities, level, config):
    # Spend one point per level, cycling through the hero's own skill list.
    choices = []
    for oid in dict.fromkeys(abilities.split(",")):
        oid = oid.strip()
        if len(oid) != 4:
            continue

        def value(field, oid=oid):
            return int(number(db.effective_value("ability", oid, field)))

        choices.append(
            (
                oid,
                max(1, value("arlv")),
                value("alsk") or int(number(config.get("heroabilitylevelskip"), 2)),
                value("alev"),
            )
        )
    plan = []
    for lvl in range(1, level + 1):
        for i, (oid, required, skip, left) in enumerate(choices):
            if left > 0 and required <= lvl:
                plan.append(oid)
                choices.pop(i)
                choices.append((oid, required + skip, skip, left - 1))
                break
    return tuple(plan)


def read_unit(db, entry, config):
    oid = entry.oid
    obj = db.get_object("unit", oid)
    if not obj:
        raise ValueError(f"Юнит {oid} отсутствует в карте")

    def raw(key):
        return str(db.effective_value("unit", oid, key) or "").strip()

    def n(key):
        return number(raw(key))

    def rule(key, default):
        return number(config.get(key), default)

    hp, mana, armor = n("uhpm"), n("umpm"), n("udef")
    bonus, speed, skills, attributes = 0, 1, (), ()
    if entry.hero:
        if entry.level > max_level(config):
            raise ValueError(f"Максимальный уровень героя — {max_level(config)}")
        attributes = tuple(
            floor(n(key) + n(growth) * (entry.level - 1) + 1e-6)
            for key, growth in [("ustr", "ustp"), ("uagi", "uagp"), ("uint", "uinp")]
        )
        strength, agility, intellect = attributes
        primary = dict(zip(("STR", "AGI", "INT"), attributes)).get(
            raw("upra").upper(), 0
        )
        bonus = int(primary * rule("strattackbonus", 1))
        hp += strength * rule("strhitpointbonus", 25)
        mana += intellect * rule("intmanabonus", 15)
        armor += rule("agidefensebase", -2) + agility * rule("agidefensebonus", 0.3)
        speed = min(5, max(0.2, 1 + agility * rule("agiattackspeedbonus", 0.02)))
        if entry.learn:
            skills = skill_plan(db, raw("uhab"), entry.level, config)
    attacks = []
    for index in (1, 2):
        prefix = f"ua{index}"
        if not int(n("uaen")) & index or n(prefix + "c") <= 0:
            continue
        sides = max(1, int(n(prefix + "s")))
        attacks.append(
            Attack(
                int(n(prefix + "b")) + bonus,
                max(0, int(n(prefix + "d"))),
                sides,
                max(0.05, n(prefix + "c") / speed),
                raw(prefix + "t").lower(),
                frozenset(raw(prefix + "g").lower().split(",")),
                int(n(prefix + "r")),
            )
        )
    building = bool(n("ubdg"))
    target = (
        "structure"
        if building
        else ("air" if "air" in raw("utar").split(",") else "ground")
    )
    return Unit(
        entry,
        obj.display_name,
        obj.icon_path,
        building,
        target,
        max(1, int(hp)),
        max(0, int(mana)),
        armor,
        raw("udty").lower(),
        int(n("ugol")),
        int(n("ulum")),
        max(0, int(n("ubld"))),
        int(n("ufoo")),
        tuple(attacks),
        skills,
        attributes,
    )


def totals(team, queues=1):
    values = dict.fromkeys(
        (
            "count",
            "gold",
            "wood",
            "cost",
            "food",
            "hp",
            "troops",
            "buildings",
            "summons",
            "mana",
            "low",
            "high",
            "dps",
        ),
        0,
    )
    jobs = []
    for u in team:
        e = u.entry
        count = e.count
        values["count"] += count
        if e.summoned:
            values["cost"] += ceil(count / e.batch) * e.price
        else:
            for key in ("gold", "wood", "food"):
                values[key] += count * getattr(u, key)
            jobs.append((u.seconds, count))
        category = "summons" if e.summoned else "buildings" if u.building else "troops"
        values[category] += count * u.hp
        values["hp"] += count * u.hp
        values["mana"] += count * u.mana
        if u.attacks:
            attack = u.attacks[0]
            values["low"] += count * attack.low
            values["high"] += count * attack.high
            values["dps"] += count * (attack.low + attack.high) / (2 * attack.period)
    # Identical parallel queues, longest jobs first. No tech tree prerequisites.
    lines = [0] * max(1, queues)
    for duration, count in sorted(jobs, reverse=True):
        for _ in range(count):
            heapreplace(lines, lines[0] + duration)
    values["time"] = max(lines)
    return values


DEFENSE = ("small", "medium", "large", "fort", "normal", "hero", "divine", "none")


def multiplier(attack, target, config):
    row = str(config.get("damagebonus" + attack.kind, "")).split(",")
    index = DEFENSE.index(target.defense) if target.defense in DEFENSE else 4
    factor = number(row[index], 1) if index < len(row) else 1
    scale = max(0, min(1, number(config.get("defensearmor"), 0.06)))
    armor = target.armor
    return max(0, factor) * (
        1 / (1 + armor * scale) if armor >= 0 else 2 - (1 - scale) ** (-armor)
    )


def simulate(teams, config, runs, shuffle, seed, stop, progress):
    """Timed volleys. Each stack focuses one enemy stack, with simultaneous casualties."""
    rng = Random(seed)
    units = [u for team in teams for u in team]
    split = len(teams[0])
    options = []
    for i, u in enumerate(units):
        targets = []
        for j, v in enumerate(units):
            if (i < split) == (j < split):
                continue
            for a in u.attacks:
                if {v.target, "enemies", "all"} & a.targets:
                    factor = multiplier(a, v, config)
                    if factor and a.high > 0:
                        targets.append((j, a, factor))
                        break
        options.append(targets)
    wins = [0, 0, 0]
    remaining = [0, 0]
    duration = 0
    for trial in range(runs):
        life = [u.hp * u.entry.count for u in units]
        events = [(0.0, i) for i, choices in enumerate(options) if choices]
        heapify(events)
        if shuffle:
            for choices in options:
                rng.shuffle(choices)
        now = 0
        while events and now <= 300:
            if stop.is_set():
                return None
            now = events[0][0]
            if now > 300:
                now = 300
                break
            hits = {}
            while events and events[0][0] == now:
                _, i = heappop(events)
                if life[i] <= 0:
                    continue
                for j, a, factor in options[i]:
                    if life[j] <= 0:
                        continue
                    count = ceil(life[i] / units[i].hp)
                    dice = a.dice * count
                    if dice <= 40:
                        roll = sum(rng.randint(1, a.sides) for _ in range(dice))
                    else:
                        # Approximate large dice pools by their mean and variance.
                        roll = max(
                            dice,
                            min(
                                dice * a.sides,
                                round(
                                    rng.gauss(
                                        dice * (a.sides + 1) / 2,
                                        (dice * (a.sides**2 - 1) / 12) ** 0.5,
                                    )
                                ),
                            ),
                        )
                    hits[j] = hits.get(j, 0) + max(0, count * a.base + roll) * factor
                    heappush(events, (round(now + a.period, 5), i))
                    break
            for j, damage in hits.items():
                life[j] = max(0, life[j] - damage)
            if not any(life[:split]) or not any(life[split:]):
                break
        left = [sum(life[:split]), sum(life[split:])]
        wins[0 if left[0] and not left[1] else 1 if left[1] and not left[0] else 2] += 1
        duration += now
        for i in range(2):
            remaining[i] += left[i]
        if (trial + 1) % max(1, runs // 100) == 0:
            progress(trial + 1)
    return wins, duration / runs, [v / runs for v in remaining]
