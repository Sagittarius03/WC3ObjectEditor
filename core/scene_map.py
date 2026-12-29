"""Read classic World Editor cameras and script handles for the scene inspector."""

import math
import re
from dataclasses import dataclass
from struct import unpack_from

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


def read_w3c(data):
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
                return cameras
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
