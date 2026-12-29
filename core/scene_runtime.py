"""JASS scheduling and the single exit path for a mounted cutscene."""
from core.scene_timeline import schedule, ease


def smooth_camera(key, unit, camera, end, events):
    """Native short pans approximate a smoothstep without a per-frame trigger."""
    if camera:
        x,y=f"{camera.x:.3f}",f"{camera.y:.3f}"
    elif unit:
        x,y=f"GetUnitX({unit})",f"GetUnitY({unit})"
    else:
        x,y=f"{key.x}.0",f"{key.y}.0"
    fields={}
    if camera:
        fields={"TARGET_DISTANCE":camera.distance,"ANGLE_OF_ATTACK":camera.attack,
                "ROTATION":camera.rotation,"ROLL":camera.roll,"FIELD_OF_VIEW":camera.fov,
                "ZOFFSET":camera.z,"FARZ":camera.far}
    elif key.distance:
        fields={"TARGET_DISTANCE":key.distance,"ANGLE_OF_ATTACK":360-key.pitch,"ROTATION":key.rotation}
    at=key.time
    events[at].extend(["set evX = GetCameraTargetPositionX()","set evY = GetCameraTargetPositionY()",
                       f"set evDX = {x} - evX",f"set evDY = {y} - evY"])
    for name,value in fields.items():
        angular=name in ("ANGLE_OF_ATTACK","ROTATION","ROLL","FIELD_OF_VIEW")
        start=f"GetCameraField(CAMERA_FIELD_{name})"+(" * bj_RADTODEG" if angular else "")
        events[at].append(f"set ev{name} = {start}")
        delta=f"{value:.4f} - ev{name}"
        if angular:
            delta=f"ModuloReal({delta} + 540.0, 360.0) - 180.0"
        events[at].append(f"set evD{name} = {delta}")
    length=min(key.duration,end-at)
    steps=max(1,min(12,round(length/125)))
    for i in range(steps):
        a,b=round(length*i/steps),round(length*(i+1)/steps)
        fraction=ease(b/key.duration)
        duration=(b-a)/1000
        group=events[at+a]
        group.append(f"call PanCameraToTimed(evX + evDX * {fraction:.6f}, evY + evDY * {fraction:.6f}, {duration:.3f})")
        for name in fields:
            group.append(f"call SetCameraField(CAMERA_FIELD_{name}, ev{name} + evD{name} * {fraction:.6f}, {duration:.3f})")
    return ["X","Y","DX","DY",*fields,*("D"+k for k in fields)]


def runtime(events,total,skip,cleanup,completion,timed):
    if not timed and not skip:
        return "\n".join(filter(None,(schedule(events),completion)))
    code=["local timer evClock = CreateTimer()"]
    if skip:
        code.extend(["local trigger evEscape = CreateTrigger()","local sound array evAudio","local integer evCount = 0",
          "call TriggerRegisterPlayerEvent(evEscape, Player(0), EVENT_PLAYER_END_CINEMATIC)",
          "call TriggerAddAction(evEscape, function DoNothing)"])
    code.append(f"call TimerStart(evClock, {total/1000+1:.3f}, false, null)")
    for at in sorted(events):
        if at:
            code.extend(["loop",f"exitwhen TimerGetElapsed(evClock) >= {at/1000:.3f}"+(" or GetTriggerExecCount(evEscape) > 0" if skip else ""),
                         f"call TriggerSleepAction(RMinBJ({0.15 if skip else 1:.2f}, {at/1000:.3f} - TimerGetElapsed(evClock)))","endloop"])
        if at==total:break
        if not events[at]:continue
        if skip:code.append("if GetTriggerExecCount(evEscape) == 0 then")
        for command in events[at]:
            if skip and command.startswith("set bj_lastPlayedSound = CreateSound("):
                command=command.replace("call KillSoundWhenDone(bj_lastPlayedSound)","set evAudio[evCount] = bj_lastPlayedSound\nset evCount = evCount + 1")
            code.append(command)
        if skip:code.append("endif")
    code.extend(["call DestroyTimer(evClock)","set evClock = null"])
    if skip:
        code.extend(["call DisableTrigger(evEscape)","loop","exitwhen evCount == 0","set evCount = evCount - 1",
                     "if GetTriggerExecCount(evEscape) > 0 then","call StopSound(evAudio[evCount], true, false)",
                     "else","call KillSoundWhenDone(evAudio[evCount])","endif","set evAudio[evCount] = null","endloop",
                     "if GetTriggerExecCount(evEscape) > 0 then",*cleanup,"endif",
                     "call DestroyTrigger(evEscape)","set evEscape = null"])
    code.extend(events[total])
    if completion:code.append(completion)
    return "\n".join(code)
