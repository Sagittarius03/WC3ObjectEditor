"""Reproducible local Qwen checks. Only prompts and fingerprints ship with the editor."""

import hashlib
import io
import wave
from pathlib import Path
from tempfile import TemporaryDirectory

from core.voice_reference import (
    UNIT_PROMPTS,
    extract_clips,
    game_pcm,
    prepare_sample,
    recommended_indices,
    store_sample,
)
from core.voice_studio import Voice

PHRASE = "Вместе мы защитим наш дом!"
EXAMPLES = {
    "thrall": (
        "Тралл",
        "Воины Орды! Займите позиции у ворот!",
        "command",
        "09cd62fcb57877abb602f49e1a8704677e5020fde55f69d4f201d6c77f0fde59",
        "a3725b1e37fe571855775dbeae622715632e95a9f920fb14113fc236b44d3b56",
    ),
    "grom": (
        "Гром Задира",
        "Пусть только попробуют перейти эту реку!",
        "neutral",
        "ab52a6ea7359c931a4c4e4fa5bee1ffa951da069723ca7197c8123b907c89a9e",
        "3e935572414a754e5890b0c088547c3195a23bc639e94d05d491d1d76115ef63",
    ),
    "cairne": (
        "Кэрн",
        "Мы не оставим наших братьев в беде.",
        "resolve",
        "e4eebf93a7e70e2313fb15c88b11fa5c375765d2f9f85de59c9e952dd09aed5a",
        "d4eddb1334c83f41c576edea79bdbb2c106d1c11b05d52727b21fa5cd25a5778",
    ),
    "arthas": (
        "Артес",
        "Как это возможно? Ведь мост был разрушен!",
        "surprise",
        "0ad5b2c8bc6651a8faba4606309cf14176cc135057d47da640f73004c208664d",
        "490550a33968794ab30cf4aad2421cfe8615803c2d267d5db079bf952e4c11b8",
    ),
    "evilarthas": (
        "Артес (нежить)",
        "Ты всё ещё надеешься на победу?",
        "contempt",
        "e9f31e0ca482d6fcc5fa60af7c2dbe9c99995fa40717ee7ec72fd9c8a4660a39",
        "ca9ca113295bb50e5b8ab91ef228cb5e14a07228217474feb55b53afd6cc163d",
    ),
    "acolyte": (
        "Послушник",
        "Повелитель, ритуал почти завершён.",
        "fatigue",
        "8501cf50f1d125b2eecd5f2a90b8beda3d4771f14ed39ececcefcafd9b8e7434",
        "ce596573fbd8ded6277a379546042976c15528874997886f2bba09479da07c31",
    ),
}


def local_example(root, sound, alternate, load_units):
    name, phrase, mood, baseline, second = EXAMPLES[sound]
    _, key, prompt = UNIT_PROMPTS[sound]
    path = root / "references" / (key + ".wav")
    payload = path.read_bytes() if path.is_file() else b""
    if hashlib.sha256(payload).hexdigest() != key:
        unit = next((u for u in load_units() if u.sound.casefold() == sound), None)
        if not unit:
            raise ValueError(
                "Нет образца. Укажите папку игры с классическими русскими MPQ в настройках."
            )
        rows = [unit.clips[i] for i in recommended_indices(unit)]
        with TemporaryDirectory() as tmp:
            parts = [game_pcm(p) for p in extract_clips(rows, Path(tmp))]
        if not all(parts):
            raise ValueError(
                "Формат звука отличается от примера. Используйте «Выбрать образец»."
            )
        payload = prepare_sample(parts, unit=True)[0]
        if hashlib.sha256(payload).hexdigest() != key:
            raise ValueError(
                "Записи игры отличаются от проверенной русской версии. Используйте «Выбрать образец» и проверьте текст."
            )
        store_sample(root, payload)
    with wave.open(io.BytesIO(payload)) as src:
        frames = src.getnframes()
    voice = Voice(
        name,
        "VoiceClone",
        engine="clone",
        reference=key,
        reference_name=name + " · пример",
        transcript=prompt,
        end_frame=frames,
        timbre=0,
        growl=0,
        emotion=mood if alternate else "neutral",
    )
    return voice, phrase if alternate else PHRASE, second if alternate else baseline
