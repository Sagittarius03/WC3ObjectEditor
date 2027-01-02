"""Voice clips imported into the map and their trigger actions."""

import re
import shutil
import wave
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

from core.map_file_import import import_assets
from core.release_optimizer import read_import_table
from core.scene_timeline import Key, montage, scene_length
from core.voice_dialogue import RATE, Line

VOICE_PATH = re.compile(r"Voice\\[a-z0-9_ -]+\.wav", re.IGNORECASE | re.ASCII)
UNIT = re.compile(r"gg_unit_[A-Za-z0-9_]+")


def map_voices(root):
    root = Path(root)
    manifest = root / "war3map.imp"
    if not manifest.is_file():
        return []
    result = []
    for flag, name in read_import_table(manifest)[1]:
        name = name.replace("/", "\\")
        if flag in (5, 8) or not VOICE_PATH.fullmatch(name):
            continue
        path = root.joinpath(*name.split("\\"))
        if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
            continue
        try:
            with wave.open(str(path), "rb") as src:
                if (
                    src.getnchannels() != 1
                    or not src.getnframes()
                    or not src.getframerate()
                ):
                    continue
                result.append(
                    (name, max(1, round(1000 * src.getnframes() / src.getframerate())))
                )
        except (wave.Error, EOFError, OSError):
            continue
    return sorted(result, key=lambda pair: pair[0].casefold())


def sound_action(name, duration, *, unit=None, point=None, volume=100, cjass=False):
    """An action body, suitable for insertion after local declarations."""
    if (
        not VOICE_PATH.fullmatch(name)
        or not 0 < duration <= 2147483647
        or not 0 <= volume <= 100
    ):
        raise ValueError("Некорректные параметры звука.")
    if unit is not None and unit != "GetTriggerUnit()" and not UNIT.fullmatch(unit):
        raise ValueError("Выберите юнита карты.")
    if point is not None and (
        unit is not None
        or len(point) != 3
        or any(not -100000 <= v <= 100000 for v in point)
    ):
        raise ValueError("Проверьте координаты источника.")
    path = name.replace("\\", "\\\\")
    spatial = "true" if unit is not None or point is not None else "false"
    sound = "bj_lastPlayedSound"
    lines = [
        f'set {sound} = CreateSound("{path}", false, {spatial}, false, 10, 10, "")',
        f"call SetSoundDuration({sound}, {int(duration)})",
        f"call SetSoundVolume({sound}, {round(volume * 127 / 100)})",
    ]
    if spatial == "true":
        lines.extend(
            [
                f"call SetSoundDistances({sound}, 600.0, 5000.0)",
                f"call SetSoundDistanceCutoff({sound}, 6000.0)",
            ]
        )
        if unit is not None:
            lines.append(f"call AttachSoundToUnit({sound}, {unit})")
        else:
            x, y, z = point
            lines.append(f"call SetSoundPosition({sound}, {x:.1f}, {y:.1f}, {z:.1f})")
    lines.extend([f"call StartSound({sound})", f"call KillSoundWhenDone({sound})"])
    if cjass:
        lines = [line.partition(" ")[2] + ";" for line in lines]
    return "\n".join(lines)


def placed_units(script):
    return sorted(set(re.findall(r"(?m)^\s*unit\s+(gg_unit_[A-Za-z0-9_]+)\b", script)))


