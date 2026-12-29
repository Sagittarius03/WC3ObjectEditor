"""Local reference recordings and classic Warcraft III unit speech catalogue."""

import hashlib
import io
import os
import re
import tempfile
import wave
from pathlib import Path

import numpy as np

from core.mpq import MPQ

RATE = 24000
MAX_SECONDS = 25
MAX_UNIT_SECONDS = 300
PRIORITY = ("war3xlocal.mpq", "war3local.mpq", "war3patch.mpq", "war3x.mpq", "war3.mpq")
LINE = re.compile(
    r"(?:what(?:sthis|ever)?|yes(?:attack)?|warcry|pissed|ready|attack|death|morph|move|attackready|birthday|weakened|funny|taunt|greeting|acknowledge|response|build|research|propernames?)\d*\.(?:wav|mp3)$",
    re.IGNORECASE,
)


def game_clips(archives):
    clips = {}
    for path in sorted(
        map(Path, archives),
        key=lambda p: (
            PRIORITY.index(p.name.lower())
            if p.name.lower() in PRIORITY
            else len(PRIORITY)
        ),
    ):
        for name in MPQ(path).listfile(verbose=False):
            name = name.replace("/", "\\")
            parts = name.split("\\")
            if len(parts) < 3 or parts[0].lower() not in ("units", "sound"):
                continue
            if any(
                x in ("", ".", "..") or any(c in x for c in ':*?"<>|[]') for x in parts
            ):
                continue
            if not LINE.search(parts[-1]):
                continue
            clips.setdefault(name.casefold(), (parts[-2], name, path))
    return sorted(clips.values(), key=lambda x: (x[0].casefold(), x[1].casefold()))


def extract_clips(rows, folder):
    # Batch the exact paths in one editor process per MPQ, especially under Wine.
    groups = {}
    paths = []
    for i, (_, name, archive) in enumerate(rows):
        dest = folder / str(i)
        dest.mkdir(parents=True, exist_ok=True)
        paths.append(dest / name.split(chr(92))[-1])
        groups.setdefault(archive, []).append((i, name, dest))
    for archive, entries in groups.items():
        mpq = MPQ(archive)

        def quote_path(path, mpq=mpq):
            return mpq._script_quote(mpq._convert(str(path)))

        commands = []
        for i, name, dest in entries:
            if mpq._extract_via_mpyq(name, dest, verbose=False):
                continue
            commands.append(
                f"extract {quote_path(archive)} {mpq._script_quote(name)} {quote_path(dest)}"
            )
        if commands:
            mpq.run_script(commands)
        for i, name, dest in entries:
            if paths[i].is_file():
                continue
            nested = dest.joinpath(*name.split(chr(92)))
            path = (
                nested if nested.is_file() else mpq.extract(name, dest, verbose=False)
            )
            if not path or not path.is_file():
                raise ValueError(f"Не удалось прочитать реплику {name}.")
            paths[i] = path
    return paths


def prepare_sample(parts, *, unit=False):
    """Prepared clips are mono signed 16-bit PCM at 24 kHz."""
    pieces = []
    warnings = []
    spoken = 0
    for raw in parts:
        x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768
        if not x.size or np.max(np.abs(x)) < 0.008:
            if unit:
                warnings.append("Пропущены пустые записи.")
                continue
            raise ValueError("В записи слишком мало звука.")
        if not unit and len(x) > RATE * MAX_SECONDS:
            raise ValueError("Выберите фрагмент до 25 секунд.")
        if np.mean(np.abs(x) > 0.998) > 0.003:
            warnings.append("Есть перегрузка.")
        peak = np.max(np.abs(x))
        indices = np.flatnonzero(np.abs(x) > peak * 0.035)
        x = x[max(0, indices[0] - 2400) : indices[-1] + 2401]
        n = len(x) // 480
        if n:
            rms = np.sqrt(np.mean(x[: n * 480].reshape(n, 480) ** 2, axis=1))
            if np.percentile(rms, 10) > 0.18 * np.max(rms):
                warnings.append("Возможен фоновый шум.")
            spoken += np.count_nonzero(rms > np.max(rms) * 0.05) * 0.02
        if pieces:
            pieces.append(np.zeros(4800, dtype=np.float32))
        pieces.append(x * 0.90 / peak)
    if not pieces or spoken < 0.7:
        raise ValueError("Слишком мало речи. Добавьте ещё одну реплику.")
    data = np.concatenate(pieces)
    seconds = len(data) / RATE
    if unit and not 1 <= seconds <= MAX_UNIT_SECONDS:
        raise ValueError("Выберите от 1 секунды до 5 минут реплик.")
    if not unit and not 1 <= seconds <= MAX_SECONDS:
        raise ValueError(
            "Нужна запись от 1 до 25 секунд. Можно объединить несколько реплик."
        )
    if seconds < 3:
        warnings.append("Для более устойчивого тембра желательно 3–10 секунд.")
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        f.writeframes((data * 32767).astype("<i2").tobytes())
    return out.getvalue(), seconds, " ".join(dict.fromkeys(warnings))


