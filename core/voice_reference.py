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