def key_action(key, actors, sounds, cameras=None, triggers=()):
    if key.kind == "preset":
        if not cameras or key.value not in cameras:
            raise ValueError("Выберите существующую камеру карты.")
        return cameras[key.value].action(key.duration)
    if key.kind == "trigger":
        if key.value not in triggers or not re.fullmatch(
            "gg_trg_[A-Za-z0-9_]+", key.value
        ):
            raise ValueError("Выберите существующий триггер карты.")
        return f"call ConditionalTriggerExecute({key.value})"
    if key.kind == "sound":
        if key.value not in sounds:
            raise ValueError("Звук ключа отсутствует в карте. Выберите другой WAV.")
        if key.role == "@point":
            return sound_action(key.value, sounds[key.value], point=(key.x, key.y, 0))
        unit = actors.get(key.role, (None, ""))[0] if key.role else None
        if key.role and not unit:
            raise ValueError(f"Назначьте юнита для источника «{key.role}».")
        return sound_action(key.value, sounds[key.value], unit=unit)
    unit = actors.get(key.role, (None, ""))[0]
    if key.kind != "frame" and (not unit or not UNIT.fullmatch(unit)):
        raise ValueError(f"Назначьте юнита для роли «{key.role}».")
    if key.kind in ("frame", "camera"):
        target = (
            f"{key.x}.0, {key.y}.0"
            if key.kind == "frame"
            else f"GetUnitX({unit}), GetUnitY({unit})"
        )
        command = f"call PanCameraToTimed({target}, {key.duration / 1000:.3f})"
        if key.distance:
            for field, value in (
                ("TARGET_DISTANCE", key.distance),
                ("ANGLE_OF_ATTACK", 360 - key.pitch),
                ("ROTATION", key.rotation),
            ):
                command += f"\ncall SetCameraField(CAMERA_FIELD_{field}, {value:.1f}, {key.duration / 1000:.3f})"
        return command
    if key.kind == "place":
        return f"call SetUnitPosition({unit}, {key.x:.1f}, {key.y:.1f})"
    if key.kind == "move":
        return f'call IssuePointOrder({unit}, "move", {key.x:.1f}, {key.y:.1f})'
    if key.value == "reset":
        return f"call ResetUnitAnimation({unit})"
    if key.value not in (
        "talk",
        "stand",
        "attack",
        "spell",
        "walk",
        "stand victory",
        "stand ready",
    ):
        raise ValueError("Выберите анимацию.")
    return f'call SetUnitAnimation({unit}, "{key.value}")'


