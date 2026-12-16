"""Build the file-list player. Each subfolder of the optional music folder is a category."""
import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
from core.mpq import MPQ, open_mpyq_archive

BASE = HERE / "PlaylistPlayer-Categories.w3x"
OUTPUT = HERE / "PlaylistPlayer-Library.w3x"

def literal(value):
    return '"' + value.replace('\\', '\\\\').replace('"', '\\"').replace('|', '||') + '"'

def replace_function(script, name, body):
    pattern = rf"(?ms)^function {name} takes .*?^endfunction\b"
    result, count = re.subn(pattern, lambda _: body, script)
    if count != 1:
        raise ValueError(name)
    return result

def add_window_controls(script):
    script = script.replace("integer playlistToggle = 0", """integer dragHandle = 0
integer closePlayer = 0
boolean dragging = false
real playerX = .4
real playerY = .2
real grabX = 0
real grabY = 0
integer playlistToggle = 0""")
    controls = """function OpenMusicWindow takes nothing returns nothing
    if GetTriggerPlayer() == GetLocalPlayer() then
        call ShowFrame(RadioBackdrop)
    endif
endfunction
function InitWindowControls takes nothing returns nothing
    local trigger opener = CreateTrigger()
    set dragHandle = CreateFrame("ButtonChat", RadioBackdrop, 14)
    call SetFrameSize(dragHandle, .145, .020)
    call SetFramePoint(dragHandle, 4, RadioBackdrop, 4, -.012, .050)
    call SetFrameText(dragHandle, "Music")
    set closePlayer = CreateFrame("ButtonChat", RadioBackdrop, 15)
    call SetFrameSize(closePlayer, .022, .020)
    call SetFramePoint(closePlayer, 4, RadioBackdrop, 4, .073, .050)
    call SetFrameText(closePlayer, "X")
    call TriggerRegisterPlayerChatEvent(opener, Player(0), "-player", true)
    call TriggerRegisterPlayerChatEvent(opener, Player(1), "-player", true)
    call TriggerAddAction(opener, function OpenMusicWindow)
    call DisplayTimedTextToPlayer(GetLocalPlayer(), 0, 0, 12, "Music: -player")
endfunction
function UpdateMusicWindow takes integer layer returns nothing
    local real x
    local real y
    if not IsKeyPressed(0x01) then
        set dragging = false
        return
    endif
    if KeySpan and layer == closePlayer then
        set playlistOpen = false
        if playlistPanel != 0 then
            call HideFrame(playlistPanel)
        endif
        call HideFrame(RadioBackdrop)
        return
    endif
    if dragging or (KeySpan and layer == dragHandle) then
        set x = FromPixelX(R2I(GetCursorXRelative()))
        set y = .6 - FromPixelY(R2I(GetCursorYRelative()))
        if not dragging then
            set grabX = x-playerX
            set grabY = y-playerY
            set dragging = true
        endif
        set playerX = RMaxBJ(.085, RMinBJ(.715, x-grabX))
        set playerY = RMaxBJ(.04, RMinBJ(.427, y-grabY))
        call SetFrameAbsolutePoint(RadioBackdrop, 4, playerX, playerY)
    endif
endfunction
"""
    script = script.replace("function PlaylistInit takes", controls+"function PlaylistInit takes")
    script = script.replace("    call PlaylistInit()", "    call PlaylistInit()\n    call InitWindowControls()")
    start = script.index("function Trig_MouseEvent_Actions takes")
    pos = script.index("        if IsKeyPressed(0x01) then", start)
    script = script[:pos]+"        call UpdateMusicWindow(layer)\n"+script[pos:]
    return script.replace("4, 0, .096)", "4, 0, .117)")


