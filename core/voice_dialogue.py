"""Frame-accurate dialogue timing, take reuse and subtitle export."""

import json
import wave
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from core.voice_takes import RATE, read_pcm


def signature(task):
    data = {
        k: v
        for k, v in task.items()
        if k not in ("seconds", "pause_ms", "reuse", "original", "edit", "source", "changed_words")
    }
    for key, value in (
        ("start_frame", 0),
        ("end_frame", 0),
        ("timbre", 80),
        ("growl", -1),
        ("emotion", "neutral"),
        ("effect_amount", 100),
    ):
        data.setdefault(key, value)
    if data.get("engine") == "clone" and not data.get("seed"):
        data["seed"] = 1
    if data.get("engine") != "clone":
        for key in ("start_frame", "end_frame", "timbre", "growl"):
            data.pop(key, None)
    return json.dumps(data, sort_keys=True, ensure_ascii=False)


@dataclass
class Line:
    task: dict
    path: Path | None = None
    frames: int = 0
    pause: int = 300
    subtitle: str = ""
    translation: str = ""

    def bind(self, path):
        with wave.open(str(path), "rb") as f:
            if (f.getnchannels(), f.getsampwidth(), f.getframerate()) != (
                1,
                2,
                RATE,
            ) or not 0 < f.getnframes() <= RATE * 300:
                raise ValueError("Неподходящий формат дубля.")
            self.frames = f.getnframes()
        self.path = Path(path)


def timeline(lines):
    start = 0
    for line in lines:
        end = start + line.frames
        yield start, end
        start = end + round(line.pause * RATE / 1000)


def timestamp(frames):
    seconds, ms = divmod(round(frames * 1000 / RATE), 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02},{ms:03}"


def subtitles(lines, translated=False):
    blocks = []
    for i, (line, (start, end)) in enumerate(
        zip(lines, timeline(lines), strict=True), 1
    ):
        text = (line.translation if translated else line.subtitle).strip()
        if not text:
            raise ValueError(f"Строка {i}. Заполните текст субтитров.")
        blocks.append(
            f"{i}\n{timestamp(start)} --> {timestamp(end)}\n{line.task['role']}: {text}\n"
        )
    return "\n".join(blocks)


def mix_dialogue(lines, path):
    if not lines or any(not line.path for line in lines):
        raise ValueError("Сначала озвучьте недостающие строки.")
    if (
        sum(line.frames + round(line.pause * RATE / 1000) for line in lines) * 2
        > 2**32 - 45
    ):
        raise ValueError("Диалог превышает предельный размер WAV.")
    with TemporaryDirectory(dir=path.parent) as temp:
        target = Path(temp) / "dialogue.wav"
        with wave.open(str(target), "wb") as f:
            f.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
            for line in lines:
                data = read_pcm(line.path)
                if len(data) != line.frames:
                    raise ValueError(
                        "Длительность дубля изменилась. Откройте диалог заново."
                    )
                f.writeframesraw(data.tobytes())
                f.writeframesraw(bytes(2 * round(line.pause * RATE / 1000)))
        target.replace(path)