def scene_action(
    lines,
    actors,
    prefix,
    *,
    translated=False,
    camera=False,
    captions=True,
    looks=None,
    moves=None,
    keys=(),
    sounds=None,
    order=None,
    starts=None,
    sources=None,
    cameras=None,
    triggers=(),
    spawned=None,
    skip=False, finish="", waves=(), steps=None,
):
    """Return JASS and the exact import names used by its sound actions."""
    if not lines or not re.fullmatch(r"Scene_[A-Za-z0-9_]{1,48}", prefix):
        raise ValueError("Проверьте название и реплики сцены.")
    events = defaultdict(list)
    files = {}
    times = montage(lines, order, starts)
    if sources is None:
        sources = [("role", 0, 0)] * len(lines)
    if len(sources) != len(lines):
        raise ValueError("Проверьте источники звука.")
    total = scene_length(times, keys, sounds or {})
    extra = defaultdict(list)
    custom_animations = {}
    from core.scene_runtime import runtime,smooth_camera
    from core.director import ai_plan, order_body
    smooth_fields={}
    shots={k.time:k for k in keys if isinstance(k,Key) and k.kind in ("preset","frame","camera")}
    changes=set(shots)
    if camera:changes.update(a for i,(a,_,_) in enumerate(times) if actors[lines[i].task["role"]][0])
    for key in keys:
        if not isinstance(key, Key) or key.time >= total:
            raise ValueError(
                "Ключ за пределами сцены. Сдвиньте его или увеличьте последнюю паузу."
            )
        action=key_action(key,actors,sounds or {},cameras,triggers)
        is_shot=key.kind in ("camera","frame","preset")
        if is_shot and shots[key.time] is not key:continue
        if is_shot and key.smooth and key.duration:
            end=min((t for t in changes if t>key.time),default=total)
            unit=actors[key.role][0] if key.kind=="camera" else None
            cam=cameras[key.value] if key.kind=="preset" else None
            for field in smooth_camera(key,unit,cam,end,extra):smooth_fields[field]=None
        else:extra[key.time].append(action)
        if key.kind == "animation":
            unit = actors[key.role][0]
            if (
                unit not in custom_animations
                or key.time >= custom_animations[unit].time
            ):
                custom_animations[unit] = key
    if looks is not None and len(looks) != len(lines):
        raise ValueError("Число направлений взгляда не совпадает с числом реплик.")
    moves = moves or {}
    if any(type(i) is not int or not 0 <= i < len(lines) for i in moves):
        raise ValueError("Неизвестная реплика маршрута.")
    for i in sorted(range(len(lines)), key=lambda n: times[n][0]):
        line = lines[i]
        start, _, stop = times[i]
        code = events[start]
        role = line.task["role"]
        unit, animation = actors[role]
        if (unit is not None and not UNIT.fullmatch(unit)) or animation not in (
            "",
            "talk",
            "stand",
            "attack",
            "spell",
        ):
            raise ValueError("Проверьте актёра и жест.")
        if not line.path or not line.frames:
            raise ValueError("Для сцены нужны все дубли.")
        silent = line.task.get("silent", False)
        if not silent:
            name = files.setdefault(line.path, f"{prefix}_{len(files) + 1:03}.wav")
        ms = max(1, round(line.frames * 1000 / RATE))
        for actor, (action, x, y) in moves.get(i, {}).items():
            if (
                not UNIT.fullmatch(actor)
                or not any(actor == a[0] for a in actors.values())
                or action not in ("place", "move")
                or not (-100000 <= x <= 100000 and -100000 <= y <= 100000)
            ):
                raise ValueError("Проверьте юнита и координаты маршрута.")
            if action == "place":
                code.append(f"call SetUnitPosition({actor}, {x:.1f}, {y:.1f})")
            else:
                code.append(f'call IssuePointOrder({actor}, "move", {x:.1f}, {y:.1f})')
        target, mode = looks[i] if looks else (None, "head")
        if target:
            if (
                not unit
                or not UNIT.fullmatch(target)
                or unit == target
                or mode not in ("head", "body")
            ):
                raise ValueError(
                    f"Реплика {i + 1}. Для поворота нужны два разных юнита."
                )
            if mode == "head":
                code.append(
                    f'call SetUnitLookAt({unit}, "head", {target}, 0.0, 0.0, 60.0)'
                )
            else:
                code.append(
                    f"call SetUnitFacingTimed({unit}, Atan2BJ(GetUnitY({target}) - GetUnitY({unit}), GetUnitX({target}) - GetUnitX({unit})), 0.35)"
                )
        if unit and camera and start not in shots:
            code.append(
                f"call PanCameraToTimed(GetUnitX({unit}), GetUnitY({unit}), 0.50)"
            )
        if unit and animation and unit not in custom_animations:
            code.append(f'call SetUnitAnimation({unit}, "{animation}")')
        text = (line.translation if translated else line.subtitle).strip()
        if captions and text:
            label = f"{role}: {text}".replace("\\", "\\\\").replace('"', '\\"')
            label = "|n".join(label.splitlines())
            if len(label.encode()) > 900 or "\0" in label:
                raise ValueError("Сократите субтитры для триггера.")
            # The regular message area is hidden by CinematicModeBJ.
            title = "|n".join(role.replace("\\", "\\\\").replace('"', '\\"').splitlines())
            body = "|n".join(text.replace("\\", "\\\\").replace('"', '\\"').splitlines())
            portrait = f"GetUnitTypeId({unit})" if unit else "0"
            color = f"GetPlayerColor(GetOwningPlayer({unit}))" if unit else "PLAYER_COLOR_RED"
            code.extend([
                "if bj_cineModeAlreadyIn then",
                "call ForceCinematicSubtitles(true)",
                f'call SetCinematicScene({portrait}, {color}, "{title}", "{body}", {(ms+350)/1000:.3f}, {ms/1000:.3f})',
                "else",
                f'call DisplayTimedTextToPlayer(GetLocalPlayer(), 0.0, 0.0, {ms / 1000:.3f}, "{label}")',
                "endif",
            ])
        mode_sound, x, y = sources[i]
        if mode_sound not in ("role", "global", "point") or not all(
            type(n) is int and abs(n) <= 100000 for n in (x, y)
        ):
            raise ValueError("Проверьте источник реплики.")
        point = (x, y, 0) if mode_sound == "point" else None
        if not silent:
            code.append(
                sound_action(
                    "Voice\\" + name,
                    ms,
                    unit=unit if mode_sound == "role" else None,
                    point=point,
                )
            )
        code = events[stop]
        if target and mode == "head":
            code.append(f"call ResetUnitLookAt({unit})")
        if unit and animation and unit not in custom_animations:
            code.append(f"call ResetUnitAnimation({unit})")
    events.setdefault(total, [])
    if captions and any((line.translation if translated else line.subtitle).strip() for line in lines):
        events[total].extend(["if bj_cineModeAlreadyIn then", "call EndCinematicScene()",
                              "call ForceCinematicSubtitles(false)", "endif"])
    for at, commands in extra.items():
        events[at].extend(commands)
    for unit, last in custom_animations.items():
        if last.value != "reset":
            events[total].append(f"call ResetUnitAnimation({unit})")
    declarations = []
    for unit, (raw, x, y, owner) in (spawned or {}).items():
        if (
            not re.fullmatch(r"gg_unit_[A-Za-z0-9]{4}_9[0-9]{7}", unit)
            or not re.fullmatch(r"[A-Za-z0-9]{4}", raw)
            or not unit.startswith("gg_unit_" + raw + "_")
            or not all(type(n) is int for n in (x, y, owner))
            or not (0 <= owner <= 15 and max(abs(x), abs(y)) <= 100000)
            or unit not in {actor[0] for actor in actors.values()}
        ):
            raise ValueError("Проверьте временного актёра.")
        declarations.append(
            f"local unit {unit} = CreateUnit(Player({owner}), '{raw}', {x}.0, {y}.0, 270.0)"
        )
        events[total].extend([f"call RemoveUnit({unit})", f"set {unit} = null"])
    cleanup=[]
    if skip:
        targets={}
        for i,points in moves.items():
            for actor,(_,x,y) in points.items():
                if actor not in targets or targets[actor][0]<=times[i][0]:targets[actor]=(times[i][0],x,y)
        for key in keys:
            if key.kind in ("place","move"):
                actor=actors[key.role][0]
                if actor not in targets or targets[actor][0]<=key.time:targets[actor]=(key.time,key.x,key.y)
        for actor in dict.fromkeys(u for u,_ in actors.values() if u and u not in (spawned or {})):
            if actor in targets:
                _,x,y=targets[actor]
                cleanup.extend([f'call IssueImmediateOrder({actor}, "stop")',f"call SetUnitPosition({actor}, {x:.1f}, {y:.1f})"])
            cleanup.extend([f"call ResetUnitLookAt({actor})",f"call ResetUnitAnimation({actor})"])
        if captions:cleanup.append("call ClearTextMessages()")
        if changes:cleanup.append("call ResetToGameCamera(0.25)")
    completion=[]
    if finish:
        if any(k.kind=="trigger" and k.value==finish for k in keys):raise ValueError("Уберите финальный триггер со шкалы, чтобы он запускался только один раз.")
        completion.append(key_action(Key(0,"trigger",value=finish),actors,{},None,triggers))
    if waves or steps:
        plan = ai_plan(waves, steps, triggers)
        if finish and any(step.get("trigger") == finish for step in steps or []):
            raise ValueError("Финальный триггер уже вызывается в сценарии отрядов. Оставьте один вызов.")
        # JASS locals precede all executable statements, even with Esc enabled.
        declarations.extend(plan.declarations)
        completion.append(order_body(plan))
    declarations.extend(f"local real ev{name}" for name in smooth_fields)
    body=runtime(events,total,skip,cleanup,"\n".join(completion),bool(smooth_fields))
    return "\n".join([*declarations,body]),files