def build(folder):
    with open_mpyq_archive(BASE) as archive:
        script = archive.read_file("war3map.j").decode()
    groups = []
    imports = []
    for category, names in [('Темы',['Comradeship','War2IntroMusic']), ('Люди',['Human1','Human2']), ('Орки',['Orc1','Orc3']), ('Нежить',['Undead1','UndeadX1'])]:
        groups.append((category, [(name, 'Sound\\Music\\mp3Music\\'+name+'.mp3') for name in names]))
    if folder:
        for sub in sorted(folder.iterdir(), key=lambda p:p.name.casefold()):
            if not sub.is_dir():
                continue
            tracks = []
            for file in sorted(sub.iterdir(), key=lambda p:p.name.casefold()):
                if file.is_file() and file.suffix.lower()=='.mp3':
                    path = f'PlaylistMusic\\track{len(imports):04}.mp3'
                    imports.append((file,path))
                    tracks.append((file.stem,path))
            if tracks:
                groups.append((sub.name,tracks))
        if not imports:
            raise ValueError('В подпапках каталога не найдены MP3')
    index = 0
    init = ['function InitMusicPathes takes nothing returns nothing']
    for g,(category,tracks) in enumerate(groups):
        init.extend([f'    set playlistLabels[{g}] = {literal(category)}',f'    set folderStart[{g}] = {index}'])
        for title,path in tracks:
            init.extend([f'    set MusicNames[{index}] = {literal(title)}', f'    set MusicPathes[{index}] = {literal(path)}', f'    set MusicDurations[{index}] = GetSoundFileDuration(MusicPathes[{index}])'])
            index += 1
    if index > 8191:
        raise ValueError('Максимум 8191 трек')
    init.extend([f'    set folderStart[{len(groups)}] = {index}',f'    set MaxTracks = {index-1}','endfunction'])
    script = replace_function(script,'InitMusicPathes','\n'.join(init))
    script = script.replace('integer playlistGroup = 0',f'integer folderCount = {len(groups)}\ninteger array folderStart\ninteger pageOffset = 0\ninteger playlistGroup = -1')
    script = replace_function(script,'PlaylistRefresh',"""function PlaylistCount takes nothing returns integer
    if playlistGroup < 0 then
        return folderCount
    endif
    return folderStart[playlistGroup+1]-folderStart[playlistGroup]
endfunction
function PlaylistRefresh takes nothing returns nothing
    local integer i = 0
    local integer entry
    loop
        exitwhen i == 4
        set entry = pageOffset+i
        if entry >= PlaylistCount() then
            call HideFrame(playlistGroups[i])
        else
            call ShowFrame(playlistGroups[i])
            if playlistGroup < 0 then
                call SetFrameText(playlistGroups[i], "["+playlistLabels[entry]+"]")
            else
                call SetFrameText(playlistGroups[i], MusicNames[folderStart[playlistGroup]+entry])
            endif
        endif
        set i = i+1
    endloop
    if playlistGroup < 0 then
        call SetFrameText(playlistTracks[0], "Категории")
    else
        call SetFrameText(playlistTracks[0], "< "+playlistLabels[playlistGroup])
    endif
    if PlaylistCount() > 4 then
        call ShowFrame(playlistTracks[1])
        call SetFrameText(playlistTracks[1], I2S(pageOffset/4+1)+"/"+I2S((PlaylistCount()+3)/4)+" >")
    else
        call HideFrame(playlistTracks[1])
    endif
endfunction""")
    script = replace_function(script,'PlaylistBuildPanel',"""function PlaylistBuildPanel takes nothing returns nothing
    local integer i = 0
    set playlistPanel = CreateFrame("ChatHistoryBackdrop", pGameUI, 7)
    call SetFrameSize(playlistPanel, .17, .109)
    call SetFramePoint(playlistPanel, 4, RadioBackdrop, 4, 0, .096)
    loop
        exitwhen i == 4
        set playlistGroups[i] = CreateFrame("ButtonChat", playlistPanel, 8+i)
        call SetFrameSize(playlistGroups[i], .156, .018)
        call SetFramePoint(playlistGroups[i], 4, playlistPanel, 4, 0, .018-.019*I2R(i))
        set i = i+1
    endloop
    set playlistTracks[0] = CreateFrame("ButtonChat", playlistPanel, 12)
    call SetFrameSize(playlistTracks[0], .104, .018)
    call SetFramePoint(playlistTracks[0], 4, playlistPanel, 4, -.026, .040)
    set playlistTracks[1] = CreateFrame("ButtonChat", playlistPanel, 13)
    call SetFrameSize(playlistTracks[1], .050, .018)
    call SetFramePoint(playlistTracks[1], 4, playlistPanel, 4, .053, .040)
    call PlaylistRefresh()
endfunction""")
    click = re.search(r'(?ms)^function PlaylistClick .*?^endfunction',script)[0].split('    elseif playlistOpen then')[0]+"""    elseif playlistOpen then
        if layer == playlistTracks[0] and playlistGroup >= 0 then
            set pageOffset = (playlistGroup/4)*4
            set playlistGroup = -1
        elseif layer == playlistTracks[1] then
            set pageOffset = pageOffset+4
            if pageOffset >= PlaylistCount() then
                set pageOffset = 0
            endif
        else
            loop
                exitwhen i == 4 or pageOffset+i >= PlaylistCount()
                if layer == playlistGroups[i] then
                    if playlistGroup < 0 then
                        set playlistGroup = pageOffset+i
                        set pageOffset = 0
                    else
                        set Current = folderStart[playlistGroup]+pageOffset+i-1
                        set Paused = false
                        call SetFrameText(Pause, "||   ||")
                        call PlayNextTrack()
                    endif
                    exitwhen true
                endif
                set i = i+1
            endloop
        endif
        call PlaylistRefresh()
    endif
endfunction"""
    script = replace_function(script,'PlaylistClick',click)
    script = add_window_controls(script)
    with tempfile.TemporaryDirectory(dir=HERE) as directory:
        stage = Path(directory)
        mapfile = stage / OUTPUT.name
        shutil.copyfile(BASE,mapfile)
        source = stage/'war3map.j'
        source.write_bytes(script.encode())
        tool = ROOT/'assets/toolchain/jasshelper'
        subprocess.run([tool/'pjass.exe',tool/'common.j',tool/'Blizzard.j',source],check=True)
        writer = MPQ(mapfile,ROOT/'MPQEditor.exe')
        files = [(source,'war3map.j'),*imports]
        for file,name in files:
            if not writer.add(file,name):
                raise OSError(name)
        with open_mpyq_archive(mapfile) as archive:
            for file,name in files:
                if archive.read_file(name)!=file.read_bytes():
                    raise OSError(name)
        mapfile.replace(OUTPUT)
    print(OUTPUT)

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path,nargs='?')
    build(parser.parse_args().folder or HERE/'FantasyMusic')