def store_sample(root, payload):
    key = hashlib.sha256(payload).hexdigest()
    folder = root / "references"
    folder.mkdir(exist_ok=True, parents=True)
    path = folder / (key + ".wav")
    if not path.exists() or path.read_bytes() != payload:
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            stage = Path(tmp) / "sample.wav"
            stage.write_bytes(payload)
            os.replace(stage, path)
    return key


def speech_passages(pcm):
    """Group complete phrases at silence boundaries near six seconds."""
    x = np.frombuffer(pcm, dtype="<i2")
    step = RATE // 100
    n = len(x) // step
    if not n:
        return []
    peak = np.max(np.abs(x[: n * step].reshape(n, step).astype(np.int32)), axis=1)
    quiet = peak <= max(20, peak.max() * 0.012)
    edges = np.flatnonzero(np.diff(np.r_[False, quiet, False].astype(np.int8)))
    pauses = [int((a + b) * step // 2) for a, b in edges.reshape(-1, 2) if b - a >= 14]
    spans = []
    start = 0
    while len(x) - start > 9 * RATE:
        candidates = [
            p
            for p in pauses
            if 3 * RATE <= p - start <= 9 * RATE and len(x) - p >= 2 * RATE
        ]
        if candidates:
            end = min(candidates, key=lambda p: abs(p - start - 6 * RATE))
        else:
            a = start // step + 400
            end = (a + int(np.argmin(peak[a : a + 300]))) * step
        spans.append((start, end))
        start = end
    spans.append((start, len(x)))
    return spans


def game_pcm(path):
    """Stable conversion for classic mono WAVs, independent of Qt's audio backend."""
    try:
        with wave.open(str(path), "rb") as src:
            rate = src.getframerate()
            frames = src.getnframes()
            if (
                (src.getsampwidth(), src.getnchannels()) != (2, 1)
                or not 8000 <= rate <= 96000
                or not 0 < frames <= rate * MAX_SECONDS
            ):
                return None
            data = np.frombuffer(src.readframes(frames), dtype="<i2")
            if len(data) != frames:
                return None
            return (
                np.interp(np.arange(0, frames, rate / RATE), np.arange(frames), data)
                .astype("<i2")
                .tobytes()
            )
    except (wave.Error, EOFError):
        return None


# Matching the prepared PCM protects other localizations and custom sound packs
# from being paired with the Russian prompts. No game audio is distributed.
UNIT_PROMPTS = {
    "thrall": (
        ["yesattack1", "yesattack2", "yesattack3", "yesattack4", "warcry1"],
        "2c31e338aaa16f7567dc7fc2d80b86865d468cbd06e092f4df4e6e9171fc82f7",
        "Никто не уйдёт! Час пробил! Лок'тар огар! В бой! За Орду!",
    ),
    "grom": (
        ["pissed1", "pissed2", "yesattack1", "yesattack3"],
        "a381ee8ebf7e4e4c785c090c6f278b5b0c8288590d899c70431c687e3ee28232",
        "Боевые топоры непобедимы! Победа будет наша! Им не жить! Трусливый глупец!",
    ),
    "cairne": (
        ["what1", "what2", "what3"],
        "2ae776f50b8bf4587132c98ff96a7a15bc95c1cf6fb3da94855e48f0284708f9",
        "Хм... Надвигается буря. Ноют старые кости. Смелее, мой юный друг!",
    ),
    "arthas": (
        ["what1", "what2", "what3", "what4", "what5"],
        "4aac716f3d12614261e89999668299a0d9de9457e71e8f36389831b3e75232e0",
        "Свет даёт мне силу. Где враг? Я служу Свету. Не нужно кланяться. Во имя правосудия!",
    ),
    "evilarthas": (
        ["what1", "what2", "what3", "what4"],
        "5a26c065030340947537349f0fde4b6d5cc496585d7fa1b73a2780d0eac1a18f",
        "Говори, глупец! Никто не смеет мне приказывать! Полегче! Ну что ещё?",
    ),
    "acolyte": (
        ["what1", "what2", "what3", "what4"],
        "129ea561c35d133c17852566fc826b84ec7e98d19cdf42b0dcd04910e63c2a7f",
        "Жизнь за Нерзула. Я жажду служить. Чего желает мой повелитель? Где прольётся моя кровь?",
    ),
}


def recommended_indices(unit):
    sound = unit.sound.casefold()
    if sound in UNIT_PROMPTS:
        files = {
            name.replace("\\", "/").split("/")[-1].casefold(): i
            for i, (_, name, _) in enumerate(unit.clips)
        }
        wanted = [sound + stem + ".wav" for stem in UNIT_PROMPTS[sound][0]]
        if all(name in files for name in wanted):
            return [files[name] for name in wanted]
    ordinary = [
        i
        for i, (action, _, _) in enumerate(unit.clips)
        if action.casefold() in {"what", "yes", "ready", "move"}
    ]
    return (
        ordinary
        if len(ordinary) >= 3
        else [
            i
            for i, (action, _, _) in enumerate(unit.clips)
            if action.casefold() not in {"pissed", "death"}
        ]
        or list(range(len(unit.clips)))
    )


def consistent_parts(parts):
    """Prefer sustained, unclipped phrases near the unit's median spectral balance."""
    features = []
    for i, raw in enumerate(parts):
        x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768
        frames = x[: len(x) // 480 * 480].reshape(-1, 480)
        if not len(frames):
            continue
        power = np.mean(frames**2, axis=1)
        active = frames[power > max(1e-6, power.max() * 0.01)]
        if len(active) < 12:
            continue
        active = active[:: max(1, (len(active) + 499) // 500)]
        spectrum = np.abs(np.fft.rfft(active * np.hanning(480))) ** 2
        bands = np.log(
            np.mean(np.add.reduceat(spectrum, [1, 6, 16, 36, 72], axis=1), axis=0)
            + 1e-6
        )
        features.append((i, bands - bands.mean(), len(active), np.mean(abs(x) > 0.998)))
    if len(features) < 3:
        return parts
    center = np.median([f[1] for f in features], axis=0)

    def score(f):
        _, bands, count, clipped = f
        return (
            np.mean(abs(bands - center))
            + max(0, 40 - count) / 40
            + min(3, clipped * 300)
        )

    chosen = []
    for item in sorted(features, key=score):
        if (
            chosen
            and score(item) > 2.5
            and sum(len(parts[i]) for i in chosen) > 6 * RATE
        ):
            break
        chosen.append(item[0])
        if sum(len(parts[i]) for i in chosen) >= 18 * RATE:
            break
    return [parts[i] for i in sorted(chosen)]


def auto_sample(parts, sound):
    preset = UNIT_PROMPTS.get(sound.casefold())
    if preset:
        payload, seconds, hint = prepare_sample(parts, unit=True)
        if hashlib.sha256(payload).hexdigest() == preset[1]:
            return payload, seconds, hint, preset[2]
    selected = consistent_parts(parts)
    payload, seconds, hint = prepare_sample(selected, unit=True)
    return payload, seconds, hint, ""