def _install(session, folder, replace=False):
    def conflict(source, target, allowed):
        if replace and allowed and source.is_file():
            return "replace"
        raise FileExistsError(f"В карте уже есть {target.name}.")

    root = session.extracted_dir
    changes = import_assets(root, root, [folder], Event(), lambda *_: None, conflict)
    session.register_imports(changes.added, changes.removed)
    return changes.added


def import_scene(session, lines, actors, prefix, **options):
    if options.get("keys") or options.get("finish") or options.get("steps"):
        from core.scene_map import resources

        options["cameras"], options["triggers"], _ = resources(session.extracted_dir)
        if options.get("keys"):
            options["sounds"] = dict(map_voices(session.extracted_dir))
    code, files = scene_action(lines, actors, prefix, **options)
    if not files:
        return code
    with TemporaryDirectory(dir=session.work_dir) as tmp:
        folder = Path(tmp) / "Voice"
        folder.mkdir()
        for path, name in files.items():
            shutil.copyfile(path, folder / name)
        for line in lines:
            if line.task.get("silent"):
                continue
            check = Line(line.task)
            check.bind(folder / files[line.path])
            if check.frames != line.frames:
                raise ValueError("Дубль изменился. Откройте монтаж заново.")
        _install(session, folder)
    return code


def assign_response(session, path, unit, target, *, replace=False):
    parts = target.replace("/", "\\").split("\\")
    if (
        not any(name == target for _, name, _ in unit.clips)
        or parts[0].casefold() not in ("units", "sound", "buildings")
        or not target.lower().endswith(".wav")
        or any(
            not re.fullmatch(r"[A-Za-z0-9_ -]+(?:\.[A-Za-z0-9_ -]+)*", p)
            or p.strip() != p
            or not p
            for p in parts
        )
    ):
        raise ValueError("Нужен стандартный WAV из набора юнита.")
    with TemporaryDirectory(dir=session.work_dir) as tmp:
        file = Path(tmp).joinpath(*parts)
        file.parent.mkdir(parents=True)
        shutil.copyfile(path, file)
        Line({}).bind(file)
        return _install(session, Path(tmp) / parts[0], replace)[0]
