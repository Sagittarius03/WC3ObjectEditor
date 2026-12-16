// vJASS, одиночная карта с основой MemHack v1.7.
// Выделите одного юнита и напишите /uname Капитан стражи
// Если клиент перехватывает команды со слешем, используйте -uname Капитан стражи
library MemHackRenameTest initializer Init requires optional UnitRenameCommand

    private function OnChat takes nothing returns nothing
        local player p = GetTriggerPlayer()
        local string msg = GetEventPlayerChatString()
        local string cmd = SubString(msg, 0, 6)
        local integer first = 6
        local integer last = StringLength(msg)
        local string newName
        local group selected
        local unit u

        // Событие чата ищет подстроку. Принимаем только отдельную команду в начале.
        if (cmd != "/uname" and cmd != "-uname") or (last > 6 and SubString(msg, 6, 7) != " ") then
            set p = null
            return
        endif

        loop
            exitwhen first >= last or SubString(msg, first, first + 1) != " "
            set first = first + 1
        endloop
        loop
            exitwhen last <= first or SubString(msg, last - 1, last) != " "
            set last = last - 1
        endloop
        set newName = SubString(msg, first, last)

        if first >= last then
            call DisplayTextToPlayer(p, 0, 0, "Пример команды /uname Капитан стражи")
        elseif StringLength(newName) > 96 then
            call DisplayTextToPlayer(p, 0, 0, "Слишком длинное имя. Максимум 96 байт.")
        else
            set selected = CreateGroup()
            call GroupEnumUnitsSelected(selected, p, null)
            set u = FirstOfGroup(selected)
            if u != null then
                call GroupRemoveUnit(selected, u)
            endif

            if u == null or FirstOfGroup(selected) != null then
                call DisplayTextToPlayer(p, 0, 0, "Выделите ровно одного юнита.")
            elseif SetUnitNameMemHack(u, newName) then
                call DisplayTextToPlayer(p, 0, 0, "Новое имя — " + newName)
            else
                call DisplayTextToPlayer(p, 0, 0, "SetUnitNameMemHack вернула false. Проверьте инициализацию API и версию игры.")
            endif
            call DestroyGroup(selected)
            set selected = null
            set u = null
        endif
        set p = null
    endfunction

    private function Init takes nothing returns nothing
        local trigger t = CreateTrigger()
        local integer i = 0
        loop
            exitwhen i >= bj_MAX_PLAYERS
            call TriggerRegisterPlayerChatEvent(t, Player(i), "uname", false)
            set i = i + 1
        endloop
        call TriggerAddAction(t, function OnChat)
        set t = null
    endfunction

endlibrary
