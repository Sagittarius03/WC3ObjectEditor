// AnyScript / WC3 1.26a and 1.27a only.
// Changes the UI name stored for a unit type (rawcode), not one live unit.
// The edit is process memory; call ASUN_RestoreAll before leaving the map.

library AnyScriptUnitName requires memory, memvars

globals
    private constant integer ASUN_UNIT_UI_ROOT_126A = 0xAB58F0
    private constant integer ASUN_UNIT_UI_ROOT_127A = 0xBE6130
    private constant integer ASUN_NAME_OFFSET = 0x28
    private constant integer ASUN_MAX_CHANGES = 128

    private integer ASUN_RestoreCount = 0
    private integer array ASUN_NameSlots
    private integer array ASUN_OriginalNamePointers
endglobals

// Find a unit UI definition by rawcode. Memory[] is the byte-addressed view
// supplied by AnyScript's loader. The object table is a linked list.
private function ASUN_FindUnitUIDef takes integer rawcode returns integer
    local integer root
    local integer firstEntry
    local integer firstNode
    local integer node
    local integer nodeId
    local integer steps = 0

    if GameVersion == v126a then
        set root = GameDll + ASUN_UNIT_UI_ROOT_126A
    elseif GameVersion == v127a then
        set root = GameDll + ASUN_UNIT_UI_ROOT_127A
    else
        return 0
    endif

    set firstEntry = Memory[root]
    if firstEntry == 0 then
        return 0
    endif

    set node = Memory[firstEntry + 8] + 0x10
    set firstNode = node
    loop
        exitwhen node <= 0 or steps >= 4096
        set nodeId = Memory[node + 8]
        if nodeId == rawcode then
            return node - 0x0C
        endif
        set node = Memory[node]
        set steps = steps + 1
        exitwhen node == firstNode
    endloop
    return 0
endfunction

// Returns false if the game version, rawcode, cache entry, or restore capacity
// is unsupported. A successful call affects all units of this rawcode.
function ASUN_SetUnitTypeName takes integer rawcode, string newName returns boolean
    local integer definition = ASUN_FindUnitUIDef(rawcode)
    local integer nameSlot
    local integer newNamePointer
    local integer i = 0

    if definition == 0 or StringLength(newName) == 0 then
        return false
    endif

    set nameSlot = Memory[definition + ASUN_NAME_OFFSET]
    if nameSlot <= 0 then
        return false
    endif

    set newNamePointer = GetStringAddress(newName)
    if newNamePointer <= 0 then
        return false
    endif

    loop
        exitwhen i >= ASUN_RestoreCount
        if ASUN_NameSlots[i] == nameSlot then
            set Memory[nameSlot] = newNamePointer
            return true
        endif
        set i = i + 1
    endloop

    if ASUN_RestoreCount >= ASUN_MAX_CHANGES then
        return false
    endif

    set ASUN_NameSlots[ASUN_RestoreCount] = nameSlot
    set ASUN_OriginalNamePointers[ASUN_RestoreCount] = Memory[nameSlot]
    set ASUN_RestoreCount = ASUN_RestoreCount + 1
    set Memory[nameSlot] = newNamePointer
    return true
endfunction

// Restore every name pointer changed through this library. Call before the
// map script is torn down; the AnyScript loader does not provide an exit hook.
function ASUN_RestoreAll takes nothing returns nothing
    local integer i = ASUN_RestoreCount
    loop
        exitwhen i <= 0
        set i = i - 1
        set Memory[ASUN_NameSlots[i]] = ASUN_OriginalNamePointers[i]
        set ASUN_NameSlots[i] = 0
        set ASUN_OriginalNamePointers[i] = 0
    endloop
    set ASUN_RestoreCount = 0
endfunction

endlibrary
