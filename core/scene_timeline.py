"""Independent scene keys use absolute milliseconds. Dialogue edits ripple only its own cues."""

from dataclasses import dataclass

from core.voice_dialogue import RATE


@dataclass(frozen=True)
class Key:
    time: int
    kind: str
    role: str = ""
    value: str = ""
    x: int = 0
    y: int = 0
    duration: int = 500

    def __post_init__(self):
        if (
            any(type(n) is not int for n in (self.time, self.x, self.y, self.duration))
            or not 0 <= self.time <= 86400000
            or not 0 <= self.duration <= 60000
            or max(abs(self.x), abs(self.y)) > 100000
            or any(type(s) is not str for s in (self.kind, self.role, self.value))
            or self.kind not in ("camera", "move", "place", "animation", "sound")
        ):
            raise ValueError("Некорректный ключ сцены.")


def spans(lines):
    frames = 0
    for line in lines:
        start = round(frames * 1000 / RATE)
        frames += line.frames
        end = round(frames * 1000 / RATE)
        frames += round(line.pause * RATE / 1000)
        yield start, end, round(frames * 1000 / RATE)


def schedule(events):
    """Equal timestamps form one ordered group without an extra game tick."""
    result = []
    cursor = 0
    for at in sorted(events):
        if at > cursor:
            result.append(f"call TriggerSleepAction({(at - cursor) / 1000:.3f})")
        result.extend(events[at])
        cursor = at
    return "\n".join(result)
