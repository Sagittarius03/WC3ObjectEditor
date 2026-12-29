"""Standalone local speech worker. Only setup.py accesses the network."""

import gc
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np

RATE = 24000
OUTPUT_RATE = 22050
CONFIG = json.loads(Path(__file__).with_name("model.json").read_text(encoding="utf8"))
MODEL = CONFIG["name"]
MODEL_SHA256 = CONFIG["sha256"]


def verify(path):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != MODEL_SHA256:
            raise ValueError("Модель Silero повреждена или имеет другую версию.")


def resample(data, count):
    return np.interp(
        np.linspace(0, len(data) - 1, max(1, count)), np.arange(len(data)), data
    )


def stretch(x, ratio):
    """Overlap-add with waveform alignment, for speech at modest tempo changes."""
    target = round(len(x) * ratio)
    if abs(target - len(x)) < 2:
        return x
    window, hop, search = 960, 480, 192
    if len(x) < window:
        return resample(x, target)
    src = np.pad(x, (0, window + search))
    result = np.zeros(target + window)
    result[:window] = src[:window]
    fade = np.linspace(0, 1, hop)
    for pos in range(hop, target, hop):
        start = max(0, round(pos / ratio) - search)
        end = min(len(src) - window, start + 2 * search)
        previous = result[pos : pos + hop]
        segment = src[start : end + hop]
        corr = np.correlate(segment, previous)
        energy = np.cumsum(np.r_[0.0, segment**2])
        index = start + np.argmax(corr / np.sqrt(energy[hop:] - energy[:-hop] + 1e-8))
        previous *= 1 - fade
        previous += src[index : index + hop] * fade
        result[pos + hop : pos + window] = src[index + hop : index + window]
    return result[:target]


# Relative tempo and pitch (semitones) for engines without style instructions.
DELIVERY = {
    "anger": (1.12, 1),
    "fear": (1.13, 2),
    "joy": (1.08, 1.5),
    "sadness": (0.84, -1.5),
    "whisper": (0.95, 0),
    "calm": (0.9, -0.5),
    "command": (1.055, -0.25),
    "resolve": (0.98, -0.35),
    "threat": (0.91, -0.75),
    "despair": (0.92, 0.65),
    "surprise": (1.06, 1.0),
    "contempt": (0.94, -0.45),
    "fatigue": (0.87, -0.7),
    "triumph": (1.05, 0.8),
}


