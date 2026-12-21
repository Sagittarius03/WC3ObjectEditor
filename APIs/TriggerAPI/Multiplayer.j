// TriggerAPI for synchronized game events. No local cursor, camera or terrain Z.
library TriggerAPIMultiplayer initializer Setup
globals
    private hashtable aliases = InitHashtable()
    private unit array focus
    private texttag array captions
    private timer refresh = CreateTimer()
endglobals

// Call from a trigger action, never from a local-player branch or a condition.
function TASelectedOwned takes player p returns unit
    local group g = GetUnitsSelectedAll(p)
    local unit u = FirstOfGroup(g)
    if u != null then
        call GroupRemoveUnit(g, u)
        if FirstOfGroup(g) != null or GetOwningPlayer(u) != p or GetUnitTypeId(u) == 0 then
            set u = null
        endif
    endif
    call DestroyGroup(g)
    set g = null
    return u
endfunction

function TAUnitName takes unit u returns string
    local integer k = GetHandleId(u)
    if HaveSavedString(aliases, k, 0) then
        return LoadStr(aliases, k, 0)
    endif
    return GetUnitName(u)
endfunction

function TARename takes unit u, string label returns boolean
    local integer k = GetHandleId(u)
    local integer i = 0
    local integer n = StringLength(label)
    local boolean seen = false
    local string ch
    if u == null or GetUnitTypeId(u) == 0 or n > 64 then
        return false
    endif
    loop
        exitwhen i >= n
        set ch = SubString(label, i, i+1)
        if ch == "|" or ch == "\n" or ch == "\r" then
            return false
        endif
        if ch != " " then
            set seen = true
        endif
        set i = i + 1
    endloop
    if n > 0 and not seen then
        return false
    endif
    if n == 0 then
        call FlushChildHashtable(aliases, k)
    else
        call SaveStr(aliases, k, 0, label)
    endif
    return true
endfunction

// One reusable caption per player. Only rendering depends on the local client.
private function Draw takes nothing returns nothing
    local integer i = 0
    local unit u
    loop
        exitwhen i == 12
        set u = focus[i]
        if u != null and HaveSavedString(aliases, GetHandleId(u), 0) then
            call SetTextTagText(captions[i], "|cffffdd80" + TAUnitName(u) + "|r", .022)
            call SetTextTagPosUnit(captions[i], u, 105.)
            call SetTextTagVisibility(captions[i], GetLocalPlayer() == Player(i) and IsUnitVisible(u, Player(i)) and IsUnitSelected(u, Player(i)))
        elseif captions[i] != null then
            call SetTextTagVisibility(captions[i], false)
        endif
        set i = i + 1
    endloop
    set u = null
endfunction

private function Selected takes nothing returns nothing
    local integer i = GetPlayerId(GetTriggerPlayer())
    local unit u = GetTriggerUnit()
    if GetTriggerEventId() == EVENT_PLAYER_UNIT_SELECTED then
        set focus[i] = u
        if HaveSavedString(aliases, GetHandleId(u), 0) then
            call DisplayTimedTextToPlayer(Player(i), 0, 0, 3, "|cffffcc00" + TAUnitName(u) + "|r")
        endif
    elseif focus[i] == u then
        set focus[i] = null
    endif
    set u = null
endfunction

function TAForgetName takes unit u returns nothing
    local integer i = 0
    call FlushChildHashtable(aliases, GetHandleId(u))
    loop
        exitwhen i == 12
        if focus[i] == u then
            set focus[i] = null
        endif
        set i = i + 1
    endloop
endfunction

hook RemoveUnit TAForgetName

private function Died takes nothing returns nothing
    local unit u = GetTriggerUnit()
    if not IsUnitType(u, UNIT_TYPE_HERO) then
        call TAForgetName(u)
    endif
    set u = null
endfunction

private function Setup takes nothing returns nothing
    local trigger selection = CreateTrigger()
    local trigger deaths = CreateTrigger()
    local integer i = 0
    loop
        exitwhen i == 12
        set captions[i] = CreateTextTag()
        call SetTextTagPermanent(captions[i], true)
        call SetTextTagVisibility(captions[i], false)
        set i = i + 1
    endloop
    call TriggerRegisterAnyUnitEventBJ(selection, EVENT_PLAYER_UNIT_SELECTED)
    call TriggerRegisterAnyUnitEventBJ(selection, EVENT_PLAYER_UNIT_DESELECTED)
    call TimerStart(refresh, 0.10, true, function Draw)
    call TriggerRegisterAnyUnitEventBJ(deaths, EVENT_PLAYER_UNIT_DEATH)
    call TriggerAddAction(selection, function Selected)
    call TriggerAddAction(deaths, function Died)
    set selection = null
    set deaths = null
endfunction

// size is 1, 3 or 5. A terrain tile is 128 units, a pathing cell is 32.
// The caller supplies a tile from the target map's W3E palette.
function TABrush takes real x, real y, string mode, integer tile, integer size returns boolean
    local integer radius = 64 * size
    local integer dy = 16 - radius
    local integer dx
    local boolean land = mode == "land"
    local boolean water = mode == "water"
    if size != 1 and size != 3 and size != 5 then
        return false
    endif
    if mode == "up" or mode == "down" then
        set radius = 128 * size
    endif
    if x-radius < GetRectMinX(bj_mapInitialPlayableArea) or x+radius > GetRectMaxX(bj_mapInitialPlayableArea) or y-radius < GetRectMinY(bj_mapInitialPlayableArea) or y+radius > GetRectMaxY(bj_mapInitialPlayableArea) then
        return false
    endif
    if mode == "paint" and tile != 0 then
        call SetTerrainType(x, y, tile, -1, size, 0)
    elseif mode == "up" then
        call TerrainDeformCrater(x, y, radius, -16., 1, true)
    elseif mode == "down" then
        call TerrainDeformCrater(x, y, radius, 16., 1, true)
    elseif land or water or mode == "block" then
        loop
            exitwhen dy >= radius
            set dx = 16 - radius
            loop
                exitwhen dx >= radius
                call SetTerrainPathable(x+dx, y+dy, PATHING_TYPE_WALKABILITY, land)
                call SetTerrainPathable(x+dx, y+dy, PATHING_TYPE_BUILDABILITY, land)
                call SetTerrainPathable(x+dx, y+dy, PATHING_TYPE_FLOATABILITY, water)
                set dx = dx + 32
            endloop
            set dy = dy + 32
        endloop
    else
        return false
    endif
    return true
endfunction
endlibrary
