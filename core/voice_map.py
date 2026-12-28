"""Voice clips imported into the map and their trigger actions."""

import re
import wave
from pathlib import Path

from core.release_optimizer import read_import_table

VOICE_PATH = re.compile(r"Voice\\[a-z0-9_ -]+\.wav", re.IGNORECASE | re.ASCII)
UNIT = re.compile(r"gg_unit_[A-Za-z0-9_]+")


def map_voices(root):
    root = Path(root)
    manifest = root / "war3map.imp"
    if not manifest.is_file():
        return []
    result = []
    for flag, name in read_import_table(manifest)[1]:
        name = name.replace("/", "\\")
        if flag in (5, 8) or not VOICE_PATH.fullmatch(name):
            continue
        path = root.joinpath(*name.split("\\"))
        if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
            continue
        try:
            with wave.open(str(path), "rb") as src:
                if (
                    src.getnchannels() != 1
                    or not src.getnframes()
                    or not src.getframerate()
                ):
                    continue
                result.append(
                    (name, max(1, round(1000 * src.getnframes() / src.getframerate())))
                )
        except (wave.Error, EOFError, OSError):
            continue
    return sorted(result, key=lambda pair: pair[0].casefold())


def sound_action(name, duration, *, unit=None, point=None, volume=100, cjass=False):
    """An action body, suitable for insertion after local declarations."""
    if (
        not VOICE_PATH.fullmatch(name)
        or not 0 < duration <= 2147483647
        or not 0 <= volume <= 100
    ):
        raise ValueError("Некорректные параметры звука.")
    if unit is not None and unit != "GetTriggerUnit()" and not UNIT.fullmatch(unit):
        raise ValueError("Выберите юнита карты.")
    if point is not None and (
        unit is not None
        or len(point) != 3
        or any(not -100000 <= v <= 100000 for v in point)
    ):
        raise ValueError("Проверьте координаты источника.")
    path = name.replace("\\", "\\\\")
    spatial = "true" if unit is not None or point is not None else "false"
    sound = "bj_lastPlayedSound"
    lines = [
        f'set {sound} = CreateSound("{path}", false, {spatial}, false, 10, 10, "")',
        f"call SetSoundDuration({sound}, {int(duration)})",
        f"call SetSoundVolume({sound}, {round(volume * 127 / 100)})",
    ]
    if spatial == "true":
        lines.extend(
            [
                f"call SetSoundDistances({sound}, 600.0, 5000.0)",
                f"call SetSoundDistanceCutoff({sound}, 6000.0)",
            ]
        )
        if unit is not None:
            lines.append(f"call AttachSoundToUnit({sound}, {unit})")
        else:
            x, y, z = point
            lines.append(f"call SetSoundPosition({sound}, {x:.1f}, {y:.1f}, {z:.1f})")
    lines.extend([f"call StartSound({sound})", f"call KillSoundWhenDone({sound})"])
    if cjass:
        lines = [line.partition(" ")[2] + ";" for line in lines]
    return "\n".join(lines)
