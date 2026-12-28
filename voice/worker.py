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
}


def process(
    samples, speed, pitch, volume, effect, emotion="neutral", effect_amount=100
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
    t = np.arange(len(x)) / RATE
    if emotion == "anger":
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
    parts = np.array_split(audio, int(np.ceil(len(audio) / (10 * rate))))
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
    }[mood]
    return task["prompt"] + f"\nDelivery for this line: {style}."


def synthesize_qwen(model, task, root, prompts):
    import torch

    args = {"text": task["text"], "language": "Russian"}
    with torch.inference_mode():
        if task["engine"] == "clone":
            key = (task["reference"], task["prompt"])
            if key not in prompts:
                recording = read_reference(root, key[0])
                prompts[key] = clone_prompt(model, recording, key[1])
            torch.manual_seed(42)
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
                task["seed"],
                *([task["reference"]] if engine == "clone" else []),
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
            samples = process(
                raw,
                task["speed"],
                task["pitch"],
                task["volume"],
                task["effect"],
                "neutral"
                if task.get("engine") == "design"
                else task.get("emotion", "neutral"),
                task.get("effect_amount", 100),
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
