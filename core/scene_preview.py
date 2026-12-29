"""Stateless pose evaluation for play, pause and backward seeking in a cutscene."""

from math import atan2, degrees, hypot


def blend(a, b, f):
    f = min(1, max(0, f))
    return tuple(x + (y - x) * f for x, y in zip(a, b, strict=True))


def pose(origin, commands, t, speed):
    x, y, angle = origin
    motion = "stand"
    since = 0
    for index, (start, kind, tx, ty) in enumerate(commands):
        if start > t:
            break
        if kind == "place":
            x, y = tx, ty
            motion = "stand"
            since = start
            continue
        distance = hypot(tx - x, ty - y)
        if distance:
            angle = degrees(atan2(ty - y, tx - x))
        travel = distance * 1000 / speed
        # A later command interrupts a walk at its current point.
        end = min(t, commands[index + 1][0]) if index + 1 < len(commands) else t
        x, y = blend((x, y), (tx, ty), (end - start) / max(1, travel))
        motion = "walk" if end - start < travel else "stand"
        since = start if motion == "walk" else start + travel
    return x, y, angle, motion, max(0, t - since)


class Playback:
    def __init__(self, origins, speeds, lines, times, actors, options):
        self.origins = origins
        self.speeds = speeds
        self.moves = {u: [] for u in origins}
        self.animations = {u: [] for u in origins}
        self.turns = []
        self.cameras = []
        self.captions = []
        keys = options["keys"]
        override = {
            actors[k.role][0]
            for k in keys
            if k.kind == "animation" and k.role in actors
        }
        for i, (a, b, end) in enumerate(times):
            line = lines[i]
            role = line.task["role"]
            unit, gesture = actors[role]
            if line.subtitle or line.translation:
                self.captions.append(
                    (
                        a,
                        b,
                        role,
                        line.translation if options["translated"] else line.subtitle,
                    )
                )
            for actor, point in options.get("moves", {}).get(i, {}).items():
                if actor in origins:
                    self.moves[actor].append((a, *point))
            if unit not in origins:
                continue
            if options["camera"]:
                self.cameras.append((a, unit, 500, None))
            if gesture and unit not in override:
                self.animations[unit].extend([(a, gesture), (end, "reset")])
            target, kind = options["looks"][i]
            if target in origins:
                self.turns.append((a, end, unit, target, kind))
        for k in keys:
            if k.kind == "frame":
                self.cameras.append(
                    (
                        k.time,
                        (k.x, k.y),
                        k.duration,
                        (k.distance, k.pitch, k.rotation) if k.distance else None,
                    )
                )
                continue
            if k.kind == "preset":
                cam = options["cameras"][k.value]
                self.cameras.append((k.time, (cam.x, cam.y), k.duration, cam.framing()))
                continue
            unit = actors.get(k.role, (None, None))[0]
            if unit not in origins:
                continue
            if k.kind in ("place", "move"):
                self.moves[unit].append((k.time, k.kind, k.x, k.y))
            if k.kind == "animation":
                self.animations[unit].append((k.time, k.value))
            if k.kind == "camera":
                self.cameras.append(
                    (
                        k.time,
                        unit,
                        k.duration,
                        (k.distance, k.pitch, k.rotation) if k.distance else None,
                    )
                )
        for events in [
            *self.moves.values(),
            *self.animations.values(),
            self.turns,
            self.cameras,
        ]:
            events.sort(key=lambda e: e[0])

    def state(self, u, t):
        return pose(self.origins[u], self.moves[u], t, max(1, self.speeds.get(u, 270)))

    def frame(self, t):
        states = {u: list(self.state(u, t)) for u in self.origins}
        for a, b, u, target, kind in self.turns:
            if t < a or (t >= b and kind == "head"):
                continue
            if any(a < at <= t for at, *_ in self.moves[u]):
                continue
            x, y = states[u][:2]
            tx, ty = states[target][:2]
            states[u][2] = degrees(atan2(ty - y, tx - x))
        for u, items in self.animations.items():
            for start, action in reversed(items):
                if start <= t:
                    if action != "reset":
                        states[u][3:] = [action, t - start]
                    break
        camera = next((p[:2] for p in self.origins.values()), None)
        lens = (820, 35, 90, 0, 0, 0, 0)
        for i, (a, u, ms, framing) in enumerate(self.cameras):
            if t < a:
                break
            end = min(t, self.cameras[i + 1][0]) if i + 1 < len(self.cameras) else t
            fraction = (end - a) / ms if ms else 1
            target = u if isinstance(u, tuple) else self.state(u, a)[:2]
            camera = blend(camera or target, target, fraction)
            if framing:
                if len(framing) == 3:
                    framing = (*framing, *lens[3:])
                before = list(lens)
                before[2] = framing[2] + (before[2] - framing[2] + 180) % 360 - 180
                if not before[5]:
                    before[5:] = framing[5:]
                lens = blend(before, framing, fraction)
        caption = "   •   ".join(
            f"{role} · {text}" for a, b, role, text in self.captions if a <= t < b
        )
        return states, ((*camera, *lens) if camera else None), caption
