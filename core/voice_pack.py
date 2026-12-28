"""Local, versioned ZIP voice sets. Only approved WAV samples can be imported."""

import hashlib
import io
import json
import struct
import wave
import zipfile
import zlib
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory

from core.pronunciation import combined_rules
from core.voice_reference import MAX_UNIT_SECONDS, RATE, store_sample
from core.voice_studio import CUSTOM_SPEAKERS, SPEAKERS, read_profiles

MAX_MANIFEST = 2 * 1024**2
MAX_PACK = 64 * 1024**2
MAX_SAMPLE = RATE * MAX_UNIT_SECONDS * 2 + 44


def _profiles(raw):
    profiles = read_profiles(json.dumps(raw))
    if not profiles or len(profiles) > 250:
        raise ValueError("Набор должен содержать от 1 до 250 корректных профилей.")
    names = set()
    for p in profiles:
        if (
            not p.name.strip()
            or p.name != p.name.strip()
            or not p.name.isprintable()
            or set(p.name) & set("[]")
            or p.name.casefold() in names
            or not p.folder.strip()
            or not p.folder.isprintable()
            or not isinstance(p.favorite, bool)
            or not all(type(i) is int for i in (p.seed, p.pitch, p.volume, p.speed))
            or (p.engine == "silero" and p.speaker not in SPEAKERS)
            or (p.engine == "custom" and p.speaker not in CUSTOM_SPEAKERS)
            or (p.engine == "clone") != bool(p.reference)
            or (p.engine == "clone" and p.speaker != "VoiceClone")
            or (p.engine == "design" and p.speaker != "VoiceDesign")
        ):
            raise ValueError(
                "Набор содержит недопустимый профиль или повторяющиеся имена."
            )
        names.add(p.name.casefold())
    return profiles


def _sample(key, data):
    if len(data) > MAX_SAMPLE or hashlib.sha256(data).hexdigest() != key:
        raise ValueError("Образец повреждён.")
    with wave.open(io.BytesIO(data), "rb") as src:
        frames = src.getnframes()
        if (
            (src.getnchannels(), src.getsampwidth(), src.getframerate()) != (1, 2, RATE)
            or not RATE <= frames <= RATE * MAX_UNIT_SECONDS
            or len(src.readframes(frames)) != frames * 2
        ):
            raise ValueError("Неверный формат записи в наборе.")
    return data


def export_pack(path, root, profiles, common):
    profiles = [replace(p, lexicon=combined_rules(common, p.lexicon)) for p in profiles]
    items = [asdict(p) for p in profiles]
    _profiles(items)
    payload = json.dumps(
        {"version": 1, "profiles": items}, ensure_ascii=False, indent=2
    ).encode()
    if len(payload) > MAX_MANIFEST:
        raise ValueError("Слишком много словарных записей. Разделите набор.")
    with TemporaryDirectory(dir=path.parent) as temp:
        output = Path(temp) / "voices.zip"
        size = len(payload)
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("voices.json", payload)
            for key in sorted({p.reference for p in profiles if p.reference}):
                filename = f"references/{key}.wav"
                data = _sample(key, (root / filename).read_bytes())
                size += len(data)
                if size > MAX_PACK:
                    raise ValueError(
                        "Объём набора превышает 64 МБ. Выберите меньше персонажей."
                    )
                archive.writestr(filename, data)
        output.replace(path)


def read_pack(path):
    if path.stat().st_size > MAX_PACK + 1024**2:
        raise ValueError("Файл набора слишком большой.")
    try:
        with zipfile.ZipFile(path) as archive:
            files = archive.infolist()
            if (
                len(files) > 251
                or len(files) != len(set(archive.namelist()))
                or sum(f.file_size for f in files) > MAX_PACK
                or any(
                    f.flag_bits & 1
                    or f.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                    for f in files
                )
                or archive.getinfo("voices.json").file_size > MAX_MANIFEST
            ):
                raise ValueError("Недопустимое содержимое набора.")
            manifest = json.loads(archive.read("voices.json"))
            if not isinstance(manifest, dict) or manifest.get("version") != 1:
                raise ValueError("Неизвестная версия набора.")
            profiles = _profiles(manifest["profiles"])
            keys = {p.reference for p in profiles if p.reference}
            if set(archive.namelist()) != {
                "voices.json",
                *(f"references/{k}.wav" for k in keys),
            }:
                raise ValueError("Неверный список файлов набора.")
            samples = {}
            for key in keys:
                info = archive.getinfo(f"references/{key}.wav")
                if info.file_size > MAX_SAMPLE:
                    raise ValueError("Слишком длинный образец.")
                samples[key] = _sample(key, archive.read(info))
            return profiles, samples
    except (
        KeyError,
        zlib.error,
        struct.error,
        TypeError,
        UnicodeError,
        EOFError,
        RecursionError,
        zipfile.BadZipFile,
        wave.Error,
        RuntimeError,
    ) as exc:
        raise ValueError("Не удалось прочитать набор голосов.") from exc


def additions(existing, imported, common=None):
    by_name = {p.name.casefold(): p for p in existing}
    result = []
    for profile in imported:
        candidate = profile
        i = 2
        while candidate.name.casefold() in by_name:
            current = by_name[candidate.name.casefold()]
            # An exported profile may contain a snapshot of the shared rules.
            if candidate == current or (
                common
                and replace(current, lexicon=combined_rules(common, current.lexicon))
                == candidate
            ):
                break
            candidate = replace(profile, name=f"{profile.name} ({i})")
            i += 1
        else:
            result.append(candidate)
            by_name[candidate.name.casefold()] = candidate
    return result


def install_samples(root, profiles, samples):
    for key in {p.reference for p in profiles if p.reference}:
        store_sample(root, samples[key])
