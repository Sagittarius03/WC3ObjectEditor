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
    distance: int = 0
    pitch: int = 35
    rotation: int = 90
    smooth:bool=False

    def __post_init__(self):
        if (
            type(self.smooth) is not bool or any(type(n) is not int for n in (self.time, self.x, self.y, self.duration))
            or any(
                type(n) is not int for n in (self.distance, self.pitch, self.rotation)
            )
            or not (
                0 <= self.distance <= 8000
                and 10 <= self.pitch <= 85
                and 0 <= self.rotation <= 360
            )
            or not 0 <= self.time <= 86400000
            or not 0 <= self.duration <= 60000
            or max(abs(self.x), abs(self.y)) > 100000
            or any(type(s) is not str for s in (self.kind, self.role, self.value))
            or self.kind
            not in (
                "camera",
                "move",
                "place",
                "animation",
                "sound",
                "preset",
                "frame",
                "trigger",
            )
        ):
            raise ValueError("Некорректный ключ сцены.")


def ease(fraction):
    t=max(0,min(1,fraction))
    return t*t*(3-2*t)


def spans(lines):
    yield from montage(lines)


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


def montage(lines, order=None, starts=None):
    """Return spans indexed by source line. Pinned clips may overlap on different tracks."""
    if order is None:
        order = list(range(len(lines)))
    if starts is None:
        starts = [None] * len(lines)
    if (
        any(type(i) is not int for i in order)
        or sorted(order) != list(range(len(lines)))
        or len(starts) != len(lines)
    ):
        raise ValueError("Проверьте порядок реплик.")
    result = [None] * len(lines)
    cursor = 0
    for i in order:
        pin = starts[i]
        if pin is not None:
            if type(pin) is not int or not 0 <= pin <= 86400000:
                raise ValueError("Некорректное время реплики.")
            cursor = round(pin * RATE / 1000)
        a = round(cursor * 1000 / RATE)
        cursor += lines[i].frames
        b = round(cursor * 1000 / RATE)
        cursor += round(lines[i].pause * RATE / 1000)
        result[i] = (a, b, round(cursor * 1000 / RATE))
    return result


def scene_length(times, keys, sounds):
    return max(
        [stop for _, _, stop in times]
        + [
            k.time + sounds.get(k.value, 0)
            for k in keys
            if isinstance(k, Key) and k.kind == "sound"
        ]
    )


def mix_scene(lines, times, total, path):
    """Stream overlapping voices in bounded blocks. Only the preview file is modified."""
    import wave
    from contextlib import ExitStack

    import numpy as np

    frames = round(total * RATE / 1000)
    if frames * 2 > 2**32 - 45:
        raise ValueError("Слишком длинная сцена для WAV.")
    with ExitStack() as stack, wave.open(str(path), "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", ""))
        sources = []
        for line, (a, _, _) in zip(lines, times, strict=True):
            src = stack.enter_context(wave.open(str(line.path), "rb"))
            if (
                src.getnchannels(),
                src.getsampwidth(),
                src.getframerate(),
                src.getnframes(),
            ) != (1, 2, RATE, line.frames):
                raise ValueError("Дубль изменился. Откройте диалог заново.")
            start = round(a * RATE / 1000)
            sources.append((start, start + line.frames, src))
        for base in range(0, frames, RATE * 4):
            end = min(base + RATE * 4, frames)
            block = np.zeros(end - base, dtype=np.int32)
            for start, stop, src in sources:
                lo, hi = max(start, base), min(stop, end)
                if hi > lo:
                    block[lo - base : hi - base] += np.frombuffer(
                        src.readframes(hi - lo), "<i2"
                    )
            out.writeframes(np.clip(block, -32768, 32767).astype("<i2").tobytes())
