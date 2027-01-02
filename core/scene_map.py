"""Read classic World Editor cameras and script handles for the scene inspector."""

import math
import re
from dataclasses import dataclass
from struct import unpack_from, pack

from core.trigger_blocks import decode


@dataclass(frozen=True)
class Camera:
    x: float
    y: float
    z: float
    rotation: float
    attack: float
    distance: float
    roll: float
    fov: float
    far: float
    handle: str = ""

    def action(self, duration):
        t = f"{duration / 1000:.3f}"
        if self.handle:
            if not re.fullmatch("gg_cam_[A-Za-z0-9_]+", self.handle):
                raise ValueError("Некорректная камера.")
            return f"call CameraSetupApplyForceDuration({self.handle}, true, {t})"
        fields = {
            "ZOFFSET": self.z,
            "ROTATION": self.rotation,
            "ANGLE_OF_ATTACK": self.attack,
            "TARGET_DISTANCE": self.distance,
            "ROLL": self.roll,
            "FIELD_OF_VIEW": self.fov,
            "FARZ": self.far,
        }
        return "\n".join(
            [
                f"call PanCameraToTimed({self.x:.3f}, {self.y:.3f}, {t})",
                *[
                    f"call SetCameraField(CAMERA_FIELD_{name}, {v:.3f}, {t})"
                    for name, v in fields.items()
                ],
            ]
        )

    def framing(self):
        return (
            max(1, self.distance),
            min(89, max(1, (-self.attack + 180) % 360 - 180)),
            self.rotation,
            self.z,
            self.roll,
            self.fov,
            self.far,
        )


def _camera_records(data):
    if len(data) < 8:
        raise ValueError("Неполный заголовок камер.")
    version, count = unpack_from("<II", data)
    if version or count > len(data) // 41:
        raise ValueError("Неизвестный формат камер.")
    for size in (40, 52):
        pos = 8
        cameras = {}
        for _ in range(count):
            end = data.find(b"\0", pos + size)
            if end <= pos + size:
                break
            values = unpack_from("<9f", data, pos)
            if not all(math.isfinite(v) and abs(v) < 1e7 for v in values):
                break
            name = decode(data[pos + size : end])
            if not name.isprintable() or name in cameras:
                break
            cameras[name] = Camera(*values)
            pos = end + 1
        else:
            if pos == len(data):
                return cameras, size
    raise ValueError("Не удалось прочитать камеры карты.")


def resources(root):
    path = root / "war3map.j"
    script = decode(path.read_bytes()) if path.is_file() else ""
    triggers = sorted(
        set(re.findall(r"(?m)^[ \t]*trigger\s+(gg_trg_[A-Za-z0-9_]+)\b", script))
    )
    path = root / "war3map.w3c"
    cameras = {}
    warning = ""
    if path.is_file():
        try:
            cameras = read_w3c(path.read_bytes())
        except (OSError, ValueError) as exc:
            warning = str(exc)
    fields = {}
    for handle, field, value in re.findall(
        r"(?m)^\s*call\s+CameraSetupSetField\s*\(\s*(gg_cam_\w+),\s*CAMERA_FIELD_(\w+),\s*([-+.0-9]+)\s*,",
        script,
    ):
        try:
            fields.setdefault(handle, {})[field] = float(value)
        except ValueError:
            continue
    for handle, x, y in re.findall(
        r"(?m)^\s*call\s+CameraSetupSetDestPosition\s*\(\s*(gg_cam_[A-Za-z0-9_]+)\s*,\s*([-+.0-9]+)\s*,\s*([-+.0-9]+)\s*,",
        script,
    ):
        get = fields.get(handle, {}).get
        try:
            values = (
                float(x),
                float(y),
                get("ZOFFSET", 0),
                get("ROTATION", 90),
                get("ANGLE_OF_ATTACK", 304),
                get("TARGET_DISTANCE", 1650),
                get("ROLL", 0),
                get("FIELD_OF_VIEW", 70),
                get("FARZ", 5000),
            )
        except ValueError:
            continue
        if not all(math.isfinite(v) and abs(v) < 1e7 for v in values):
            continue
        name = next(
            (n for n in cameras if n.replace(" ", "_") == handle[7:]), handle[7:]
        )
        cameras[name] = Camera(*values, handle)
    return cameras, triggers, warning

def read_w3c(data):
    return _camera_records(data)[0]


