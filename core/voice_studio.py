"""Local studio project data. The editor does not import PyTorch."""

import json
import os
import sys
import wave
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

from core.map_file_import import import_assets

SCRIPTS = Path(__file__).resolve().parents[1] / "voice"
EFFECTS = {
    "clean": "Без эффекта",
    "demon": "Демон",
    "undead": "Нежить",
    "dragon": "Дракон",
    "ghost": "Призрак",
    "golem": "Голем",
    "divine": "Божество",
    "helmet": "Рыцарь",
    "herald": "Глашатай",
}


def studio_root():
    if sys.platform == "win32":
        base = Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData/Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    else:
        base = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share")
    return base / "WC3ObjectEditor/voice"


def interpreter(root):
    return (
        root / "runtime" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    )


@dataclass(frozen=True)
class Voice:
    name: str
    speaker: str
    folder: str = "Мои голоса"
    favorite: bool = False
    speed: int = 100
    pitch: int = 0
    volume: int = 100
    effect: str = "clean"

    def task(self, text):
        return {
            "speaker": self.speaker,
            "text": text,
            "speed": self.speed,
            "pitch": self.pitch,
            "volume": self.volume,
            "effect": self.effect,
            "role": self.name,
        }


def dialogue(source, default, profiles):
    """Unmarked lines use current settings. [Role] switches voice for one line."""
    roles = {p.name.casefold(): p for p in profiles}
    roles[default.name.casefold()] = default
    result = []
    for number, line in enumerate(source.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        voice = default
        if line.startswith("["):
            name, _, line = line[1:].partition("]")
            voice = roles.get(name.strip().casefold())
            if not voice:
                raise ValueError(f"Строка {number}. Нет голоса «{name}».")
            line = line.strip()
        if not 1 <= len(line) <= 350:
            raise ValueError(f"Строка {number}. Нужно от 1 до 350 символов.")
        result.append(voice.task(line))
    if not result or len(result) > 100:
        raise ValueError("Введите от 1 до 100 реплик, каждую с новой строки.")
    return result


def read_profiles(raw):
    try:
        profiles = [Voice(**item) for item in json.loads(raw)]
        if not all(
            isinstance(v.name, str)
            and isinstance(v.folder, str)
            and isinstance(v.speaker, str)
            and v.effect in EFFECTS
            and 70 <= v.speed <= 140
            and 0 < v.volume <= 150
            and -6 <= v.pitch <= 6
            for v in profiles
        ):
            return []
        return profiles
    except (TypeError, ValueError):
        return []


def import_take(session, path):
    # Stage a complete folder so the normal importer handles case, collisions,
    # manifest updates and rollback exactly as it does for external assets.
    with TemporaryDirectory(dir=session.work_dir) as tmp:
        folder = Path(tmp) / "Voice"
        folder.mkdir()
        with wave.open(str(path), "rb") as src:
            if (src.getnchannels(), src.getsampwidth(), src.getframerate()) != (
                1,
                2,
                22050,
            ):
                raise ValueError("Ожидался WAV 22 050 Гц, моно, 16 бит.")
        (folder / f"Voice_{path.parent.name}_{path.name}").write_bytes(
            path.read_bytes()
        )
        root = session.extracted_dir
        changes = import_assets(
            root, root, [folder], Event(), lambda *_: None, lambda *_: "keep"
        )
        session.register_imports(changes.added, changes.removed)
        return changes.added[0]