def process(
    samples,
    speed,
    pitch,
    volume,
    effect,
    emotion="neutral",
    effect_amount=100,
    tone=None,
):
    x = np.asarray(samples, dtype=np.float64).flatten()
    if not x.size or not np.isfinite(x).all() or not np.any(x):
        raise ValueError("Нет звука. Проверьте текст реплики.")
    tempo, shift = DELIVERY.get(emotion, (1, 0))
    speed *= tempo
    pitch += shift
    mix = effect_amount / 100
    if not mix:
        effect = "clean"
    pitch += mix * {
        "demon": -4,
        "dragon": -6,
        "undead": -2,
        "ghost": 3,
        "golem": -4,
    }.get(effect, 0)
    factor = 2 ** (pitch / 12)
    x = stretch(resample(x, round(len(x) / factor)), factor * 100 / speed)
    if tone is not None:
        x = equalize(x, *tone)
    t = np.arange(len(x)) / RATE
    if emotion in {
        "command",
        "resolve",
        "threat",
        "despair",
        "surprise",
        "contempt",
        "fatigue",
        "triumph",
    }:
        # Shape the speech envelope without changing pauses or adding noise in silence.
        u = t / max(t[-1], 1e-6)
        if emotion == "command":
            x = np.tanh(2.1 * x) * (1.18 - 0.25 * u)
        elif emotion == "resolve":
            x = np.tanh(1.55 * x) * (0.94 + 0.16 * u)
        elif emotion == "threat":
            x = np.tanh(1.9 * x) * (0.91 + 0.14 * u)
        elif emotion == "despair":
            x *= (1.0 + 0.12 * np.sin(2 * np.pi * 5.2 * t)) * (1.12 - 0.26 * u)
        elif emotion == "surprise":
            x *= 0.86 + 0.42 * np.exp(-(((u - 0.72) / 0.19) ** 2))
        elif emotion == "contempt":
            x *= 1.0 + 0.22 * np.cos(np.pi * u)
        elif emotion == "fatigue":
            x *= 1.0 - 0.35 * u
            volume *= 0.85
        else:
            x = np.tanh(1.8 * x) * (0.85 + 0.35 * u)
    elif emotion == "anger":
        x = np.tanh(2.8 * x)
    elif emotion == "fear":
        x *= 1 + 0.18 * np.sin(2 * np.pi * 7 * t)
    elif emotion == "whisper":
        breath = np.random.default_rng(7).standard_normal(len(x))
        envelope = np.convolve(abs(x), np.ones(96) / 96, "same")[: len(x)]
        x = 0.55 * x + 0.23 * envelope * breath
        volume *= 0.72
    elif emotion == "sadness":
        x = np.convolve(x, np.ones(4) / 4, "same")
    elif emotion == "joy":
        x += 0.55 * np.diff(x, prepend=0)
    dry = x.copy() if 0 < mix < 1 and effect != "clean" else None
    if effect in ("helmet", "herald", "undead"):
        # Narrow the voice band before adding resonance.
        x = np.convolve(
            x - np.convolve(x, np.ones(90) / 90, "same"), np.ones(6) / 6, "same"
        )
        if effect == "herald":
            x = np.tanh(3 * x)
    if effect in ("demon", "golem", "undead", "dragon"):
        hz = {"demon": 29, "golem": 78, "undead": 47, "dragon": 20}[effect]
        x = np.tanh(1.6 * x) * (0.75 + 0.35 * np.cos(2 * np.pi * hz * t))
    if effect in ("divine", "ghost", "demon"):
        x += 0.4 * np.interp(
            np.arange(len(x)) * (1.015 if effect == "divine" else 0.98),
            np.arange(len(x)),
            x,
            right=0,
        )
    delay = (
        {
            "demon": 78,
            "dragon": 150,
            "undead": 95,
            "ghost": 210,
            "divine": 165,
            "golem": 30,
            "helmet": 16,
            "herald": 119,
        }.get(effect, 0)
        * RATE
        // 1000
    )
    if delay:
        wet = np.pad(x, (0, delay * 3))
        for i, gain in enumerate((0.34, 0.16, 0.08), 1):
            wet[i * delay : i * delay + len(x)] += x * gain
        x = wet
    if dry is not None:
        x *= mix
        x[: len(dry)] += dry * (1 - mix)
    x = resample(x, round(len(x) * OUTPUT_RATE / RATE))
    x *= 0.90 * volume / 100 / max(0.01, np.abs(x).max())
    return (np.clip(x, -1, 1) * 32767).astype("<i2")


def write_audio(path, samples):
    temp = path.with_suffix(".part")
    with wave.open(str(temp), "wb") as output:
        output.setparams((1, 2, OUTPUT_RATE, 0, "NONE", "not compressed"))
        output.writeframes(samples.tobytes())
    temp.replace(path)


def synthesize(model, task):
    import torch

    text = task["text"].strip().lower()
    if not text or len(text) > 350:
        raise ValueError("Разделите текст на строки до 350 символов.")
    with torch.inference_mode():
        data = model.apply_tts(text=text, speaker=task["speaker"], sample_rate=RATE)
    return data.detach().cpu().numpy()


