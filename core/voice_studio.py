"""Local studio project data. The editor does not import PyTorch."""

import json
import os
import re
import shutil
import sys
import wave
from dataclasses import dataclass, field, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

from core.map_file_import import import_assets
from core.pronunciation import pronounce, validate_rules

SCRIPTS = Path(__file__).resolve().parents[1] / "voice"
QWEN = json.loads((SCRIPTS / "model.json").read_text(encoding="utf8"))["qwen"]
EMOTIONS = {
    "neutral": "Нейтрально",
    "anger": "Ярость",
    "fear": "Страх",
    "sadness": "Печаль",
    "joy": "Радость",
    "whisper": "Шёпот",
    "calm": "Спокойствие",
    "command": "Приказ",
    "resolve": "Решимость",
    "threat": "Угроза",
    "despair": "Отчаяние",
    "surprise": "Удивление",
    "contempt": "Презрение",
    "fatigue": "Усталость",
    "triumph": "Ликование",
}

SPEAKERS = {
    "ru_dmitriy": "Дмитрий",
    "ru_zhadyra": "Жадыра",
    "ru_igor": "Игорь",
    "ru_aigul": "Айгуль",
    "ru_albina": "Альбина",
    "ru_alexandr": "Александр",
    "ru_alfia": "Альфия",
    "ru_alfia2": "Альфия 2",
    "ru_bogdan": "Богдан",
    "ru_ekaterina": "Екатерина",
    "ru_vika": "Вика",
    "ru_gamat": "Гамат",
    "ru_karina": "Карина",
    "ru_kejilgan": "Кейилган",
    "ru_kermen": "Кермен",
    "ru_marat": "Марат",
    "ru_miyau": "Мияу",
    "ru_nurgul": "Нургуль",
    "ru_oksana": "Оксана",
    "ru_onaoy": "Онаой",
    "ru_ramilia": "Рамиля",
    "ru_roman": "Роман",
    "ru_safarhuja": "Сафархуджа",
    "ru_saida": "Саида",
    "ru_sibday": "Сибдей",
    "ru_zara": "Зара",
    "ru_zhazira": "Жазира",
    "ru_zinaida": "Зинаида",
    "ru_eduard": "Эдуард",
}
CUSTOM_SPEAKERS = (
    "Vivian",
    "Serena",
    "Uncle_Fu",
    "Dylan",
    "Eric",
    "Ryan",
    "Aiden",
    "Ono_Anna",
    "Sohee",
)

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


