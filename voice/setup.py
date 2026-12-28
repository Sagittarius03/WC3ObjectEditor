"""Install the optional voice engine in a dedicated environment. Python 3.12."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.request import urlopen

CONFIG = json.loads(Path(__file__).with_name("model.json").read_text(encoding="utf8"))
MODEL = CONFIG["name"]
MODEL_SHA256 = CONFIG["sha256"]


def download_qwen(root, engine):
    from huggingface_hub import snapshot_download

    if engine == "whisper":
        folder = root / "whisper-base"
        snapshot_download(
            "openai/whisper-base",
            revision=CONFIG["whisper_revision"],
            local_dir=folder,
            allow_patterns=["*.json", "*.txt", "*.safetensors"],
            max_workers=3,
        )
        (folder / ".ready").write_text(CONFIG["whisper_revision"], encoding="ascii")
        return
    spec = CONFIG["qwen"][engine]
    folder = root / spec["folder"]
    snapshot_download(
        "Qwen/Qwen3-TTS-12Hz-" + spec["folder"],
        revision=spec["revision"],
        local_dir=folder,
        allow_patterns=["*.json", "*.txt", "*.safetensors"],
        max_workers=3,
    )
    import qwen_tts  # noqa: F401 - check that all dependencies can load

    (folder / ".ready").write_text(spec["revision"], encoding="ascii")


def install(root, engine="silero"):
    gpu = engine in CONFIG["qwen"]
    os.environ.setdefault("UV_HTTP_TIMEOUT", "300")
    os.environ.setdefault("UV_CONCURRENT_DOWNLOADS", "3")
    os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "180")
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    root.mkdir(parents=True, exist_ok=True)
    runtime = root / ("qwen-runtime" if gpu else "runtime")
    py = runtime / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    uv = shutil.which("uv")
    if uv:
        if not py.exists():
            subprocess.run([uv, "venv", "--python", "3.12", runtime], check=True)
        installer = [uv, "pip", "install", "--python", str(py)]
    else:
        if not py.exists():
            subprocess.run([sys.executable, "-m", "venv", runtime], check=True)
        installer = [str(py), "-m", "pip", "install"]
    if gpu:
        print("STAGE 1/3 · Устанавливаю PyTorch и CUDA…", flush=True)
        subprocess.run(
            [
                *installer,
                "torch==2.8.0",
                "torchaudio==2.8.0",
                "--index-url",
                "https://download.pytorch.org/whl/cu126",
            ],
            check=True,
        )
        print("STAGE 2/3 · Устанавливаю Qwen TTS…", flush=True)
        subprocess.run([*installer, "numpy==2.2.6", "qwen-tts==0.1.1"], check=True)
        print("STAGE 3/3 · Загружаю модель и проверяю установку…", flush=True)
        subprocess.run(
            [py, "-I", "-X", "utf8", Path(__file__), root, engine, "download"],
            check=True,
        )
        return
    subprocess.run([*installer, "numpy==2.2.6"], check=True)
    subprocess.run(
        [
            *installer,
            "torch==2.8.0",
            "--index-url",
            "https://download.pytorch.org/whl/cpu",
        ],
        check=True,
    )
    with tempfile.TemporaryDirectory(dir=root) as folder:
        path = Path(folder) / MODEL
        with (
            urlopen(
                "https://models.silero.ai/models/tts/ru/" + MODEL, timeout=90
            ) as src,
            path.open("wb") as dst,
        ):
            shutil.copyfileobj(src, dst)
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != MODEL_SHA256:
                raise ValueError(
                    "Контрольная сумма модели не совпала. Файл не установлен."
                )
        path.replace(root / MODEL)
    subprocess.run(
        [
            py,
            "-I",
            "-X",
            "utf8",
            Path(__file__).with_name("worker.py"),
            root,
            "--voices",
        ],
        check=True,
    )


if __name__ == "__main__":
    if sys.argv[-1] == "download":
        download_qwen(Path(sys.argv[1]), sys.argv[2])
    else:
        install(Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else "silero")
