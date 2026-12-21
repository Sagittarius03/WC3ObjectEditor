library EvialWorldEdit initializer Setup requires TriggerAPIMultiplayer, Utils, EvialEconomy
globals
    private integer array tiles
    private string array pending
    private integer array brushTile
    private integer array brushSize
    private timer array timeout
    private timer array cooldown
endglobals

private function Allowed takes player p returns boolean
    return EvialStartApplied and GetPlayerId(p) < 12 and GetPlayerSlotState(p) == PLAYER_SLOT_STATE_PLAYING
endfunction

function EvialRename takes player p, string label returns nothing
    local unit u = TASelectedOwned(p)
    if u == null then
        call error(p, "Выберите одного своего юнита.")
        return
    endif
    if label == "-" then
        set label = ""
    elseif label == "" or label == null then
        call send_message(p, TAUnitName(u) + "  •  /unitname <имя>  •  /unitname - для сброса")
        set u = null
        return
    endif
    if TARename(u, label) then
        call send_message(p, "Имя юнита — " + TAUnitName(u))
    else
        call error(p, "Укажите имя до 64 байт без цветовых кодов.")
    endif
    set u = null
endfunction

function EvialApplyBrush takes player p, real x, real y, string mode, integer tile, integer size returns nothing
    local integer i = GetPlayerId(p)
    if not Allowed(p) then
        return
    endif
    if TimerGetRemaining(cooldown[i]) > 0. then
        call error(p, "Подождите полсекунды перед следующим изменением.")
        return
    endif
    if TABrush(x, y, mode, tile, size) then
        call TimerStart(cooldown[i], .5, false, null)
        call send_message(p, "Ландшафт изменён • " + I2S(R2I(x)) + ", " + I2S(R2I(y)))
    else
        call error(p, "Кисть выходит за границу игровой области.")
    endif
endfunction

private function Point takes nothing returns nothing
    local player p = GetTriggerPlayer()
    local integer i = GetPlayerId(p)
    local integer order = GetIssuedOrderId()
    if i < 12 and pending[i] != null and TimerGetRemaining(timeout[i]) > 0. and (order == 851971 or order == 851986) and GetOwningPlayer(GetTriggerUnit()) == p then
        call PauseTimer(timeout[i])
        call EvialApplyBrush(p, GetOrderPointX(), GetOrderPointY(), pending[i], brushTile[i], brushSize[i])
        set pending[i] = null
    endif
    set p = null
endfunction

function EvialTerrainCommand takes player p, string args, boolean byOrder returns nothing
    local string mode = GetWord(args)
    local string width = GetArgs(args)
    local integer size = 1
    local integer id = GetPlayerId(p)
    local integer tile = 0
    local unit u
    if mode == "" or mode == "help" then
        call DisplayTimedTextToPlayer(p, 0, 0, 18, "/terrain <режим> [1|3|5] — под своим выбранным юнитом")
        call DisplayTimedTextToPlayer(p, 0, 0, 18, "/brush <режим> [1|3|5] — следующий приказ движения, /brush off — отмена")
        call DisplayTimedTextToPlayer(p, 0, 0, 18, "up / down — высота ±16 • land / water / block — проходимость")
        call DisplayTimedTextToPlayer(p, 0, 0, 18, "Покрытие 1–8 • Lrok cGc1 Alvd Bdrh Bdsd Ygsb cQc1 cWc2")
        call DisplayTimedTextToPlayer(p, 0, 0, 18, "Покрытие 9–16 • Lgrd Ysqd Idki cNc1 cGc2 Zsan Qcbp Zdrg")
        return
    endif
    if not Allowed(p) then
        call error(p, "Ландшафт доступен всем игрокам после начала игры.")
        return
    endif
    set pending[id] = null
    call PauseTimer(timeout[id])
    if mode == "off" then
        call send_message(p, "Кисть отключена.")
        return
    endif
    if width != "" then
        if width != "1" and width != "3" and width != "5" then
            call error(p, "Размер кисти — 1, 3 или 5.")
            return
        endif
        set size = S2I(width)
    endif
    if mode != "up" and mode != "down" and mode != "land" and mode != "water" and mode != "block" then
        set tile = S2I(mode)
        if tile < 1 or tile > 16 or I2S(tile) != mode then
            call error(p, "Неизвестное покрытие или режим. Помощь — /terrain")
            return
        endif
        set tile = tiles[tile]
        set mode = "paint"
    endif
    if byOrder then
        set pending[id] = mode
        set brushTile[id] = tile
        set brushSize[id] = size
        call TimerStart(timeout[id], 15., false, null)
        call send_message(p, "В течение 15 секунд отдайте своему юниту приказ идти в нужную точку.")
        return
    endif
    set u = TASelectedOwned(p)
    if u == null then
        call error(p, "Выберите одного своего юнита.")
    else
        call EvialApplyBrush(p, GetUnitX(u), GetUnitY(u), mode, tile, size)
    endif
    set u = null
endfunction

private function Setup takes nothing returns nothing
    local trigger points = CreateTrigger()
    local integer i = 0
    loop
        exitwhen i == 12
        set timeout[i] = CreateTimer()
        set cooldown[i] = CreateTimer()
        call TriggerRegisterPlayerUnitEvent(points, Player(i), EVENT_PLAYER_UNIT_ISSUED_POINT_ORDER, null)
        set i = i + 1
    endloop
    call TriggerAddAction(points, function Point)
    set points = null
    set tiles[1] = 'Lrok'
    set tiles[2] = 'cGc1'
    set tiles[3] = 'Alvd'
    set tiles[4] = 'Bdrh'
    set tiles[5] = 'Bdsd'
    set tiles[6] = 'Ygsb'
    set tiles[7] = 'cQc1'
    set tiles[8] = 'cWc2'
    set tiles[9] = 'Lgrd'
    set tiles[10] = 'Ysqd'
    set tiles[11] = 'Idki'
    set tiles[12] = 'cNc1'
    set tiles[13] = 'cGc2'
    set tiles[14] = 'Zsan'
    set tiles[15] = 'Qcbp'
    set tiles[16] = 'Zdrg'
endfunction
endlibrary
