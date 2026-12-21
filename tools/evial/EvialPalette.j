// An entry occupies page*12 + command slot. All state changes are synchronized.
library EvialPalette initializer Setup requires EvialWorldEdit, GatePathingSystem
globals
    private hashtable lookup = InitHashtable()
    private hashtable props = InitHashtable()
    private integer array ability
    private integer array action
    private integer array value
    private string array detail
    private unit array desk
    private integer array page
    private integer array nextPage
    private real array angle
    private string array voice
    private string array socket
    private timer array rebuild
    private effect array ground
    private real array gx
    private real array gy
    private integer array last
endglobals

private function Entry takes integer index, integer rawId, integer op, integer arg, string extra returns nothing
    set ability[index] = rawId
    set action[index] = op
    set value[index] = arg
    set detail[index] = extra
    call SaveInteger(lookup, 0, rawId, index+1)
endfunction

private function Change takes nothing returns nothing
    local integer i = LoadInteger(lookup, 1, GetHandleId(GetExpiredTimer()))
    local unit u = desk[i]
    local integer j = 0
    local integer a
    if u != null and GetUnitTypeId(u) == 'zPal' then
        loop
            exitwhen j == 12
            set a = ability[page[i]*12+j]
            if a != 0 then
                call UnitRemoveAbility(u, a)
            endif
            set j = j + 1
        endloop
        set page[i] = nextPage[i]
        set j = 0
        loop
            exitwhen j == 12
            set a = ability[page[i]*12+j]
            if a != 0 then
                call UnitAddAbility(u, a)
            endif
            set j = j + 1
        endloop
    endif
    set u = null
endfunction

private function Navigate takes integer i, integer n returns nothing
    set nextPage[i] = n
    // Let Channel finish before replacing the ability under the cursor.
    call TimerStart(rebuild[i], .05, false, function Change)
endfunction

function EvialShowPalette takes player p returns nothing
    local integer i = GetPlayerId(p)
    local integer start = GetPlayerStartLocation(p)
    if i >= 12 or not EvialStartApplied then
        return
    endif
    if desk[i] == null or GetUnitTypeId(desk[i]) == 0 or GetOwningPlayer(desk[i]) != p then
        set desk[i] = CreateUnit(p, 'zPal', GetStartLocationX(start), GetStartLocationY(start), 270.)
        if desk[i] == null then
            call DisplayTimedTextToPlayer(p,0,0,5,"Не удалось создать палетку.")
            return
        endif
        set angle[i] = 270.
    endif
    call Navigate(i, 0)
    call SelectUnitForPlayerSingle(desk[i], p)
    call DisplayTimedTextToPlayer(p,0,0,6,"Палетка • QWER / ASDF / ZXCV • V — назад • C — поворот")
endfunction

private function ClearUnitEffect takes unit u returns nothing
    local integer k = GetHandleId(u)
    if HaveSavedHandle(props,k,2) then
        call DestroyEffect(LoadEffectHandle(props,k,2))
        call RemoveSavedHandle(props,k,2)
    endif
endfunction

private function Cleanup takes unit u returns nothing
    local integer k = GetHandleId(u)
    local sound audio
    call ClearUnitEffect(u)
    if HaveSavedHandle(props,k,1) then
        set audio = LoadSoundHandle(props,k,1)
        call StopSound(audio,true,false)
        set audio = null
    endif
    if LoadInteger(props,k,0) == 8 then
        call GatePathingSystem_ReleaseGate(u)
    endif
    call FlushChildHashtable(props,k)
endfunction

hook RemoveUnit Cleanup

private function Dead takes nothing returns nothing
    call Cleanup(GetTriggerUnit())
endfunction

private function Spawn takes player p, integer index, real x, real y returns nothing
    local integer i = GetPlayerId(p)
    local unit u
    local sound audio
    if not RectContainsCoords(bj_mapInitialPlayableArea,x,y) then
        return
    endif
    set u = CreateUnit(p,value[index],x,y,angle[i])
    if u == null then
        call DisplayTimedTextToPlayer(p,0,0,4,"Не удалось разместить объект.")
        return
    endif
    call SaveInteger(props,GetHandleId(u),0,action[index])
    if action[index] == 8 then
        call GatePathingSystem_UpdateGate(u,false)
    elseif action[index] == 9 then
        set audio = CreateSound(voice[i],true,true,true,10,10,"DefaultEAXON")
        call SetSoundDistances(audio,250.,1500.)
        call SetSoundDistanceCutoff(audio,1800.)
        call SetSoundVolume(audio,95)
        call AttachSoundToUnit(audio,u)
        call SaveSoundHandle(props,GetHandleId(u),1,audio)
        call StartSound(audio)
        set audio = null
    endif
    set u = null
