// Demo command: type `uname <name>` to rename the o00A unit type.
// Replace 'o00A' with the rawcode of the unit type in your map.
// This changes the UI name for every instance of that type.

library AnyScriptUnitNameExample initializer ASUN_ExampleInit requires AnyScriptUnitName

globals
    private constant integer ASUN_EXAMPLE_RAWCODE = 'o00A'
    private trigger array ASUN_ChatTriggers
endglobals

private function ASUN_OnChat takes nothing returns nothing
    local string chatText = GetEventPlayerChatString()
    local string requestedName = SubString(chatText, 6, StringLength(chatText))

    if ASUN_SetUnitTypeName(ASUN_EXAMPLE_RAWCODE, requestedName) then
        call BJDebugMsg("AnyScript: UI name changed for this unit type.")
    else
        call BJDebugMsg("AnyScript: unsupported game version, rawcode, or name.")
    endif
endfunction

private function ASUN_ExampleInit takes nothing returns nothing
    local integer playerIndex = 0
    loop
        exitwhen playerIndex >= 12
        set ASUN_ChatTriggers[playerIndex] = CreateTrigger()
        call TriggerRegisterPlayerChatEvent(ASUN_ChatTriggers[playerIndex], Player(playerIndex), "uname ", false)
        call TriggerAddAction(ASUN_ChatTriggers[playerIndex], function ASUN_OnChat)
        set playerIndex = playerIndex + 1
    endloop
endfunction

endlibrary