def load_model(root):
    import torch

    torch.set_num_threads(
        1
        if os.getenv("WC3_VOICE_ECO") == "1"
        else max(1, min(4, (os.cpu_count() or 1) // 2))
    )
    model_path = root / MODEL
    verify(model_path)
    return torch.package.PackageImporter(str(model_path)).load_pickle(
        "tts_models", "model"
    )


def check_memory(engine, free_mib):
    minimum = CONFIG["qwen"][engine]["free_mib"]
    if free_mib < minimum:
        raise ValueError(
            f"Свободно {free_mib} МБ видеопамяти, нужно {minimum} МБ. Освободите память или выберите Silero на CPU."
        )


def load_qwen(root, engine):
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError(
            "Для Qwen нужна видеокарта NVIDIA с CUDA. Выберите Silero на CPU."
        )
    check_memory(engine, torch.cuda.mem_get_info()[0] // (1024**2))
    from qwen_tts import Qwen3TTSModel

    spec = CONFIG["qwen"][engine]
    return Qwen3TTSModel.from_pretrained(
        str(root / spec["folder"]),
        device_map="cuda:0",
        dtype=torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16,
        attn_implementation="sdpa",
        local_files_only=True,
    )


def read_reference(root, key):
    if not re.fullmatch("[a-f0-9]{64}", key):
        raise ValueError("Некорректный идентификатор образца.")
    path = root / "references" / (key + ".wav")
    if path.stat().st_size > RATE * 2 * CONFIG["max_reference_seconds"] + 128:
        raise ValueError("Образец слишком большой.")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != key:
        raise ValueError("Запись изменилась. Закрепите образец заново.")
    with wave.open(io.BytesIO(data), "rb") as src:
        if (src.getnchannels(), src.getsampwidth(), src.getframerate()) != (1, 2, RATE):
            raise ValueError("Некорректный формат образца.")
        audio = (
            np.frombuffer(src.readframes(src.getnframes()), dtype="<i2").astype(
                np.float32
            )
            / 32768
        )
    return audio, RATE


# Estimate pitch and periodicity on short frames. Sample at most 1200 frames
# across a long reference to keep the working set independent of its length.
def voice_features(audio, reference=False):
    size, hop = 1440, 480
    if len(audio) < size:
        return None
    windows = np.lib.stride_tricks.sliding_window_view(audio, size)[::hop]
    stride = max(1, (len(windows) + 1199) // 1200) if reference else 1
    windows = windows[::stride]
    peaks = []
    frequencies = []
    levels = []
    lags = np.arange(22, 146)
    for first in range(0, len(windows), 128):
        block = windows[first : first + 128].astype(np.float64)
        block -= block.mean(axis=1, keepdims=True)
        levels.extend(np.mean(block**2, axis=1))
        # Normalized autocorrelation at 8 kHz, favouring the shortest strong period.
        low = block.reshape(len(block), -1, 3).mean(axis=2)
        corr = np.fft.irfft(abs(np.fft.rfft(low, 1024)) ** 2)
        energy = np.cumsum(np.pad(low**2, ((0, 0), (1, 0))), axis=1)
        n = low.shape[1]
        scores = corr[:, lags] / np.sqrt(
            energy[:, n - lags] * np.maximum(0, energy[:, [-1]] - energy[:, lags])
            + 1e-12
        )
        idx = np.argmax(scores - 0.0009 * lags, axis=1)
        peaks.extend(scores[np.arange(len(block)), idx])
        frequencies.extend(RATE / 3 / lags[idx])
    levels = np.array(levels)
    peaks = np.array(peaks)
    frequencies = np.array(frequencies)
    active = levels > max(1e-9, np.percentile(levels, 95) * 0.025)
    voiced = active & (peaks > 0.4)
    if voiced.sum() < 4 or voiced.sum() < 0.3 * active.sum():
        return None
    profile = spectral_profile(windows) if reference else None
    return (
        np.median(frequencies[voiced]),
        np.median(peaks[active]),
        profile,
        np.arange(len(peaks)) * stride * hop + size // 2,
        frequencies,
        voiced,
    )


def match_voice(audio, reference, strength, growl):
    """Return the shaped voice and a bounded pitch offset for the existing shifter."""
    if reference is None or (not strength and growl <= 0):
        return audio, 0, None
    features = voice_features(audio)
    if features is None:
        return audio, 0, None
    hz, clarity, _, times, freq, voiced = features
    target, periodicity, profile = reference[:3]
    mix = strength / 100
    pitch = float(np.clip(12 * np.log2(target / hz), -3, 3)) * mix
    x = audio.astype(np.float64)
    # Uneven vocal cycles supply subharmonics. Leave sibilants and gaps alone.
    amount = (
        growl / 100
        if growl >= 0
        else mix * np.clip((clarity - periodicity - 0.045) * 4, 0, 0.85)
    )
    if amount:
        grid = np.arange(len(x))
        weight = np.interp(grid, times, voiced.astype(float))
        track = np.interp(grid, times[voiced], freq[voiced])
        phase = np.cumsum(track) * (np.pi / RATE)
        jitter = np.interp(
            grid, times, np.random.default_rng(42).normal(0, 0.85, len(times))
        )
        pulse = np.sin(phase + jitter + 0.55 * np.sin(0.37 * phase))
        level = np.max(abs(x)) * 0.22 + 1e-8
        grit = np.tanh(x / level) * level
        x += amount * weight * (0.63 * x * pulse + 0.48 * grit)
    return x, pitch, (profile, mix) if strength else None


def spectral_profile(windows):
    size = windows.shape[1]
    spectrum = np.zeros(size // 2 + 1)
    window = np.hanning(size)
    for first in range(0, len(windows), 128):
        block = windows[first : first + 128]
        spectrum += np.sum(abs(np.fft.rfft(block * window)) ** 2, axis=0)
    edges = np.array([60, 140, 260, 450, 750, 1250, 2200, 3700, 5900, 8600, 11000])
    bands = np.add.reduceat(spectrum, np.round(edges * size / RATE).astype(int))[:-1]
    profile = 10 * np.log10(bands / (bands.sum() + 1e-12) + 1e-8)
    return profile


def equalize(x, profile, mix):
    # Measure after pitch and time corrections, before applying character effects.
    size = 1440
    if len(x) < size:
        return x
    windows = np.lib.stride_tricks.sliding_window_view(x, size)[::480]
    bands = spectral_profile(windows)
    # Match broad spectral regions, never narrow harmonics or individual vowels.
    centers = [0, 100, 200, 355, 600, 1000, 1725, 2950, 4800, 7250, 9800, RATE // 2]
    db = np.r_[0, np.clip(profile - bands, -5, 5) * mix, 0]
    response = 10 ** (np.interp(np.fft.rfftfreq(512, 1 / RATE), centers, db) / 20)
    kernel = np.fft.fftshift(np.fft.irfft(response))[128:385] * np.hanning(257)
    x = np.convolve(x, kernel, "same")
    return x


def split_reference(audio, rate):
    # Prefer a pause within one second of each nominal boundary.
    count = int(np.ceil(len(audio) / (10 * rate)))
    step = rate // 100
    boundaries = []
    for i in range(1, count):
        center = len(audio) * i // count
        area = audio[center - rate : center + rate]
        power = np.mean(area.reshape(-1, step) ** 2, axis=1)
        scores = np.convolve(power, np.ones(8) / 8, "valid")
        offset = (np.arange(len(scores)) + 4) * step - rate
        best = np.argmin(scores + abs(offset) * max(scores.max(), 1e-9) * 0.001 / rate)
        boundaries.append(center + offset[best])
    return np.split(audio, boundaries)


def passage(root, key, start, end):
    audio, rate = read_reference(root, key)
    if not (start or end):
        return audio, rate
    if not (0 <= start < end <= len(audio) and end - start <= 25 * rate):
        raise ValueError("Выберите фрагмент образца заново.")
    return audio[start:end], rate


def transcribe(root, task):
    import torch
    from transformers import WhisperForConditionalGeneration, WhisperProcessor

    torch.set_num_threads(min(4, max(1, (os.cpu_count() or 1) // 2)))
    audio, rate = passage(
        root, task["reference"], task["start_frame"], task["end_frame"]
    )
    folder = root / "whisper-base"
    processor = WhisperProcessor.from_pretrained(folder, local_files_only=True)
    model = WhisperForConditionalGeneration.from_pretrained(
        folder, local_files_only=True
    ).eval()
    data = resample(audio, round(len(audio) * 16000 / rate)).astype(np.float32)
    inputs = processor(
        data, sampling_rate=16000, return_tensors="pt", return_attention_mask=True
    )
    with torch.inference_mode():
        tokens = model.generate(
            **inputs, language="ru", task="transcribe", max_new_tokens=120, num_beams=3
        )
    return processor.batch_decode(tokens, skip_special_tokens=True)[0].strip()


def clone_prompt(model, recording, transcript):
    audio, rate = recording
    if len(audio) <= 25 * rate:
        return model.create_voice_clone_prompt(
            ref_audio=recording,
            ref_text=transcript or None,
            x_vector_only_mode=not transcript,
        )
    # Pool all segments instead of fitting only the beginning into the context.
    total = None
    parts = split_reference(audio, rate)
    for part in parts:
        prompt = model.create_voice_clone_prompt(
            ref_audio=(part, rate), ref_text=None, x_vector_only_mode=True
        )
        embedding = prompt[0].ref_spk_embedding
        total = embedding.float() if total is None else total + embedding.float()
    prompt[0].ref_spk_embedding = (total / len(parts)).to(embedding.dtype)
    return prompt


def design_instruction(task):
    mood = task.get("emotion", "neutral")
    if mood == "neutral":
        return task["prompt"]
    style = {
        "anger": "angry",
        "joy": "joyful",
        "fear": "frightened",
        "calm": "calm",
        "sadness": "sad",
        "whisper": "whispered",
        "command": "firm, commanding, sharply articulated",
        "resolve": "determined and steady",
        "threat": "quietly menacing",
        "despair": "desperate, with a trembling voice",
        "surprise": "startled and surprised",
        "contempt": "contemptuous, dismissive",
        "fatigue": "weary, exhausted",
        "triumph": "triumphant, celebrating victory",
    }[mood]
    return task["prompt"] + f"\nDelivery for this line: {style}."


def synthesize_qwen(model, task, root, prompts):
    import torch

    args = {"text": task["text"], "language": "Russian"}
    with torch.inference_mode():
        if task["engine"] == "clone":
            key = (
                task["reference"],
                task["prompt"],
                task.get("start_frame", 0),
                task.get("end_frame", 0),
            )
            if key not in prompts:
                recording = passage(root, key[0], key[2], key[3])
                prompts[key] = clone_prompt(model, recording, key[1])
            # Variant 1 preserves the fixed seed of existing clone profiles.
            torch.manual_seed(41 + (task.get("seed") or 1))
            waves, rate = model.generate_voice_clone(
                **args, voice_clone_prompt=prompts[key]
            )
        elif task["engine"] == "design":
            torch.manual_seed(task["seed"])
            waves, rate = model.generate_voice_design(
                **args, instruct=design_instruction(task)
            )
        else:
            waves, rate = model.generate_custom_voice(**args, speaker=task["speaker"])
    wave_data = np.asarray(waves[0]).flatten()
    if rate != RATE:
        return resample(wave_data, round(len(wave_data) * RATE / rate))
    return wave_data


def cached_audio(root, task, render):
    # Keep the unprocessed take so edits to pitch, tempo or effects do not
    # change how an actor pronounced the line.
    engine = task.get("engine", "silero")
    if engine == "silero":
        key = json.dumps([MODEL_SHA256, task["speaker"], task["text"].strip().lower()])
    else:
        key = json.dumps(
            [
                CONFIG["qwen"][engine]["revision"],
                task["speaker"],
                task["text"],
                design_instruction(task) if engine == "design" else task["prompt"],
                0 if engine == "clone" and task["seed"] == 1 else task["seed"],
                *([task["reference"], "pause-v2"] if engine == "clone" else []),
                *(
                    [task["start_frame"], task["end_frame"]]
                    if engine == "clone" and task.get("end_frame")
                    else []
                ),
            ]
        )
    path = root / "cache" / (hashlib.sha256(key.encode()).hexdigest() + ".npy")
    if task.get("reuse") and path.is_file():
        try:
            data = np.load(path, allow_pickle=False)
            if (
                data.dtype == np.float32
                and data.ndim == 1
                and data.size
                and np.isfinite(data).all()
            ):
                return data, True
        except (ValueError, OSError, EOFError):
            pass
    data = np.asarray(render(task), dtype=np.float32).flatten()
    path.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        temp = Path(directory) / "raw.npy"
        np.save(temp, data, allow_pickle=False)
        temp.replace(path)
    return data, False


def main():
    root = Path(sys.argv[1])
    os.environ.update(
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        GRADIO_ANALYTICS_ENABLED="False",
    )
    model = None
    active = None
    prompts = {}
    profiles = {}

    def render(task):
        nonlocal model, active
        engine = task.get("engine", "silero")
        if active != engine:
            if model is not None:
                import torch

                model = None
                prompts.clear()
                gc.collect()
                if active != "silero":
                    torch.cuda.empty_cache()
            active = None
            model = load_model(root) if engine == "silero" else load_qwen(root, engine)
            active = engine
        if engine == "silero":
            return synthesize(model, task)
        return synthesize_qwen(model, task, root, prompts)

    if sys.argv[2] == "--transcribe":
        print(
            json.dumps({"text": transcribe(root, json.loads(sys.stdin.buffer.read()))})
        )
        return
    if sys.argv[2] == "--voices":
        model = load_model(root)
        print(json.dumps([s for s in model.speakers if s.startswith("ru_")]))
        return
    folder = Path(sys.argv[2])
    tasks = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    # A mixed dialogue still needs only one model in memory at a time.
    for i, task in sorted(
        enumerate(tasks), key=lambda pair: pair[1].get("engine", "silero")
    ):
        try:
            raw, cached = cached_audio(root, task, render)
            offset = 0
            tone = None
            if task.get("engine") == "clone" and (
                task.get("timbre", 80) or task.get("growl", -1) > 0
            ):
                ref = (
                    task["reference"],
                    task.get("start_frame", 0),
                    task.get("end_frame", 0),
                )
                if ref not in profiles:
                    profiles[ref] = voice_features(
                        passage(root, *ref)[0], reference=True
                    )
                raw, offset, tone = match_voice(
                    raw, profiles[ref], task.get("timbre", 80), task.get("growl", -1)
                )
            samples = process(
                raw,
                task["speed"],
                task["pitch"] + offset,
                task["volume"],
                task["effect"],
                "neutral"
                if task.get("engine") == "design"
                else task.get("emotion", "neutral"),
                task.get("effect_amount", 100),
                tone,
            )
            write_audio(folder / f"{i}.wav", samples)
            print(
                json.dumps(
                    {
                        "index": i,
                        "seconds": len(samples) / OUTPUT_RATE,
                        "cached": cached,
                    }
                ),
                flush=True,
            )
        except Exception as exc:  # noqa: BLE001 - isolate errors from third-party models per line
            print(
                json.dumps({"index": i, "error": str(exc) or type(exc).__name__}),
                flush=True,
            )


if __name__ == "__main__":
    main()