endfunction

private function GroundEffect takes integer i, string path, real x, real y returns nothing
    local integer j = i*32 + last[i]
    if ground[j] != null then
        call DestroyEffect(ground[j])
    endif
    set ground[j] = AddSpecialEffect(path,x,y)
    set gx[j] = x
    set gy[j] = y
    set last[i] = ModuloInteger(last[i]+1,32)
endfunction

private function RemoveGround takes integer i, real x, real y returns nothing
    local integer j = i*32
    loop
        exitwhen j == i*32+32
        if ground[j] != null and (gx[j]-x)*(gx[j]-x)+(gy[j]-y)*(gy[j]-y) <= 25600. then
            call DestroyEffect(ground[j])
            set ground[j] = null
        endif
        set j = j+1
    endloop
endfunction

private function Cast takes nothing returns nothing
    local integer index = LoadInteger(lookup,0,GetSpellAbilityId())-1
    local integer op
    local player p
    local integer i
    local real x
    local real y
    local unit target
    if index < 0 or not EvialStartApplied then
        return
    endif
    set op = action[index]
    set p = GetOwningPlayer(GetTriggerUnit())
    set i = GetPlayerId(p)
    if i < 12 and op == 15 then
        call EvialShowPalette(p)
    elseif i < 12 and desk[i] == GetTriggerUnit() and page[i] == index/12 then
        set target = GetSpellTargetUnit()
        set x = GetSpellTargetX()
        set y = GetSpellTargetY()
        if op == 1 then
            call Navigate(i,value[index])
        elseif op == 2 then
            set angle[i] = ModuloReal(angle[i]+45.,360.)
            call DisplayTimedTextToPlayer(p,0,0,3,"Поворот • "+I2S(R2I(angle[i]))+"°")
        elseif op == 5 then
            call EvialApplyBrush(p,x,y,detail[index],0,value[index])
        elseif op == 6 then
            call EvialApplyBrush(p,x,y,"paint",value[index],S2I(detail[index]))
        elseif op >= 7 and op <= 9 then
            call Spawn(p,index,x,y)
        elseif op == 10 then
            set voice[i] = detail[index]
            call Navigate(i,value[index])
        elseif op == 12 then
            set socket[i] = detail[index]
            call Navigate(i,value[index])
        elseif op == 13 then
            call RemoveGround(i,x,y)
        elseif op == 14 and socket[i] == "" then
            call GroundEffect(i,detail[index],x,y)
        elseif target == null or GetOwningPlayer(target) != p then
            call DisplayTimedTextToPlayer(p,0,0,4,"Выберите своего юнита.")
        elseif op == 3 then
            if HaveSavedInteger(props,GetHandleId(target),0) then
                call RemoveUnit(target)
            else
                call DisplayTimedTextToPlayer(p,0,0,4,"Удалять можно только объекты палетки.")
            endif
        elseif op == 4 then
            call ClearUnitEffect(target)
        elseif op == 11 then
            if detail[index] == "reset" then
                call ResetUnitAnimation(target)
            else
                call SetUnitAnimation(target,detail[index])
            endif
        elseif op == 14 then
            call ClearUnitEffect(target)
            call SaveEffectHandle(props,GetHandleId(target),2,AddSpecialEffectTarget(detail[index],target,socket[i]))
        endif
    endif
    set target = null
    set p = null
endfunction

private function Setup takes nothing returns nothing
    local trigger cast = CreateTrigger()
    local trigger deaths = CreateTrigger()
    local integer i = 0
    loop
        exitwhen i == 12
        set rebuild[i] = CreateTimer()
        call SaveInteger(lookup,1,GetHandleId(rebuild[i]),i)
        set i = i+1
    endloop
    call TriggerRegisterAnyUnitEventBJ(cast,EVENT_PLAYER_UNIT_SPELL_EFFECT)
    call TriggerAddAction(cast,function Cast)
    call TriggerRegisterAnyUnitEventBJ(deaths,EVENT_PLAYER_UNIT_DEATH)
    call TriggerAddAction(deaths,function Dead)
    set cast = null
    set deaths = null
    // GENERATED ENTRIES
endfunction
endlibrary
