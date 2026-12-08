# AnyScriptUnitName

Source-only cJASS helper for Warcraft III 1.26a/1.27a AnyScript maps.

Add `AnyScriptUnitName.j` to the map's cJASS sources and compile with the same cJASS toolchain as the map. It needs the `memory` and `memvars` libraries from AnyScript's `loader.j`.

API:

- `ASUN_SetUnitTypeName(rawcode, newName) -> boolean`
- `ASUN_RestoreAll()` restores every name pointer changed through this API.

This edits the UI object definition for the rawcode, so it affects the name for every instance of that unit type. It does not rename only the selected instance. Since AnyScript's loader does not expose a map-unload callback, the map must call `ASUN_RestoreAll()` before its script is unloaded. The supplied AnyScript sample contains no cJASS compiler; this source has not been compiled or run in Warcraft.