def append_camera(data, name, camera):
    """Append without transcoding old names or changing Reforged extension fields."""
    if data is None:
        data = bytes(8)
    old, size = _camera_records(data)
    if not name.strip() or not name.isprintable() or len(name.encode()) > 120:
        raise ValueError("Введите имя камеры длиной до 120 байт.")
    if name.casefold() in {x.casefold() for x in old}:
        raise ValueError("Камера с таким именем уже есть.")
    record = pack("<10f", camera.x, camera.y, camera.z, camera.rotation, camera.attack,
                  camera.distance, camera.roll, camera.fov, camera.far, 100.)
    updated = (pack("<II", 0, len(old)+1) + data[8:] + record + bytes(size-40)
               + name.encode() + bytes(1))
    if name not in read_w3c(updated):
        raise ValueError("Проверьте имя камеры.")
    return updated


def store_camera(session, name, camera):
    root = session.extracted_dir
    path = root / "war3map.w3c"
    cameras, _, warning = resources(root)
    if warning:
        raise ValueError(warning)
    if name.casefold().replace(" ", "_") in {n.casefold().replace(" ", "_") for n in cameras}:
        raise ValueError("Это имя уже занято камерой карты или скрипта.")
    updated = append_camera(path.read_bytes() if path.is_file() else None, name, camera)
    session.write_map_files({"war3map.w3c": updated})
    return resources(root)[0]


def move_camera(session,name,cam):
    """Change only the nine lens fields, preserving names and extended records."""
    root=session.extracted_dir
    data=(root/"war3map.w3c").read_bytes()
    records,size=_camera_records(data)
    active=resources(root)[0].get(name)
    if not active or name not in records or active.handle:
        raise ValueError("Камера управляется скриптом. Сохраните ракурс как новую камеру.")
    values=(cam.x,cam.y,cam.z,cam.rotation,cam.attack,cam.distance,cam.roll,cam.fov,cam.far)
    if not all(math.isfinite(v) and abs(v)<1e7 for v in values) or cam.distance<=0:
        raise ValueError("Проверьте положение камеры.")
    pos=8
    for key in records:
        if name==key:
            updated=data[:pos]+pack("<9f",*values)+data[pos+36:]
            read_w3c(updated)
            session.write_map_files({"war3map.w3c":updated})
            return resources(root)[0]
        pos=data.index(b"\0",pos+size)+1
    raise ValueError("Камера удалена.")


def read_montages(folder):
    """Read the portable cast and shot list. Resolve only local map WAV members."""
    import json
    from core.scene_timeline import Key

    path = folder / "Scenes.json"
    if path.stat().st_size > 4194304:
        raise ValueError("Слишком большой список сцен.")
    records = json.loads(path.read_text(encoding="utf-8-sig"))
    result = {}
    try:
        if not isinstance(records, list):
            raise ValueError
        for rec in records:
            title = rec["title"]
            clips = rec["clips"]
            if not isinstance(title, str) or not title.strip() or title in result:
                raise ValueError
            if not isinstance(clips, list) or not 1 <= len(clips) <= 500:
                raise ValueError
            actors = rec["actors"]
            if not isinstance(actors, dict) or not all(
                isinstance(v, list) and len(v)==2 and isinstance(v[1], str)
                and re.fullmatch(r"gg_unit_[A-Za-z0-9_]+", v[0]) for v in actors.values()
            ):
                raise ValueError
            names = {v[0]: k for k,v in actors.items()}
            tasks, paths, pauses = [], [], []
            for clip in clips:
                filename = clip["file"]
                if not re.fullmatch(r"[A-Za-z0-9_-]+\.wav", filename, re.I):
                    raise ValueError
                audio = (folder / filename).resolve()
                if audio.parent != folder.resolve() or not audio.is_file():
                    raise ValueError
                if not isinstance(clip["text"], str) or clip["role"] not in actors:
                    raise ValueError
                if type(clip["pause"]) is not int or not 0 <= clip["pause"] <= 60000:
                    raise ValueError
                tasks.append(dict(role=clip["role"], text=clip["text"]))
                paths.append(audio)
                pauses.append(clip["pause"])
            looks = [[names[u] if u else None, mode] for u,mode in rec["looks"]]
            if len(looks)!=len(clips) or any(m not in ("head","body") for _,m in looks):
                raise ValueError
            for item in rec["keys"]:
                Key(**item)
            draft = dict(keys=rec["keys"], actors=actors, looks=looks, moves=[],
                         camera=False, captions=True, pauses=pauses,
                         sources=[["global", 0, 0] for _ in clips], skip=rec.get("skip") is True)
            result[title] = tasks, paths, draft
    except (KeyError, ValueError, TypeError, AttributeError) as exc:
        raise ValueError("Проверьте ключи, роли и файлы WAV в Scenes.json.") from exc
    return result