def interpreter(root, gpu=False):
    return (
        root
        / ("qwen-runtime" if gpu else "runtime")
        / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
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

    engine: str = "silero"
    prompt: str = ""
    seed: int = 1
    reference: str = ""
    reference_name: str = ""
    transcript: str = ""
    lexicon: dict[str, str] = field(default_factory=dict, hash=False)

    emotion: str = "neutral"
    effect_amount: int = 100
    timbre: int = 80
    growl: int = -1
    start_frame: int = 0
    end_frame: int = 0

    def task(self, text):
        if self.engine == "clone" and not re.fullmatch("[a-f0-9]{64}", self.reference):
            raise ValueError(f"Выберите образец для персонажа «{self.name}».")
        if self.engine == "design" and not self.prompt.strip():
            raise ValueError(f"Опишите голос персонажа «{self.name}».")
        return {
            "speaker": self.speaker,
            "text": text,
            "speed": self.speed,
            "pitch": self.pitch,
            "volume": self.volume,
            "effect": self.effect,
            "emotion": self.emotion,
            "effect_amount": self.effect_amount,
            "timbre": self.timbre,
            "growl": self.growl,
            "start_frame": self.start_frame,
            "end_frame": self.end_frame,
            "role": self.name,
            "engine": self.engine,
            "reference": self.reference if self.engine == "clone" else "",
            "prompt": self.prompt
            if self.engine == "design"
            else self.transcript
            if self.engine == "clone"
            else "",
            "seed": self.seed if self.engine in ("design", "clone") else 0,
        }


def dialogue(source, default, profiles, common=None):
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
        if line.startswith("{"):
            tag, sep, line = line[1:].partition("}")
            emotions = {label.casefold(): key for key, label in EMOTIONS.items()}
            mood = emotions.get(tag.strip().casefold())
            if not sep or not mood:
                raise ValueError(f"Строка {number}. Неизвестная эмоция «{tag}».")
            voice = replace(voice, emotion=mood)
            line = line.strip()
        pause = re.search(r"\{пауза\s+(\d{1,2}(?:[.,]\d{1,3})?)\s*(?:с)?\}\s*$",line,re.I)
        if pause:
            pause_ms=round(1000*float(pause[1].replace(",",".")))
            if pause_ms>60000:raise ValueError(f"Строка {number}. Пауза должна быть от 0 до 60 секунд.")
            line=line[:pause.start()].rstrip()
        if re.search(r"\{пауза\b",line,re.I):
            raise ValueError(f"Строка {number}. Поставьте паузу в конце реплики, например {{пауза 1,5}}.")
        if not 1 <= len(line) <= 350:
            raise ValueError(f"Строка {number}. Нужно от 1 до 350 символов.")
        spoken = pronounce(line, common or {}, voice.lexicon, voice.engine)
        if len(spoken) > 350 or not spoken.strip():
            raise ValueError(
                f"Строка {number}. После подстановки нужно от 1 до 350 символов."
            )
        task = voice.task(spoken)
        if pause:task["pause_ms"]=pause_ms
        if spoken != line:
            task["original"] = line
        result.append(task)
    if not result or len(result) > 100:
        raise ValueError("Введите от 1 до 100 реплик, каждую с новой строки.")
    return result


def read_profiles(raw):
    try:
        profiles = [Voice(**item) for item in json.loads(raw)]
        for voice in profiles:
            validate_rules(voice.lexicon)
        if not all(
            isinstance(v.name, str)
            and isinstance(v.folder, str)
            and isinstance(v.speaker, str)
            and v.engine in ("silero", *QWEN)
            and isinstance(v.prompt, str)
            and all(
                isinstance(value, str)
                for value in (v.reference, v.reference_name, v.transcript)
            )
            and (not v.reference or re.fullmatch("[a-f0-9]{64}", v.reference))
            and isinstance(v.seed, int)
            and 1 <= v.seed <= 999999
            and v.effect in EFFECTS
            and v.emotion in EMOTIONS
            and type(v.effect_amount) is int
            and 0 <= v.effect_amount <= 100
            and type(v.start_frame) is int
            and type(v.end_frame) is int
            and (
                (v.start_frame == v.end_frame == 0)
                or (
                    v.engine == "clone"
                    and v.transcript.strip()
                    and 0 <= v.start_frame < v.end_frame <= 300 * 24000
                    and v.end_frame - v.start_frame <= 25 * 24000
                )
            )
            and type(v.timbre) is int
            and 0 <= v.timbre <= 100
            and type(v.growl) is int
            and -1 <= v.growl <= 100
            and 70 <= v.speed <= 140
            and 0 < v.volume <= 150
            and -6 <= v.pitch <= 6
            for v in profiles
        ):
            return []
        return profiles
    except (TypeError, ValueError):
        return []


def import_take(session, path, *, dialogue_name=None):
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
        if dialogue_name is not None:
            if not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", dialogue_name):
                raise ValueError(
                    "Имя диалога допускает 1–48 латинских букв, цифры, дефис и подчёркивание."
                )
            name = f"Dialogue_{dialogue_name}.wav"
        else:
            name = f"Voice_{path.parent.name}_{path.name}"
        shutil.copyfile(path, folder / name)
        root = session.extracted_dir
        changes = import_assets(
            root, root, [folder], Event(), lambda *_: None, lambda *_: "keep"
        )
        session.register_imports(changes.added, changes.removed)
        return changes.added[0]


def plan_batch(root, tasks, candidates=1):
    """Validate dependencies before starting, including mixed CPU/GPU scripts."""
    engines = {task["engine"] for task in tasks}
    for task in tasks:
        if (
            task["engine"] == "clone"
            and not (root / "references" / (task["reference"] + ".wav")).is_file()
        ):
            raise ValueError(
                f"Запись для «{task['role']}» не найдена. Выберите образец заново."
            )
    if candidates > 1:
        if len(tasks) != 1 or not engines <= {"design", "clone"}:
            raise ValueError(
                "Для сравнения вариантов оставьте одну реплику Qwen по описанию или образцу."
            )
        tasks = [
            dict(tasks[0], seed=(tasks[0]["seed"] - 1 + i) % 999999 + 1)
            for i in range(candidates)
        ]
    if "silero" in engines and not (root / "v5_cis_base.pt").is_file():
        raise ValueError("Сначала установите Silero для реплик на CPU.")
    for engine in engines - {"silero"}:
        model = root / QWEN[engine]["folder"]
        if not all(
            (model / name).is_file()
            for name in (
                "model.safetensors",
                "speech_tokenizer/model.safetensors",
                ".ready",
            )
        ):
            raise ValueError(f"Выберите и установите Qwen {model.name}.")
    exe = interpreter(root, gpu=bool(engines - {"silero"}))
    if not exe.is_file():
        raise ValueError("Установите движок для выбранных голосов.")
    return exe, tasks
