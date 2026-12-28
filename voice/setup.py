"""Install the optional voice engine in a dedicated environment. Python 3.12."""

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.request import urlopen

CONFIG = json.loads(Path(__file__).with_name("model.json").read_text(encoding="utf8"))
MODEL = CONFIG["name"]
MODEL_SHA256 = CONFIG["sha256"]


def install(root):
    root.mkdir(parents=True, exist_ok=True)
    runtime = root / "runtime"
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
    install(Path(sys.argv[1]))
