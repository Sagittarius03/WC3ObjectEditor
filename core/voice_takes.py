"""Local, non-destructive editing of studio PCM takes."""

import json
import wave
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import numpy as np

RATE = 22050
LIMIT = RATE * 300
EDITS = {
    "trim": "Обрезка",
    "cut": "Вырезание",
    "in": "Нарастание",
    "out": "Затухание",
    "norm": "Нормализация",
    "replace": "Замена",
}


def read_pcm(path):
    with wave.open(str(path), "rb") as f:
        count = f.getnframes()
        if (f.getframerate(), f.getsampwidth(), f.getnchannels()) != (
            RATE,
            2,
            1,
        ) or not 0 < count <= LIMIT:
            raise ValueError("Нужен моно WAV 22 050 Гц, 16 бит, до 5 минут.")
        samples = np.frombuffer(f.readframes(count), "<i2")
        if len(samples) != count:
            raise ValueError("Запись повреждена.")
        return samples


def edit_pcm(samples, operation, span=None, clip=None):
    if span is None and operation != "norm":
        raise ValueError("Сначала выделите участок на волне.")
    start, end = span or (0, len(samples))
    if not 0 <= start < end <= len(samples):
        raise ValueError("Проверьте границы выделения.")
    part = samples[start:end]
    if operation == "trim":
        return part
    if operation in ("cut", "replace"):
        if operation == "cut":
            clip = samples[:0]
        elif clip is None or not len(clip):
            raise ValueError("Сначала скопируйте фрагмент.")
        size = len(samples) - len(part) + len(clip)
        if not 0 < size <= LIMIT:
            raise ValueError(
                "Итоговая запись должна содержать звук и длиться до 5 минут."
            )
        result = np.concatenate([samples[:start], clip, samples[end:]])
        # Ramp both sides of internal splices to avoid clicks.
        for edge in {start, start + len(clip)}:
            n = min(RATE // 500, edge, len(result) - edge)
            if n:
                ramp = np.linspace(0, 1, n, dtype=np.float32)
                result[edge - n : edge] = (result[edge - n : edge] * ramp[::-1]).round()
                result[edge : edge + n] = (result[edge : edge + n] * ramp).round()
        return result
    if operation == "norm":
        peak = max(abs(int(part.min())), abs(int(part.max())))
        if not peak:
            raise ValueError("В выделении только тишина.")
        gain = 29204 / peak  # -1 dBFS
    elif operation in ("in", "out"):
        gain = np.linspace(0, 1, len(part), dtype=np.float32)
        if operation == "out":
            gain = gain[::-1]
    else:
        raise ValueError("Неизвестная операция.")
    result = samples.copy()
    result[start:end] = np.rint(part * gain)
    return result


def batch_name():
    return datetime.now().strftime("%Y%m%d_%H%M%S_%f_") + uuid4().hex[:8]


def save_edit(path, data, operation, span, clip=None):
    samples = edit_pcm(read_pcm(path), operation, span, clip)
    library = path.parent.parent
    target = library / batch_name()
    edited = dict(
        data,
        seconds=len(samples) / RATE,
        edit=EDITS[operation],
        changed_words=operation in ("cut", "trim", "replace")
        or data.get("changed_words", False),
        source=data.get("source", path.relative_to(library).as_posix()),
    )
    with TemporaryDirectory(dir=library.parent) as tmp:
        stage = Path(tmp) / "edit"
        stage.mkdir()
        with wave.open(str(stage / "0.wav"), "wb") as f:
            f.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
            f.writeframes(samples.tobytes())
        (stage / "0.json").write_text(
            json.dumps(edited, ensure_ascii=False), encoding="utf8"
        )
        stage.rename(target)
    return target / "0.json", edited


def move_takes(paths, source, target):
    """Move WAV/JSON pairs, rolling the batch back if e.g. a player holds a file."""
    if source.is_symlink() or target.is_symlink():
        raise ValueError("Недопустимая папка дублей.")
    moves = []
    for path in paths:
        rel = path.relative_to(source)
        if (
            len(rel.parts) != 2
            or ".." in rel.parts
            or path.suffix != ".wav"
            or path.parent.is_symlink()
        ):
            raise ValueError("Недопустимый путь дубля.")
        for old in (path, path.with_suffix(".json")):
            new = target / old.relative_to(source)
            if (
                not old.is_file()
                or old.is_symlink()
                or new.parent.is_symlink()
                or new.exists()
            ):
                raise ValueError(
                    f"Не удалось переместить {old.name}. Проверьте наличие файлов и совпадения имён."
                )
            moves.append((old, new))
    done = []
    try:
        for old, new in moves:
            new.parent.mkdir(parents=True, exist_ok=True)
            old.rename(new)
            done.append((old, new))
    except OSError:
        for old, new in reversed(done):
            new.rename(old)
        raise
    for folder in {old.parent for old, new in done}:
        with suppress(OSError):
            folder.rmdir()
