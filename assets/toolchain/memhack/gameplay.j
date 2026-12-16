// MemHack API 1.7 by Sandro Takaishvili (Unryze) and contributors. See CREDITS.txt.
// Gameplay modules only. Requires an existing MemHack runtime.
library APIMemoryFrameData
    function GetFrameType takes integer pFrame returns integer
        if pFrame != 0 then
            return LoadInteger( MemHackTable, StringHash( "FrameTypeTable" ), ReadRealMemory( pFrame ) )
        endif

        return 0
    endfunction

    function GetFrameTypeName takes integer pFrame returns string
        if pFrame != 0 then
            return LoadStr( MemHackTable, StringHash( "FrameTypeTable" ), ReadRealMemory( pFrame ) )
        endif

        return ""
    endfunction

    function GetFrameTypeNameByIndex takes integer index returns string
        if index > 0 then
            return LoadStr( MemHackTable, StringHash( "FrameTypeTable" ), index )
        endif

        return ""
    endfunction

    function GetFrameLayoutAddress takes integer pFrame returns integer
        local integer fid = GetFrameType( pFrame )

        if fid != 0 then
            return LoadInteger( MemHackTable, StringHash( "FrameTypeTable" ), fid + 0x1000 )
        endif

        return 0
    endfunction

    function GetFrameHasLayout takes integer pFrame returns boolean
        return GetFrameLayoutAddress( pFrame ) != 0
    endfunction

    function GetFrameLayoutByType takes integer pFrame, integer fid returns integer
        local boolean haslayout = false
        local string f_name1 = ""

        if fid != 0 then
            set f_name1 = GetFrameTypeName( pFrame )
            set haslayout = LoadInteger( MemHackTable, StringHash( "FrameTypeTable" ), fid + 0x1000 ) != 0 and f_name1 != "CHeroBar" and f_name1 != "CPeonBar" and f_name1 != "CUpperButtonBar" and f_name1 != "CResourceBar"

            if not haslayout or ReadRealMemory( pFrame ) != LoadInteger( MemHackTable, StringHash( "FrameTypeTable" ), fid ) then
                return pFrame
            else
                return pFrame + 0xB4 // if 1.29+ 0xBC
            endif
        endif

        return 0
    endfunction

    function GetFrameLayout takes integer pFrame returns integer
        return GetFrameLayoutByType( pFrame, GetFrameType( pFrame ) )
    endfunction

    function IsFrameLayoutByType takes integer pFrame, integer fid returns boolean
        return GetFrameLayoutByType( pFrame, fid ) == pFrame
    endfunction

    function IsFrameLayout takes integer pFrame returns boolean
        return GetFrameLayout( pFrame ) == pFrame
    endfunction

    function AddFrameType takes string name, integer vtype, integer pVtable, integer pVTableObj returns nothing
        local integer hid = StringHash( "FrameTypeTable" )

        if pVtable != 0 then
            call SaveStr(     MemHackTable, hid, vtype,          name  )
            call SaveInteger( MemHackTable, hid, vtype,          pGameDLL + pVtable )

            call SaveStr(     MemHackTable, hid, pGameDLL + pVtable,    name  )
            call SaveInteger( MemHackTable, hid, pGameDLL + pVtable,    vtype )

            if pVTableObj != 0 then
                call SaveInteger( MemHackTable, hid, vtype + 0x1000, pGameDLL + pVTableObj )

                call SaveInteger( MemHackTable, hid, pGameDLL + pVTableObj, vtype )
                call SaveStr(     MemHackTable, hid, pGameDLL + pVTableObj, name  )
            endif
        endif
    endfunction
    
    function Init_APIMemoryFrameData takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                if true then // Generation of Frame Type Table
                    call AddFrameType( "CBackdropFrame",                1, 0x98109C, 0x981074 )
                    call AddFrameType( "CButtonFrame",                  2, 0x9813A4, 0x98137C )
                    call AddFrameType( "CChatMode",                     3, 0x94CA1C, 0x000000 )
                    call AddFrameType( "CCommandButton",                4, 0x94EA04, 0x000000 )
                    call AddFrameType( "CCursorFrame",                  5, 0x9822E4, 0x9822B8 )
                    call AddFrameType( "CEditBox",                      6, 0x980994, 0x980968 )
                    call AddFrameType( "CFrame",                        7, 0x97FB5C, 0x97FB34 )
                    call AddFrameType( "CFloatingFrame",                8, 0x98175C, 0x981730 )
                    call AddFrameType( "CGameUI",                       9, 0x94847C, 0x948454 )
                    call AddFrameType( "CHeroBarButton",               10, 0x951A34, 0x951A14 )
                    call AddFrameType( "CHighlightFrame",              11, 0x98161C, 0x9815F4 )
                    call AddFrameType( "CLayoutFrame",                 12, 0x97FAF0, 0x000000 )
                    call AddFrameType( "CMessageFrame",                13, 0x98150C, 0x9814E4 )
                    call AddFrameType( "CMinimap",                     14, 0x952184, 0x95215C )
                    call AddFrameType( "CModelFrame",                  15, 0x981254, 0x98122C )
                    call AddFrameType( "CPortraitButton",              16, 0x95233C, 0x952314 )
                    call AddFrameType( "CScreenFrame",                 17, 0x97FD24, 0x97FCFC )
                    call AddFrameType( "CSimpleButton",                18, 0x97F934, 0x000000 )
                    call AddFrameType( "CSimpleFontString",            19, 0x9800AC, 0x000000 )
                    call AddFrameType( "CSimpleFrame",                 20, 0x97FC5C, 0x000000 )
                    call AddFrameType( "CSimpleGlueFrame",             21, 0x980AAC, 0x000000 )
                    call AddFrameType( "CUknown_1",                    22, 0x000000, 0x000000 )
                    call AddFrameType( "CSimpleMessageFrame",          23, 0x97FA2C, 0x000000 )
                    call AddFrameType( "CSlider",                      24, 0x980F1C, 0x980EF4 )
                    call AddFrameType( "CSpriteFrame",                 25, 0x98022C, 0x980200 )
                    call AddFrameType( "CStatBar",                     26, 0x95075C, 0x000000 )
                    call AddFrameType( "CTextArea",                    27, 0x980C7C, 0x980C54 )
                    call AddFrameType( "CTextButtonFrame",             28, 0x980DBC, 0x980D90 )
                    call AddFrameType( "CTextFrame",                   29, 0x98065C, 0x980630 )
                    call AddFrameType( "CUberToolTipWar3",             30, 0x9517E4, 0x000000 )
                    call AddFrameType( "CWorldFrameWar3",              31, 0x9536D4, 0x9536A8 )
                    call AddFrameType( "CGlueButtonWar3",              32, 0x96EA84, 0x96EA58 )
                    call AddFrameType( "CGlueTextButtonWar3",          33, 0x96C164, 0x96C138 )
                    call AddFrameType( "CGlueCheckBoxWar3",            34, 0x96E944, 0x96E918 )
                    call AddFrameType( "CGluePopupMenuWar3",           35, 0x96BFDC, 0x96BFB4 )
                    call AddFrameType( "CGlueEditBoxWar3",             36, 0x96EBC4, 0x96EB98 )
                    call AddFrameType( "CSlashChatBox",                37, 0x96FC44, 0x96FC1C )
                    call AddFrameType( "CTimerTextFrame",              38, 0x96C6BC, 0x96C690 )
                    call AddFrameType( "CSimpleStatusBar",             39, 0x980134, 0x000000 )
                    call AddFrameType( "CStatusBar",                   40, 0x981F0C, 0x981EE4 )
                    call AddFrameType( "CUpperButtonBar",              41, 0x94E544, 0x94E524 )
                    call AddFrameType( "CResourceBar",                 42, 0x94F38C, 0x000000 )
                    call AddFrameType( "CSimpleConsole",               43, 0x94DE8C, 0x000000 )
                    call AddFrameType( "CPeonBar",                     44, 0x951D64, 0x951D48 )
                    call AddFrameType( "CHeroBar",                     45, 0x951ACC, 0x951AB0 )
                    call AddFrameType( "CTimeOfDayIndicator",          46, 0x951FBC, 0x951F90 )
                    call AddFrameType( "CInfoBar",                     47, 0x9527C4, 0x000000 )
                    call AddFrameType( "CTimeCover",                   48, 0x94E1B4, 0x94E188 )
                    call AddFrameType( "CProgressIndicator",           49, 0x94A4AC, 0x000000 )
                    call AddFrameType( "CHeroLevelBar",                50, 0x951B7C, 0x000000 )
                    call AddFrameType( "CBuildTimeIndicator",          51, 0x94F7E4, 0x000000 )
                    call AddFrameType( "CInfoPanelDestructableDetail", 52, 0x94EFB4, 0x000000 )
                    call AddFrameType( "CInfoPanelItemDetail",         53, 0x94D624, 0x000000 )
                    call AddFrameType( "CInfoPanelIconAlly",           54, 0x94D4D4, 0x000000 )
                    call AddFrameType( "CInfoPanelIconHero",           55, 0x94D3E4, 0x000000 )
                    call AddFrameType( "CInfoPanelIconGold",           56, 0x94D36C, 0x000000 )
                    call AddFrameType( "CInfoPanelIconFood",           57, 0x94D2F4, 0x000000 )
                    call AddFrameType( "CInfoPanelIconRank",           58, 0x94D27C, 0x000000 )
                    call AddFrameType( "CInfoPanelIconArmor",          59, 0x94D204, 0x000000 )
                    call AddFrameType( "CInfoPanelIconDamage",         60, 0x94D18C, 0x000000 )
                    call AddFrameType( "CInfoPanelCargoDetail",        61, 0x94F0EC, 0x000000 )
                    call AddFrameType( "CInfoPanelBuildingDetail",     62, 0x94FFFC, 0x000000 )
                    call AddFrameType( "CInfoPanelUnitDetail",         63, 0x94F06C, 0x000000 )
                    call AddFrameType( "CSimpleTexture",               64, 0x9800E8, 0x000000 )
                endif
            elseif PatchVersion == "1.26a" then
                if true then // Generation of Frame Type Table
                    call AddFrameType( "CBackdropFrame",                1, 0x96F3F4, 0x96F3CC )
                    call AddFrameType( "CButtonFrame",                  2, 0x96F6FC, 0x96F6D4 )
                    call AddFrameType( "CChatMode",                     3, 0x93A8BC, 0x000000 )
                    call AddFrameType( "CCommandButton",                4, 0x93EBC4, 0x000000 )
                    call AddFrameType( "CCursorFrame",                  5, 0x97063C, 0x970610 )
                    call AddFrameType( "CEditBox",                      6, 0x96ECEC, 0x96ECC0 )
                    call AddFrameType( "CFrame",                        7, 0x96DEB4, 0x96DE8C )
                    call AddFrameType( "CFloatingFrame",                8, 0x96FAB4, 0x96FA88 )
                    call AddFrameType( "CGameUI",                       9, 0x93631C, 0x9362F4 )
                    call AddFrameType( "CHeroBarButton",               10, 0x93F8DC, 0x93F8BC )
                    call AddFrameType( "CHighlightFrame",              11, 0x96F974, 0x96F94C )
                    call AddFrameType( "CLayoutFrame",                 12, 0x96DE48, 0x000000 )
                    call AddFrameType( "CMessageFrame",                13, 0x96F864, 0x96F83C )
                    call AddFrameType( "CMinimap",                     14, 0x94002C, 0x940004 )
                    call AddFrameType( "CModelFrame",                  15, 0x96F5AC, 0x96F584 )
                    call AddFrameType( "CPortraitButton",              16, 0x9401E4, 0x9401BC )
                    call AddFrameType( "CScreenFrame",                 17, 0x96E07C, 0x96E054 )
                    call AddFrameType( "CSimpleButton",                18, 0x96DC8C, 0x000000 )
                    call AddFrameType( "CSimpleFontString",            19, 0x96E404, 0x000000 )
                    call AddFrameType( "CSimpleFrame",                 20, 0x96DFB4, 0x000000 )
                    call AddFrameType( "CSimpleGlueFrame",             21, 0x96EE04, 0x000000 )
                    call AddFrameType( "CUknown_1",                    22, 0x000000, 0x000000 )
                    call AddFrameType( "CSimpleMessageFrame",          23, 0x96DD84, 0x000000 )
                    call AddFrameType( "CSlider",                      24, 0x96F274, 0x96F24C )
                    call AddFrameType( "CSpriteFrame",                 25, 0x96E584, 0x96E558 )
                    call AddFrameType( "CStatBar",                     26, 0x93E604, 0x000000 )
                    call AddFrameType( "CTextArea",                    27, 0x96EFD4, 0x96EFAC )
                    call AddFrameType( "CTextButtonFrame",             28, 0x96F114, 0x96F0E8 )
                    call AddFrameType( "CTextFrame",                   29, 0x96E9B4, 0x96E988 )
                    call AddFrameType( "CUberToolTipWar3",             30, 0x93F68C, 0x000000 )
                    call AddFrameType( "CWorldFrameWar3",              31, 0x94157C, 0x941550 )
                    call AddFrameType( "CGlueButtonWar3",              32, 0x95C92C, 0x95C900 )
                    call AddFrameType( "CGlueTextButtonWar3",          33, 0x95A00C, 0x959FE0 )
                    call AddFrameType( "CGlueCheckBoxWar3",            34, 0x95C7EC, 0x95C7C0 )
                    call AddFrameType( "CGluePopupMenuWar3",           35, 0x959E84, 0x959E5C )
                    call AddFrameType( "CGlueEditBoxWar3",             36, 0x95CA6C, 0x95CA40 )
                    call AddFrameType( "CSlashChatBox",                37, 0x95DAEC, 0x95DAC4 )
                    call AddFrameType( "CTimerTextFrame",              38, 0x95A564, 0x95A538 )
                    call AddFrameType( "CSimpleStatusBar",             39, 0x96E48C, 0x000000 )
                    call AddFrameType( "CStatusBar",                   40, 0x970264, 0x97023C )
                    call AddFrameType( "CUpperButtonBar",              41, 0x93C3E4, 0x93C3C4 )
                    call AddFrameType( "CResourceBar",                 42, 0x93D22C, 0x000000 )
                    call AddFrameType( "CSimpleConsole",               43, 0x93BD2C, 0x000000 )
                    call AddFrameType( "CPeonBar",                     44, 0x93FC0C, 0x93FBF0 )
                    call AddFrameType( "CHeroBar",                     45, 0x93F974, 0x93F958 )
                    call AddFrameType( "CTimeOfDayIndicator",          46, 0x93FE64, 0x93FE38 )
                    call AddFrameType( "CInfoBar",                     47, 0x94066C, 0x000000 )
                    call AddFrameType( "CTimeCover",                   48, 0x93C054, 0x93C028 )
                    call AddFrameType( "CProgressIndicator",           49, 0x93834C, 0x000000 )
                    call AddFrameType( "CHeroLevelBar",                50, 0x93FA24, 0x000000 )
                    call AddFrameType( "CBuildTimeIndicator",          51, 0x93D684, 0x000000 )
                    call AddFrameType( "CInfoPanelDestructableDetail", 52, 0x93CE54, 0x000000 )
                    call AddFrameType( "CInfoPanelItemDetail",         53, 0x93B4C4, 0x000000 )
                    call AddFrameType( "CInfoPanelIconAlly",           54, 0x93B374, 0x000000 )
                    call AddFrameType( "CInfoPanelIconHero",           55, 0x93B284, 0x000000 )
                    call AddFrameType( "CInfoPanelIconGold",           56, 0x93B20C, 0x000000 )
                    call AddFrameType( "CInfoPanelIconFood",           57, 0x93B194, 0x000000 )
                    call AddFrameType( "CInfoPanelIconRank",           58, 0x93B11C, 0x000000 )
                    call AddFrameType( "CInfoPanelIconArmor",          59, 0x93B0A4, 0x000000 )
                    call AddFrameType( "CInfoPanelIconDamage",         60, 0x93B02C, 0x000000 )
                    call AddFrameType( "CInfoPanelCargoDetail",        61, 0x93CF8C, 0x000000 )
                    call AddFrameType( "CInfoPanelBuildingDetail",     62, 0x93DE9C, 0x000000 )
                    call AddFrameType( "CInfoPanelUnitDetail",         63, 0x93CF0C, 0x000000 )
                    call AddFrameType( "CSimpleTexture",               64, 0x96E440, 0x000000 )
                endif
        elseif PatchVersion == "1.27a" then
                if true then // Generation of Frame Type Table
                    call AddFrameType( "CBackdropFrame",                1, 0x95AC3C, 0x95AD38 )
                    call AddFrameType( "CButtonFrame",                  2, 0x95B318, 0x95B42C )
                    call AddFrameType( "CChatMode",                     3, 0x98FB4C, 0x000000 )
                    call AddFrameType( "CCommandButton",                4, 0x98F6A8, 0x000000 )
                    call AddFrameType( "CCursorFrame",                  5, 0x95D0BC, 0x95D1AC )
                    call AddFrameType( "CEditBox",                      6, 0x95BCBC, 0x95BDD4 )
                    call AddFrameType( "CFrame",                        7, 0x95A760, 0x95A848 )
                    call AddFrameType( "CFloatingFrame",                8, 0x95D1D4, 0x95D2BC )
                    call AddFrameType( "CGameUI",                       9, 0x98C3EC, 0x98C4D4 )
                    call AddFrameType( "CHeroBarButton",               10, 0x990E44, 0x990EBC )
                    call AddFrameType( "CHighlightFrame",              11, 0x95ADD4, 0x95AEBC )
                    call AddFrameType( "CLayoutFrame",                 12, 0x95CB54, 0x000000 )
                    call AddFrameType( "CMessageFrame",                13, 0x95AF28, 0x95B010 )
                    call AddFrameType( "CMinimap",                     14, 0x99244C, 0x992538 )
                    call AddFrameType( "CModelFrame",                  15, 0x95AAE4, 0x95ABE0 )
                    call AddFrameType( "CPortraitButton",              16, 0x9922FC, 0x992424 )
                    call AddFrameType( "CScreenFrame",                 17, 0x95D2E4, 0x95D3CC )
                    call AddFrameType( "CSimpleButton",                18, 0x95C9A4, 0x000000 )
                    call AddFrameType( "CSimpleFontString",            19, 0x95CE00, 0x000000 )
                    call AddFrameType( "CSimpleFrame",                 20, 0x95C8A4, 0x000000 )
                    call AddFrameType( "CSimpleGlueFrame",             21, 0x95CE64, 0x000000 )
                    call AddFrameType( "CUknown_1",                    22, 0x000000, 0x000000 )
                    call AddFrameType( "CSimpleMessageFrame",          23, 0x95CF38, 0x000000 )
                    call AddFrameType( "CSlider",                      24, 0x95B468, 0x95B584 )
                    call AddFrameType( "CSpriteFrame",                 25, 0x95A8A4, 0x95A994 )
                    call AddFrameType( "CStatBar",                     26, 0x98F52C, 0x000000 )
                    call AddFrameType( "CTextArea",                    27, 0x95C610, 0x95C724 )
                    call AddFrameType( "CTextButtonFrame",             28, 0x95BF60, 0x95C074 )
                    call AddFrameType( "CTextFrame",                   29, 0x95B050, 0x95B164 )
                    call AddFrameType( "CUberToolTipWar3",             30, 0x98F364, 0x000000 )
                    call AddFrameType( "CWorldFrameWar3",              31, 0x98DCD0, 0x98DDB8 )
                    call AddFrameType( "CGlueButtonWar3",              32, 0x975D40, 0x975E54 )
                    call AddFrameType( "CGlueTextButtonWar3",          33, 0x975E7C, 0x975F90 )
                    call AddFrameType( "CGlueCheckBoxWar3",            34, 0x977A44, 0x977B58 )
                    call AddFrameType( "CGluePopupMenuWar3",           35, 0x975FB8, 0x9760CC )
                    call AddFrameType( "CGlueEditBoxWar3",             36, 0x9760F4, 0x97620C )
                    call AddFrameType( "CSlashChatBox",                37, 0x977278, 0x977390 )
                    call AddFrameType( "CTimerTextFrame",              38, 0x979FBC, 0x97A0D0 )
                    call AddFrameType( "CSimpleStatusBar",             39, 0x95CABC, 0x000000 )
                    call AddFrameType( "CStatusBar",                   40, 0x95B1B0, 0x95B2B8 )
                    call AddFrameType( "CUpperButtonBar",              41, 0x98EF64, 0x98EFD4 )
                    call AddFrameType( "CResourceBar",                 42, 0x993E54, 0x000000 )
                    call AddFrameType( "CSimpleConsole",               43, 0x992D68, 0x000000 )
                    call AddFrameType( "CPeonBar",                     44, 0x992C60, 0x992CD4 )
                    call AddFrameType( "CHeroBar",                     45, 0x990ED8, 0x990F4C )
                    call AddFrameType( "CTimeOfDayIndicator",          46, 0x994620, 0x994710 )
                    call AddFrameType( "CInfoBar",                     47, 0x99197C, 0x000000 )
                    call AddFrameType( "CTimeCover",                   48, 0x994510, 0x9945F8 )
                    call AddFrameType( "CProgressIndicator",           49, 0x98B0E4, 0x000000 )
                    call AddFrameType( "CHeroLevelBar",                50, 0x991010, 0x000000 )
                    call AddFrameType( "CBuildTimeIndicator",          51, 0x98F438, 0x000000 )
                    call AddFrameType( "CInfoPanelDestructableDetail", 52, 0x991778, 0x000000 )
                    call AddFrameType( "CInfoPanelItemDetail",         53, 0x9916F8, 0x000000 )
                    call AddFrameType( "CInfoPanelIconAlly",           54, 0x991584, 0x000000 )
                    call AddFrameType( "CInfoPanelIconHero",           55, 0x991510, 0x000000 )
                    call AddFrameType( "CInfoPanelIconGold",           56, 0x99149C, 0x000000 )
                    call AddFrameType( "CInfoPanelIconFood",           57, 0x991428, 0x000000 )
                    call AddFrameType( "CInfoPanelIconRank",           58, 0x9913B4, 0x000000 )
                    call AddFrameType( "CInfoPanelIconArmor",          59, 0x991340, 0x000000 )
                    call AddFrameType( "CInfoPanelIconDamage",         60, 0x9912CC, 0x000000 )
                    call AddFrameType( "CInfoPanelCargoDetail",        61, 0x991678, 0x000000 )
                    call AddFrameType( "CInfoPanelBuildingDetail",     62, 0x99116C, 0x000000 )
                    call AddFrameType( "CInfoPanelUnitDetail",         63, 0x9915F8, 0x000000 )
                    call AddFrameType( "CSimpleTexture",               64, 0x95CDC4, 0x000000 )
                endif
        elseif PatchVersion == "1.27b" then
                if true then // Generation of Frame Type Table
                    call AddFrameType( "CBackdropFrame",                1, 0xA8B5AC, 0xA8B6A8 )
                    call AddFrameType( "CButtonFrame",                  2, 0xA8BC88, 0xA8BD9C )
                    call AddFrameType( "CChatMode",                     3, 0xABD488, 0x000000 )
                    call AddFrameType( "CCommandButton",                4, 0xABCFF4, 0x000000 )
                    call AddFrameType( "CCursorFrame",                  5, 0xA8DA14, 0xA8DB04 )
                    call AddFrameType( "CEditBox",                      6, 0xA8C62C, 0xA8C744 )
                    call AddFrameType( "CFrame",                        7, 0xA8B0D0, 0xA8B1B8 )
                    call AddFrameType( "CFloatingFrame",                8, 0xA8DB2C, 0xA8DC14 )
                    call AddFrameType( "CGameUI",                       9, 0xAB9D90, 0xAB9E78 )
                    call AddFrameType( "CHeroBarButton",               10, 0xABE768, 0xABE7E0 )
                    call AddFrameType( "CHighlightFrame",              11, 0xA8B744, 0xA8B82C )
                    call AddFrameType( "CLayoutFrame",                 12, 0xA8D4B4, 0x000000 )
                    call AddFrameType( "CMessageFrame",                13, 0xA8B898, 0xA8B980 )
                    call AddFrameType( "CMinimap",                     14, 0xAB0EE4, 0xAB0FD4 )
                    call AddFrameType( "CModelFrame",                  15, 0xA8B454, 0xA8B550 )
                    call AddFrameType( "CPortraitButton",              16, 0xABFBC0, 0xABFCE8 )
                    call AddFrameType( "CScreenFrame",                 17, 0xA8DC3C, 0xA8DD24 )
                    call AddFrameType( "CSimpleButton",                18, 0xA8D304, 0x000000 )
                    call AddFrameType( "CSimpleFontString",            19, 0xA8D760, 0x000000 )
                    call AddFrameType( "CSimpleFrame",                 20, 0xA8D204, 0x000000 )
                    call AddFrameType( "CSimpleGlueFrame",             21, 0xA8D7C4, 0x000000 )
                    call AddFrameType( "CUknown_1",                    22, 0x000000, 0x000000 )
                    call AddFrameType( "CSimpleMessageFrame",          23, 0xA8D88C, 0x000000 )
                    call AddFrameType( "CSlider",                      24, 0xA8BDD8, 0xA8BEF4 )
                    call AddFrameType( "CSpriteFrame",                 25, 0xA8B214, 0xA8B304 )
                    call AddFrameType( "CStatBar",                     26, 0xABCE78, 0x000000 )
                    call AddFrameType( "CTextArea",                    27, 0xA8CF7C, 0xA8D090 )
                    call AddFrameType( "CTextButtonFrame",             28, 0xA8C8CC, 0xA8C9E0 )
                    call AddFrameType( "CTextFrame",                   29, 0xA8B9C0, 0xA8BAD4 )
                    call AddFrameType( "CUberToolTipWar3",             30, 0xABCCC8, 0x000000 )
                    call AddFrameType( "CWorldFrameWar3",              31, 0xABB66C, 0xABB754 )
                    call AddFrameType( "CGlueButtonWar3",              32, 0xAA3D00, 0xAA3E14 )
                    call AddFrameType( "CGlueTextButtonWar3",          33, 0xAA3E3C, 0xAA3F50 )
                    call AddFrameType( "CGlueCheckBoxWar3",            34, 0xAA59C0, 0xAA5AD4 )
                    call AddFrameType( "CGluePopupMenuWar3",           35, 0xAA3F78, 0xAA408C )
                    call AddFrameType( "CGlueEditBoxWar3",             36, 0xAA40B4, 0xAA41CC )
                    call AddFrameType( "CSlashChatBox",                37, 0xAA5238, 0xAA5350 )
                    call AddFrameType( "CTimerTextFrame",              38, 0xAA7E70, 0xAA7F84 )
                    call AddFrameType( "CSimpleStatusBar",             39, 0xA8D41C, 0x000000 )
                    call AddFrameType( "CStatusBar",                   40, 0xA8BB20, 0xA8BC28 )
                    call AddFrameType( "CUpperButtonBar",              41, 0xABC8D8, 0xABC948 )
                    call AddFrameType( "CResourceBar",                 42, 0xAC16A8, 0x000000 )
                    call AddFrameType( "CSimpleConsole",               43, 0xAC05FC, 0x000000 )
                    call AddFrameType( "CPeonBar",                     44, 0xAC0504, 0xAC0578 )
                    call AddFrameType( "CHeroBar",                     45, 0xABE7FC, 0xABE870 )
                    call AddFrameType( "CTimeOfDayIndicator",          46, 0xAC1E58, 0xAC1F48 )
                    call AddFrameType( "CInfoBar",                     47, 0xABF288, 0x000000 )
                    call AddFrameType( "CTimeCover",                   48, 0xAC1D48, 0xAC1E30 )
                    call AddFrameType( "CProgressIndicator",           49, 0xAB8BE8, 0x000000 )
                    call AddFrameType( "CHeroLevelBar",                50, 0xABE924, 0x000000 )
                    call AddFrameType( "CBuildTimeIndicator",          51, 0xABCD94, 0x000000 )
                    call AddFrameType( "CInfoPanelDestructableDetail", 52, 0xABF084, 0x000000 )
                    call AddFrameType( "CInfoPanelItemDetail",         53, 0xABF004, 0x000000 )
                    call AddFrameType( "CInfoPanelIconAlly",           54, 0xABEE90, 0x000000 )
                    call AddFrameType( "CInfoPanelIconHero",           55, 0xABEE1C, 0x000000 )
                    call AddFrameType( "CInfoPanelIconGold",           56, 0xABEDA8, 0x000000 )
                    call AddFrameType( "CInfoPanelIconFood",           57, 0xABED34, 0x000000 )
                    call AddFrameType( "CInfoPanelIconRank",           58, 0xABECC0, 0x000000 )
                    call AddFrameType( "CInfoPanelIconArmor",          59, 0xABEC4C, 0x000000 )
                    call AddFrameType( "CInfoPanelIconDamage",         60, 0xABEBD8, 0x000000 )
                    call AddFrameType( "CInfoPanelCargoDetail",        61, 0xABEF84, 0x000000 )
                    call AddFrameType( "CInfoPanelBuildingDetail",     62, 0xABEA78, 0x000000 )
                    call AddFrameType( "CInfoPanelUnitDetail",         63, 0xABEF04, 0x000000 )
                    call AddFrameType( "CSimpleTexture",               64, 0xA8D724, 0x000000 )
                endif
        elseif PatchVersion == "1.28f" then
                if true then // Generation of Frame Type Table
                    call AddFrameType( "CBackdropFrame",                1, 0xA7AFBC, 0xA7B0B8 )
                    call AddFrameType( "CButtonFrame",                  2, 0xA7B698, 0xA7B7AC )
                    call AddFrameType( "CChatMode",                     3, 0xAADE54, 0x000000 )
                    call AddFrameType( "CCommandButton",                4, 0xAAD9B8, 0x000000 )
                    call AddFrameType( "CCursorFrame",                  5, 0xA7D42C, 0xA7D51C )
                    call AddFrameType( "CEditBox",                      6, 0xA7C03C, 0xA7C154 )
                    call AddFrameType( "CFrame",                        7, 0xA7AAE0, 0xA7ABC8 )
                    call AddFrameType( "CFloatingFrame",                8, 0xA7D544, 0xA7D62C )
                    call AddFrameType( "CGameUI",                       9, 0xAAA730, 0xAAA818 )
                    call AddFrameType( "CHeroBarButton",               10, 0xAAF130, 0xAAF1A8 )
                    call AddFrameType( "CHighlightFrame",              11, 0xA7B154, 0xA7B23C )
                    call AddFrameType( "CLayoutFrame",                 12, 0xA7CEC4, 0x000000 )
                    call AddFrameType( "CMessageFrame",                13, 0xA7B2A8, 0xA7B390 )
                    call AddFrameType( "CMinimap",                     14, 0xAB0704, 0xAB07F0 )
                    call AddFrameType( "CModelFrame",                  15, 0xA7AE64, 0xA7AF60 )
                    call AddFrameType( "CPortraitButton",              16, 0xAB05B4, 0xAB06DC )
                    call AddFrameType( "CScreenFrame",                 17, 0xA7D654, 0xA7D73C )
                    call AddFrameType( "CSimpleButton",                18, 0xA7CD14, 0x000000 )
                    call AddFrameType( "CSimpleFontString",            19, 0xA7D178, 0x000000 )
                    call AddFrameType( "CSimpleFrame",                 20, 0xA7CC14, 0x000000 )
                    call AddFrameType( "CSimpleGlueFrame",             21, 0xA7D1DC, 0x000000 )
                    call AddFrameType( "CUknown_1",                    22, 0x000000, 0x000000 )
                    call AddFrameType( "CSimpleMessageFrame",          23, 0xA7D2A8, 0x000000 )
                    call AddFrameType( "CSlider",                      24, 0xA7B7E8, 0xA7B904 )
                    call AddFrameType( "CSpriteFrame",                 25, 0xA7AC24, 0xA7AD14 )
                    call AddFrameType( "CStatBar",                     26, 0xAAD83C, 0x000000 )
                    call AddFrameType( "CTextArea",                    27, 0xA7C98C, 0xA7CAA0 )
                    call AddFrameType( "CTextButtonFrame",             28, 0xA7C2DC, 0xA7C3F0 )
                    call AddFrameType( "CTextFrame",                   29, 0xA7B3D0, 0xA7B4E4 )
                    call AddFrameType( "CUberToolTipWar3",             30, 0xAAD684, 0x000000 )
                    call AddFrameType( "CWorldFrameWar3",              31, 0xAAC008, 0xAAC0F0 )
                    call AddFrameType( "CGlueButtonWar3",              32, 0xA93B68, 0xA93C7C )
                    call AddFrameType( "CGlueTextButtonWar3",          33, 0xA93CA4, 0xA93DB8 )
                    call AddFrameType( "CGlueCheckBoxWar3",            34, 0xA95844, 0xA95958 )
                    call AddFrameType( "CGluePopupMenuWar3",           35, 0xA93DE0, 0xA93EF4 )
                    call AddFrameType( "CGlueEditBoxWar3",             36, 0xA93F1C, 0xA94034 )
                    call AddFrameType( "CSlashChatBox",                37, 0xA950A0, 0xA951B8 )
                    call AddFrameType( "CTimerTextFrame",              38, 0xA97D38, 0xA97E4C )
                    call AddFrameType( "CSimpleStatusBar",             39, 0xA7CE2C, 0x000000 )
                    call AddFrameType( "CStatusBar",                   40, 0xA7B530, 0xA7B638 )
                    call AddFrameType( "CUpperButtonBar",              41, 0xAAD28C, 0xAAD2FC )
                    call AddFrameType( "CResourceBar",                 42, 0xAB20D4, 0x000000 )
                    call AddFrameType( "CSimpleConsole",               43, 0xAB1008, 0x000000 )
                    call AddFrameType( "CPeonBar",                     44, 0xAB0F08, 0xAB0F7C )
                    call AddFrameType( "CHeroBar",                     45, 0xAAF1C4, 0xAAF238 )
                    call AddFrameType( "CTimeOfDayIndicator",          46, 0xAB2890, 0xAB2980 )
                    call AddFrameType( "CInfoBar",                     47, 0xAAFC58, 0x000000 )
                    call AddFrameType( "CTimeCover",                   48, 0xAB2780, 0xAB2868 )
                    call AddFrameType( "CProgressIndicator",           49, 0xAA950C, 0x000000 )
                    call AddFrameType( "CHeroLevelBar",                50, 0xAAF2F0, 0x000000 )
                    call AddFrameType( "CBuildTimeIndicator",          51, 0xAAD750, 0x000000 )
                    call AddFrameType( "CInfoPanelDestructableDetail", 52, 0xAAFA54, 0x000000 )
                    call AddFrameType( "CInfoPanelItemDetail",         53, 0xAAF9D4, 0x000000 )
                    call AddFrameType( "CInfoPanelIconAlly",           54, 0xAAF860, 0x000000 )
                    call AddFrameType( "CInfoPanelIconHero",           55, 0xAAF7EC, 0x000000 )
                    call AddFrameType( "CInfoPanelIconGold",           56, 0xAAF778, 0x000000 )
                    call AddFrameType( "CInfoPanelIconFood",           57, 0xAAF704, 0x000000 )
                    call AddFrameType( "CInfoPanelIconRank",           58, 0xAAF690, 0x000000 )
                    call AddFrameType( "CInfoPanelIconArmor",          59, 0xAAF61C, 0x000000 )
                    call AddFrameType( "CInfoPanelIconDamage",         60, 0xAAF5A8, 0x000000 )
                    call AddFrameType( "CInfoPanelCargoDetail",        61, 0xAAF954, 0x000000 )
                    call AddFrameType( "CInfoPanelBuildingDetail",     62, 0xAAF448, 0x000000 )
                    call AddFrameType( "CInfoPanelUnitDetail",         63, 0xAAF8D4, 0x000000 )
                    call AddFrameType( "CSimpleTexture",               64, 0xA7D13C, 0x000000 )
                endif
            endif
        endif
    endfunction
endlibrary

library APIMemoryWC3GameUI
    globals
        integer pGameUI         = 0
        integer pWorldFrameWar3 = 0
    endglobals

    function GetGameUI takes integer bInit, integer bRelease returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CGameUI" ), StringHash( "GetInstance" ) )

        if addr != 0 then
            return fast_call_2( addr, bInit, bRelease )
        endif

        return 0
    endfunction

    function GetRootFrame takes nothing returns integer
        if pGameUI != 0 then
            return pGameUI + 0xB4 //180
        endif

        return 0
    endfunction

    // Frame Game API Engine
    function GetUIWorldFrameWar3 takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x3BC ) // if ReadRealMemory( GetUIWorldFrameWar3 + 0x1AC ) == 9 ???
        endif

        return 0
    endfunction

    function GetUIMinimap takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x3C0 )
        endif

        return 0
    endfunction

    function GetUIInfoBar takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x3C4 )
        endif

        return 0
    endfunction

    function GetUICommandBar takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x3C8 )
        endif

        return 0
    endfunction

    function GetUIResourceBarFrame takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x3CC )
        endif

        return 0
    endfunction

    function GetUIUpperButtonBarFrame takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x3D0 )
        endif

        return 0
    endfunction

    function GetUIUnknown1 takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x3D4 ) // ?
        endif

        return 0
    endfunction

    function GetUIClickableBlock takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x3D8 )
        endif

        return 0
    endfunction

    function GetUIHeroBar takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x3DC )
        endif

        return 0
    endfunction

    function GetUIPeonBar takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x3E0 )
        endif

        return 0
    endfunction

    function GetUIMessage takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x3E4 )
        endif

        return 0
    endfunction

    function GetUIUnitMessage takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x3E8 )
        endif

        return 0
    endfunction

    function GetUIChatMessage takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x3EC )
        endif

        return 0
    endfunction

    function GetUITopMessage takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x3F0 )
        endif

        return 0
    endfunction

    function GetUIPortrait takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x3F4 )
        endif

        return 0
    endfunction

    function GetUITimeOfDayIndicator takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x3F8 )
        endif

        return 0
    endfunction

    function GetUIChatEditBar takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x3FC )
        endif

        return 0
    endfunction

    function GetUICinematicPanel takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x400 )
        endif

        return 0
    endfunction

    function GetUIUnknown2 takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x404 ) // ?
        endif

        return 0
    endfunction

    function GetUIMinimapButton1 takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x408 )
        endif

        return 0
    endfunction

    function GetUIMinimapButton2 takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x40C )
        endif

        return 0
    endfunction

    function GetUIMinimapButton3 takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x410 )
        endif

        return 0
    endfunction

    function GetUIMinimapButton4 takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x414 )
        endif

        return 0
    endfunction

    function GetUIMinimapButton5 takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x418 )
        endif

        return 0
    endfunction

    function GetUIFrameB takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x41C )
        endif

        return 0
    endfunction

    function GetUIMouseBorders takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x420 )
        endif

        return 0
    endfunction

    function GetUIFrameA takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x424 )
        endif

        return 0
    endfunction

    function GetUISimpleConsole takes nothing returns integer
        if pGameUI != 0 then
            return ReadRealMemory( pGameUI + 0x428 )
        endif

        return 0
    endfunction

    function GetPanelButton takes integer pFrame, integer row, integer column returns integer
        if pFrame > 0 then
            return ReadRealMemory( ReadRealMemory( 0x10 * row + ReadRealMemory( pFrame + 0x154 ) + 0x8 ) + 0x4 * column )
        endif

        return 0
    endfunction

    function GetMinimapButton takes integer id returns integer
        local integer pMiniMap = GetUIMinimap( )

        if pMiniMap > 0 then
            if id >= 0 and id <= 4 then 
                return ReadRealMemory( pMiniMap + id * 4 )
            endif
        endif

        return 0
    endfunction

    function GetUpperButtonBarButton takes integer id returns integer
        local integer pOff              = 0
        local integer pUpperButtonBar   = GetUIUpperButtonBarFrame( )

        if pUpperButtonBar > 0 then
            if id == 0 then
                set pOff = 0x138
            elseif id == 1 then
                set pOff = 0x130
            elseif id == 2 then
                set pOff = 0x134
            elseif id == 3 then
                set pOff = 0x160
            endif

            if pOff > 0 then
                return ReadRealMemory( pUpperButtonBar + pOff )
            endif
        endif

        return 0
    endfunction

    function GetSkillBarButtonXY takes integer row, integer column returns integer
        local integer pCommandBar = GetUICommandBar( )

        if pCommandBar > 0 then
            if row >= 0 and row <= 2 and column >= 0 and column <= 3 then
                return GetPanelButton( pCommandBar, row, column )
            endif
        endif

        return 0
    endfunction
	
    function GetSkillBarButton takes integer id returns integer
        local integer pUIBar = GetUICommandBar( )
        local integer pSkillBar = 0

        if pUIBar > 0 then
            if id >= 0 and id <= 11 then
                set pSkillBar = ReadRealMemory( pUIBar + 0x154 )

                if pSkillBar > 0 then
                    return ReadRealMemory( ReadRealMemory( pSkillBar + 0x8 ) ) + id * 0x1C0
                endif
            endif
        endif

        return 0
    endfunction

    function GetItemBarButton takes integer id returns integer
        local integer pInfoBar = GetUIInfoBar( )
        local integer pItemBar = 0

        if pInfoBar > 0 then
            if id >= 0 and id <= 5 then
                set pItemBar = ReadRealMemory( pInfoBar + 0x148 )

                if pItemBar > 0 then
                    //return ReadRealMemory( ReadRealMemory( pItemBar + 0x130 ) + id * 0x8 + 0x4 )
                    return ReadRealMemory( ReadRealMemory( pItemBar + 0x130 ) + 0x4 ) + id * 0x1C0
                endif
            endif
        endif

        return 0
    endfunction
    
    function GetCommandBarButton takes integer id returns integer
        if id >= 0 and id <= 11 then
            return GetSkillBarButton( id )
    elseif id >= 12 and id <= 17 then
            return GetSkillBarButton( id - 12 )
        endif

        return 0
    endfunction

    function GetHeroBarButton takes integer id returns integer
        local integer pHeroBar = GetUIHeroBar( )

        if pHeroBar > 0 then
            if id >= 0 and id <= 6 then
                return GetPanelButton( pHeroBar, id, 0 )
            endif
        endif

        return 0
    endfunction
    
    function GetHeroBarHealthBar takes integer id returns integer
        local integer pHeroBar = GetHeroBarButton( id )
        
        if pHeroBar > 0 then
            return ReadRealMemory( pHeroBar + 0x1CC )
        endif

        return 0
    endfunction

    function GetHeroBarManaBar takes integer id returns integer
        local integer pHeroBar = GetHeroBarButton( id )
        
        if pHeroBar > 0 then
            return ReadRealMemory( pHeroBar + 0x1D0 )
        endif

        return 0
    endfunction

    function UpdateGameUI takes nothing returns nothing
        local integer addr = LoadInteger( MemHackTable, StringHash( "CGameUI" ), StringHash( "UpdateUI" ) )

        if addr != 0 then
            call this_call_1( addr, 0 )
        endif
    endfunction

    function LoadImageTexture takes string texturepath, integer flag1, integer flag2 returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CGameUI" ), StringHash( "LoadImage" ) )
        local integer arg  = LoadInteger( MemHackTable, StringHash( "PointerArray" ), 0 )

        if addr != 0 and arg != 0 and texturepath != "" then
            call WriteRealMemory( arg + 0x0, 0 )
            call WriteRealMemory( arg + 0x4, 0 )
            return fast_call_3( addr, GetStringAddress( texturepath ), arg + 0x0, arg + 0x4 )
        endif

        return 0
    endfunction

    function UnloadImageTexture takes integer pTexture returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CGameUI" ), StringHash( "UnloadImage" ) )

        if addr != 0 and pTexture != 0 then
            return this_call_1( addr, pTexture )
        endif

        return 0
    endfunction
    
    function SetWar3MapMap takes string minimap returns integer
        local integer pMiniMap      = GetUIMinimap( )
        local integer pTexture      = 0
        local integer pOldTexture   = 0

        if pMiniMap != 0 and minimap != "" then
          set pTexture = LoadImageTexture( minimap, 0, 0 )

            if pTexture != 0 then
                set pOldTexture = ReadRealMemory( pMiniMap + 0x17C ) // if 1.29+ then 0x188

                if pOldTexture != 0 then
                    call WriteRealMemory( pMiniMap + 0x17C, pTexture )
                    return UnloadImageTexture( pOldTexture )
                else
                    return UnloadImageTexture( pTexture )
                endif
            endif
        endif

        return 0
    endfunction

    function Init_APIMemoryGameUI takes nothing returns nothing
        if PatchVersion != "" then
           if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CGameUI" ), StringHash( "GetInstance" ), pGameDLL + 0x301250 )
                call SaveInteger( MemHackTable, StringHash( "CGameUI" ), StringHash( "UpdateUI" ),    pGameDLL + 0x333240 )
                call SaveInteger( MemHackTable, StringHash( "CGameUI" ), StringHash( "LoadImage" ),   pGameDLL + 0x7283A0 )
                call SaveInteger( MemHackTable, StringHash( "CGameUI" ), StringHash( "UnloadImage" ), pGameDLL + 0x4DECB0 )
                set pWorldFrameWar3           = pGameDLL + 0x9536A8
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CGameUI" ), StringHash( "GetInstance" ), pGameDLL + 0x300710 )
                call SaveInteger( MemHackTable, StringHash( "CGameUI" ), StringHash( "UpdateUI" ),    pGameDLL + 0x332700 )
                call SaveInteger( MemHackTable, StringHash( "CGameUI" ), StringHash( "LoadImage" ),   pGameDLL + 0x727C00 )
                call SaveInteger( MemHackTable, StringHash( "CGameUI" ), StringHash( "UnloadImage" ), pGameDLL + 0x4DE1B0 )
                set pWorldFrameWar3           = pGameDLL + 0x941550
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CGameUI" ), StringHash( "GetInstance" ), pGameDLL + 0x34F3A0 )
                call SaveInteger( MemHackTable, StringHash( "CGameUI" ), StringHash( "UpdateUI" ),    pGameDLL + 0x3599F0 )
                call SaveInteger( MemHackTable, StringHash( "CGameUI" ), StringHash( "LoadImage" ),   pGameDLL + 0x6FEA00 )
                call SaveInteger( MemHackTable, StringHash( "CGameUI" ), StringHash( "UnloadImage" ), pGameDLL + 0x197AB0 )
                set pWorldFrameWar3           = pGameDLL + 0x98DCD0
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CGameUI" ), StringHash( "GetInstance" ), pGameDLL + 0x36CB20 )
                call SaveInteger( MemHackTable, StringHash( "CGameUI" ), StringHash( "UpdateUI" ),    pGameDLL + 0x377190 )
                call SaveInteger( MemHackTable, StringHash( "CGameUI" ), StringHash( "LoadImage" ),   pGameDLL + 0x71C150 )
                call SaveInteger( MemHackTable, StringHash( "CGameUI" ), StringHash( "UnloadImage" ), pGameDLL + 0x1B57E0 )
                set pWorldFrameWar3           = pGameDLL + 0xABB66C
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CGameUI" ), StringHash( "GetInstance" ), pGameDLL + 0x3A0B70 )
                call SaveInteger( MemHackTable, StringHash( "CGameUI" ), StringHash( "UpdateUI" ),    pGameDLL + 0x3AB2A0 )
                call SaveInteger( MemHackTable, StringHash( "CGameUI" ), StringHash( "LoadImage" ),   pGameDLL + 0x750320 )
                call SaveInteger( MemHackTable, StringHash( "CGameUI" ), StringHash( "UnloadImage" ), pGameDLL + 0x1E8060 )
                set pWorldFrameWar3           = pGameDLL + 0xAAC008
            endif

            set pGameUI = GetGameUI( 0, 0 )
        endif
    endfunction
endlibrary

library APIMemoryWC3GameUIButton
    function IsCommandButton takes integer pButton returns boolean
        return GetFrameTypeName( pButton ) == "CCommandButton"
    endfunction

    function GetButtonData takes integer pCommandButton returns integer
        if IsCommandButton( pCommandButton ) then
            return ReadRealMemory( pCommandButton + 0x190 )
        endif

        return 0
    endfunction

    function GetButtonGoldCost takes integer pCommandButton returns integer
        local integer pButton = GetButtonData( pCommandButton )

        if pButton > 0 then
            return ReadRealMemory( pButton + 0x58C )
        endif

        return -1
    endfunction

    function GetButtonLumberCost takes integer pCommandButton returns integer
        local integer pButton = GetButtonData( pCommandButton )

        if pButton > 0 then
            return ReadRealMemory( pButton + 0x590 )
        endif

        return -1
    endfunction

    function GetButtonManaCost takes integer pCommandButton returns integer
        local integer pButton = GetButtonData( pCommandButton )

        if pButton > 0 then
            return ReadRealMemory( pButton + 0x594 )
        endif

        return -1
    endfunction

    function GetButtonCooldownOld takes integer pCommandButton returns real
        local integer pAbil     = 0
        local integer pAbilId   = 0
        local integer pOrderId  = 0
        local integer goldcost  = 0
        local integer pAbilVal2 = 0
        local integer pButton   = 0
        local real prAbilVal1   = 0.
        local real prAbilVal2   = 0.

        if IsCommandButton( pCommandButton ) then
            set pButton = ReadRealMemory( pCommandButton + 0x190 )

            if pButton > 0 then
                set pAbil    = ReadRealMemory( pButton + 0x6D4 )
                set pAbilId  = ReadRealMemory( pButton + 0x4   )
                set pOrderId = ReadRealMemory( pButton + 0x8   )
                set goldcost = ReadRealMemory( pButton + 0x58C )

                //call DisplayTextToPlayer( GetLocalPlayer( ), 0, 0, "pButton = " + IntToHex( pButton ) )
                //call DisplayTextToPlayer( GetLocalPlayer( ), 0, 0, "pButton + 0x6D4 = " + IntToHex( pAbil ) )

                if pAbil != 0 and pAbilId != 'AHer' and pAbilId != 'Amai' and pAbilId != 'Asei' and pAbilId != 'Asel' then //  and goldcost == 0
                    set pAbil = ReadRealMemory( pAbil + 0xDC )
                    //call DisplayTextToPlayer( GetLocalPlayer( ), 0, 0, "pAbil + 0xDC = " + IntToHex( pAbil ) )

                    if pAbil > 0 then
                        set pAbilVal2 = ReadRealMemory( pAbil + 0x0C )
                        //call DisplayTextToPlayer( GetLocalPlayer( ), 0, 0, "ReadRealMemory( pAbil + 0x0C ) = " + IntToHex( pAbilVal2 ) )

                        if pAbilVal2 > 0 then
                            set prAbilVal1 = GetRealFromMemory( ReadRealMemory( pAbil + 0x04 ) )
                            set prAbilVal2 = GetRealFromMemory( ReadRealMemory( pAbilVal2 + 0x40 ) )
                            
                            //call DisplayTextToPlayer( GetLocalPlayer( ), 0, 0, "prAbilVal1 = " + R2S( pAbilVal2 ) )
                            //call DisplayTextToPlayer( GetLocalPlayer( ), 0, 0, "prAbilVal2 = " + R2S( pAbilVal2 ) )
                            return prAbilVal1 - prAbilVal2
                        endif
                    endif
                endif
            endif
        endif

        return 0.
    endfunction

    function GetButtonCooldown takes integer pCommandButton, boolean addcheck returns real
        local integer i           = 0
        local integer pAbil       = 0
        local integer pAbilId     = 0
        local integer flag        = 0
        local integer pOrderId    = 0
        local integer pButtonData = 0
        local integer pTimer      = 0
        local integer pObj        = 0
        local integer arg         = LoadInteger( MemHackTable, StringHash( "PointerArray" ), 0 )

        if IsCommandButton( pCommandButton ) then
            set pButtonData = ReadRealMemory( pCommandButton + 0x190 )

            if pButtonData != 0 then
                set pOrderId = ReadRealMemory( pButtonData + 0x8   )
                set flag     = ReadRealMemory( pButtonData + 0x10  )
                set pAbil    = ReadRealMemory( pButtonData + 0x6D4 )

                if pAbil != 0 then
                     set pAbilId  = ReadRealMemory( pAbil + 0x34 )

                    if pAbilId == 0 or pAbilId == 'AHer' or pAbilId == 'Apit' or pAbilId == 'Asid' or pAbilId == 'Asud' then
                        return 0.
                elseif pAbilId == 'Amai' or pAbilId == 'Asei' or pAbilId == 'Asel' then
                        loop
                            exitwhen i > 12
                            set pObj = ReadRealMemory( pAbil + 0xCC + i * 0x4 )

                            if pObj == pOrderId then
                                // to check for charges -> ReadRealFloat( ReadRealMemory( pAbil + 0x100 + i * 4 ) + 0xC )

                                if ReadRealFloat( pAbil + 0x1C4 + i * 0x1C + 0xC ) != .0 then
                                    set pTimer = pAbil + 0x1C4 + i * 0x1C
                                else
                                    set pTimer = pAbil + 0x318 + i * 0x1C
                                endif

                                if pTimer != 0 then
                                    call this_call_2( ReadRealMemory( ReadRealMemory( pTimer ) + 0x18 ), pTimer, arg + 0x4 )
                                    return ReadRealFloat( arg + 0x4 )
                                endif
                                exitwhen true
                            endif
                            set i = i + 1
                        endloop
                    else
                        if addcheck and flag == 0x2000401 then
                            return 0.
                        endif

                        set flag = ReadRealMemory( pAbil + 0x20 )

                        if BitwiseAnd( flag, 0x200 ) != 0 and BitwiseAnd( flag, 0x400 ) == 0 then
                            set pTimer = pAbil + 0xD0

                            if pTimer != 0 then
                                call this_call_2( ReadRealMemory( ReadRealMemory( pTimer ) + 0x18 ), pTimer, arg + 0x4 )
                                return ReadRealFloat( arg + 0x4 )
                            endif
                        endif
                    endif
                endif
            endif
        endif

        return 0.
    endfunction
    
    function IsButtonOnCooldown takes integer pCommandButton returns boolean
        return GetButtonCooldown( pCommandButton, true ) > 0.
    endfunction

    function Init_APIMemoryGameUIButton takes nothing returns nothing
        
    endfunction
endlibrary

library APIMemoryWC3GameWindow
    // Window API Engine
    function GetWindowWidth takes nothing returns real
        local integer addr = LoadInteger( MemHackTable, StringHash( "GameWindowAPI" ), StringHash( "Width" ) )
    
        if addr != 0 then
            return ReadRealFloat( addr )
        endif

        return 0.
    endfunction

    function GetWindowHeight takes nothing returns real
        local integer addr = LoadInteger( MemHackTable, StringHash( "GameWindowAPI" ), StringHash( "Height" ) )

        if addr != 0 then
            return ReadRealFloat( addr )
        endif

        return 0.
    endfunction
    
    function GetWindowCenterX takes nothing returns real
        return GetWindowX( LoadInteger( MemHackTable, StringHash( "GameWindowAPI" ), StringHash( "Window" ) ) ) + GetWindowWidth( ) * 0.5
    endfunction

    function GetWindowCenterY takes nothing returns real
        return GetWindowY( LoadInteger( MemHackTable, StringHash( "GameWindowAPI" ), StringHash( "Window" ) ) ) + GetWindowHeight( ) * 0.5
    endfunction

    function GetWarcraftWindow takes nothing returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "GameWindowAPI" ), StringHash( "GetWindow" ) )
        local integer hwnd = 0

        if addr != 0 then
            set hwnd = this_call_1( addr, 0 )
        else
            set hwnd = FindWindow( "Warcraft III", "Warcraft III" )
        endif

        return hwnd
    endfunction
    
    function FromPixelX takes integer i returns real
        return i * 0.8 / GetWindowWidth( )
    endfunction

    function FromPixelY takes integer i returns real
        return i * 0.6 / GetWindowHeight( )
    endfunction
    //===========================================

    function Init_APIMemoryGameWindow takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "GameWindowAPI" ), StringHash( "Width" ),     pGameDLL + 0xAF577C )
                call SaveInteger( MemHackTable, StringHash( "GameWindowAPI" ), StringHash( "Height" ),    pGameDLL + 0xAF5778 )
                call SaveInteger( MemHackTable, StringHash( "GameWindowAPI" ), StringHash( "GetWindow" ), pGameDLL + 0x6BB510 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "GameWindowAPI" ), StringHash( "Width" ),     pGameDLL + 0xADE91C )
                call SaveInteger( MemHackTable, StringHash( "GameWindowAPI" ), StringHash( "Height" ),    pGameDLL + 0xADE918 )
                call SaveInteger( MemHackTable, StringHash( "GameWindowAPI" ), StringHash( "GetWindow" ), pGameDLL + 0x6BAD70 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "GameWindowAPI" ), StringHash( "Width" ),     pGameDLL + 0xBBA22C )
                call SaveInteger( MemHackTable, StringHash( "GameWindowAPI" ), StringHash( "Height" ),    pGameDLL + 0xBBA228 )
                call SaveInteger( MemHackTable, StringHash( "GameWindowAPI" ), StringHash( "GetWindow" ), pGameDLL + 0x14D670 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "GameWindowAPI" ), StringHash( "Width" ),     pGameDLL + 0xD47CC4 )
                call SaveInteger( MemHackTable, StringHash( "GameWindowAPI" ), StringHash( "Height" ),    pGameDLL + 0xD47CC0 )
                call SaveInteger( MemHackTable, StringHash( "GameWindowAPI" ), StringHash( "GetWindow" ), pGameDLL + 0x08B0A0 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "GameWindowAPI" ), StringHash( "Width" ),     pGameDLL + 0xD0FAB4 )
                call SaveInteger( MemHackTable, StringHash( "GameWindowAPI" ), StringHash( "Height" ),    pGameDLL + 0xD0FAB0 )
                call SaveInteger( MemHackTable, StringHash( "GameWindowAPI" ), StringHash( "GetWindow" ), pGameDLL + 0x0B49B0 )
            endif

            call SaveInteger( MemHackTable, StringHash( "GameWindowAPI" ), StringHash( "Window" ), GetWarcraftWindow( ) )
        endif
    endfunction
endlibrary

library MemoryHackCFrameAPI
    function CreateCFrameByTagNameEx takes string baseframe, integer parent, integer unk1, integer createContext, integer priority returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CFrame" ), StringHash( "CreateByTagName" ) )

        if addr != 0 and baseframe != "" then
            return fast_call_5( addr, GetStringAddress( baseframe ), parent, unk1, createContext, priority )
        endif

        return 0
    endfunction

    function CreateCFrameByTagName takes string baseframe, integer parent, integer id returns integer
        return CreateCFrameByTagNameEx( baseframe, parent, 0, 0, id )
    endfunction

    function GetCFrameByName takes string name, integer id returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CFrame" ), StringHash( "GetByName" ) )

        if addr != 0 and name != "" then
            return fast_call_2( addr, GetStringAddress( name ), id )
        endif

        return 0
    endfunction

    function SetStringHashNodeListSize takes integer size returns boolean
        local integer addr1 = LoadInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "GrowStringHashNode" ) )
        local integer addr2 = LoadInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "StringManager" ) )

        if addr1 != 0 and addr2 != 0 then
            if ReadRealMemory( addr2 + 0x14 ) < size then // if 1.29+ + 0x18
                call this_call_2( addr1, addr2, size )
            endif

            return true
        endif

        return false
    endfunction
    
    function SetBaseFrameHashNodeListSize takes integer size returns boolean
        local integer addr1 = LoadInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "GrowFrameHashNode" ) )
        local integer addr2 = LoadInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "FDFHashList" ) )

        if addr1 != 0 and addr2 != 0 then
            if ReadRealMemory( addr2 + 0x14 ) < size then // if 1.29+ + 0x18
                call this_call_2( addr1, addr2, size )
            endif

            return true
        endif

        return false
    endfunction
    
    function LoadTOCFile takes string filename returns integer
        local integer addr1 = LoadInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "ReadTOCFile" ) )
        local integer addr2 = LoadInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "DefaultCStatus" ) )
        local integer addr3 = LoadInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "StringManager" ) )
        local integer addr4 = LoadInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "FDFHashList" ) )
        local integer retval = 0

        if addr1 != 0 and addr2 != 0 and SetStringHashNodeListSize( 0xFFFF ) and SetBaseFrameHashNodeListSize( 0xFFFF ) then
            set retval = fast_call_4( addr1, GetStringAddress( filename ), addr3, addr4, addr2 )
            //call ReallocateCallMemory( ) // no longer needed, now also causes crash, as the data integrity even after TOC call is fine.
        endif

        return retval
    endfunction

    function Init_MemHackCFrameAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CFrame" ), StringHash( "CreateByTagName" ),       pGameDLL + 0x5C9D00 )
                call SaveInteger( MemHackTable, StringHash( "CFrame" ), StringHash( "GetByName" ),             pGameDLL + 0x5FB110 )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "DefaultCStatus" ),     pGameDLL + 0xAA2824 )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "StringManager" ),      pGameDLL + 0xAE4074 )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "FDFHashList" ),        pGameDLL + 0xAE40C4 )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "GrowStringHashNode" ), pGameDLL + 0x5CB150 )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "GrowFrameHashNode" ),  pGameDLL + 0x5D5DF0 )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "ReadTOCFile" ),        pGameDLL + 0x5D9580 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CFrame" ), StringHash( "CreateByTagName" ),       pGameDLL + 0x5C9560 )
                call SaveInteger( MemHackTable, StringHash( "CFrame" ), StringHash( "GetByName" ),             pGameDLL + 0x5FA970 )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "DefaultCStatus" ),     pGameDLL + 0xA8C804 )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "StringManager" ),      pGameDLL + 0xACD214 )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "FDFHashList" ),        pGameDLL + 0xACD264 )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "GrowStringHashNode" ), pGameDLL + 0x5CA9B0 )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "GrowFrameHashNode" ),  pGameDLL + 0x5D5650 )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "ReadTOCFile" ),        pGameDLL + 0x5D8DE0 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CFrame" ), StringHash( "CreateByTagName" ),       pGameDLL + 0x0909C0 )
                call SaveInteger( MemHackTable, StringHash( "CFrame" ), StringHash( "GetByName" ),             pGameDLL + 0x09EF40 )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "DefaultCStatus" ),     pGameDLL + 0xB662CC )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "StringManager" ),      pGameDLL + 0xBB9CAC )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "FDFHashList" ),        pGameDLL + 0xBB9CFC )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "GrowStringHashNode" ), pGameDLL + 0x067560 )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "GrowFrameHashNode" ),  pGameDLL + 0x066ED0 )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "ReadTOCFile" ),        pGameDLL + 0x066590 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CFrame" ), StringHash( "CreateByTagName" ),       pGameDLL + 0x0E4740 )
                call SaveInteger( MemHackTable, StringHash( "CFrame" ), StringHash( "GetByName" ),             pGameDLL + 0x0F2CA0 )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "DefaultCStatus" ),     pGameDLL + 0xCE3A4C )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "StringManager" ),      pGameDLL + 0xD47744 )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "FDFHashList" ),        pGameDLL + 0xD47794 )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "GrowStringHashNode" ), pGameDLL + 0x0BB550 )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "GrowFrameHashNode" ),  pGameDLL + 0x0BAEC0 )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "ReadTOCFile" ),        pGameDLL + 0x0BA580 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CFrame" ), StringHash( "CreateByTagName" ),       pGameDLL + 0x112D90 )
                call SaveInteger( MemHackTable, StringHash( "CFrame" ), StringHash( "GetByName" ),             pGameDLL + 0x1212F0 )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "DefaultCStatus" ),     pGameDLL + 0xCB1A94 )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "StringManager" ),      pGameDLL + 0xD0F524 )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "FDFHashList" ),        pGameDLL + 0xD0F574 )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "GrowStringHashNode" ), pGameDLL + 0x0E9D40 )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "GrowFrameHashNode" ),  pGameDLL + 0x0E96B0 )
                call SaveInteger( MemHackTable, StringHash( "CFrameAPI" ), StringHash( "ReadTOCFile" ),        pGameDLL + 0x0E8D70 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackCLayerAPI
    function FindCLayerUnderCursorEx takes integer pActiveLayer, integer pMouseEvent returns integer
        local integer addr  = LoadInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "FindUnderCursor" ) )
        local integer pData = 0
        local integer value = 0

        if addr != 0 and pActiveLayer != 0 and pMouseEvent != 0 then
            set pData = ReadRealMemory( pActiveLayer )

            if pData != 0 then
                set pData = this_call_2( addr, pData, pMouseEvent )

                if pData != 0 then
                    if ReadRealMemory( pData ) != pWorldFrameWar3 then
                        return pData
                    endif
                endif
            endif
        endif

        return 0
    endfunction

    function FindCLayerUnderCursor takes nothing returns integer
        return FindCLayerUnderCursorEx( LoadInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "ActiveFrame" ) ), LoadInteger( MemHackTable, StringHash( "CMouse" ), StringHash( "Event" ) ) )
    endfunction
    
    function SetCLayerOwner takes integer pFrame, integer pParentFrame returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "SetOwner" ) )

        if addr != 0 and pFrame != 0 and pParentFrame != 0 then
            return this_call_4( addr, pFrame, pParentFrame, 1, 0 )
        endif

        return 0
    endfunction

    function HideCLayer takes integer pFrame returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "Hide" ) )

        if addr != 0 and pFrame != 0 then
            return this_call_1( addr, pFrame )
        endif

        return 0
    endfunction

    function ShowCLayer takes integer pFrame returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "Show" ) )

        if addr != 0 and pFrame != 0 then
            return this_call_1( addr, pFrame )
        endif

        return 0
    endfunction

    function SetCLayerVisibility takes integer pFrame, boolean flag returns boolean
        if flag then
            return I2B( ShowCLayer( pFrame ) )
        else
            return I2B( HideCLayer( pFrame ) )
        endif

        return false
    endfunction

    function IsCLayerHidden takes integer pFrame returns boolean
        if pFrame != 0 then
            return IsFlagBitSet( ReadRealMemory( pFrame + 0xB0 ), 0x1 )
        endif

        return false
    endfunction

    function IsCLayerVisible takes integer pFrame returns boolean
        return not IsCLayerHidden( pFrame )
    endfunction

    function SetCLayerPriority takes integer pFrame, integer priority returns boolean
        if pFrame != 0 then
            call HideCLayer( pFrame )
            call WriteRealMemory( pFrame + 0xA8, priority )
            return I2B( ShowCLayer( pFrame ) )
        endif

        return false
    endfunction

    function SetCLayerAlpha takes integer pFrame, integer alpha returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "SetAlpha" ) )
        local integer fid  = 0

        if addr != 0 and pFrame != 0 then
            set fid = GetFrameType( pFrame )

            if fid != 0 and fid != 6 then
                return this_call_3( addr, pFrame, alpha, 0 )
            endif
        endif

        return 0
    endfunction

    function SetCLayerFont takes integer pFrame, string filename, real height, integer flag returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "SetFont" ) )
        local integer fid  = 0

        if addr != 0 and pFrame != 0 then
            set fid = GetFrameType( pFrame )

            if fid != 6 and fid != 19 and fid != 23 then
                if not IsFrameLayoutByType( pFrame, fid ) then
                    return this_call_4( addr, pFrame, GetStringAddress( filename ), SetRealIntoMemory( height ), flag )
                endif
            endif
        endif

        return 0
    endfunction

    function SetCLayerTooltip takes integer pFrame, integer pTooltip returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetAllPoints" ) )
        local integer fid  = 0

        if addr != 0 then
            set fid = GetFrameType( pFrame )

            if fid > 0 then
                if pTooltip > 0 then
                    //call WriteRealMemory( pFrame + 0x230, 1 )
                    //call this_call_2( addr, pTooltip + 0xB4, 1 ) //if 1.29+ then 0xBC
                endif
                
                set addr = LoadInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "SetTooltip" ) )

                if addr != 0 then
                    return this_call_2( addr, pFrame, pTooltip )
                endif
            endif
        endif

        return 0
    endfunction

    function Init_MemHackCLayerAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "FindUnderCursor" ), pGameDLL + 0x5FE1C0 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "SetOwner" ),        pGameDLL + 0x5FFE70 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "Hide" ),            pGameDLL + 0x5FEE90 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "Show" ),            pGameDLL + 0x5FEE30 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "SetAlpha" ),        pGameDLL + 0x5FE660 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "SetFont" ),         pGameDLL + 0x5FC100 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "SetTooltip" ),      pGameDLL + 0x5FFFA0 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "ActiveFrame" ),     pGameDLL + 0xAE54CC )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "FindUnderCursor" ), pGameDLL + 0x5FDA20 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "SetOwner" ),        pGameDLL + 0x5FF6D0 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "Hide" ),            pGameDLL + 0x5FE6F0 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "Show" ),            pGameDLL + 0x5FE690 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "SetAlpha" ),        pGameDLL + 0x5FDEC0 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "SetFont" ),         pGameDLL + 0x5FB960 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "SetTooltip" ),      pGameDLL + 0x5FF800 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "ActiveFrame" ),     pGameDLL + 0xACE66C )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "FindUnderCursor" ), pGameDLL + 0x0996E0 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "SetOwner" ),        pGameDLL + 0x09D2B0 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "Hide" ),            pGameDLL + 0x09A320 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "Show" ),            pGameDLL + 0x09D450 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "SetAlpha" ),        pGameDLL + 0x09CA50 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "SetFont" ),         pGameDLL + 0x09CE60 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "SetTooltip" ),      pGameDLL + 0x09D3D0 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "ActiveFrame" ),     pGameDLL + 0xBB9D88 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "FindUnderCursor" ), pGameDLL + 0x0ED440 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "SetOwner" ),        pGameDLL + 0x0F1010 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "Hide" ),            pGameDLL + 0x0EE080 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "Show" ),            pGameDLL + 0x0F11B0 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "SetAlpha" ),        pGameDLL + 0x0F07B0 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "SetFont" ),         pGameDLL + 0x0F0BC0 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "SetTooltip" ),      pGameDLL + 0x0F1130 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "ActiveFrame" ),     pGameDLL + 0xD47820 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "FindUnderCursor" ), pGameDLL + 0x11BA90 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "SetOwner" ),        pGameDLL + 0x11F660 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "Hide" ),            pGameDLL + 0x11C6D0 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "Show" ),            pGameDLL + 0x11F800 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "SetAlpha" ),        pGameDLL + 0x11EE00 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "SetFont" ),         pGameDLL + 0x11F210 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "SetTooltip" ),      pGameDLL + 0x11F780 )
                call SaveInteger( MemHackTable, StringHash( "CLayer" ), StringHash( "ActiveFrame" ),     pGameDLL + 0xD0F600 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackCLayoutFrameAPI
    function SetCLayoutFrameAbsolutePoint takes integer pFrame, integer point, real offsetX, real offsetY returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetAbsolutePoint" ) )
        local integer fid  = 0

        if addr != 0 and pFrame != 0 then
            set fid = GetFrameLayout( pFrame )

            if fid != 0 then
                return this_call_5( addr, pFrame, point, SetRealIntoMemory( offsetX ), SetRealIntoMemory( offsetY ), 1 )
            endif
        endif

        return 0
    endfunction

    function SetCLayoutFrameCageMouse takes integer pFrame, boolean flag returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "CageMouse" ) )
        local integer fid  = 0

        if addr != 0 and pFrame != 0 then
            set fid = GetFrameType( pFrame )

            if fid != 0 then
                return this_call_2( addr, pFrame, B2I( flag ) )
            endif
        endif

        return 0
    endfunction

    function ClearCLayoutFrameAllPoints takes integer pFrame returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "ClearAllPoints" ) )

        if addr != 0 and pFrame != 0 then
            set pFrame = GetFrameLayout( pFrame )

            if pFrame != 0 then
                return this_call_2( addr, pFrame, 1 )
            endif
        endif

        return 0
    endfunction

    function SetCLayoutFrameWidth takes integer pFrame, real width returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetWidth" ) )
        local integer fid  = 0

        if addr != 0 and pFrame != 0 then
            set fid = GetFrameType( pFrame )

            if fid != 0 then
                set pFrame = GetFrameLayout( pFrame )
                return this_call_2( addr, pFrame, SetRealIntoMemory( width ) )
            endif
        endif

        return 0
    endfunction

    function SetCLayoutFrameHeight takes integer pFrame, real height returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetHeight" ) )
        local integer fid  = 0

        if addr != 0 and pFrame != 0 then
            set fid = GetFrameType( pFrame )

            if fid != 0 then
                set pFrame = GetFrameLayout( pFrame )
                return this_call_2( addr, pFrame, SetRealIntoMemory( height ) )
            endif
        endif

        return 0
    endfunction

    function SetCLayoutFrameAllPoints takes integer pFrame, integer relativeframe returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetAllPoints" ) )

        if addr != 0 and pFrame != 0 then
            set pFrame = GetFrameLayout( pFrame )

            if pFrame != 0 and GetFrameLayout( relativeframe ) > 0 then
                return this_call_3( addr, pFrame, relativeframe, 1 )
            endif
        endif

        return 0
    endfunction

    function SetCLayoutFrameSize takes integer pFrame, real width, real height returns integer
        if pFrame != 0 and GetFrameLayout( pFrame ) != 0 then
            call SetCLayoutFrameWidth( pFrame, width )
            call SetCLayoutFrameHeight( pFrame, height )
            return 1
        endif

        return 0
    endfunction

    function SetCLayoutFramePoint takes integer pFrame, integer point, integer pParentFrame, integer relativePoint, real x, real y returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetRelativePoint" ) )

        if addr != 0 and pFrame != 0 and pParentFrame != 0 then
            call this_call_7( addr, pFrame, point, pParentFrame, relativePoint, SetRealIntoMemory( x ), SetRealIntoMemory( y ), 1 )
            return 1
        endif

        return 0
    endfunction

    function SetCLayoutFrameScale takes integer pFrame, real scale returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetScale" ) )

        if addr != 0 and pFrame != 0 then
            set pFrame = GetFrameLayout( pFrame )

            if pFrame != 0 then
                return this_call_2( addr, pFrame, SetRealIntoMemory( scale ) )
            endif
        endif

        return 0
    endfunction

    function GetCLayoutFrameHeight takes integer pFrame returns real
        local integer addr = LoadInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "GetHeight" ) )
        local string f_name = ""

        if addr != 0 then
            set f_name = GetFrameTypeName( pFrame )
            
            if f_name != "CModelFrame" and f_name != "CSimpleFontString" and f_name != "CSpriteFrame" and f_name != "CTextFrame" then // 15 | 19 | 25 | 29
                set pFrame = GetFrameLayoutByType( pFrame, GetFrameType( pFrame ) )

                if pFrame != 0 then
                    return GetRealFromMemory( this_call_1( addr, pFrame ) )
                endif
            endif
        endif

        return 0.
    endfunction

    function Init_MemHackCLayoutFrameAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "GetHeight" ),        pGameDLL + 0x605740 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetScale" ),         pGameDLL + 0x6064E0 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetRelativePoint" ), pGameDLL + 0x606F10 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "ClearAllPoints" ),   pGameDLL + 0x606A10 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetWidth" ),         pGameDLL + 0x606530 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetHeight" ),        pGameDLL + 0x606550 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetAbsolutePoint" ), pGameDLL + 0x606950 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "CaseMouse" ),        pGameDLL + 0x605760 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetAllPoints" ),     pGameDLL + 0x606F90 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "GetHeight" ),        pGameDLL + 0x604FA0 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetScale" ),         pGameDLL + 0x605D40 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetRelativePoint" ), pGameDLL + 0x606770 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "ClearAllPoints" ),   pGameDLL + 0x606270 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetWidth" ),         pGameDLL + 0x605D90 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetHeight" ),        pGameDLL + 0x605DB0 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetAbsolutePoint" ), pGameDLL + 0x6061B0 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "CaseMouse" ),        pGameDLL + 0x604FC0 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetAllPoints" ),     pGameDLL + 0x6067F0 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "GetHeight" ),        pGameDLL + 0x0BCDF0 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetScale" ),         pGameDLL + 0x0BD7E0 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetRelativePoint" ), pGameDLL + 0x0BD8A0 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "ClearAllPoints" ),   pGameDLL + 0x0BCB50 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetWidth" ),         pGameDLL + 0x0BD960 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetHeight" ),        pGameDLL + 0x0BD7C0 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetAbsolutePoint" ), pGameDLL + 0x0BD830 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "CaseMouse" ),        pGameDLL + 0x0BC8D0 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetAllPoints" ),     pGameDLL + 0x0BD750 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "GetHeight" ),        pGameDLL + 0x110B50 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetScale" ),         pGameDLL + 0x111540 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetRelativePoint" ), pGameDLL + 0x111600 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "ClearAllPoints" ),   pGameDLL + 0x1108B0 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetWidth" ),         pGameDLL + 0x1116C0 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetHeight" ),        pGameDLL + 0x111520 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetAbsolutePoint" ), pGameDLL + 0x111590 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "CaseMouse" ),        pGameDLL + 0x110630 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetAllPoints" ),     pGameDLL + 0x1114B0 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "GetHeight" ),        pGameDLL + 0x13F170 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetScale" ),         pGameDLL + 0x13FB60 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetRelativePoint" ), pGameDLL + 0x13FC20 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "ClearAllPoints" ),   pGameDLL + 0x13EE90 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetWidth" ),         pGameDLL + 0x13FCE0 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetHeight" ),        pGameDLL + 0x13FB40 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetAbsolutePoint" ), pGameDLL + 0x13FBB0 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "CaseMouse" ),        pGameDLL + 0x13EB60 )
                call SaveInteger( MemHackTable, StringHash( "CLayoutFrame" ), StringHash( "SetAllPoints" ),     pGameDLL + 0x13FAD0 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackCFrameBackDropAPI
    function AllocateCBackdropFrameMemory takes nothing returns integer
        return StormAllocateMemory( 0x1DC, "MemHackCBackdropFrame", 4, 0 )
    endfunction
    
    function CreateCBackdropFrameEx takes integer pBackDrop, integer pParent, integer createContext, integer priority returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CBackDropFrame" ), StringHash( "Create" ) )

        if addr != 0 and pBackDrop != 0 then
            return this_call_4( addr, pBackDrop, pParent, createContext, priority )
        endif

        return 0
    endfunction
    
    function CreateCBackdropFrame takes integer pParent, integer priority returns integer
        return CreateCBackdropFrameEx( AllocateCBackdropFrameMemory( ), pParent, 0, priority )
    endfunction
    
    function LoadCBackDropFrameTexture takes string texturepath, boolean create returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CBackDropFrame" ), StringHash( "LoadTexture" ) )

        if addr != 0 and texturepath != "" then
            return std_call_2( addr, GetStringAddress( texturepath ), B2I( create ) )
        endif

        return 0
    endfunction

    function SetCBackDropFrameTexture takes integer pFrame, string texturepath, boolean flag returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CBackDropFrame" ), StringHash( "SetTexture" ) )
        local string f_name = ""

        if addr != 0 and pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CBackdropFrame" then // 1
                return this_call_6( addr, pFrame, GetStringAddress( texturepath ), 0, B2I( flag ), 0, 1 )
            endif
        endif

        return 0
    endfunction

    function Init_MemHackCBackDropFrameAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CBackDropFrame" ), StringHash( "Create" ),      pGameDLL + 0x621670 )
                call SaveInteger( MemHackTable, StringHash( "CBackDropFrame" ), StringHash( "LoadTexture" ), pGameDLL + 0x621780 )
                call SaveInteger( MemHackTable, StringHash( "CBackDropFrame" ), StringHash( "SetTexture" ),  pGameDLL + 0x621A70 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CBackDropFrame" ), StringHash( "Create" ),      pGameDLL + 0x620ED0 )
                call SaveInteger( MemHackTable, StringHash( "CBackDropFrame" ), StringHash( "LoadTexture" ), pGameDLL + 0x620FE0 )
                call SaveInteger( MemHackTable, StringHash( "CBackDropFrame" ), StringHash( "SetTexture" ),  pGameDLL + 0x6212D0 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CBackDropFrame" ), StringHash( "Create" ),      pGameDLL + 0x0A4700 )
                call SaveInteger( MemHackTable, StringHash( "CBackDropFrame" ), StringHash( "LoadTexture" ), pGameDLL + 0x0A4AE0 )
                call SaveInteger( MemHackTable, StringHash( "CBackDropFrame" ), StringHash( "SetTexture" ),  pGameDLL + 0x0A62A0 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CBackDropFrame" ), StringHash( "Create" ),      pGameDLL + 0x0F8460 )
                call SaveInteger( MemHackTable, StringHash( "CBackDropFrame" ), StringHash( "LoadTexture" ), pGameDLL + 0x0F8840 )
                call SaveInteger( MemHackTable, StringHash( "CBackDropFrame" ), StringHash( "SetTexture" ),  pGameDLL + 0x0FA000 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CBackDropFrame" ), StringHash( "Create" ),      pGameDLL + 0x126AD0 )
                call SaveInteger( MemHackTable, StringHash( "CBackDropFrame" ), StringHash( "LoadTexture" ), pGameDLL + 0x126EB0 )
                call SaveInteger( MemHackTable, StringHash( "CBackDropFrame" ), StringHash( "SetTexture" ),  pGameDLL + 0x128670 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackCFrameEditBoxAPI
    function SetCEditBoxFocus takes integer pFrame, boolean flag returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CEditBox" ), StringHash( "SetFocus" ) )
        local string f_name = ""

        if addr != 0 and pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CEditBox" then // 6
                return this_call_2( addr, pFrame, B2I( flag ) )
            endif
        endif

        return 0
    endfunction

    function SetCEditBoxFont takes integer pFrame, string filename, real height, integer flag returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CEditBox" ), StringHash( "SetFont" ) )
        local string f_name = ""

        if addr != 0 and pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CEditBox" then // 6
                return this_call_4( addr, pFrame, GetStringAddress( filename ), SetRealIntoMemory( height ), flag )
            endif
        endif

        return 0
    endfunction

    function GetCEditBoxText takes integer pFrame returns string
        local integer addr = LoadInteger( MemHackTable, StringHash( "CEditBox" ), StringHash( "GetText" ) )
        local string f_name = ""

        if addr != 0 and pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CEditBox" then // 6
                return ToJString( this_call_1( addr, pFrame ) )
            endif
        endif

        return ""
    endfunction

    function SetCEditBoxText takes integer pFrame, string text returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CEditBox" ), StringHash( "SetText" ) )
        local string f_name = ""

        if addr != 0 and pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CEditBox" or f_name == "CGlueEditBoxWar3" or f_name == "CSlashChatBox" then // 6 | 36 | 37
                return B2I( this_call_3( addr, pFrame, GetStringAddress( text ), 1 ) > 0 )
            endif
        endif

        return 0
    endfunction

    function Init_MemHackCEditBoxAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CEditBox" ), StringHash( "GetText" ),  pGameDLL + 0x614640 )
                call SaveInteger( MemHackTable, StringHash( "CEditBox" ), StringHash( "SetText" ),  pGameDLL + 0x6162F0 )
                call SaveInteger( MemHackTable, StringHash( "CEditBox" ), StringHash( "SetFont" ),  pGameDLL + 0x614440 )
                call SaveInteger( MemHackTable, StringHash( "CEditBox" ), StringHash( "SetFocus" ), pGameDLL + 0x615920 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CEditBox" ), StringHash( "GetText" ),  pGameDLL + 0x613EA0 )
                call SaveInteger( MemHackTable, StringHash( "CEditBox" ), StringHash( "SetText" ),  pGameDLL + 0x615B50 )
                call SaveInteger( MemHackTable, StringHash( "CEditBox" ), StringHash( "SetFont" ),  pGameDLL + 0x613CA0 )
                call SaveInteger( MemHackTable, StringHash( "CEditBox" ), StringHash( "SetFocus" ), pGameDLL + 0x615180 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CEditBox" ), StringHash( "GetText" ),  pGameDLL + 0x0AEDF0 )
                call SaveInteger( MemHackTable, StringHash( "CEditBox" ), StringHash( "SetText" ),  pGameDLL + 0x0B0450 )
                call SaveInteger( MemHackTable, StringHash( "CEditBox" ), StringHash( "SetFont" ),  pGameDLL + 0x0B0350 )
                call SaveInteger( MemHackTable, StringHash( "CEditBox" ), StringHash( "SetFocus" ), pGameDLL + 0x0B0260 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CEditBox" ), StringHash( "GetText" ),  pGameDLL + 0x102B50 )
                call SaveInteger( MemHackTable, StringHash( "CEditBox" ), StringHash( "SetText" ),  pGameDLL + 0x1041B0 )
                call SaveInteger( MemHackTable, StringHash( "CEditBox" ), StringHash( "SetFont" ),  pGameDLL + 0x1040B0 )
                call SaveInteger( MemHackTable, StringHash( "CEditBox" ), StringHash( "SetFocus" ), pGameDLL + 0x103FC0 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CEditBox" ), StringHash( "GetText" ),  pGameDLL + 0x1311C0 )
                call SaveInteger( MemHackTable, StringHash( "CEditBox" ), StringHash( "SetText" ),  pGameDLL + 0x132820 )
                call SaveInteger( MemHackTable, StringHash( "CEditBox" ), StringHash( "SetFont" ),  pGameDLL + 0x132720 )
                call SaveInteger( MemHackTable, StringHash( "CEditBox" ), StringHash( "SetFocus" ), pGameDLL + 0x132630 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackCModelFrameAPI
    function AddCModelFrameModel takes integer pFrame, string model, integer modeltype returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CModelFrame" ), StringHash( "AddModel" ) )
        local string f_name = ""

        if addr != 0 and pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CModelFrame" then // 15
                return this_call_3( addr, pFrame, GetStringAddress( model ), modeltype )
            endif
        endif

        return 0
    endfunction

    function GetCModelFrameHeight takes integer pFrame returns real
        local integer addr = LoadInteger( MemHackTable, StringHash( "CModelFrame" ), StringHash( "GetHeight" ) )
        local string f_name = ""

        if addr != 0 and pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CModelFrame" then // 15
                return GetRealFromMemory( this_call_1( addr, pFrame ) )
            endif
        endif

        return 0.
    endfunction

    function Init_MemHackCModelFrameAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CModelFrame" ), StringHash( "AddModel" ),  pGameDLL + 0x621D70 )
                call SaveInteger( MemHackTable, StringHash( "CModelFrame" ), StringHash( "GetHeight" ), pGameDLL + 0x622100 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CModelFrame" ), StringHash( "AddModel" ),  pGameDLL + 0x6215D0 )
                call SaveInteger( MemHackTable, StringHash( "CModelFrame" ), StringHash( "GetHeight" ), pGameDLL + 0x621960 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CModelFrame" ), StringHash( "AddModel" ),  pGameDLL + 0x0A3FA0 )
                call SaveInteger( MemHackTable, StringHash( "CModelFrame" ), StringHash( "GetHeight" ), pGameDLL + 0x0A4180 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CModelFrame" ), StringHash( "AddModel" ),  pGameDLL + 0x0F7D00 )
                call SaveInteger( MemHackTable, StringHash( "CModelFrame" ), StringHash( "GetHeight" ), pGameDLL + 0x0F7EE0 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CModelFrame" ), StringHash( "AddModel" ),  pGameDLL + 0x126370 )
                call SaveInteger( MemHackTable, StringHash( "CModelFrame" ), StringHash( "GetHeight" ), pGameDLL + 0x126550 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackCSimpleButtonAPI
    function CreateCSimpleButton takes integer pParent returns integer
        local integer addr    = LoadInteger( MemHackTable, StringHash( "CSimpleButton" ), StringHash( "Create" ) )
        local integer baseobj = 0

        if addr != 0 then
            set baseobj = StormAllocateMemory( 0x168, "MemHackCSimpleButton", 14, 0 )

            if baseobj > 0 then
                return this_call_2( addr, baseobj, pParent )
            endif
        endif

        return 0
    endfunction

    function DestroyCSimpleButton takes integer pButton returns boolean
        if pButton > 0 then
            return this_call_2( ReadRealMemory( pButton + 0x8 ), pButton, 1 ) > 0
        endif

        return false
    endfunction
    
    function SetCSimpleButtonStateTexture takes integer pButton, integer state, string texturepath returns boolean
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSimpleButton" ), StringHash( "SetStateTexture" ) )

        if addr != 0 and pButton != 0 then
            return this_call_3( addr, pButton, state, GetStringAddress( texturepath ) ) > 0
        endif

        return false
    endfunction

    function SetCSimpleButtonState takes integer pButton, integer state returns boolean
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSimpleButton" ), StringHash( "SetState" ) )

        if addr != 0 and pButton != 0 then
            return this_call_2( addr, pButton, state ) > 0
        endif

        return false
    endfunction

    function ClickCSimpleButton takes integer pButton, integer buttonType returns integer
        // 0x1 = LButton | 0x4 = RButton
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSimpleButton" ), StringHash( "Click" ) )

        if addr != 0 and pButton != 0 then
            return this_call_2( addr, pButton, buttonType )
        endif

        return 0
    endfunction

    function ClickCSimpleButtonEx takes integer pButton, integer buttonType returns boolean
        // 0x1 = LButton | 0x4 = RButton
        local integer oldflag = 0
        local integer retval = 0

        if pButton != 0 then
            set oldflag = ReadRealMemory( pButton + 0x138 )

            if not IsFlagBitSet( oldflag, 0x2 ) then
                call WriteRealMemory( pButton + 0x138, BitwiseXor( oldflag, 0x2 ) )
            endif

            set retval = ClickCSimpleButton( pButton, buttonType )
            call WriteRealMemory( pButton + 0x138, oldflag )
        endif

        return retval != 0
    endfunction
    
    function Init_MemHackCSimpleButtonAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleButton" ), StringHash( "Create" ),          pGameDLL + 0x603880 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleButton" ), StringHash( "SetState" ),        pGameDLL + 0x603780 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleButton" ), StringHash( "SetStateTexture" ), pGameDLL + 0x6039C0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleButton" ), StringHash( "Click" ),           pGameDLL + 0x603BE0 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleButton" ), StringHash( "Create" ),          pGameDLL + 0x6030E0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleButton" ), StringHash( "SetState" ),        pGameDLL + 0x602FE0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleButton" ), StringHash( "SetStateTexture" ), pGameDLL + 0x603220 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleButton" ), StringHash( "Click" ),           pGameDLL + 0x603440 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleButton" ), StringHash( "Create" ),          pGameDLL + 0x0BB2A0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleButton" ), StringHash( "SetState" ),        pGameDLL + 0x0BB4E0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleButton" ), StringHash( "SetStateTexture" ), pGameDLL + 0x0BBA40 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleButton" ), StringHash( "Click" ),           pGameDLL + 0x0BB560 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleButton" ), StringHash( "Create" ),          pGameDLL + 0x3A1620 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleButton" ), StringHash( "SetState" ),        pGameDLL + 0x10F240 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleButton" ), StringHash( "SetStateTexture" ), pGameDLL + 0x10F7A0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleButton" ), StringHash( "Click" ),           pGameDLL + 0x10F2C0 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleButton" ), StringHash( "Create" ),          pGameDLL + 0x3D5730 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleButton" ), StringHash( "SetState" ),        pGameDLL + 0x13D770 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleButton" ), StringHash( "SetStateTexture" ), pGameDLL + 0x13DCD0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleButton" ), StringHash( "Click" ),           pGameDLL + 0x13D7F0 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackCSimpleFontAPI
    function AllocCSimpleFont takes nothing returns integer
        return StormAllocateMemory( 0xC4, "MemHackCSimpleFontString", 4, 0 )
    endfunction

    function CreateCSimpleFontEx takes integer pParent, integer arg1, integer arg2 returns integer
        local integer addr    = LoadInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "Create" ) )
        local integer baseobj = 0

        if addr != 0 then
            set baseobj = AllocCSimpleFont( )

            if baseobj != 0 then
                return this_call_4( addr, baseobj, pParent, arg1, arg2 )
            endif
        endif

        return 0
    endfunction

    function CreateCSimpleFont takes integer pParent returns integer
        return CreateCSimpleFontEx( pParent, 2, 1 )
    endfunction

    function GetCSimpleFontByName takes string name, integer id returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "GetByName" ) )

        if addr != 0 and name != "" then
            return fast_call_2( addr, GetStringAddress( name ), id )
        endif

        return 0
    endfunction

    function GetCSimpleFontTextByName takes string name, integer id returns string
        local integer pFrame = GetCSimpleFontByName( name, id )

        // GetFrameTextMaxLength = 0x94
        // GetFrameTextLength = 0x98
        if pFrame > 0 then
            return ToJString( ReadRealMemory( pFrame + 0x9C ) )
        endif

        return ""
    endfunction

    function SetCSimpleFontStringScale takes integer pFrame, real scale returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "SetScale" ) )
        local string f_name = ""

        if addr != 0 and pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CSimpleFontString" then // 19
                return this_call_2( addr, pFrame, SetRealIntoMemory( scale ) )
            endif
        endif

        return 0
    endfunction

    function SetCSimpleFontStringFont takes integer pFrame, string filename, real height, integer flag returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "SetFont" ) )
        local string f_name = ""

        if addr != 0 and pFrame != 0 and filename != "" then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CSimpleFontString" then // 19
                return this_call_4( addr, pFrame, GetStringAddress( filename ), SetRealIntoMemory( height ), flag )
            endif
        endif

        return 0
    endfunction

    function GetCSimpleFontStringHeight takes integer pFrame returns real
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "GetHeight" ) )
        local string f_name = ""

        if addr != 0 and pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CSimpleFontString" then // 19
                return GetRealFromMemory( this_call_1( addr, pFrame ) )
            endif
        endif

        return 0.
    endfunction

    function SetCSimpleFontText takes integer pFrame, string text returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "SetText" ) )
        local string f_name = ""

        if addr != 0 and pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CSimpleFontString" then // 19
                return B2I( this_call_2( addr, pFrame, GetStringAddress( text ) ) > 0 )
            endif
        endif

        return 0
    endfunction

    function Init_MemHackCSimpleFontAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "Create" ),    pGameDLL + 0x60DD20 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "GetByName" ), pGameDLL + 0x61CF50 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "SetText" ),   pGameDLL + 0x60D1B0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "SetFont" ),   pGameDLL + 0x60E1C0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "GetHeight" ), pGameDLL + 0x60D710 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "SetScale" ),  pGameDLL + 0x60E470 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "Create" ),    pGameDLL + 0x60D580 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "GetByName" ), pGameDLL + 0x61C7B0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "SetText" ),   pGameDLL + 0x60CA10 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "SetFont" ),   pGameDLL + 0x60DA20 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "GetHeight" ), pGameDLL + 0x60CF70 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "SetScale" ),  pGameDLL + 0x60DCD0 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "Create" ),    pGameDLL + 0x0BFB10 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "GetByName" ), pGameDLL + 0x0C8EF0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "SetText" ),   pGameDLL + 0x0C1020 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "SetFont" ),   pGameDLL + 0x0C0B40 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "GetHeight" ), pGameDLL + 0x0C0490 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "SetScale" ),  pGameDLL + 0x0C0D90 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "Create" ),    pGameDLL + 0x113870 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "GetByName" ), pGameDLL + 0x11CC50 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "SetText" ),   pGameDLL + 0x114D80 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "SetFont" ),   pGameDLL + 0x1148A0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "GetHeight" ), pGameDLL + 0x1141F0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "SetScale" ),  pGameDLL + 0x114AF0 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "Create" ),    pGameDLL + 0x141F20 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "GetByName" ), pGameDLL + 0x14B300 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "SetText" ),   pGameDLL + 0x143430 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "SetFont" ),   pGameDLL + 0x142F50 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "GetHeight" ), pGameDLL + 0x1428A0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFontString" ), StringHash( "SetScale" ),  pGameDLL + 0x1431A0 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackCSimpleGlueAPI
    function SetCSimpleGlueFrameScale takes integer pGlueFrame, real scale returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSimpleGlueFrame" ), StringHash( "SetScale" ) )
        local string f_name = ""

        if addr != 0 and pGlueFrame != 0 then
            set f_name = GetFrameTypeName( pGlueFrame )

            if f_name == "CSimpleGlueFrame" then // 21
                return this_call_2( addr, pGlueFrame, SetRealIntoMemory( scale ) )
            endif
        endif

        return 0
    endfunction

    function Init_MemHackCSimpleGlueAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleGlueFrame" ), StringHash( "SetScale" ), pGameDLL + 0x617270 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleGlueFrame" ), StringHash( "SetScale" ), pGameDLL + 0x616AD0 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleGlueFrame" ), StringHash( "SetScale" ), pGameDLL + 0x0C19C0 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleGlueFrame" ), StringHash( "SetScale" ), pGameDLL + 0x115720 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleGlueFrame" ), StringHash( "SetScale" ), pGameDLL + 0x143DD0 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackCSimpleFrameAPI
    function AllocCSimpleFrame takes nothing returns integer
        return StormAllocateMemory( 0x124, "MemHackCSimpleFrame", 4, 0 )
    endfunction

    function CreateCSimpleFrame takes integer pParent returns integer
        local integer addr    = LoadInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "Create" ) )
        local integer baseobj = 0

        if addr != 0 then
            set baseobj = AllocCSimpleFrame( )

            if baseobj != 0 then
                return this_call_2( addr, baseobj, pParent )
            endif
        endif

        return 0
    endfunction

    function GetCSimpleFrameByName takes string name, integer id returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "GetByName" ) )

        if addr != 0 and name != "" then
            return fast_call_2( addr, GetStringAddress( name ), id )
        endif

        return 0
    endfunction
    
    function HideCSimpleFrame takes integer pCSimpleFrame returns boolean
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "Hide" ) )

        if addr != 0 and pCSimpleFrame != 0 then
            call this_call_1( addr, pCSimpleFrame )
            return true
        endif

        return false
    endfunction

    function ShowCSimpleFrame takes integer pCSimpleFrame returns boolean
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "Show" ) )

        if addr != 0 and pCSimpleFrame != 0 then
            call this_call_1( addr, pCSimpleFrame )
            return true
        endif

        return false
    endfunction
    
    function SetCSimpleFrameVisibility takes integer pCSimpleFrame, boolean flag returns boolean
        if flag then
            return ShowCSimpleFrame( pCSimpleFrame )
        else
            return HideCSimpleFrame( pCSimpleFrame )
        endif

        return false
    endfunction

    function IsCSimpleFrameVisible takes integer pCSimpleFrame returns boolean
        if pCSimpleFrame != 0 then
            return ReadRealMemory( pCSimpleFrame + 0x94 ) == 1
        endif

        return false
    endfunction

    function SetCSimpleFrameScale takes integer pCSimpleFrame, real scale returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "SetScale" ) )
        local string f_name  = ""

        if addr != 0 and pCSimpleFrame != 0 then
            set f_name = GetFrameTypeName( pCSimpleFrame )

            if SubString( f_name, 0, 7 ) == "CSimple" then // 23 | 39
                return this_call_2( addr, pCSimpleFrame, SetRealIntoMemory( scale ) )
            endif
        endif

        return 0
    endfunction

    function SetCSimpleFramePriority takes integer pCSimpleFrame, integer priority returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "SetPriority" ) )
        local integer fid  = 0

        if addr != 0 and pCSimpleFrame != 0 and priority >= 0 and priority <= 8 then
            set fid = GetFrameType( pCSimpleFrame )

            if fid != 0 then
                if IsFrameLayout( pCSimpleFrame ) then
                    return this_call_2( addr, pCSimpleFrame, priority )
                else
                    call WriteRealMemory( pCSimpleFrame + 0xA8, priority ) // if 1.29+ then 0xB0
                    return 1
                endif
            endif
        endif

        return 0
    endfunction

    function SetCSimpleFrameParent takes integer pCSimpleFrame, integer pParentCSimpleFrame returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "SetParent" ) )

        if addr != 0 and pCSimpleFrame != 0 and pParentCSimpleFrame != 0 then
            if IsFrameLayout( pCSimpleFrame ) and IsFrameLayout( pParentCSimpleFrame ) then
                return this_call_2( addr, pCSimpleFrame, pParentCSimpleFrame  )
            endif
        endif

        return 0
    endfunction

    function Init_MemHackCSimpleFrameAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "Create" ),      pGameDLL + 0x60A410 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "GetByName" ),   pGameDLL + 0x61CF10 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "Hide" ),        pGameDLL + 0x60A270 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "Show" ),        pGameDLL + 0x60A2F0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "SetScale" ),    pGameDLL + 0x60A1C0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "SetPriority" ), pGameDLL + 0x2F64F0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "SetParent" ),   pGameDLL + 0x60A120 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "Create" ),      pGameDLL + 0x609C70 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "GetByName" ),   pGameDLL + 0x61C770 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "Hide" ),        pGameDLL + 0x609AD0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "Show" ),        pGameDLL + 0x609B50 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "SetScale" ),    pGameDLL + 0x609A20 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "SetPriority" ), pGameDLL + 0x2F59B0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "SetParent" ),   pGameDLL + 0x609980 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "Create" ),      pGameDLL + 0x0B8C00 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "GetByName" ),   pGameDLL + 0x0C8FD0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "Hide" ),        pGameDLL + 0x0B96B0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "Show" ),        pGameDLL + 0x0BA100 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "SetScale" ),    pGameDLL + 0x0B9FA0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "SetPriority" ), pGameDLL + 0x356430 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "SetParent" ),   pGameDLL + 0x0BA040 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "Create" ),      pGameDLL + 0x10C960 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "GetByName" ),   pGameDLL + 0x11CD30 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "Hide" ),        pGameDLL + 0x10D410 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "Show" ),        pGameDLL + 0x10DE60 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "SetScale" ),    pGameDLL + 0x10DD00 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "SetPriority" ), pGameDLL + 0x373BD0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "SetParent" ),   pGameDLL + 0x10DDA0 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "Create" ),      pGameDLL + 0x13AE90 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "GetByName" ),   pGameDLL + 0x14B3E0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "Hide" ),        pGameDLL + 0x13B940 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "Show" ),        pGameDLL + 0x13C390 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "SetScale" ),    pGameDLL + 0x13C230 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "SetPriority" ), pGameDLL + 0x3A7CA0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleFrame" ), StringHash( "SetParent" ),   pGameDLL + 0x13C2D0 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackCSimpleConsoleAPI
    function CreateCSimpleConsoleByTagName takes string tagName, integer parent, integer id returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSimpleConsole" ), StringHash( "CreateByTagName" ) )

        if addr != 0 and tagName != "" then
            return fast_call_3( addr, GetStringAddress( tagName ), parent, id )
        endif

        return 0
    endfunction

    function Init_MemHackCSimpleConsoleAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleConsole" ), StringHash( "CreateByTagName" ), pGameDLL + 0x5C9DB0 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleConsole" ), StringHash( "CreateByTagName" ), pGameDLL + 0x5C9610 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleConsole" ), StringHash( "CreateByTagName" ), pGameDLL + 0x090A60 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleConsole" ), StringHash( "CreateByTagName" ), pGameDLL + 0x0E47E0 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleConsole" ), StringHash( "CreateByTagName" ), pGameDLL + 0x112E30 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackCSpriteFrameAPI
    function SetCSpriteFrameArt takes integer pFrame, string model, integer modeltype, boolean flag returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSpriteFrame" ), StringHash( "SetArt" ) )
        local string f_name = ""

        if addr != 0 and pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CSpriteFrame" then // 25
                return this_call_4( addr, pFrame, GetStringAddress( model ), modeltype, B2I( flag ) )
            endif
        endif

        return 0
    endfunction

    function GetCSpriteFrameHeight takes integer pFrame returns real
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSpriteFrame" ), StringHash( "GetHeight" ) )
        local string f_name = ""

        if addr != 0 and pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CSpriteFrame" then // 25
                return GetRealFromMemory( this_call_1( addr, pFrame ) )
            endif
        endif

        return 0.
    endfunction

    function SetCSpriteFrameScale takes integer pFrame, real scale returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSpriteFrame" ), StringHash( "SetScale" ) )
        local string f_name = ""

        if addr != 0 and pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CSpriteFrame" then // 25
                return this_call_2( addr, pFrame, SetRealIntoMemory( scale ) )
            endif
        endif

        return 0
    endfunction

    function Init_MemHackCSpriteFrameAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CSpriteFrame" ), StringHash( "SetArt" ),    pGameDLL + 0x60FB00 )
                call SaveInteger( MemHackTable, StringHash( "CSpriteFrame" ), StringHash( "GetHeight" ), pGameDLL + 0x60F2A0 )
                call SaveInteger( MemHackTable, StringHash( "CSpriteFrame" ), StringHash( "SetScale" ),  pGameDLL + 0x60F600 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CSpriteFrame" ), StringHash( "SetArt" ),    pGameDLL + 0x60F360 )
                call SaveInteger( MemHackTable, StringHash( "CSpriteFrame" ), StringHash( "GetHeight" ), pGameDLL + 0x60EB00 )
                call SaveInteger( MemHackTable, StringHash( "CSpriteFrame" ), StringHash( "SetScale" ),  pGameDLL + 0x60EE60 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CSpriteFrame" ), StringHash( "SetArt" ),    pGameDLL + 0x0A38C0 )
                call SaveInteger( MemHackTable, StringHash( "CSpriteFrame" ), StringHash( "GetHeight" ), pGameDLL + 0x0A3260 )
                call SaveInteger( MemHackTable, StringHash( "CSpriteFrame" ), StringHash( "SetScale" ),  pGameDLL + 0x0A39A0 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CSpriteFrame" ), StringHash( "SetArt" ),    pGameDLL + 0x0F7620 )
                call SaveInteger( MemHackTable, StringHash( "CSpriteFrame" ), StringHash( "GetHeight" ), pGameDLL + 0x0F6FC0 )
                call SaveInteger( MemHackTable, StringHash( "CSpriteFrame" ), StringHash( "SetScale" ),  pGameDLL + 0x0F7700 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CSpriteFrame" ), StringHash( "SetArt" ),    pGameDLL + 0x125C90 )
                call SaveInteger( MemHackTable, StringHash( "CSpriteFrame" ), StringHash( "GetHeight" ), pGameDLL + 0x125630 )
                call SaveInteger( MemHackTable, StringHash( "CSpriteFrame" ), StringHash( "SetScale" ),  pGameDLL + 0x125D70 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackCSimpleMessageFrameAPI
    function SetCSimpleMessageFrameFont takes integer pFrame, string filename, real height, integer flag returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSimpleMessageFrame" ), StringHash( "SetFont" ) )
        local string f_name = ""
        
        if addr != 0 and pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CSimpleMessageFrame" then // 23
                return this_call_4( addr, pFrame, GetStringAddress( filename ), SetRealIntoMemory( height ), flag )
            endif
        endif

        return 0
    endfunction

    function Init_MemHackCSimpleMessageFrameAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleMessageFrame" ), StringHash( "SetFont" ), pGameDLL + 0x6042B0 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleMessageFrame" ), StringHash( "SetFont" ), pGameDLL + 0x603B10 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleMessageFrame" ), StringHash( "SetFont" ), pGameDLL + 0x0C2E80 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleMessageFrame" ), StringHash( "SetFont" ), pGameDLL + 0x116BE0 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleMessageFrame" ), StringHash( "SetFont" ), pGameDLL + 0x145290 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackCSliderAPI
    function SetCSliderCurrentValue takes integer pFrame, real value returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSlider" ), StringHash( "SetCurrentValue" ) )
        local string f_name = ""

        if addr != 0 and pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CSlider" then // 24
                return this_call_3( addr, pFrame, SetRealIntoMemory( value ), 1 )
            endif
        endif

        return 0
    endfunction

    function Init_MemHackCSliderAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CSlider" ), StringHash( "SetCurrentValue" ), pGameDLL + 0x61F610 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CSlider" ), StringHash( "SetCurrentValue" ), pGameDLL + 0x61EE70 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CSlider" ), StringHash( "SetCurrentValue" ), pGameDLL + 0x0AB3B0 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CSlider" ), StringHash( "SetCurrentValue" ), pGameDLL + 0x0FF110 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CSlider" ), StringHash( "SetCurrentValue" ), pGameDLL + 0x12D780 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackCTextAreaAPI
    function SetCTextAreaText takes integer pFrame, string text returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CTextArea" ), StringHash( "SetText" ) )
        local string f_name = ""

        if addr != 0 and pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CTextArea" then // 27
                return B2I( this_call_2( addr, pFrame, GetStringAddress( text ) ) > 0 )
            endif
        endif

        return 0
    endfunction

    function Init_MemHackCTextAreaAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CTextArea" ), StringHash( "SetText" ), pGameDLL + 0x61E830 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CTextArea" ), StringHash( "SetText" ), pGameDLL + 0x61E090 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CTextArea" ), StringHash( "SetText" ), pGameDLL + 0x0B6500 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CTextArea" ), StringHash( "SetText" ), pGameDLL + 0x10A260 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CTextArea" ), StringHash( "SetText" ), pGameDLL + 0x138790 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackCTextFrameAPI
    function SetCTextFrameTextColour takes integer pFrame, integer colour returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CTextFrame" ), StringHash( "SetTextColour" ) )
        local string f_name = ""

        if addr != 0 and pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CEditBox" or f_name == "CTextFrame" then // 6 | 29
                return this_call_2( addr, pFrame, colour ) // ARGB colour
            endif
        endif

        return 0
    endfunction

    function SetCTextFrameTextColourEx takes integer pFrame, integer alpha, integer red, integer blue, integer green returns integer
        return SetCTextFrameTextColour( pFrame, CreateInteger1( alpha, red, green, blue ) )
    endfunction

    function GetCTextFrameHeight takes integer pFrame returns real
        local integer addr = LoadInteger( MemHackTable, StringHash( "CTextFrame" ), StringHash( "GetHeight" ) )
        local string f_name = ""

        if addr != 0 and pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CTextFrame" then // 29
                return GetRealFromMemory( this_call_1( addr, pFrame ) )
            endif
        endif

        return 0.
    endfunction

    function SetCTextFrameText takes integer pFrame, string text returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CTextFrame" ), StringHash( "SetText" ) )
        local string f_name = ""

        if addr != 0 and pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CTextButtonFrame" or f_name == "CTextFrame" or f_name == "CGlueTextButtonWar3" or f_name == "CTimerTextFrame" then // 28 | 29 | 33 | 38
                if f_name == "CTextButtonFrame" or f_name == "CGlueTextButtonWar3" then // 28 | 33
                    // if 1.29.2+ then 0x1F4
                    set pFrame = ReadRealMemory( pFrame + 0x1E4 )
                endif

                return B2I( this_call_2( addr, pFrame, GetStringAddress( text ) ) > 0 )
            endif
        endif

        return 0
    endfunction

    function Init_MemHackCTextFrameAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CTextFrame" ), StringHash( "GetHeight" ),     pGameDLL + 0x612040 )
                call SaveInteger( MemHackTable, StringHash( "CTextFrame" ), StringHash( "SetText" ),       pGameDLL + 0x6124E0 )
                call SaveInteger( MemHackTable, StringHash( "CTextFrame" ), StringHash( "SetTextColour" ), pGameDLL + 0x611D30 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CTextFrame" ), StringHash( "GetHeight" ),     pGameDLL + 0x6118A0 )
                call SaveInteger( MemHackTable, StringHash( "CTextFrame" ), StringHash( "SetText" ),       pGameDLL + 0x611D40 )
                call SaveInteger( MemHackTable, StringHash( "CTextFrame" ), StringHash( "SetTextColour" ), pGameDLL + 0x611590 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CTextFrame" ), StringHash( "GetHeight" ),     pGameDLL + 0x0A9770 )
                call SaveInteger( MemHackTable, StringHash( "CTextFrame" ), StringHash( "SetText" ),       pGameDLL + 0x0AA130 )
                call SaveInteger( MemHackTable, StringHash( "CTextFrame" ), StringHash( "SetTextColour" ), pGameDLL + 0x0AA210 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CTextFrame" ), StringHash( "GetHeight" ),     pGameDLL + 0x0FD4D0 )
                call SaveInteger( MemHackTable, StringHash( "CTextFrame" ), StringHash( "SetText" ),       pGameDLL + 0x0FDE90 )
                call SaveInteger( MemHackTable, StringHash( "CTextFrame" ), StringHash( "SetTextColour" ), pGameDLL + 0x0FDF70 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CTextFrame" ), StringHash( "GetHeight" ),     pGameDLL + 0x12BB40 )
                call SaveInteger( MemHackTable, StringHash( "CTextFrame" ), StringHash( "SetText" ),       pGameDLL + 0x12C500 )
                call SaveInteger( MemHackTable, StringHash( "CTextFrame" ), StringHash( "SetTextColour" ), pGameDLL + 0x12C5E0 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackCSimpleStatusBarAPI
    function SetCSimpleStatusBarTexture takes integer pFrame, string texturepath, boolean flag returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSimpleStatusBar" ), StringHash( "SetTexture" ) )
        local string f_name = ""

        if addr != 0 and pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CSimpleStatusBar" then // 39
                return this_call_3( addr, pFrame, GetStringAddress( texturepath ), B2I( flag ) )
            endif
        endif

        return 0
    endfunction

    function SetCSimpleStatusBarValue takes integer pFrame, real value returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSimpleStatusBar" ), StringHash( "SetValue" ) )
        local string f_name = ""

        if addr != 0 and pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CSimpleStatusBar" then // 39
                return this_call_2( addr, pFrame, SetRealIntoMemory( value ) )
            endif
        endif

        return 0
    endfunction

    function SetCSimpleStatusBarMinMaxValue takes integer pFrame, real minval, real maxval returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSimpleStatusBar" ), StringHash( "SetMinMaxValue" ) )
        local string f_name = ""

        if addr != 0 and pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CSimpleStatusBar" then // 39
                return this_call_3( addr, pFrame, SetRealIntoMemory( minval ), SetRealIntoMemory( maxval ) )
            endif
        endif

        return 0
    endfunction

    function Init_MemHackCSimpleStatusBarAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleStatusBar" ), StringHash( "SetTexture" ),     pGameDLL + 0x60EDB0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleStatusBar" ), StringHash( "SetValue" ),       pGameDLL + 0x60EBD0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleStatusBar" ), StringHash( "SetMinMaxValue" ), pGameDLL + 0x60EB50 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleStatusBar" ), StringHash( "SetTexture" ),     pGameDLL + 0x60E610 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleStatusBar" ), StringHash( "SetValue" ),       pGameDLL + 0x60E430 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleStatusBar" ), StringHash( "SetMinMaxValue" ), pGameDLL + 0x60E3B0 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleStatusBar" ), StringHash( "SetTexture" ),     pGameDLL + 0x0BC130 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleStatusBar" ), StringHash( "SetValue" ),       pGameDLL + 0x0BC2E0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleStatusBar" ), StringHash( "SetMinMaxValue" ), pGameDLL + 0x0BC270 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleStatusBar" ), StringHash( "SetTexture" ),     pGameDLL + 0x10FE90 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleStatusBar" ), StringHash( "SetValue" ),       pGameDLL + 0x110040 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleStatusBar" ), StringHash( "SetMinMaxValue" ), pGameDLL + 0x10FFD0 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleStatusBar" ), StringHash( "SetTexture" ),     pGameDLL + 0x13E3C0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleStatusBar" ), StringHash( "SetValue" ),       pGameDLL + 0x13E570 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleStatusBar" ), StringHash( "SetMinMaxValue" ), pGameDLL + 0x13E500 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackCStatusBarAPI
    function SetCStatusBarArt takes integer pFrame, string model, integer modeltype returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CStatusBar" ), StringHash( "SetArt" ) )
        local string f_name  = ""

        if addr != 0 and pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CStatusBar" then // 40
                return this_call_3( addr, pFrame, GetStringAddress( model ), modeltype )
            endif
        endif

        return 0
    endfunction

    function SetCStatusBarValue takes integer pFrame, real value returns integer
        local real minval  = 0.
        local real maxval  = 0.
        local real curval  = 0.
        local real newval  = 0.
        local string f_name  = ""

        if pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CStatusBar" then // 40 // FUNCTION_CStatusBar__SetValue => 1.27a = 0x0AA870
                set minval = GetRealFromMemory( ReadRealMemory( pFrame + 0x1B4 ) )
                set maxval = GetRealFromMemory( ReadRealMemory( pFrame + 0x1B8 ) )
                set curval = GetRealFromMemory( ReadRealMemory( pFrame + 0x1BC ) )

                if value <= minval then
                    set value = minval
                endif

                call WriteRealMemory( pFrame + 0x1BC, SetRealIntoMemory( value ) )
                return 1
                //return CallThisCallWith2Args( ReadRealMemory( pFrame + 0xEC ), pFrame, 0 ) ?
            endif
        endif

        return 0
    endfunction

    function SetCStatusBarMinMaxValue takes integer pFrame, real minval, real maxval returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CStatusBar" ), StringHash( "SetMinMaxValue" ) )
        local string f_name  = ""

        if addr != 0 and pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CStatusBar" then // 40
                return this_call_3( addr, pFrame, SetRealIntoMemory( minval ), SetRealIntoMemory( maxval ) )
            endif
        endif

        return 0
    endfunction

    function Init_MemHackCStatusBarAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CStatusBar" ), StringHash( "SetArt" ),         pGameDLL + 0x628140 )
                call SaveInteger( MemHackTable, StringHash( "CStatusBar" ), StringHash( "SetMinMaxValue" ), pGameDLL + 0x627F60 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CStatusBar" ), StringHash( "SetArt" ),         pGameDLL + 0x6279A0 )
                call SaveInteger( MemHackTable, StringHash( "CStatusBar" ), StringHash( "SetMinMaxValue" ), pGameDLL + 0x6277C0 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CStatusBar" ), StringHash( "SetArt" ),         pGameDLL + 0x0AA760 )
                call SaveInteger( MemHackTable, StringHash( "CStatusBar" ), StringHash( "SetMinMaxValue" ), pGameDLL + 0x0AA7F0 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CStatusBar" ), StringHash( "SetArt" ),         pGameDLL + 0x0FE4C0 )
                call SaveInteger( MemHackTable, StringHash( "CStatusBar" ), StringHash( "SetMinMaxValue" ), pGameDLL + 0x0FE550 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CStatusBar" ), StringHash( "SetArt" ),         pGameDLL + 0x12CB30 )
                call SaveInteger( MemHackTable, StringHash( "CStatusBar" ), StringHash( "SetMinMaxValue" ), pGameDLL + 0x12CBC0 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackCSimpleTextureAPI
    function AllocCSimpleTexture takes nothing returns integer
        return StormAllocateMemory( 0xE8, "MemHackCSimpleTexture", 4, 0 )
    endfunction

    function CreateCSimpleTexture takes integer pParent returns integer
        local integer addr    = LoadInteger( MemHackTable, StringHash( "CSimpleTexture" ), StringHash( "Create" ) )
        local integer baseobj = 0

        if addr != 0 then
            set baseobj = AllocCSimpleTexture( )

            if baseobj > 0 then
                return this_call_4( addr, baseobj, pParent, 2, 1 )
            endif
        endif

        return 0
    endfunction

    function FillCSimpleTexture takes integer pFrame, integer colour returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSimpleTexture" ), StringHash( "Fill" ) )
        local integer arg  = LoadInteger( MemHackTable, StringHash( "PointerArray" ), 0 )

        if addr != 0 and arg != 0 and pFrame != 0 then
            call WriteRealMemory( arg + 0x0, colour )
            return B2I( this_call_2( addr, pFrame, arg + 0x0 ) == 0 )
        endif

        return 0
    endfunction

    function GetCSimpleTextureByName takes string name, integer id returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSimpleTexture" ), StringHash( "GetByName" ) )

        if addr != 0 and name != "" then
            return fast_call_2( addr, GetStringAddress( name ), id )
        endif

        return 0
    endfunction

    function SetCSimpleTextureTexture takes integer pFrame, string texturepath, boolean flag returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSimpleTexture" ), StringHash( "SetTexture" ) )
        local string f_name = ""

        if addr != 0 and pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if f_name == "CSimpleTexture" then // 64
                return this_call_3( addr, pFrame, GetStringAddress( texturepath ), B2I( flag ) )
            endif
        endif

        return 0
    endfunction

    function Init_MemHackCSimpleTextureAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleTexture" ), StringHash( "Create" ),     pGameDLL + 0x60E0A0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleTexture" ), StringHash( "Fill" ),       pGameDLL + 0x60DB50 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleTexture" ), StringHash( "GetByName" ),  pGameDLL + 0x61CF30 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleTexture" ), StringHash( "SetTexture" ), pGameDLL + 0x60E830 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleTexture" ), StringHash( "Create" ),     pGameDLL + 0x60D900 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleTexture" ), StringHash( "Fill" ),       pGameDLL + 0x60D3B0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleTexture" ), StringHash( "GetByName" ),  pGameDLL + 0x61C790 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleTexture" ), StringHash( "SetTexture" ), pGameDLL + 0x60E090 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleTexture" ), StringHash( "Create" ),     pGameDLL + 0x0C90B0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleTexture" ), StringHash( "Fill" ),       pGameDLL + 0x324AD0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleTexture" ), StringHash( "GetByName" ),  pGameDLL + 0x0C1170 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleTexture" ), StringHash( "SetTexture" ), pGameDLL + 0x0C11E0 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleTexture" ), StringHash( "Create" ),     pGameDLL + 0x113930 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleTexture" ), StringHash( "Fill" ),       pGameDLL + 0x342220 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleTexture" ), StringHash( "GetByName" ),  pGameDLL + 0x114ED0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleTexture" ), StringHash( "SetTexture" ), pGameDLL + 0x114F40 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleTexture" ), StringHash( "Create" ),     pGameDLL + 0x141FE0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleTexture" ), StringHash( "Fill" ),       pGameDLL + 0x3761E0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleTexture" ), StringHash( "GetByName" ),  pGameDLL + 0x143580 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleTexture" ), StringHash( "SetTexture" ), pGameDLL + 0x1435F0 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackCSimpleRegionAPI
    // CSimpleRegion is baseline frame type for CSimpleTexture, CSimpleFontString. So you can use this API on them as well.

    function ShowCSimpleRegion takes integer pSimpleRegion returns nothing
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSimpleRegion" ), StringHash( "Show" ) )

        if addr != 0 and pSimpleRegion != 0 then
            call this_call_1( addr, pSimpleRegion )
        endif
    endfunction

    function HideCSimpleRegion takes integer pSimpleRegion returns nothing
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSimpleRegion" ), StringHash( "Hide" ) )

        if addr != 0 and pSimpleRegion != 0 then
            call this_call_1( addr, pSimpleRegion )
        endif
    endfunction
    
    function SetCSimpleRegionVisibility takes integer pSimpleRegion, boolean flag returns nothing
        if flag then
            call ShowCSimpleRegion( pSimpleRegion )
        else
            call HideCSimpleRegion( pSimpleRegion )
        endif
    endfunction

    function SetCSimpleRegionVertexColour takes integer pFrame, integer colour returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CSimpleRegion" ), StringHash( "SetVertexColour" ) )
        local integer arg  = LoadInteger( MemHackTable, StringHash( "PointerArray" ), 0 )
        local string f_name = ""

        if addr != 0 and arg != 0 then
            set f_name = GetFrameTypeName( pFrame )

            if SubString( f_name, 0, 7 ) == "CSimple" then
                // old check f_name == "CSimpleFontString" or f_name == "CSimpleStatusBar" or f_name == "CSimpleTexture" => 19 | 39 | 64
                if f_name == "CSimpleStatusBar" then // 39
                    set pFrame = ReadRealMemory( pFrame + 0x134 ) // if 1.29+ then 0x138
                endif

                if pFrame != 0 then
                    call WriteRealMemory( arg + 0x0, colour )
                    return this_call_2( addr, pFrame, arg + 0x0 ) 
                endif
            endif
        endif

        return 0
    endfunction

    function SetCSimpleRegionVertexColourEx takes integer pFrame, integer alpha, integer red, integer blue, integer green returns integer
        return SetCSimpleRegionVertexColour( pFrame, GetARGBColour( alpha, red, blue, green ) )
    endfunction

    function Init_MemHackCSimpleRegionAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleRegion" ), StringHash( "Show" ), pGameDLL + 0x60EF60 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleRegion" ), StringHash( "Hide" ), pGameDLL + 0x60EF80 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleRegion" ), StringHash( "SetVertexColour" ), pGameDLL + 0x60EEE0 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleRegion" ), StringHash( "Show" ), pGameDLL + 0x60E7C0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleRegion" ), StringHash( "Hide" ), pGameDLL + 0x60E7E0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleRegion" ), StringHash( "SetVertexColour" ), pGameDLL + 0x60E740 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleRegion" ), StringHash( "Show" ), pGameDLL + 0x0BFA70 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleRegion" ), StringHash( "Hide" ), pGameDLL + 0x0BF8D0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleRegion" ), StringHash( "SetVertexColour" ), pGameDLL + 0x0BFA30 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleRegion" ), StringHash( "Show" ), pGameDLL + 0x1137D0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleRegion" ), StringHash( "Hide" ), pGameDLL + 0x113630 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleRegion" ), StringHash( "SetVertexColour" ), pGameDLL + 0x113790 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CSimpleRegion" ), StringHash( "Show" ), pGameDLL + 0x141E80 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleRegion" ), StringHash( "Hide" ), pGameDLL + 0x141CE0 )
                call SaveInteger( MemHackTable, StringHash( "CSimpleRegion" ), StringHash( "SetVertexColour" ), pGameDLL + 0x141E40 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackFrameAPI
    // Frame API Engine
    function GetFrameByName takes string name, integer id returns integer
        local integer addr = GetCFrameByName( name, id )

        if addr == 0 then
            set addr = GetCSimpleFrameByName( name, id )

            if addr == 0 then
                set addr = GetCSimpleTextureByName( name, id )

                if addr == 0 then
                    set addr = GetCSimpleFontByName( name, id )
                endif
            endif
        endif

        return addr
    endfunction
    
    function GetTooltipUberFrame takes nothing returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "GetTooltipFrame" ) )
        
        if addr != 0 then
            return fast_call_1( addr, 0 )
        endif

        return 0
    endfunction

    function CreateFrameEx takes string baseframe, integer parent, integer point, integer relativepoint, integer id returns integer
        return CreateCFrameByTagNameEx( baseframe, parent, point, relativepoint, id )
    endfunction

    function CreateFrame takes string baseframe, integer parent, integer id returns integer
        return CreateFrameEx( baseframe, parent, 0, 0, id )
    endfunction

    function CreateSimpleFrame takes integer parent returns integer
        return CreateCSimpleFrame( parent )
    endfunction

    function HideFrame takes integer pFrame returns integer
        return HideCLayer( pFrame )
    endfunction

    function ShowFrame takes integer pFrame returns integer
        return ShowCLayer( pFrame )
    endfunction

    function SetFrameAlpha takes integer pFrame, integer alpha returns integer
        return SetCLayerAlpha( pFrame, alpha )
    endfunction

    function SetLayerFont takes integer pFrame, string filename, real height, integer flag returns integer
        return SetCLayerFont( pFrame, filename, height, flag )
    endfunction

    function SetFrameTooltip takes integer pFrame, integer pTooltip returns integer
        return SetCLayerTooltip( pFrame, pTooltip )
    endfunction

    function SetFrameFocus takes integer pFrame, boolean flag returns integer
        return SetCEditBoxFocus( pFrame, flag )
    endfunction

    function SetFrameCageMouse takes integer pFrame, boolean flag returns integer
        return SetCLayoutFrameCageMouse( pFrame, flag )
    endfunction

    function SetFrameAbsolutePoint takes integer pFrame, integer point, real x, real y returns integer
        local integer fid_1 = GetFrameType( pFrame )

        if fid_1 > 0 then
            set pFrame = GetFrameLayoutByType( pFrame, fid_1 )
            return SetCLayoutFrameAbsolutePoint( pFrame, point, x, y )
        endif

        return 0
    endfunction

    function SetFramePoint takes integer pFrame, integer point, integer pParentFrame, integer relativePoint, real x, real y returns integer
        local integer fid_1 = GetFrameType( pFrame )
        local integer fid_2 = GetFrameType( pParentFrame )

        if fid_1 > 0 and fid_2 > 0 then
            set pFrame = GetFrameLayoutByType( pFrame, fid_1 )
            set pParentFrame = GetFrameLayoutByType( pParentFrame, fid_2 )
            return SetCLayoutFramePoint( pFrame, point, pParentFrame, relativePoint, x, y )
        endif

        return 0
    endfunction

    function ClearFrameAllPoints takes integer pFrame returns integer
        return ClearCLayoutFrameAllPoints( pFrame )
    endfunction

    function SetFrameWidth takes integer pFrame, real width returns integer
        return SetCLayoutFrameWidth( pFrame, width )
    endfunction

    function SetFrameHeight takes integer pFrame, real height returns integer
        return SetCLayoutFrameHeight( pFrame, height )
    endfunction

    function SetFrameAllPoints takes integer pFrame, integer relativeframe returns integer
        return SetCLayoutFrameAllPoints( pFrame, relativeframe )
    endfunction

    function SetFrameSize takes integer pFrame, real width, real height returns integer
        return SetCLayoutFrameSize( pFrame, width, height )
    endfunction

    function SetLayoutFrameScale takes integer pFrame, real scale returns integer
        return SetCLayoutFrameScale( pFrame, scale )
    endfunction

    function SetFrameVertexColour takes integer pFrame, integer colour returns integer
        return SetCSimpleRegionVertexColour( pFrame, colour )
    endfunction

    function SetFrameVertexColourEx takes integer pFrame, integer alpha, integer red, integer blue, integer green returns integer
        return SetCSimpleRegionVertexColourEx( pFrame, alpha, red, blue, green )
    endfunction

    function GetFrameSkinByName takes string name, integer id returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "GetSkinByName" ) )

        if addr != 0 and name != "" then
            return fast_call_2( addr, GetStringAddress( name ), id )
        endif

        return 0
    endfunction

    function DestroyFrame takes integer pFrame returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "DestroyFrame" ) )

        if addr != 0 and pFrame != 0 then
            return this_call_2( addr, pFrame, 1 )
        endif

        return 0
    endfunction

    function GetFrameState takes integer pFrame, integer state returns boolean
        if pFrame != 0 then
            return BitwiseAnd( state, ReadRealMemory( pFrame + 0x1D4 ) ) == state
        endif

        return false
    endfunction
    
    function IsFrameEnabled takes integer pFrame returns boolean
        return GetFrameState( pFrame, 1 )
    endfunction

    function SetFrameState takes integer pFrame, boolean flag returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "SetFrameState" ) )

        if addr != 0 and pFrame != 0 then
            return this_call_2( addr, pFrame, B2I( flag ) )
        endif

        return 0
    endfunction

    function EnableFrame takes integer pFrame returns integer
        return SetFrameState( pFrame, true )
    endfunction
    
    function DisableFrame takes integer pFrame returns integer
        return SetFrameState( pFrame, false )
    endfunction

    function GetFrameTextByName takes string name, integer id returns string
        return GetCSimpleFontTextByName( name, id )
    endfunction

    function SetFrameTextColour takes integer pFrame, integer colour returns integer
        return SetCTextFrameTextColour( pFrame, colour )
    endfunction

    function SetFrameTextColourEx takes integer pFrame, integer alpha, integer red, integer blue, integer green returns integer
        return SetCTextFrameTextColourEx( pFrame, alpha, red, green, blue )
    endfunction

    function FindLayerUnderCursor takes nothing returns integer
        return FindCLayerUnderCursor( )
    endfunction
    
    function ClickCControl takes integer pFrame, integer buttonType returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "ClickCControl" ) )

        if addr != 0 and pFrame != 0 then
            return this_call_2( addr, pFrame, buttonType )
        endif

        return 0
    endfunction

    function ClickFrameEx takes integer pFrame, integer buttonType returns integer
        // LButton = 0x1 | RButton = 0x4
        local string f_name = ""

        if pFrame != 0 then
            set f_name = GetFrameTypeName( pFrame )
        
            if f_name != "CSimpleButton" and f_name != "CCommandButton" then
                return ClickCControl( pFrame, buttonType )
            else
                return ClickCSimpleButton( pFrame, buttonType )
            endif
        endif

        return 0
    endfunction
    
    function ClickFrame takes integer pFrame returns integer
        return ClickFrameEx( pFrame, 1 )
    endfunction

    function SetFrameModel takes integer pFrame, string model, integer modeltype, boolean flag returns integer
        local string f_name = GetFrameTypeName( pFrame ) // fid = GetFrameType( pFrame )

        if f_name == "CModelFrame" then // 15
            return AddCModelFrameModel( pFrame, model, modeltype )
    elseif f_name == "CSpriteFrame" then // 25
            return SetCSpriteFrameArt( pFrame, model, modeltype, flag )
    elseif f_name == "CStatusBar" then // 40
            return SetCStatusBarArt( pFrame, model, modeltype )
        endif

        return 0
    endfunction

    function GetFrameAlpha takes integer pFrame returns integer
        local integer fid = GetFrameType( pFrame )

        if fid > 0 then
            return ReadRealMemory( pFrame + 0xAC )
        endif

        return 0
    endfunction

    function UpdateFrame takes integer pFrame returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "UpdateFrame" ) )

        if addr != 0 and pFrame != 0 then
            return this_call_2( addr, pFrame, 0 )
        endif

        return 0
    endfunction

    function SetFrameStepValue takes integer pFrame, real step returns nothing
        local string f_name = GetFrameTypeName( pFrame )

        if f_name == "CSlider" then // fid == 24
            call WriteRealMemory( pFrame + 0x1F8, SetRealIntoMemory( step ) )
        endif
    endfunction

    function GetFrameParent takes integer pFrame returns integer
        local integer fid  = GetFrameType( pFrame )
        local integer pOff = 0

        if fid > 0 then
            if not IsFrameLayout( pFrame ) then
                set pOff = 0x20
            else
                set pOff = 0x68 // if 1.29+ set pOff = 0x70
            endif

            if pOff > 0 then
                return ReadRealMemory( pFrame + pOff )
            endif
        endif

        return 0
    endfunction

    function SetFrameParent takes integer pFrame, integer pParentFrame returns integer
        if GetFrameType( pFrame ) > 0 and GetFrameType( pParentFrame ) > 0 then
            if IsFrameLayout( pFrame ) then
                if IsFrameLayout( pParentFrame ) then
                    return SetCSimpleFrameParent( pFrame, pParentFrame )
                endif
            else
                if IsFrameLayout( pParentFrame ) then
                    return SetCLayerOwner( pFrame, pParentFrame )
                endif
            endif
        endif

        return 0
    endfunction

    function GetFrameName takes integer pFrame returns string
        local integer fid   = GetFrameType( pFrame )
        local integer pText = 0

        if fid > 0 then
            if IsFrameLayout( pFrame ) then
                set pText = pFrame + 0x7C  // if 1.29+  0x80
            else
                set pText = pFrame + 0x160 // if 1.29+ 0x16C
            endif

            if pText > 0 then
                return ToJString( ReadRealMemory( pText ) )
            endif
        endif

        return ""
    endfunction

    function SetFrameTexture takes integer pFrame, string texturepath, boolean flag returns integer
        local string f_name = GetFrameTypeName( pFrame )

        if f_name == "CBackdropFrame" then // 1
            return SetCBackDropFrameTexture( pFrame, texturepath, flag )
    elseif f_name == "CSimpleStatusBar" then // 39
            return SetCSimpleStatusBarTexture( pFrame, texturepath, flag )
    elseif f_name == "CSimpleTexture" then // 64
            return SetCSimpleTextureTexture( pFrame, texturepath, flag )
        endif

        return 0
    endfunction

    function SetFrameScale takes integer pFrame, real scale returns integer
        local string f_name = GetFrameTypeName( pFrame )

        if f_name != "" then
            if f_name == "CSimpleFontString" then // 19
                return SetCSimpleFontStringScale( pFrame, scale )
        elseif f_name == "CSimpleGlueFrame" then // 21
                return SetCSimpleGlueFrameScale( pFrame, scale )
        elseif f_name == "CSimpleMessageFrame" or f_name == "CSimpleStatusBar" then // 23 | 39
                return SetCSimpleFrameScale( pFrame, scale )
            else
                return SetLayoutFrameScale( pFrame, scale )
            endif
        endif

        return 0
    endfunction
    
    function GetFrameValue takes integer pFrame returns real
        local string f_name = GetFrameTypeName( pFrame )
        local integer pOff = 0

        if f_name == "CSlider" then // 24
            set pOff = 0x500 // if 1.29+ 0x516
    elseif f_name == "CSimpleStatusBar" then // 39
            set pOff = 0x130 // if 1.29+ 0x12C
    elseif f_name == "CStatusBar" then // 40
            set pOff = 0x1BC // if 1.29+ 0x1CC
        endif

        if pOff != 0 then
            return ReadRealFloat( pFrame + pOff )
        endif

        return 0.
    endfunction

    function SetFrameValue takes integer pFrame, real value returns integer
        local string f_name = GetFrameTypeName( pFrame )

        if f_name == "CSlider" then // 24
            return SetCSliderCurrentValue( pFrame, value )
    elseif f_name == "CSimpleStatusBar" then // 39
            return SetCSimpleStatusBarValue( pFrame, value )
    elseif f_name == "CStatusBar" then // 40
            return SetCStatusBarValue( pFrame, value )
        endif

        return 0
    endfunction

    function SetFrameMinMaxValue takes integer pFrame, real minval, real maxval returns integer
        local string f_name = GetFrameTypeName( pFrame )
        local real cur_val      = 0.
        local real new_val      = 0.

        if f_name != "" and minval < maxval then
            if f_name == "CSlider" then // 24
                call WriteRealMemory( pFrame + 0x1EC, SetRealIntoMemory( minval ) )
                call WriteRealMemory( pFrame + 0x1F0, SetRealIntoMemory( maxval ) )
                set cur_val = GetRealFromMemory( ReadRealMemory( pFrame + 0x1F4 ) )

                if minval <= cur_val then
                    if cur_val > maxval then
                        set new_val = maxval
                    endif
                else
                    set new_val = minval
                endif

                return SetCSliderCurrentValue( pFrame, new_val )
            endif
        
            if f_name == "CSimpleStatusBar" then // 39
                return SetCSimpleStatusBarMinMaxValue( pFrame, minval, maxval )
            endif

            if f_name == "CStatusBar" then // 40
                return SetCStatusBarMinMaxValue( pFrame, minval, maxval )
            endif
        endif

        return 0
    endfunction
    //===========================================

    // Frame Point API Engine
    function SetFrameFont takes integer pFrame, string filename, real height, integer flag returns integer
        local string f_name = GetFrameTypeName( pFrame )

        if f_name != "" then
            if f_name == "CEditBox" then // 6
                return SetCEditBoxFont( pFrame, filename, height, flag )
        elseif f_name == "CSimpleFontString" then // 19
                return SetCSimpleFontStringFont( pFrame, filename, height, flag )
        elseif f_name == "CSimpleMessageFrame" then // 23
                return SetCSimpleMessageFrameFont( pFrame, filename, height, flag )
            else
                if not IsFrameLayoutByType( pFrame, GetFrameType( pFrame ) ) then
                    return SetLayerFont( pFrame, filename, height, flag )
                endif
            endif
        endif

        return 0
    endfunction
    
    function GetFrameWidth takes integer pFrame returns real
        local string f_name = GetFrameTypeName( pFrame )

        if f_name != "" then
            return GetRealFromMemory( ReadRealMemory( pFrame + 0x58 ) )
        endif

        return 0.
    endfunction

    function GetFrameHeight takes integer pFrame returns real
        local string f_name = GetFrameTypeName( pFrame )

        if f_name != "" then
            if f_name == "CModelFrame" then // 15
                return GetCModelFrameHeight( pFrame )
        elseif f_name == "CSimpleFontString" then // 19
                return GetCSimpleFontStringHeight( pFrame )
        elseif f_name == "CSpriteFrame" then // 25
                return GetCSpriteFrameHeight( pFrame )
        elseif f_name == "CTextFrame" then // 29
                return GetCTextFrameHeight( pFrame )
            else
                return GetCLayoutFrameHeight( pFrame )
            endif
        endif

        // return GetRealFromMemory( ReadRealMemory( pFrame + 0x5C ) )
        return 0.
    endfunction

    function GetFramePoint takes integer pFrame, integer point returns integer
        local string f_name = GetFrameTypeName( pFrame )

        if f_name != "" then
            return ReadRealMemory( pFrame + 0x4 * point + 0x8 )
        endif

        return 0
    endfunction

    // Frame Absolute Point API
    function GetFrameAbsolutePoint takes integer pFrame, integer point returns integer
        return GetFramePoint( pFrame, point )
    endfunction

    function GetFrameAbsolutePointX takes integer pFrame, integer point returns real
        local integer pFramePoint = GetFramePoint( pFrame, point )

        if pFramePoint > 0 then
            return GetRealFromMemory( ReadRealMemory( pFramePoint + 0x4 ) )
        endif

        return 0.
    endfunction

    function GetFrameAbsolutePointY takes integer pFrame, integer point returns real
        local integer pFramePoint = GetFramePoint( pFrame, point )

        if pFramePoint > 0 then
            return GetRealFromMemory( ReadRealMemory( pFramePoint + 0x8 ) )
        endif

        return 0.
    endfunction
    //===========================================

    // Frame Relative Point API
    function GetFrameRelativePoint takes integer pFrame, integer point returns integer
        return GetFramePoint( pFrame, point )
    endfunction

    function GetFrameRelativePointParent takes integer pFrame, integer point returns integer
        local integer pFramePoint = GetFramePoint( pFrame, point )

        if pFramePoint > 0 then
            return ReadRealMemory( pFramePoint + 0x4 )
        endif

        return 0
    endfunction

    function GetFramePointRelativePoint takes integer pFrame, integer point returns integer
        local integer pFramePoint = GetFramePoint( pFrame, point )

        if pFramePoint > 0 then
            return ReadRealMemory( pFramePoint + 0x8 )
        endif

        return 0
    endfunction

    function GetFrameRelativePointX takes integer pFrame, integer point returns real
        local integer pFramePoint = GetFramePoint( pFrame, point )

        if pFramePoint > 0 then
            return GetRealFromMemory( ReadRealMemory( pFramePoint + 0xC ) )
        endif

        return 0.
    endfunction

    function GetFrameRelativePointY takes integer pFrame, integer point returns real
        local integer pFramePoint = GetFramePoint( pFrame, point )

        if pFramePoint > 0 then
            return GetRealFromMemory( ReadRealMemory( pFramePoint + 0x10 ) )
        endif

        return 0.
    endfunction
    //===========================================

    //===========================================

    // Frame Text API Engine
    function GetFrameTextMaxLength takes integer pFrame returns integer
        local string f_name = GetFrameTypeName( pFrame )

        if f_name == "CEditBox" then // 6
            return ReadRealMemory( pFrame + 0x1F0 )
        endif

        return 0
    endfunction

    function SetFrameMaxTextLength takes integer pFrame, integer length returns nothing
        local string f_name = GetFrameTypeName( pFrame )

        if f_name == "CEditBox" then // 6
            call WriteRealMemory( pFrame + 0x1F0, length )
        endif
    endfunction

    function GetFrameTextLength takes integer pFrame returns integer
        local string f_name = GetFrameTypeName( pFrame )

        if f_name == "CEditBox" then // 6
            return ReadRealMemory( pFrame + 0x1F4 )
        endif

        return 0
    endfunction

    function GetFrameText takes integer pFrame returns string
        local string f_name = GetFrameTypeName( pFrame )
        local integer pFrameText = 0

        if f_name != "" then
            if f_name == "CEditBox" then // 6
                set pFrameText = ReadRealMemory( pFrame + 0x1E4 )
        elseif f_name == "CSimpleFontString" then // 19
                set pFrameText = ReadRealMemory( pFrame + 0x01C )
        elseif f_name == "CTextArea" then // 27
                set pFrameText = ReadRealMemory( pFrame + 0x230 )
        elseif f_name == "CTextFrame" then // 29
                set pFrameText = ReadRealMemory( pFrame + 0x1E8 )
            endif

            if pFrameText > 0 then
                return ToJString( pFrameText )
            endif
        endif

        return ""
    endfunction

    function SetFrameText takes integer pFrame, string text returns integer
        local string f_name = GetFrameTypeName( pFrame )

        if f_name != "" then
            if f_name == "CEditBox" or f_name == "CGlueEditBoxWar3" or f_name == "CSlashChatBox" then // 6 | 36 | 37
                return SetCEditBoxText( pFrame, text )
        elseif f_name == "CSimpleFontString" then // 19
                return SetCSimpleFontText( pFrame, text )
        elseif f_name == "CTextArea" then // 27
                return SetCTextAreaText( pFrame, text )
        elseif f_name == "CTextButtonFrame" or f_name == "CTextFrame" or f_name == "CGlueTextButtonWar3" or f_name == "CTimerTextFrame" then // 28 | 29 | 33 | 38
                return SetCTextFrameText( pFrame, text )
            endif
        endif

        return 0
    endfunction
    //===========================================

    function IsReplay takes nothing returns boolean
        return GetCFrameByName( "ReplayVisionMenu", 0 ) != 0
    endfunction

    function SetAllyCheckbox takes integer mode returns nothing
        local integer i = 0
        local integer pAllyCheckBoxAddr

        loop
            exitwhen i > 11
            set pAllyCheckBoxAddr = GetCFrameByName( "UnitsCheckBox", i )

            if pAllyCheckBoxAddr > 0 then
                set pAllyCheckBoxAddr = pAllyCheckBoxAddr + 0x1D4

                if BitwiseAnd( ReadRealMemory( pAllyCheckBoxAddr ), mode ) == 0 then // BitwiseAnd( ReadRealMemory( pAllyCheckBoxAddr ), 1 ) == 0
                    call WriteRealMemory( pAllyCheckBoxAddr, BitwiseOr( ReadRealMemory( pAllyCheckBoxAddr ), mode ) )
                endif
            endif

            set i = i + 1
        endloop
    endfunction

    function EnableAllyCheckbox takes nothing returns nothing
        call SetAllyCheckbox( 1 )
    endfunction

    function DisableAllyCheckbox takes nothing returns nothing
        call SetAllyCheckbox( 0 )
    endfunction

    function DisableSaveGameMenu takes nothing returns nothing
        // SaveButton frame and menu are not rendered in the first seconds of init.
        // Thus, this function MUST be called with a delay after map init.
        local integer pSaveGameSaveButton = GetCFrameByName( "SaveGameFileEditBox", 0 )

        if pSaveGameSaveButton > 0 then
            call WriteRealMemory( pSaveGameSaveButton + 0x1D4, 0 )
            call WriteRealMemory( pSaveGameSaveButton + 0x108, 0 )
            call WriteRealMemory( pSaveGameSaveButton + 0x1E8, 0 )
            
            set pSaveGameSaveButton = GetCFrameByName( "FileListFrame", 0 )
            if pSaveGameSaveButton > 0 then
                call WriteRealMemory( pSaveGameSaveButton + 0x10C, 0x3B03123E )
            endif
        endif
    endfunction
    
    function Init_MemHackFrameAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "GetTooltipFrame" ), pGameDLL + 0x337D80 )
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "GetSkinByName" ),   pGameDLL + 0x320070 )
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "DestroyFrame" ),    pGameDLL + 0x6070B0 )
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "SetFrameState" ),   pGameDLL + 0x602580 )
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "ClickCControl" ),   pGameDLL + 0x6026C0 )
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "UpdateFrame" ),     pGameDLL + 0x606460 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "GetTooltipFrame" ), pGameDLL + 0x337240 )
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "GetSkinByName" ),   pGameDLL + 0x31F530 )
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "DestroyFrame" ),    pGameDLL + 0x606910 )
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "SetFrameState" ),   pGameDLL + 0x336C20 )
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "ClickCControl" ),   pGameDLL + 0x601F20 )
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "UpdateFrame" ),     pGameDLL + 0x605CC0 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "GetTooltipFrame" ), pGameDLL + 0x399720 )
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "GetSkinByName" ),   pGameDLL + 0x324AD0 )
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "DestroyFrame" ),    pGameDLL + 0x0A1870 )
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "SetFrameState" ),   pGameDLL + 0x0A95F0 )
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "ClickCControl" ),   pGameDLL + 0x0BE3A0 )
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "UpdateFrame" ),     pGameDLL + 0x0BD630 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "GetTooltipFrame" ), pGameDLL + 0x3B6ED0 )
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "GetSkinByName" ),   pGameDLL + 0x342220 )
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "DestroyFrame" ),    pGameDLL + 0x0F55D0 )
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "SetFrameState" ),   pGameDLL + 0x112030 )
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "ClickCControl" ),   pGameDLL + 0x112100 )
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "UpdateFrame" ),     pGameDLL + 0x111390 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "GetTooltipFrame" ), pGameDLL + 0x3EAFC0 )
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "GetSkinByName" ),   pGameDLL + 0x3761E0 )
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "DestroyFrame" ),    pGameDLL + 0x123C20 )
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "SetFrameState" ),   pGameDLL + 0x1406E0 )
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "ClickCControl" ),   pGameDLL + 0x1407B0 )
                call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "UpdateFrame" ),     pGameDLL + 0x13F9B0 )
            endif

            call SaveInteger( MemHackTable, StringHash( "FrameAPI" ), StringHash( "TooltipUberFrame" ), GetTooltipUberFrame( ) )
        endif
    endfunction
endlibrary

library MemoryHackUIAPI
    globals
        constant integer ANCHOR_TOPLEFT     = 0
        constant integer ANCHOR_TOP         = 1
        constant integer ANCHOR_TOPRIGHT    = 2
        constant integer ANCHOR_LEFT        = 3
        constant integer ANCHOR_CENTER      = 4
        constant integer ANCHOR_RIGHT       = 5
        constant integer ANCHOR_BOTTOMLEFT  = 6
        constant integer ANCHOR_BOTTOM      = 7
        constant integer ANCHOR_BOTTOMRIGHT = 8
        boolean IsGameUIEnabled             = true
    endglobals

    function SetUIFramePoint takes integer pFrame, integer point, integer pParentFrame, integer relativePoint, real x, real y returns integer
        if pFrame != 0 and pParentFrame != 0 then
            return SetCLayoutFramePoint( GetFrameLayoutByType( pFrame, GetFrameType( pFrame ) ), point, GetFrameLayoutByType( pParentFrame, GetFrameType( pParentFrame ) ), relativePoint, x, y )
        endif

        return 0
    endfunction

    function HideUI takes nothing returns nothing
        local integer pRootFrame = GetRootFrame( )

        if pRootFrame != 0 then
            call SetUIFramePoint( GetUIUpperButtonBarFrame( ), ANCHOR_TOPLEFT, pRootFrame, ANCHOR_TOPLEFT, 0.0, 1.0 ) // crash
            call SetUIFramePoint( GetUIResourceBarFrame( ), ANCHOR_TOPRIGHT, pRootFrame, ANCHOR_TOPRIGHT, 0.0, 1.0 ) // crash

            call SetUIFramePoint( GetUISimpleConsole( ), ANCHOR_TOPLEFT, pRootFrame, ANCHOR_TOPLEFT, 10.0, 0.0 )
            call SetUIFramePoint( GetUISimpleConsole( ), ANCHOR_TOPRIGHT, pRootFrame, ANCHOR_TOPRIGHT, -10.0, 0.0 )

            call SetUIFramePoint( GetUIPortrait( ), ANCHOR_BOTTOMLEFT, pRootFrame, ANCHOR_BOTTOMLEFT, 1.0, 1.0 )
            call SetUIFramePoint( GetUIMinimap( ), ANCHOR_BOTTOMLEFT, pRootFrame, ANCHOR_BOTTOMLEFT, 1.0, 1.0 )

            call SetUIFramePoint( GetUIPeonBar( ), ANCHOR_BOTTOMLEFT, pRootFrame, ANCHOR_BOTTOMLEFT, 1.0, 1.0 ) // crash
            call SetUIFramePoint( GetUIHeroBar( ), ANCHOR_TOPLEFT, pRootFrame, ANCHOR_TOPLEFT, 0.0, 1.0 ) // crash

            call SetUIFramePoint( GetUITimeOfDayIndicator( ), ANCHOR_BOTTOMLEFT, pRootFrame, ANCHOR_BOTTOMLEFT, 1.0, 1.0 )
            call SetUIFramePoint( ReadRealMemory( GetUITimeOfDayIndicator( ) + 0x1B0 ), ANCHOR_TOP, pRootFrame, ANCHOR_TOP, 1.0, 0.0 ) // TimeOfDayIndicator UBERTIP
            call SetUIFramePoint( ReadRealMemory( GetUIInfoBar( ) + 0x14C ), ANCHOR_BOTTOMRIGHT, pRootFrame, ANCHOR_TOPLEFT, 1.0, 0.0 ) // ConsoleInventoryCoverTexture
            call HideFrame( GetUITimeOfDayIndicator( ) )
        endif
    endfunction

    function ShowUI takes nothing returns nothing
        local integer pRootFrame = GetRootFrame( )

        if pRootFrame != 0 then
            call SetUIFramePoint( GetUIUpperButtonBarFrame( ), ANCHOR_TOPLEFT, pRootFrame, ANCHOR_TOPLEFT, 0.0, 0.0 )
            call SetUIFramePoint( GetUIResourceBarFrame( ), ANCHOR_TOPRIGHT, pRootFrame, ANCHOR_TOPRIGHT, 0.0, 0.0 )

            call SetUIFramePoint( GetUISimpleConsole( ), ANCHOR_TOPLEFT, pRootFrame, ANCHOR_TOPLEFT, 0.0, 0.0 )
            call SetUIFramePoint( GetUISimpleConsole( ), ANCHOR_TOPRIGHT, pRootFrame, ANCHOR_TOPRIGHT, 0.0, 0.0 )

            call SetUIFramePoint( GetUIPortrait( ), ANCHOR_BOTTOMLEFT, pRootFrame, ANCHOR_BOTTOMLEFT, 0.207500, 0.030625 )
            call SetUIFramePoint( GetUIMinimap( ), ANCHOR_BOTTOMLEFT, pRootFrame, ANCHOR_BOTTOMLEFT, 0.009375, 0.006875 )

            call SetUIFramePoint( GetUIPeonBar( ), ANCHOR_BOTTOMLEFT, pRootFrame, ANCHOR_BOTTOMLEFT, 0.003750, 0.170000 )
            call SetUIFramePoint( GetUIHeroBar( ), ANCHOR_TOPLEFT, pRootFrame, ANCHOR_TOPLEFT, 0.003750, -0.026250 )

            call SetUIFramePoint( GetUITimeOfDayIndicator( ), ANCHOR_BOTTOMLEFT, pRootFrame, ANCHOR_BOTTOMLEFT, 0.0, 0.0 )
            call SetUIFramePoint( ReadRealMemory( GetUITimeOfDayIndicator( ) + 0x1B0 ), ANCHOR_TOP, pRootFrame, ANCHOR_TOP, 0.0, 0.0 ) // TimeOfDayIndicator UBERTIP
            call SetUIFramePoint( ReadRealMemory( GetUIInfoBar( ) + 0x14C ), ANCHOR_BOTTOMRIGHT, pRootFrame, ANCHOR_TOPLEFT, -0.200000, 0.0 ) // ConsoleInventoryCoverTexture
            call ShowFrame( GetUITimeOfDayIndicator( ) )
        endif
    endfunction

    function EditBlackBorders takes real topX, real topY, real botX, real botY returns nothing
        local integer pRootFrame        = GetRootFrame( )
        local integer pWorldFrameWar3   = GetUIWorldFrameWar3( )// + 0xB4

        if pRootFrame != 0 then
            call SetUIFramePoint( pWorldFrameWar3, ANCHOR_TOPRIGHT, pRootFrame, ANCHOR_TOPRIGHT, topX, topY )
            call SetUIFramePoint( pWorldFrameWar3, ANCHOR_BOTTOMLEFT, pRootFrame, ANCHOR_BOTTOMLEFT, botX, botY )
        endif
    endfunction

    function HideBlackBorders takes nothing returns nothing
        call EditBlackBorders( 0., 0., 0., 0. )
    endfunction
    
    function ShowBlackBorders takes nothing returns nothing
        call EditBlackBorders( 0., -.02, 0., .13 )
    endfunction

    function EditMiniMap takes integer point, real topX, real topY, real botX, real botY returns nothing
        local integer pRootFrame    = GetRootFrame( )
        local integer pMiniMapFrame = GetUIMinimap( )// + 0xB4

        if pRootFrame > 0 then
            call SetUIFramePoint( pMiniMapFrame, ANCHOR_TOPRIGHT, pRootFrame, point, topX, topY )
            call SetUIFramePoint( pMiniMapFrame, ANCHOR_BOTTOMLEFT, pRootFrame, point, botX, botY )
        endif
    endfunction

    function HideMiniMap takes nothing returns nothing
        local real xMul = .8 / GetWindowWidth( )
        local real yMul = .6 / GetWindowHeight( )

        call EditMiniMap( ANCHOR_TOPRIGHT, -2. * xMul + xMul, 0., -2. * xMul, -yMul )
    endfunction
    
    function ShowMiniMap takes nothing returns nothing
        call EditMiniMap( ANCHOR_BOTTOMLEFT, 0.14875, 0.145, 0.009375, 0.006875 )
    endfunction

    function EditCommandBarButton takes integer row, integer column, integer anchor, real offsetX, real offsetY, real width, real height returns nothing
        local integer pButtonFrame = GetSkillBarButtonXY( row, column )
        local integer pRootFrame = GetRootFrame( )

        if pButtonFrame > 0 then
            if width >= 0. then
                call SetFrameWidth( pButtonFrame, width )
            endif

            if height >= 0. then
                call SetFrameHeight( pButtonFrame, height )
            endif

            call SetUIFramePoint( pButtonFrame, ANCHOR_TOPLEFT, pRootFrame, anchor, offsetX, -offsetY )
        endif
    endfunction

    function EditItemBarButton takes integer buttonId, integer anchor, real offsetX, real offsetY, real width, real height returns nothing
        local integer pButtonFrame = GetItemBarButton( buttonId )
        local integer pRootFrame = GetRootFrame( )

        if pButtonFrame > 0 then
            if width >= 0. then
                call SetFrameWidth( pButtonFrame, width )
            endif

            if height >= 0. then
                call SetFrameHeight( pButtonFrame, height )
            endif

            call SetUIFramePoint( pButtonFrame, ANCHOR_TOPLEFT, pRootFrame, anchor, offsetX, -offsetY )
        endif
    endfunction

    function EditMinimapButton takes integer buttonId, integer anchor, real offsetX, real offsetY, real width, real height returns nothing
        local integer pButtonFrame = GetMinimapButton( buttonId )
        local integer pRootFrame = GetRootFrame( )

        if pButtonFrame > 0 then
            if width >= 0. then
                call SetFrameWidth( pButtonFrame, width )
            endif

            if height >= 0. then
                call SetFrameHeight( pButtonFrame, height )
            endif

            call SetUIFramePoint( pButtonFrame, ANCHOR_TOPLEFT, pRootFrame, anchor, offsetX, -offsetY )
        endif
    endfunction

    function EditUpperButtonBarButton takes integer buttonId, integer anchor, real offsetX, real offsetY, real width, real height returns nothing
        local integer pButtonFrame = GetUpperButtonBarButton( buttonId )
        local integer pRootFrame = GetRootFrame( )

        if pButtonFrame > 0 then
            if width >= 0. then
                call SetFrameWidth( pButtonFrame, width )
            endif

            if height >= 0. then
                call SetFrameHeight( pButtonFrame, height )
            endif
            
            if buttonId == 0 then
                call SetUIFramePoint( pButtonFrame, ANCHOR_TOPLEFT, pRootFrame, anchor, offsetX, -offsetY )
            else
                call SetUIFramePoint( pButtonFrame, ANCHOR_LEFT, pRootFrame, anchor, offsetX, -( offsetY + GetFrameHeight( pButtonFrame ) / 2. ) )
            endif
        endif
    endfunction

    function EditHeroBarButton takes integer buttonId, integer anchor, real offsetX, real offsetY, real width, real height returns nothing
        local integer pButtonFrame = GetHeroBarButton( buttonId )
        local integer pRootFrame = GetRootFrame( )

        if pButtonFrame > 0 then
            if width >= 0. then
                call SetFrameWidth( pButtonFrame, width )
            endif

            if height >= 0. then
                call SetFrameHeight( pButtonFrame, height )
            endif

            call SetUIFramePoint( pButtonFrame, ANCHOR_TOPLEFT, pRootFrame, anchor, offsetX, -offsetY )
        endif
    endfunction

    function EditHeroBarHealthBar takes integer buttonId, integer anchor, real offsetX, real offsetY, real width, real height returns nothing
        local integer pHealthFrame = GetHeroBarHealthBar( buttonId )
        local integer pRootFrame = GetRootFrame( )

        if pHealthFrame > 0 then
            if width >= 0. then
                call SetFrameWidth( pHealthFrame, width )
            endif

            if height >= 0. then
                call SetFrameHeight( pHealthFrame, height )
            endif

            call SetUIFramePoint( pHealthFrame, ANCHOR_TOP, pRootFrame, anchor, offsetX + GetFrameWidth( pHealthFrame ) / 2., -offsetY )
        endif
    endfunction

    function EditHeroBarManaBar takes integer buttonId, integer anchor, real offsetX, real offsetY, real width, real height returns nothing
        local integer pManaFrame = GetHeroBarManaBar( buttonId )
        local integer pRootFrame = GetRootFrame( )

        if pManaFrame > 0 then
            if width >= 0. then
                call SetFrameWidth( pManaFrame, width )
            endif

            if height >= 0. then
                call SetFrameHeight( pManaFrame, height )
            endif

            call SetUIFramePoint( pManaFrame, ANCHOR_TOP, pRootFrame, anchor, offsetX + GetFrameWidth( pManaFrame ) / 2., -offsetY )
        endif
    endfunction

    function EditTooltipUber takes integer anchor, real offsetX, real offsetY, real width returns nothing
        local integer pTooltipUberFrame = GetTooltipUberFrame( )
        local integer pRootFrame        = GetRootFrame( )

        if pTooltipUberFrame != 0 then
            if width >= 0. then
                call SetFrameWidth( pTooltipUberFrame, width ) // Borders
                call SetFrameWidth( ReadRealMemory( pTooltipUberFrame + 0x180 ), width ) // Text
            endif
            //call SetUIFramePoint( pTooltipUberFrame, ANCHOR_BOTTOMRIGHT, pRootFrame, anchor, offsetX + GetFrameWidth( pTooltipUberFrame ), -( offsetY + GetFrameHeight( pTooltipUberFrame ) ) ) // offsetX = 0, offsetY = 0 - top left corner
            call SetUIFramePoint( pTooltipUberFrame, ANCHOR_BOTTOMRIGHT, pRootFrame, anchor, offsetX, -offsetY ) // offsetX = 0, offsetY = 0 - bottom right corner
        endif
    endfunction

    function ShowAllUI takes nothing returns nothing
        call ShowBlackBorders( )
        call ShowUI( )
        call ShowMiniMap( )
    endfunction
    
    function HideAllUI takes nothing returns nothing
        call HideBlackBorders( )
        call HideUI( )
        call HideMiniMap( )
    endfunction

    function ToggleUI takes nothing returns nothing
        set IsGameUIEnabled = not IsGameUIEnabled

        if IsGameUIEnabled then
            call ShowAllUI( )
        else
            call HideAllUI( )
        endif
    endfunction
    
    function Init_MemHackUIAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
        elseif PatchVersion == "1.26a" then
        elseif PatchVersion == "1.27a" then
        elseif PatchVersion == "1.27b" then
        elseif PatchVersion == "1.28f" then
            endif
        endif
    endfunction
endlibrary

library MemoryHackCASpriteBaseAPI
    function GetSpriteBaseType takes integer pSpriteBase returns integer
        local integer vtable = 0

        if pSpriteBase != 0 then
            set vtable = ReadRealMemory( pSpriteBase )

            if vtable != 0 then
                if vtable == LoadInteger( MemHackTable, StringHash( "CSpriteMini" ), StringHash( "vtableBase" ) ) then
                    return 1
            elseif vtable == LoadInteger( MemHackTable, StringHash( "CSpriteMini" ), StringHash( "vtableExt" ) ) then
                    return 1
            elseif vtable == LoadInteger( MemHackTable, StringHash( "CSpriteUber" ), StringHash( "vtableBase" ) ) then
                    return 2
            elseif vtable == LoadInteger( MemHackTable, StringHash( "CSpriteUber" ), StringHash( "vtableExt" ) ) then
                    return 2
                endif
            endif
        endif

        return 0
    endfunction

    function GetSpriteBaseModelComplex takes integer pSpriteBase returns integer
        //pSpriteBase->pModelComplex | pSpriteBase[8]
        if pSpriteBase != 0 then
            return ReadRealMemory( pSpriteBase + 0x20 )
        endif

        return 0
    endfunction

    function GetSpriteBaseAnimComplex takes integer pSpriteBase returns integer
        // pModelComplex->pAnimationComplex | pModelComplex[38]
        local integer pData = GetSpriteBaseModelComplex( pSpriteBase )

        if pData != 0 then
            return ReadRealMemory( pSpriteBase + 0x98 )
        endif

        return 0
    endfunction
    
    function GetSpriteBaseFloat takes integer pSpriteBase, integer offset returns real
        if pSpriteBase != 0 then
            return ReadRealFloat( pSpriteBase + offset )
        endif

        return 0.
    endfunction

    function SetSpriteBaseFloat takes integer pSpriteBase, integer offset, real value returns real
        if pSpriteBase != 0 then
            call WriteRealFloat( pSpriteBase + offset, value )
        endif

        return 0.
    endfunction

    function GetSpriteBaseX takes integer pSpriteBase returns real
        local integer s_type = GetSpriteBaseType( pSpriteBase )
        local integer offset = 0
        
        if s_type == 1 or s_type == 2 then
            if s_type == 1 then
                set offset = 0x88
            else
                set offset = 0xC0
            endif

            return GetSpriteBaseFloat( pSpriteBase, offset )
        endif

        return 0.
    endfunction

    function SetSpriteBaseX takes integer pSpriteBase, real x returns nothing
        local integer s_type = GetSpriteBaseType( pSpriteBase )
        local integer offset = 0

		if s_type == 1 or s_type == 2 then
			if s_type == 1 then
				set offset = 0x88
			else
				set offset = 0xC0
			endif

			call SetSpriteBaseFloat( pSpriteBase, offset, x )
		endif
    endfunction

    function GetSpriteBaseY takes integer pSpriteBase returns real
		local integer s_type = GetSpriteBaseType( pSpriteBase )
        local integer offset = 0
        
		if s_type == 1 or s_type == 2 then
			if s_type == 1 then
				set offset = 0x8C
			else
				set offset = 0xC4
			endif

			return GetSpriteBaseFloat( pSpriteBase, offset )
		endif

		return 0.
    endfunction

    function SetSpriteBaseY takes integer pSpriteBase, real y returns nothing
		local integer s_type = GetSpriteBaseType( pSpriteBase )
        local integer offset = 0

		if s_type == 1 or s_type == 2 then
			if s_type == 1 then
				set offset = 0x8C
			else
				set offset = 0xC4
			endif

			call SetSpriteBaseFloat( pSpriteBase, offset, y )
		endif
    endfunction

    function GetSpriteBaseZ takes integer pSpriteBase returns real
		local integer s_type = GetSpriteBaseType( pSpriteBase )
        local integer offset = 0

		if s_type == 1 or s_type == 2 then
			if s_type == 1 then
				set offset = 0x90
			else
				set offset = 0xC8
			endif

			return GetSpriteBaseFloat( pSpriteBase, offset )
		endif

		return 0.
    endfunction

    function SetSpriteBaseZ takes integer pSpriteBase, real z returns nothing
		local integer s_type = GetSpriteBaseType( pSpriteBase )
        local integer offset = 0

		if s_type == 1 or s_type == 2 then
			if s_type == 1 then
				set offset = 0x90
			else
				set offset = 0xC8
			endif

			call SetSpriteBaseFloat( pSpriteBase, offset, z )
		endif
    endfunction

    function SetSpriteBasePosition takes integer pSpriteBase, real x, real y, real z returns nothing
		local integer s_type = GetSpriteBaseType( pSpriteBase )
        local integer offset = 0

        if s_type == 1 or s_type == 2 then
            if s_type == 1 then
                set offset = pSpriteBase + 0x88
            else
                set offset = pSpriteBase + 0xC0
            endif

            call WriteRealFloat( pSpriteBase + 0x0, x )
            call WriteRealFloat( pSpriteBase + 0x4, y )
            call WriteRealFloat( pSpriteBase + 0x8, z )
        endif
    endfunction    

    function GetSpriteBaseTimeScale takes integer pSpriteBase returns real
		local integer s_type = GetSpriteBaseType( pSpriteBase )
        local integer pData = 0
        
		if s_type == 1 or s_type == 2 then
			if s_type == 1 then
                set pData = GetSpriteBaseAnimComplex( pSpriteBase )

                if pData != 0 then
                    return ReadRealFloat( pSpriteBase + 0x48 ) // pAnimationComplex->timescale | pAnimationComplex[18]
                endif
			else
				return ReadRealFloat( pSpriteBase + 0x190 )
			endif
		endif

        return 0.
    endfunction

    function SetSpriteBaseTimeScale takes integer pSpriteBase, real timescale returns nothing
		local integer s_type = GetSpriteBaseType( pSpriteBase )
        local integer pData = 0

		if s_type == 1 or s_type == 2 then
			if s_type == 1 then
                set pData = GetSpriteBaseAnimComplex( pSpriteBase )

                if pData != 0 then
                    call WriteRealFloat( pSpriteBase + 0x48, timescale ) // pAnimationComplex->timescale | pAnimationComplex[18]
                endif
			else
				call WriteRealFloat( pSpriteBase + 0x190, timescale )
			endif
		endif
    endfunction

    function GetSpriteBaseScale takes integer pSpriteBase returns real
		local integer s_type = GetSpriteBaseType( pSpriteBase )
        local integer offset = 0
        
		if s_type == 1 or s_type == 2 then
			if s_type == 1 then
				set offset = 0x94
			else
				set offset = 0xE8
			endif

			return ReadRealFloat( pSpriteBase + offset )
		endif
		
		return 0.
    endfunction

    function SetSpriteBaseScale takes integer pSpriteBase, real scale returns nothing
		local integer s_type = GetSpriteBaseType( pSpriteBase )
        local integer offset = 0
        
		if s_type == 1 or s_type == 2 then
			if s_type == 1 then
				set offset = 0x94
			else
				set offset = 0xE8
			endif

			call WriteRealFloat( pSpriteBase + offset, scale )
		endif
    endfunction

    function SetSpriteBaseMaterialScale takes integer pSpriteBase, real scaleX, real scaleY, real scaleZ returns nothing
		local integer s_type = GetSpriteBaseType( pSpriteBase )
        local integer pMatrix = 0
        
        if s_type == 1 or s_type == 2 then
            if s_type == 1 then
                set pMatrix = pSpriteBase + 0x64
            else
                set pMatrix = pSpriteBase + 0x108
            endif

			call WriteRealFloat( pMatrix + 0x00, scaleX )
            call WriteRealFloat( pMatrix + 0x10, scaleY )
            call WriteRealFloat( pMatrix + 0x20, scaleZ )
		endif
    endfunction

    function UpdateSpriteBase takes integer pSpriteBase returns nothing
		local integer s_type = GetSpriteBaseType( pSpriteBase )

        if s_type == 1 or s_type == 2 then
            call this_call_1( ReadRealMemory( ReadRealMemory( pSpriteBase ) + 0x14 ), pSpriteBase )
        endif
    endfunction

    function SetSpriteBasePositionEx takes integer pSpriteBase, real x, real y, real z returns nothing
        local integer pvector3 = 0
		local integer s_type = GetSpriteBaseType( pSpriteBase )

        if s_type == 1 or s_type == 2 then
            set pvector3 = LoadInteger( MemHackTable, StringHash( "CustomData" ), StringHash( "Vector3" ) )
            call WriteRealFloat( pvector3 + 0x0, x )
            call WriteRealFloat( pvector3 + 0x4, y )
            call WriteRealFloat( pvector3 + 0x8, z )

            call this_call_2( ReadRealMemory( ReadRealMemory( pSpriteBase ) + 0x1C ), pSpriteBase, pvector3 )
        endif
    endfunction

    function SetSpriteBaseScaleEx takes integer pSpriteBase, real scale returns nothing
		local integer s_type = GetSpriteBaseType( pSpriteBase )

        if s_type == 1 or s_type == 2 then
            call this_call_2( ReadRealMemory( ReadRealMemory( pSpriteBase ) + 0x24 ), pSpriteBase, SetRealIntoMemory( scale ) )
        endif
    endfunction

    function SetSpriteBaseTimeScaleEx takes integer pSpriteBase, real timescale returns nothing
		local integer s_type = GetSpriteBaseType( pSpriteBase )

        if s_type == 1 or s_type == 2 then
            call this_call_2( ReadRealMemory( ReadRealMemory( pSpriteBase ) + 0x28 ), pSpriteBase, SetRealIntoMemory( timescale ) )
        endif
    endfunction

    function SetSpriteBaseColourEx takes integer pSpriteBase, integer colour, boolean flag returns nothing
		local integer s_type = GetSpriteBaseType( pSpriteBase )
        local integer arg    = LoadInteger( MemHackTable, StringHash( "PointerArray" ), 0 )

        if arg != 0 and ( s_type == 1 or s_type == 2 ) then
            call WriteRealMemory( arg + 0x0, colour )
            call this_call_2( ReadRealMemory( ReadRealMemory( pSpriteBase ) + 0x30 ), pSpriteBase, arg + 0x0 )

            if flag then
                call UpdateSpriteBase( pSpriteBase )
            endif
        endif
    endfunction

    function SetSpriteBaseAlphaEx takes integer pSpriteBase, integer alpha, boolean flag returns nothing
		local integer s_type = GetSpriteBaseType( pSpriteBase )

        if s_type == 1 or s_type == 2 and alpha >= 0 and alpha <= 0xFF then
            call this_call_2( ReadRealMemory( ReadRealMemory( pSpriteBase ) + 0x34 ), pSpriteBase, alpha )

            if flag then
                call UpdateSpriteBase( pSpriteBase )
            endif
        endif
    endfunction

    function SetSpriteBaseAnimationByIndexWithRarity takes integer pSpriteBase, integer index, integer rarity returns nothing
        local integer addr   = LoadInteger( MemHackTable, StringHash( "CSpriteBase" ), StringHash( "SetAnimation" ) )
		local integer s_type = GetSpriteBaseType( pSpriteBase )

        if addr != 0 and ( s_type == 1 or s_type == 2 ) then
            call fast_call_3( addr, pSpriteBase, index, rarity )
        endif
    endfunction
    
    function SetSpriteBaseAnimationByIndex takes integer pSpriteBase, integer index returns nothing
        call SetSpriteBaseAnimationByIndexWithRarity( pSpriteBase, index, 0 )
    endfunction

    // Effect Rotation API Radians
    function GetSpriteBaseYawRad takes integer pSpriteBase returns real // Z | Yaw | returns Degrees!
		local integer s_type 	= GetSpriteBaseType( pSpriteBase )
        local integer pMatrix   = 0
        local real r11          = 0.
        local real r21          = 0.
        local real r31          = 0.
        local real yaw          = 0.
        local real pitch        = 0.

        if s_type == 1 or s_type == 2 then
            if s_type == 1 then
                set pMatrix = pSpriteBase + 0x64
            else
                set pMatrix = pSpriteBase + 0x108
            endif

            set r11   = ReadRealFloat( pMatrix +  0x0 )
            set r21   = ReadRealFloat( pMatrix +  0xC )
            set r31   = ReadRealFloat( pMatrix + 0x18 )
            set pitch = -Asin( r31 ) // Atan2( -r31, SquareRoot( Pow( r32, 2 ) + Pow( r33, 2 ) ) )
            set yaw   = -Atan2( r21, r11 )

            if yaw < 0 then
                set yaw = 6.28319 + yaw
            endif
        endif

        return yaw
    endfunction

    function GetSpriteBasePitchRad takes integer pSpriteBase returns real // Y | returns Degrees!
		local integer s_type 	= GetSpriteBaseType( pSpriteBase )
        local integer pMatrix   = 0
        local real r31          = 0.
        local real r32          = 0.
        local real r33          = 0.
        local real pitch        = 0.

        if s_type == 1 or s_type == 2 then
            if s_type == 1 then
                set pMatrix = pSpriteBase + 0x7C
            else
                set pMatrix = pSpriteBase + 0x120
            endif

            set r31   = ReadRealFloat( pMatrix + 0x0 )
            set r32   = ReadRealFloat( pMatrix + 0x4 )
            set r33   = ReadRealFloat( pMatrix + 0x8 )
            set pitch = -Asin( r31 ) // Atan2( -r31, SquareRoot( Pow( r32, 2 ) + Pow( r33, 2 ) ) )

            if r31 < 0. and r33 > 0. then
                set pitch = pitch
        elseif r31 < 0. and r33 < 0. then
                set pitch = 3.14159 - pitch
        elseif r31 > 0. and r33 < 0. then
                set pitch = 3.14159 - pitch
        elseif r31 > 0. and r33 > 0. then
                set pitch = 6.28319 + pitch
            endif
        endif
        
        return pitch
    endfunction

    function GetSpriteBaseRollRad takes integer pSpriteBase returns real // X | returns Degrees!
		local integer s_type 	= GetSpriteBaseType( pSpriteBase )
        local integer pMatrix   = 0
        local real r31          = 0.
        local real r32          = 0.
        local real r33          = 0.
        local real pitch        = 0.
        local real roll         = 0.

        if s_type == 1 or s_type == 2 then
            if s_type == 1 then
                set pMatrix = pSpriteBase + 0x7C
            else
                set pMatrix = pSpriteBase + 0x120
            endif

            set r31     = ReadRealFloat( pMatrix + 0x0 )
            set r32     = ReadRealFloat( pMatrix + 0x4 )
            set r33     = ReadRealFloat( pMatrix + 0x8 )
            set pitch   = -Asin( r31 )
            set roll    = Atan2( r32 / Cos( pitch ), r33 / Cos( pitch ) )

            if roll < 0. then
                set roll = 6.28319 + roll
            endif
        endif
        
        return roll
    endfunction

    function GetSpriteBaseFacingRad takes integer pSpriteBase returns real // Z | Yaw | returns Degrees!
        return GetSpriteBaseYawRad( pSpriteBase )
    endfunction

    function SetSpriteBaseSpaceRotationRad takes integer pSpriteBase, real yaw, real pitch, real roll returns nothing
		local integer s_type 	= GetSpriteBaseType( pSpriteBase )
        local integer pMatrix   = 0
        local real Sx = Sin( roll )
        local real Sy = Sin( pitch )
        local real Sz = Sin( -yaw )
        local real Cx = Cos( roll )
        local real Cy = Cos( pitch )
        local real Cz = Cos( -yaw )

        if s_type == 1 or s_type == 2 then
            if s_type == 1 then
                set pMatrix = pSpriteBase + 0x64
            else
                set pMatrix = pSpriteBase + 0x108
            endif

            call WriteRealFloat( pMatrix +  0x0, Cy * Cz )
            call WriteRealFloat( pMatrix +  0x4, -Cy * Sz )
            call WriteRealFloat( pMatrix +  0x8, Sy )
            call WriteRealFloat( pMatrix +  0xC, Cz * Sx * Sy + Cx * Sz )
            call WriteRealFloat( pMatrix + 0x10, Cx * Cz - Sx * Sy * Sz )
            call WriteRealFloat( pMatrix + 0x14, -Cy * Sx )
            call WriteRealFloat( pMatrix + 0x18, -Cx * Cz * Sy + Sx * Sz )
            call WriteRealFloat( pMatrix + 0x1C, Cz * Sx + Cx * Sy * Sz )
            call WriteRealFloat( pMatrix + 0x20, Cx * Cy )
        endif
    endfunction

    function SetSpriteBaseYawRad takes integer pSpriteBase, real angle returns nothing // Z Yaw | In Degrees!
		local integer s_type 	= GetSpriteBaseType( pSpriteBase )
        local integer pMatrix   = 0
        local real r31          = 0.
        local real r32          = 0.
        local real r33          = 0.
        local real pitch        = 0.
        local real roll         = 0.

        if s_type == 1 or s_type == 2 then
            if s_type == 1 then
                set pMatrix = pSpriteBase + 0x7C
            else
                set pMatrix = pSpriteBase + 0x120
            endif

            set r31      = ReadRealFloat( pMatrix + 0x0 )
            set r32      = ReadRealFloat( pMatrix + 0x4 )
            set r33      = ReadRealFloat( pMatrix + 0x8 )
            set pitch    = -Asin( r31 ) //Atan2( -r31, SquareRoot( Pow( r32, 2 ) + Pow( r33, 2 ) ) )
            set roll     = Atan2( r32 / Cos( pitch ), r33 / Cos( pitch ) )

            call SetSpriteBaseSpaceRotationRad( pSpriteBase, angle, pitch, roll )
        endif
    endfunction

    function SetSpriteBasePitchRad takes integer pSpriteBase, real angle returns nothing // Y | In Degrees!
		local integer s_type 	= GetSpriteBaseType( pSpriteBase )
        local integer pMatrix   = 0
        local real r11          = 0.
        local real r21          = 0.
        local real r32          = 0.
        local real r33          = 0.
        local real yaw          = 0.
        local real roll         = 0.

        if s_type == 1 or s_type == 2 then
            if s_type == 1 then
                set pMatrix = pSpriteBase + 0x64
            else
                set pMatrix = pSpriteBase + 0x108
            endif

            set r11     = ReadRealFloat( pMatrix + 0x0 )
            set r21     = ReadRealFloat( pMatrix + 0xC )
            set r32     = ReadRealFloat( pMatrix + 0x1C )
            set r33     = ReadRealFloat( pMatrix + 0x20 )
            set yaw     = Atan2( r21 / Cos( angle ), r11 / Cos( angle ) )
            set roll    = Atan2( r32 / Cos( angle ), r33 / Cos( angle ) )

            call SetSpriteBaseSpaceRotationRad( pSpriteBase, yaw, angle, roll )
        endif
    endfunction

    function SetSpriteBaseRollRad takes integer pSpriteBase, real angle returns nothing // X | In Degrees!
		local integer s_type 	= GetSpriteBaseType( pSpriteBase )
        local integer pMatrix   = 0
        local real r11          = 0.
        local real r21          = 0.
        local real r31          = 0.
        local real yaw          = 0.
        local real pitch        = 0.

        if s_type == 1 or s_type == 2 then
            if s_type == 1 then
                set pMatrix = pSpriteBase + 0x64
            else
                set pMatrix = pSpriteBase + 0x108
            endif

            set r11     = ReadRealFloat( pMatrix +  0x0 )
            set r21     = ReadRealFloat( pMatrix +  0xC )
            set r31     = ReadRealFloat( pMatrix + 0x18 )
            set pitch   = -Asin( r31 ) // Atan2( -r31, SquareRoot( Pow( r32, 2 ) + Pow( r33, 2 ) ) )
            set yaw     = Atan2( r21 / Cos( pitch ), r11 / Cos( pitch ) )

            call SetSpriteBaseSpaceRotationRad( pSpriteBase, yaw, pitch, angle )
        endif
    endfunction

    function SetSpriteBaseOrientationRad takes integer pSpriteBase, real yaw, real pitch, real roll returns nothing
		local integer s_type = GetSpriteBaseType( pSpriteBase )

        if s_type == 1 or s_type == 2 then
            call SetSpriteBaseSpaceRotationRad( pSpriteBase, yaw, pitch, roll )
        endif
    endfunction
    //===================================================================
    
    // Effect Rotation API Degrees
    function SetSpriteBaseSpaceRotation takes integer pSpriteBase, real yaw, real pitch, real roll returns nothing
        call SetSpriteBaseSpaceRotationRad( pSpriteBase, Deg2Rad( yaw ), Deg2Rad( pitch ), Deg2Rad( roll ) )
    endfunction
    
    function GetSpriteBaseYaw takes integer pSpriteBase returns real // Z | Yaw | returns Degrees!
        return Rad2Deg( GetSpriteBaseYawRad( pSpriteBase ) )
    endfunction

    function GetSpriteBaseFacing takes integer pSpriteBase returns real
        return Rad2Deg( GetSpriteBaseFacingRad( pSpriteBase ) )
    endfunction
    
    function GetSpriteBasePitch takes integer pSpriteBase returns real
        return Rad2Deg( GetSpriteBasePitchRad( pSpriteBase ) )
    endfunction

    function GetSpriteBaseRoll takes integer pSpriteBase returns real
        return Rad2Deg( GetSpriteBaseRollRad( pSpriteBase ) )
    endfunction

    function SetSpriteBaseYaw takes integer pSpriteBase, real angle returns nothing
        call SetSpriteBaseYawRad( pSpriteBase, Deg2Rad( angle ) )
    endfunction

    function SetSpriteBaseFacing takes integer pSpriteBase, real angle returns nothing
        call SetSpriteBaseYawRad( pSpriteBase, Deg2Rad( angle ) )
    endfunction

    function SetSpriteBasePitch takes integer pSpriteBase, real angle returns nothing
        call SetSpriteBasePitchRad( pSpriteBase, Deg2Rad( angle ) )
    endfunction

    function SetSpriteBaseRoll takes integer pSpriteBase, real angle returns nothing
        call SetSpriteBaseRollRad( pSpriteBase, Deg2Rad( angle ) )
    endfunction

    function SetSpriteBaseOrientation takes integer pSpriteBase, real yaw, real pitch, real roll returns nothing
        call SetSpriteBaseOrientationRad( pSpriteBase, Deg2Rad( yaw ), Deg2Rad( pitch ), Deg2Rad( roll ) )
    endfunction
    //===================================================================

    function SetSpriteBaseScaleXYZ takes integer pSpriteBase, real x, real y, real z returns nothing
		local integer s_type 	= GetSpriteBaseType( pSpriteBase )
        local integer pMatrix   = 0

        if s_type == 1 or s_type == 2 then
            if s_type == 1 then
                set pMatrix = pSpriteBase + 0x64
            else
                set pMatrix = pSpriteBase + 0x108
            endif

            call WriteRealFloat( pMatrix +  0x0, x )
            call WriteRealFloat( pMatrix + 0x10, y )
            call WriteRealFloat( pMatrix + 0x20, z )
        endif
    endfunction

    function ResetSpriteBaseMatrix takes integer pSpriteBase returns nothing
		local integer s_type 	= GetSpriteBaseType( pSpriteBase )
        local integer pMatrix   = 0

        if s_type == 1 or s_type == 2 then
            if s_type == 1 then
                set pMatrix = pSpriteBase + 0x64
            else
                set pMatrix = pSpriteBase + 0x108
            endif

            call WriteRealFloat( pMatrix +  0x0, 1. )
            call WriteRealFloat( pMatrix +  0x4, 0. )
            call WriteRealFloat( pMatrix +  0x8, 0. )
            call WriteRealFloat( pMatrix +  0xC, 0. )
            call WriteRealFloat( pMatrix + 0x10, 1. )
            call WriteRealFloat( pMatrix + 0x14, 0. )
            call WriteRealFloat( pMatrix + 0x18, 0. )
            call WriteRealFloat( pMatrix + 0x1C, 0. )
            call WriteRealFloat( pMatrix + 0x20, 1. )
        endif
    endfunction

    function Init_MemHackCSpriteBaseAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CSpriteBase" ), StringHash( "SetAnimation" ), pGameDLL + 0x4D8700 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CSpriteBase" ), StringHash( "SetAnimation" ), pGameDLL + 0x4D7C00 )
        elseif PatchVersion == "1.27a" then // v20 = *v6 & 0x1000000;
                call SaveInteger( MemHackTable, StringHash( "CSpriteBase" ), StringHash( "SetAnimation" ), pGameDLL + 0x186820 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CSpriteBase" ), StringHash( "SetAnimation" ), pGameDLL + 0x1A4540 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CSpriteBase" ), StringHash( "SetAnimation" ), pGameDLL + 0x1D6DD0 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackCASpriteMiniAPI
    function GetSpriteMiniX takes integer pSpriteMini returns real
        return GetSpriteBaseX( pSpriteMini )
    endfunction

    function SetSpriteMiniX takes integer pSpriteMini, real x returns nothing
        call SetSpriteBaseX( pSpriteMini, x )
    endfunction

    function GetSpriteMiniY takes integer pSpriteMini returns real
        return GetSpriteBaseY( pSpriteMini )
    endfunction

    function SetSpriteMiniY takes integer pSpriteMini, real y returns nothing
        call SetSpriteBaseY( pSpriteMini, y )
    endfunction

    function GetSpriteMiniZ takes integer pSpriteMini returns real
        return GetSpriteBaseZ( pSpriteMini )
    endfunction

    function SetSpriteMiniZ takes integer pSpriteMini, real z returns nothing
        call SetSpriteBaseZ( pSpriteMini, z )
    endfunction

    function SetSpriteMiniPosition takes integer pSpriteMini, real x, real y, real z returns nothing
        call SetSpriteBasePosition( pSpriteMini, x, y, z )
    endfunction

    function GetSpriteMiniTimeScale takes integer pSpriteMini returns real
        // pSpriteMini->pModelComplex->pAnimationComplex[18] // ((pSpriteMini[8])[38])[18]
        return 0.
    endfunction

    function SetSpriteMiniTimeScale takes integer pSpriteMini, real speed returns nothing
        call SetSpriteBaseTimeScaleEx( pSpriteMini, speed )
    endfunction

    function GetSpriteMiniScale takes integer pSpriteMini returns real
        return GetSpriteBaseScale( pSpriteMini )
    endfunction

    function SetSpriteMiniScale takes integer pSpriteMini, real scale returns nothing
        call SetSpriteBaseScale( pSpriteMini, scale )
    endfunction

    function SetSpriteMiniPositionEx takes integer pSpriteMini, real x, real y, real z returns nothing
        call SetSpriteBasePositionEx( pSpriteMini, x, y, z )
    endfunction

    function SetSpriteMiniScaleEx takes integer pSpriteMini, real scale returns nothing
        call SetSpriteBaseScaleEx( pSpriteMini, scale )
    endfunction

    function SetSpriteMiniColour takes integer pSpriteMini, integer colour, boolean flag returns nothing
        call SetSpriteBaseColourEx( pSpriteMini, colour, flag )
    endfunction

    function SetSpriteMiniAlpha takes integer pSpriteMini, integer alpha, boolean flag returns nothing
        call SetSpriteBaseAlphaEx( pSpriteMini, alpha, flag )
    endfunction

    function SetSpriteMiniAnimationByIndexWithRarity takes integer pSpriteMini, integer index, integer rarity returns nothing
        call SetSpriteBaseAnimationByIndexWithRarity( pSpriteMini, index, rarity )
    endfunction
    
    function SetSpriteMiniAnimationByIndex takes integer pSpriteMini, integer index returns nothing
        call SetSpriteMiniAnimationByIndexWithRarity( pSpriteMini, index, 0 )
    endfunction
    
    // Effect Rotation API Radians
    function GetSpriteMiniYawRad takes integer pSpriteMini returns real // Z | Yaw | returns Degrees!
        return GetSpriteBaseYawRad( pSpriteMini )
    endfunction

    function GetSpriteMiniPitchRad takes integer pSpriteMini returns real // Y | returns Degrees!
        return GetSpriteBasePitchRad( pSpriteMini )
    endfunction

    function GetSpriteMiniRollRad takes integer pSpriteMini returns real // X | returns Degrees!
        return GetSpriteBaseRollRad( pSpriteMini )
    endfunction

    function GetSpriteMiniFacingRad takes integer pSpriteMini returns real // Z | Yaw | returns Degrees!
        return GetSpriteMiniYawRad( pSpriteMini )
    endfunction

    function SetSpriteMiniSpaceRotationRad takes integer pSpriteMini, real yaw, real pitch, real roll returns nothing
        call SetSpriteBaseSpaceRotationRad( pSpriteMini, yaw, pitch, roll )
    endfunction

    function SetSpriteMiniYawRad takes integer pSpriteMini, real angle returns nothing // Z Yaw | In Degrees!
        call SetSpriteBaseYawRad( pSpriteMini, angle )
    endfunction

    function SetSpriteMiniPitchRad takes integer pSpriteMini, real angle returns nothing // Y | In Degrees!
        call SetSpriteBasePitchRad( pSpriteMini, angle )
    endfunction

    function SetSpriteMiniRollRad takes integer pSpriteMini, real angle returns nothing // X | In Degrees!
        call SetSpriteBaseRollRad( pSpriteMini, angle )
    endfunction

    function SetSpriteMiniOrientationRad takes integer pSpriteMini, real yaw, real pitch, real roll returns nothing
        call SetSpriteBaseOrientationRad( pSpriteMini, yaw, pitch, roll )
    endfunction
    //===================================================================
    
    // Effect Rotation API Degrees
    function SetSpriteMiniSpaceRotation takes integer pSpriteMini, real yaw, real pitch, real roll returns nothing
        call SetSpriteMiniSpaceRotationRad( pSpriteMini, Deg2Rad( yaw ), Deg2Rad( pitch ), Deg2Rad( roll ) )
    endfunction
    
    function GetSpriteMiniYaw takes integer pSpriteMini returns real // Z | Yaw | returns Degrees!
        return Rad2Deg( GetSpriteMiniYawRad( pSpriteMini ) )
    endfunction

    function GetSpriteMiniFacing takes integer pSpriteMini returns real
        return Rad2Deg( GetSpriteMiniFacingRad( pSpriteMini ) )
    endfunction
    
    function GetSpriteMiniPitch takes integer pSpriteMini returns real
        return Rad2Deg( GetSpriteMiniPitchRad( pSpriteMini ) )
    endfunction

    function GetSpriteMiniRoll takes integer pSpriteMini returns real
        return Rad2Deg( GetSpriteMiniRollRad( pSpriteMini ) )
    endfunction

    function SetSpriteMiniYaw takes integer pSpriteMini, real angle returns nothing
        call SetSpriteMiniYawRad( pSpriteMini, Deg2Rad( angle ) )
    endfunction

    function SetSpriteMiniFacing takes integer pSpriteMini, real angle returns nothing
        call SetSpriteMiniYawRad( pSpriteMini, Deg2Rad( angle ) )
    endfunction

    function SetSpriteMiniPitch takes integer pSpriteMini, real angle returns nothing
        call SetSpriteMiniPitchRad( pSpriteMini, Deg2Rad( angle ) )
    endfunction

    function SetSpriteMiniRoll takes integer pSpriteMini, real angle returns nothing
        call SetSpriteMiniRollRad( pSpriteMini, Deg2Rad( angle ) )
    endfunction

    function SetSpriteMiniOrientation takes integer pSpriteMini, real yaw, real pitch, real roll returns nothing
        call SetSpriteMiniOrientationRad( pSpriteMini, Deg2Rad( yaw ), Deg2Rad( pitch ), Deg2Rad( roll ) )
    endfunction
    //===================================================================

    function SetSpriteMiniScaleXYZ takes integer pSpriteMini, real x, real y, real z returns nothing
        call SetSpriteBaseScaleXYZ( pSpriteMini, x, y, z )
    endfunction

    function ResetSpriteMiniMatrix takes integer pSpriteMini returns nothing
        call ResetSpriteBaseMatrix( pSpriteMini )
    endfunction

    function Init_MemHackCSpriteMiniAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CSpriteMini" ), StringHash( "vtableBase" ), pGameDLL + 0x966E2C )
                call SaveInteger( MemHackTable, StringHash( "CSpriteMini" ), StringHash( "vtableExt" ),  pGameDLL + 0x966F2C )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CSpriteMini" ), StringHash( "vtableBase" ), pGameDLL + 0x954CD4 )
                call SaveInteger( MemHackTable, StringHash( "CSpriteMini" ), StringHash( "vtableExt" ),  pGameDLL + 0x954DD4 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CSpriteMini" ), StringHash( "vtableBase" ), pGameDLL + 0x9646F4 )
                call SaveInteger( MemHackTable, StringHash( "CSpriteMini" ), StringHash( "vtableExt" ),  pGameDLL + 0x9648D4 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CSpriteMini" ), StringHash( "vtableBase" ), pGameDLL + 0xA927BC )
                call SaveInteger( MemHackTable, StringHash( "CSpriteMini" ), StringHash( "vtableExt" ),  pGameDLL + 0xA9299C )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CSpriteMini" ), StringHash( "vtableBase" ), pGameDLL + 0xA825A4 )
                call SaveInteger( MemHackTable, StringHash( "CSpriteMini" ), StringHash( "vtableExt" ),  pGameDLL + 0xA82784 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackCASpriteUberAPI
    function GetSpriteUberColour takes integer pSpriteUber returns integer
        if pSpriteUber != 0 then
            return ReadRealMemory( pSpriteUber + 0x148 )
        endif

        return 0
    endfunction

    function SetSpriteUberAlpha takes integer pSpriteUber, integer alpha returns nothing
        call SetSpriteBaseAlphaEx( pSpriteUber, alpha, true )
    endfunction    

    function SetSpriteUberColour takes integer pSpriteUber, integer colour returns nothing
        call SetSpriteBaseColourEx( pSpriteUber, colour, true )
    endfunction

    function SetSpriteUberColourEx takes integer pSpriteUber, integer red, integer green, integer blue, integer alpha returns nothing
        if pSpriteUber != 0 then
            call SetSpriteUberColour( pSpriteUber, CreateInteger1( alpha, red, green, blue ) )
        endif
    endfunction

    function SetSpriteUberVertexColour takes integer pSpriteUber, integer red, integer green, integer blue, integer alpha returns nothing
        call SetSpriteUberColourEx( pSpriteUber, red, green, blue, alpha )
        call SetSpriteUberAlpha( pSpriteUber, alpha )
    endfunction

    function GetSpriteUberColourA takes integer pSpriteUber returns integer
        if pSpriteUber != 0 then
            return GetByteFromInteger( GetSpriteUberColour( pSpriteUber ), 1 )
        endif
        
        return -1
    endfunction

    function SetSpriteUberColourA takes integer pSpriteUber, integer alpha returns nothing
        local integer colour = 0

        if pSpriteUber != 0 then
            set colour = GetSpriteUberColour( pSpriteUber )
            call SetSpriteUberColour( pSpriteUber, CreateInteger1( alpha, GetByteFromInteger( colour, 2 ), GetByteFromInteger( colour, 3 ), GetByteFromInteger( colour, 4 ) ) )
        endif
    endfunction

    function GetSpriteUberColourR takes integer pSpriteUber returns integer
        if pSpriteUber != 0 then
            return GetByteFromInteger( GetSpriteUberColour( pSpriteUber ), 2 )
        endif

        return -1
    endfunction

    function SetSpriteUberColourR takes integer pSpriteUber, integer red returns nothing
        local integer colour = 0

        if pSpriteUber != 0 then
            set colour = GetSpriteUberColour( pSpriteUber )
            call SetSpriteUberColour( pSpriteUber, CreateInteger1( GetByteFromInteger( colour, 1 ), red, GetByteFromInteger( colour, 3 ), GetByteFromInteger( colour, 4 ) ) )
        endif
    endfunction
    
    function GetSpriteUberColourG takes integer pSpriteUber returns integer
        if pSpriteUber != 0 then
            return GetByteFromInteger( GetSpriteUberColour( pSpriteUber ), 3 )
        endif

        return -1
    endfunction

    function SetSpriteUberColourG takes integer pSpriteUber, integer green returns nothing
        local integer colour = 0

        if pSpriteUber != 0 then
            set colour = GetSpriteUberColour( pSpriteUber )
            call SetSpriteUberColour( pSpriteUber, CreateInteger1( GetByteFromInteger( colour, 1 ), GetByteFromInteger( colour, 2 ), green, GetByteFromInteger( colour, 4 ) ) )
        endif
    endfunction

    function GetSpriteUberColourB takes integer pSpriteUber returns integer
        if pSpriteUber != 0 then
            return GetByteFromInteger( GetSpriteUberColour( pSpriteUber ), 4 )
        endif

        return -1
    endfunction

    function SetSpriteUberColourB takes integer pSpriteUber, integer blue returns nothing
        local integer colour = 0

        if pSpriteUber != 0 then
            set colour = GetSpriteUberColour( pSpriteUber )
            call SetSpriteUberColour( pSpriteUber, CreateInteger1( GetByteFromInteger( colour, 1 ), GetByteFromInteger( colour, 2 ), GetByteFromInteger( colour, 3 ), blue ) )
        endif
    endfunction

    function SetSpriteUberAnimationByIndex takes integer pSpriteUber, integer index returns nothing
        call SetSpriteBaseAnimationByIndex( pSpriteUber, index )
    endfunction

    function SetSpriteUberAnimationByIndexWithRarity takes integer pSpriteUber, integer index, integer rarity returns nothing
        call SetSpriteBaseAnimationByIndexWithRarity( pSpriteUber, index, rarity )
    endfunction

    function GetSpriteUberX takes integer pSpriteUber returns real
        return GetSpriteBaseX( pSpriteUber )
    endfunction

    function SetSpriteUberX takes integer pSpriteUber, real x returns nothing
        call SetSpriteBaseX( pSpriteUber, x )
    endfunction

    function GetSpriteUberY takes integer pSpriteUber returns real
        return GetSpriteBaseY( pSpriteUber )
    endfunction

    function SetSpriteUberY takes integer pSpriteUber, real y returns nothing
        call SetSpriteBaseY( pSpriteUber, y )
    endfunction

    function GetSpriteUberZ takes integer pSpriteUber returns real
        return GetSpriteBaseZ( pSpriteUber )
    endfunction

    function SetSpriteUberZ takes integer pSpriteUber, real z returns nothing
        call SetSpriteBaseZ( pSpriteUber, z )
    endfunction

    function SetSpriteUberPosition takes integer pSpriteUber, real x, real y, real z returns nothing
        call SetSpriteBasePosition( pSpriteUber, x, y, z )
    endfunction

    function GetSpriteUberTimeScale takes integer pSpriteUber returns real
        return GetSpriteBaseTimeScale( pSpriteUber )
    endfunction

    function SetSpriteUberTimeScale takes integer pSpriteUber, real speed returns nothing
        call SetSpriteBaseTimeScale( pSpriteUber, speed )
    endfunction

    function GetSpriteUberScale takes integer pSpriteUber returns real
        return GetSpriteBaseScale( pSpriteUber )
    endfunction

    function SetSpriteUberScale takes integer pSpriteUber, real scale returns nothing
        call SetSpriteBaseScale( pSpriteUber, scale )
    endfunction

    // Effect Rotation API Radians
    function GetSpriteUberYawRad takes integer pSpriteUber returns real // Z | Yaw | returns Degrees!
        return GetSpriteBaseYawRad( pSpriteUber )
    endfunction

    function GetSpriteUberPitchRad takes integer pSpriteUber returns real // Y | returns Degrees!
        return GetSpriteBasePitchRad( pSpriteUber )
    endfunction

    function GetSpriteUberRollRad takes integer pSpriteUber returns real // X | returns Degrees!
        return GetSpriteBaseRollRad( pSpriteUber )
    endfunction

    function GetSpriteUberFacingRad takes integer pSpriteUber returns real // Z | Yaw | returns Degrees!
        return GetSpriteUberYawRad( pSpriteUber )
    endfunction

    function SetSpriteUberSpaceRotationRad takes integer pSpriteUber, real yaw, real pitch, real roll returns nothing
        call SetSpriteBaseSpaceRotationRad( pSpriteUber, yaw, pitch, roll )
    endfunction

    function SetSpriteUberYawRad takes integer pSpriteUber, real angle returns nothing // Z Yaw | In Degrees!
        call SetSpriteBaseYawRad( pSpriteUber, angle )
    endfunction

    function SetSpriteUberPitchRad takes integer pSpriteUber, real angle returns nothing // Y | In Degrees!
        call SetSpriteBasePitchRad( pSpriteUber, angle )
    endfunction

    function SetSpriteUberRollRad takes integer pSpriteUber, real angle returns nothing // X | In Degrees!
        call SetSpriteBaseRollRad( pSpriteUber, angle )
    endfunction

    function SetSpriteUberOrientationRad takes integer pSpriteUber, real yaw, real pitch, real roll returns nothing
        call SetSpriteBaseOrientationRad( pSpriteUber, yaw, pitch, roll )
    endfunction
    //===================================================================
    
    // Effect Rotation API Degrees
    function SetSpriteUberSpaceRotation takes integer pSpriteUber, real yaw, real pitch, real roll returns nothing
        call SetSpriteUberSpaceRotationRad( pSpriteUber, Deg2Rad( yaw ), Deg2Rad( pitch ), Deg2Rad( roll ) )
    endfunction
    
    function GetSpriteUberYaw takes integer pSpriteUber returns real // Z | Yaw | returns Degrees!
        return Rad2Deg( GetSpriteUberYawRad( pSpriteUber ) )
    endfunction

    function GetSpriteUberFacing takes integer pSpriteUber returns real
        return Rad2Deg( GetSpriteUberFacingRad( pSpriteUber ) )
    endfunction
    
    function GetSpriteUberPitch takes integer pSpriteUber returns real
        return Rad2Deg( GetSpriteUberPitchRad( pSpriteUber ) )
    endfunction

    function GetSpriteUberRoll takes integer pSpriteUber returns real
        return Rad2Deg( GetSpriteUberRollRad( pSpriteUber ) )
    endfunction

    function SetSpriteUberYaw takes integer pSpriteUber, real angle returns nothing
        call SetSpriteUberYawRad( pSpriteUber, Deg2Rad( angle ) )
    endfunction

    function SetSpriteUberFacing takes integer pSpriteUber, real angle returns nothing
        call SetSpriteUberYawRad( pSpriteUber, Deg2Rad( angle ) )
    endfunction

    function SetSpriteUberPitch takes integer pSpriteUber, real angle returns nothing
        call SetSpriteUberPitchRad( pSpriteUber, Deg2Rad( angle ) )
    endfunction

    function SetSpriteUberRoll takes integer pSpriteUber, real angle returns nothing
        call SetSpriteUberRollRad( pSpriteUber, Deg2Rad( angle ) )
    endfunction

    function SetSpriteUberOrientation takes integer pSpriteUber, real yaw, real pitch, real roll returns nothing
        call SetSpriteUberOrientationRad( pSpriteUber, Deg2Rad( yaw ), Deg2Rad( pitch ), Deg2Rad( roll ) )
    endfunction
    //===================================================================

    function SetSpriteUberScaleXYZ takes integer pSpriteUber, real x, real y, real z returns nothing
        call SetSpriteBaseScaleXYZ( pSpriteUber, x, y, z )
    endfunction

    function ResetSpriteUberMatrix takes integer pSpriteUber returns nothing
        call ResetSpriteBaseMatrix( pSpriteUber )
    endfunction

    function Init_MemHackCSpriteUberAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CSpriteUber" ), StringHash( "vtableBase" ), pGameDLL + 0x966EA4 )
                call SaveInteger( MemHackTable, StringHash( "CSpriteUber" ), StringHash( "vtableExt" ),  pGameDLL + 0x966FC4 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CSpriteUber" ), StringHash( "vtableBase" ), pGameDLL + 0x954D4C )
                call SaveInteger( MemHackTable, StringHash( "CSpriteUber" ), StringHash( "vtableExt" ),  pGameDLL + 0x954E6C )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CSpriteUber" ), StringHash( "vtableBase" ), pGameDLL + 0x9647BC )
                call SaveInteger( MemHackTable, StringHash( "CSpriteUber" ), StringHash( "vtableExt" ),  pGameDLL + 0x96485C )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CSpriteUber" ), StringHash( "vtableBase" ), pGameDLL + 0xA92884 )
                call SaveInteger( MemHackTable, StringHash( "CSpriteUber" ), StringHash( "vtableExt" ),  pGameDLL + 0xA92924 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CSpriteUber" ), StringHash( "vtableBase" ), pGameDLL + 0xA8266C )
                call SaveInteger( MemHackTable, StringHash( "CSpriteUber" ), StringHash( "vtableExt" ),  pGameDLL + 0xA8270C )
            endif
        endif
    endfunction    
endlibrary

library MemoryHackCObjectAPI
    function GetARGBColour takes integer alpha, integer red, integer green, integer blue returns integer
        return CreateInteger1( alpha, red, green, blue )
    endfunction

    function IsObjectHidden takes integer pObject returns boolean
        if pObject > 0 then
            return IsFlagBitSet( ReadRealMemory( pObject + 0x20 ), 1 )
        endif

        return false
    endfunction

    function ShowObject takes integer pObject, boolean flag returns nothing
        if pObject > 0 then
            call WriteRealMemory( pObject + 0x20, B2I( not flag ) )
        endif
    endfunction

    function GetObjectTypeId takes integer pObj returns integer
        // Do NOT use this with effects or trackables, since they do not have TypeId
        if pObj > 0 then
            return ReadRealMemory( pObj + 0x30 )
        endif

        return 0
    endfunction    

    function GetObjectSprite takes integer pObject returns integer
        // Units and Effects return CSpriteUber | items and destructables returns CSpriteMini
        if pObject != 0 then
            return ReadRealMemory( pObject + 0x28 )
        endif

        return 0
    endfunction

    function GetObjectSpriteFloat takes integer pObject, integer offset returns real
        local integer pSprite = GetObjectSprite( pObject )

        if pSprite != 0 then
            return ReadRealFloat( pSprite + offset )
        endif

        return 0.
    endfunction

    function SetObjectSpriteFloat takes integer pObject, integer offset, real value returns real
        local integer pSprite = GetObjectSprite( pObject )

        if pSprite != 0 then
            call WriteRealFloat( pSprite + offset, value )
        endif

        return 0.
    endfunction

    function UpdateObjectColour takes integer pObject returns nothing // pObject = ConvertHandle( h )
        // Does not work on CSpriteMini, refer to GetObjectSprite for explanation.
        local integer pSprite = GetObjectSprite( pObject )
        local integer flag    = 0

        if pSprite != 0 then
            call WriteRealMemory( pSprite + 0x140, 0 )
            call WriteRealMemory( pSprite + 0x13C, 0 )
            set flag = ReadRealMemory( pSprite + 0x138 )

            if not IsFlagBitSet( flag, 0x800 ) then
                call WriteRealMemory( pSprite + 0x138, flag + 0x800 )
            endif
        endif
    endfunction

    function SetObjectAlpha takes integer pObject, integer alpha returns nothing
        // Does not work on items/units/destructables/doodads, meaning only works on Effects (they are pure CSpriteUber)
        local integer addr    = LoadInteger( MemHackTable, StringHash( "CObject" ), StringHash( "SetAlpha" ) )
        local integer pSprite = GetObjectSprite( pObject )

        if addr != 0 and pSprite != 0 then
            if alpha >= 0x00 and alpha <= 0xFF then
                call fast_call_3( addr, pSprite, alpha, 0 )
            endif
        endif
    endfunction

    function GetObjectColour takes integer pObject returns integer
        // Does not work on CSpriteMini, refer to GetObjectSprite for explanation.
        local integer pSprite = GetObjectSprite( pObject )

        if pSprite != 0 then
            return ReadRealMemory( pSprite + 0x148 )
        endif

        return 0
    endfunction

    function SetObjectColour takes integer pObject, integer colour returns nothing
        // Does not work on CSpriteMini, refer to GetObjectSprite for explanation.
        local integer pSprite = GetObjectSprite( pObject )

        if pSprite != 0 then
            call WriteRealMemory( pSprite + 0x148, colour )
            call UpdateObjectColour( pObject )
        endif
    endfunction

    function SetObjectColourEx takes integer pObject, integer red, integer green, integer blue, integer alpha returns nothing
        if pObject != 0 then
            call SetObjectColour( pObject, CreateInteger1( alpha, red, green, blue ) )
        endif
    endfunction
    
    function SetObjectVertexColour takes integer pObject, integer red, integer green, integer blue, integer alpha returns nothing
        call SetObjectColourEx( pObject, red, green, blue, alpha )
        call SetObjectAlpha( pObject, alpha )
    endfunction

    function GetObjectColourA takes integer pObject returns integer
        if pObject != 0 then
            return GetByteFromInteger( GetObjectColour( pObject ), 1 )
        endif
        
        return -1
    endfunction

    function SetObjectColourA takes integer pObject, integer alpha returns nothing
        local integer colour = 0

        if pObject != 0 then
            set colour = GetObjectColour( pObject )
            call SetObjectColour( pObject, CreateInteger1( alpha, GetByteFromInteger( colour, 2 ), GetByteFromInteger( colour, 3 ), GetByteFromInteger( colour, 4 ) ) )
        endif
    endfunction

    function GetObjectColourR takes integer pObject returns integer
        if pObject != 0 then
            return GetByteFromInteger( GetObjectColour( pObject ), 2 )
        endif

        return -1
    endfunction

    function SetObjectColourR takes integer pObject, integer red returns nothing
        local integer colour = 0

        if pObject != 0 then
            set colour = GetObjectColour( pObject )
            call SetObjectColour( pObject, CreateInteger1( GetByteFromInteger( colour, 1 ), red, GetByteFromInteger( colour, 3 ), GetByteFromInteger( colour, 4 ) ) )
        endif
    endfunction
    
    function GetObjectColourG takes integer pObject returns integer
        if pObject != 0 then
            return GetByteFromInteger( GetObjectColour( pObject ), 3 )
        endif

        return -1
    endfunction

    function SetObjectColourG takes integer pObject, integer green returns nothing
        local integer colour = 0

        if pObject != 0 then
            set colour = GetObjectColour( pObject )
            call SetObjectColour( pObject, CreateInteger1( GetByteFromInteger( colour, 1 ), GetByteFromInteger( colour, 2 ), green, GetByteFromInteger( colour, 4 ) ) )
        endif
    endfunction

    function GetObjectColourB takes integer pObject returns integer
        if pObject != 0 then
            return GetByteFromInteger( GetObjectColour( pObject ), 4 )
        endif

        return -1
    endfunction

    function SetObjectColourB takes integer pObject, integer blue returns nothing
        local integer colour = 0

        if pObject != 0 then
            set colour = GetObjectColour( pObject )
            call SetObjectColour( pObject, CreateInteger1( GetByteFromInteger( colour, 1 ), GetByteFromInteger( colour, 2 ), GetByteFromInteger( colour, 3 ), blue ) )
        endif
    endfunction
    
    function SetObjectAnimationByIndex takes integer pObject, integer index returns nothing
        call SetSpriteBaseAnimationByIndex( GetObjectSprite( pObject ), index )
    endfunction

    function SetObjectAnimationByIndexWithRarity takes integer pObject, integer index, integer rarity returns nothing
        call SetSpriteBaseAnimationByIndexWithRarity( GetObjectSprite( pObject ), index, rarity )
    endfunction
    
    function SetObjectModel takes integer pObject, string model, boolean flag returns nothing
        // Works on every handle, even items.
        local integer pData = 0

        if pObject > 0 then
            set pData = ReadRealMemory( pObject ) + 0x88

            if pData > 0 then
                set pData = ReadRealMemory( pData )

                if pData > 0 then
                    call this_call_3( pData, pObject, GetStringAddress( model ), B2I( flag ) )
                endif
            endif
        endif
    endfunction

    function GetObjectX takes integer pObject returns real
        return GetObjectSpriteFloat( pObject, 0xC0 )
    endfunction

    function SetObjectX takes integer pObject, real x returns nothing
        local integer pSprite   = GetObjectSprite( pObject )
        local integer pSmartPos = 0

        if pSprite != 0 then
            set pSmartPos = this_call_1( ReadRealMemory( ReadRealMemory( pObject ) + 0xB0 ), pObject )
            call SetSmartPositionAxisEx( pSmartPos, x, ReadRealFloat( pSprite + 0xC4 ), 1 )
            call WriteRealFloat( pSprite + 0xC0, x )
        endif
    endfunction

    function GetObjectY takes integer pObject returns real
        return GetObjectSpriteFloat( pObject, 0xC4 )
    endfunction

    function SetObjectY takes integer pObject, real y returns nothing
        local integer pSprite   = GetObjectSprite( pObject )
        local integer pSmartPos = 0

        if pSprite != 0 then
            set pSmartPos = this_call_1( ReadRealMemory( ReadRealMemory( pObject ) + 0xB0 ), pObject )
            call SetSmartPositionAxisEx( pSmartPos, ReadRealFloat( pSprite + 0xC0 ), y, 1 )
            call WriteRealFloat( pSprite + 0xC4, y )
        endif
    endfunction

    function GetObjectZ takes integer pObject returns real
        return GetObjectSpriteFloat( pObject, 0xC8 )
    endfunction

    function SetObjectZ takes integer pObject, real z returns nothing
        call SetObjectSpriteFloat( pObject, 0xC8, z )
    endfunction

    function SetObjectPosition takes integer pObject, real x, real y, real z returns nothing
        local integer pSprite   = GetObjectSprite( pObject )
        local integer pSmartPos = 0

        if pSprite != 0 then
            set pSmartPos = this_call_1( ReadRealMemory( ReadRealMemory( pObject ) + 0xB0 ), pObject )
            call SetSmartPositionAxisEx( pSmartPos, x, y, 1 )
            call WriteRealFloat( pSprite + 0xC0, x )
            call WriteRealFloat( pSprite + 0xC4, y )
            call WriteRealFloat( pSprite + 0xC8, z )
        endif
    endfunction

    function GetObjectTimeScale takes integer pObject returns real
        return GetObjectSpriteFloat( pObject, 0x190 )
    endfunction

    function SetObjectTimeScale takes integer pObject, real speed returns nothing
        call SetObjectSpriteFloat( pObject, 0x190, speed )
    endfunction

    function GetObjectScale takes integer pObject returns real
        return GetObjectSpriteFloat( pObject, 0xE8 )
    endfunction

    function SetObjectScale takes integer pObject, real scale returns nothing
        call SetObjectSpriteFloat( pObject, 0xE8, scale )
    endfunction

    // Effect Rotation API Radians
    function GetObjectYawRad takes integer pObject returns real // Z | Yaw | returns Degrees!
        local integer pSprite   = GetObjectSprite( pObject )
        local real r11          = 0.
        local real r21          = 0.
        local real r31          = 0.
        local real yaw          = 0.
        local real pitch        = 0.

        if pSprite != 0 then
            set r11   = ReadRealFloat( pSprite + 0x108 )
            set r21   = ReadRealFloat( pSprite + 0x114 )
            set r31   = ReadRealFloat( pSprite + 0x120 )
            set pitch = -Asin( r31 ) // Atan2( -r31, SquareRoot( Pow( r32, 2 ) + Pow( r33, 2 ) ) )
            set yaw   = -Atan2( r21, r11 )

            if yaw < 0 then
                set yaw = 6.28319 + yaw
            endif
        endif

        return yaw
    endfunction

    function GetObjectPitchRad takes integer pObject returns real // Y | returns Degrees!
        local integer pSprite   = GetObjectSprite( pObject )
        local real r31          = 0.
        local real r32          = 0.
        local real r33          = 0.
        local real pitch        = 0.

        if pSprite != 0 then
            set r31   = ReadRealFloat( pSprite + 0x120 )
            set r32   = ReadRealFloat( pSprite + 0x124 )
            set r33   = ReadRealFloat( pSprite + 0x128 )
            set pitch = -Asin( r31 ) // Atan2( -r31, SquareRoot( Pow( r32, 2 ) + Pow( r33, 2 ) ) )

            if r31 < 0. and r33 > 0. then
                set pitch = pitch
        elseif r31 < 0. and r33 < 0. then
                set pitch = 3.14159 - pitch
        elseif r31 > 0. and r33 < 0. then
                set pitch = 3.14159 - pitch
        elseif r31 > 0. and r33 > 0. then
                set pitch = 6.28319 + pitch
            endif
        endif
        
        return pitch
    endfunction

    function GetObjectRollRad takes integer pObject returns real // X | returns Degrees!
        local integer pSprite   = GetObjectSprite( pObject )
        local real r31          = 0.
        local real r32          = 0.
        local real r33          = 0.
        local real pitch        = 0.
        local real roll         = 0.

        if pSprite != 0 then
            set r31     = ReadRealFloat( pSprite + 0x120 )
            set r32     = ReadRealFloat( pSprite + 0x124 )
            set r33     = ReadRealFloat( pSprite + 0x128 )
            set pitch   = -Asin( r31 )
            set roll    = Atan2( r32 / Cos( pitch ), r33 / Cos( pitch ) )

            if roll < 0. then
                set roll = 6.28319 + roll
            endif
        endif
        
        return roll
    endfunction

    function GetObjectFacingRad takes integer pObject returns real // Z | Yaw | returns Degrees!
        return GetObjectYawRad( pObject )
    endfunction

    function SetObjectSpaceRotationRad takes integer pObject, real yaw, real pitch, real roll returns nothing
        local integer pSprite = GetObjectSprite( pObject )
        local real Sx = Sin( roll )
        local real Sy = Sin( pitch )
        local real Sz = Sin( -yaw )
        local real Cx = Cos( roll )
        local real Cy = Cos( pitch )
        local real Cz = Cos( -yaw )

        if pSprite != 0 then
            call WriteRealFloat( pSprite + 0x108, Cy * Cz )
            call WriteRealFloat( pSprite + 0x10C, -Cy * Sz )
            call WriteRealFloat( pSprite + 0x110, Sy )
            call WriteRealFloat( pSprite + 0x114, Cz * Sx * Sy + Cx * Sz )
            call WriteRealFloat( pSprite + 0x118, Cx * Cz - Sx * Sy * Sz )
            call WriteRealFloat( pSprite + 0x11C, -Cy * Sx )
            call WriteRealFloat( pSprite + 0x120, -Cx * Cz * Sy + Sx * Sz )
            call WriteRealFloat( pSprite + 0x124, Cz * Sx + Cx * Sy * Sz )
            call WriteRealFloat( pSprite + 0x128, Cx * Cy )
        endif
    endfunction

    function SetObjectYawRad takes integer pObject, real angle returns nothing // Z Yaw | In Degrees!
        local integer pSprite   = GetObjectSprite( pObject )
        local real r31          = 0.
        local real r32          = 0.
        local real r33          = 0.
        local real pitch        = 0.
        local real roll         = 0.

        if pSprite != 0 then
            set r31      = ReadRealFloat( pSprite + 0x120 )
            set r32      = ReadRealFloat( pSprite + 0x124 )
            set r33      = ReadRealFloat( pSprite + 0x128 )
            set pitch    = -Asin( r31 ) //Atan2( -r31, SquareRoot( Pow( r32, 2 ) + Pow( r33, 2 ) ) )
            set roll     = Atan2( r32 / Cos( pitch ), r33 / Cos( pitch ) )

            call SetObjectSpaceRotationRad( pObject, angle, pitch, roll )
        endif
    endfunction

    function SetObjectPitchRad takes integer pObject, real angle returns nothing // Y | In Degrees!
        local integer pSprite   = GetObjectSprite( pObject )
        local real r11          = 0.
        local real r21          = 0.
        local real r32          = 0.
        local real r33          = 0.
        local real yaw          = 0.
        local real roll         = 0.

        if pSprite != 0 then
            set r11     = ReadRealFloat( pSprite + 0x108 )
            set r21     = ReadRealFloat( pSprite + 0x114 )
            set r32     = ReadRealFloat( pSprite + 0x124 )
            set r33     = ReadRealFloat( pSprite + 0x128 )
            set yaw     = Atan2( r21 / Cos( angle ), r11 / Cos( angle ) )
            set roll    = Atan2( r32 / Cos( angle ), r33 / Cos( angle ) )

            call SetObjectSpaceRotationRad( pObject, yaw, angle, roll )
        endif
    endfunction

    function SetObjectRollRad takes integer pObject, real angle returns nothing // X | In Degrees!
        local integer pSprite   = GetObjectSprite( pObject )
        local real r11          = 0.
        local real r21          = 0.
        local real r31          = 0.
        local real yaw          = 0.
        local real pitch        = 0.

        if pSprite != 0 then
            set r11     = ReadRealFloat( pSprite + 0x108 )
            set r21     = ReadRealFloat( pSprite + 0x114 )
            set r31     = ReadRealFloat( pSprite + 0x120 )
            set pitch   = -Asin( r31 ) // Atan2( -r31, SquareRoot( Pow( r32, 2 ) + Pow( r33, 2 ) ) )
            set yaw     = Atan2( r21 / Cos( pitch ), r11 / Cos( pitch ) )

            call SetObjectSpaceRotationRad( pObject, yaw, pitch, angle )
        endif
    endfunction

    function SetObjectOrientationRad takes integer pObject, real yaw, real pitch, real roll returns nothing
        if pObject > 0 then
            call SetObjectSpaceRotationRad( pObject, yaw, pitch, roll )
            //call SetObjectRollRad( pObject, roll )
            //call SetObjectPitchRad( pObject, pitch )
            //call SetObjectYawRad( pObject, yaw )
        endif
    endfunction
    //===================================================================
    
    // Effect Rotation API Degrees
    function SetObjectSpaceRotation takes integer pObject, real yaw, real pitch, real roll returns nothing
        call SetObjectSpaceRotationRad( pObject, Deg2Rad( yaw ), Deg2Rad( pitch ), Deg2Rad( roll ) )
    endfunction
    
    function GetObjectYaw takes integer pObject returns real // Z | Yaw | returns Degrees!
        return Rad2Deg( GetObjectYawRad( pObject ) )
    endfunction

    function GetObjectFacing takes integer pObject returns real
        return Rad2Deg( GetObjectFacingRad( pObject ) )
    endfunction
    
    function GetObjectPitch takes integer pObject returns real
        return Rad2Deg( GetObjectPitchRad( pObject ) )
    endfunction

    function GetObjectRoll takes integer pObject returns real
        return Rad2Deg( GetObjectRollRad( pObject ) )
    endfunction

    function SetObjectYaw takes integer pObject, real angle returns nothing
        call SetObjectYawRad( pObject, Deg2Rad( angle ) )
    endfunction

    function SetObjectFacing takes integer pObject, real angle returns nothing
        call SetObjectYawRad( pObject, Deg2Rad( angle ) )
    endfunction

    function SetObjectPitch takes integer pObject, real angle returns nothing
        call SetObjectPitchRad( pObject, Deg2Rad( angle ) )
    endfunction

    function SetObjectRoll takes integer pObject, real angle returns nothing
        call SetObjectRollRad( pObject, Deg2Rad( angle ) )
    endfunction

    function SetObjectOrientation takes integer pObject, real yaw, real pitch, real roll returns nothing
        call SetObjectOrientationRad( pObject, Deg2Rad( yaw ), Deg2Rad( pitch ), Deg2Rad( roll ) )
    endfunction
    //===================================================================

    function SetObjectScaleEx takes integer pObject, real x, real y, real z returns nothing
        call SetSpriteBaseMaterialScale( GetObjectSprite( pObject ), x, y, z )
    endfunction

    function ResetObjectMatrix takes integer pObject returns nothing
        call ResetSpriteBaseMatrix( GetObjectSprite( pObject ) )
    endfunction

    function Init_APIMemoryObjectData takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CObject" ), StringHash( "SetAlpha" ), pGameDLL + 0x4D3D50 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CObject" ), StringHash( "SetAlpha" ), pGameDLL + 0x4D3250 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CObject" ), StringHash( "SetAlpha" ), pGameDLL + 0x186FA0 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CObject" ), StringHash( "SetAlpha" ), pGameDLL + 0x1A4CC0 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CObject" ), StringHash( "SetAlpha" ), pGameDLL + 0x1D7550 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackPlayerAPI
    function GetCGameObjectStruct takes nothing returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CGameWar3" ), StringHash( "Instance" ) )

        if addr != 0 then
            return ReadRealMemory( addr )
        endif

        return 0
    endfunction
    
    function GetRealPlayerById takes integer i returns integer
        local integer addr = GetCGameObjectStruct( )

        if addr != 0 then
            return ReadRealMemory( addr + ( i * 4 ) + 0x58 )
        endif

        return 0
    endfunction

    function GetLocalPlayerIdReal takes nothing returns integer
        local integer addr = GetCGameObjectStruct( )

        if addr != 0 then
            return ReadRealMemory( addr + 0xA )
        endif

        return -1
    endfunction

    function GetLocalPlayerReal takes nothing returns integer
        return GetRealPlayerById( GetLocalPlayerIdReal( ) )
    endfunction

    function GetPlayerSelectedUnitReal takes integer cplayer returns integer
        local integer addr = 0

        if cplayer != 0 then
            set addr = ReadRealMemory( addr + 0x34 )

            if addr != 0 then
                return ReadRealMemory( addr + 0x1E0 )
            endif
        endif

        return -1
    endfunction

    function SetPlayerSelectedUnitReal takes integer cplayer, integer pConvertedHandle returns nothing
        local integer addr = 0

        if cplayer != 0 and pConvertedHandle != 0 then
            set addr = ReadRealMemory( addr + 0x34 )

            if addr != 0 then
                call WriteRealMemory( addr + 0x1E0, pConvertedHandle )
            endif
        endif
    endfunction

    function GetOrderPlayerId takes unit u returns integer 
        local integer pHandle = ConvertHandle( u )
        local integer pAddr1
        local integer pAddr2

        if pHandle > 0 then
            set pAddr1 = ReadRealMemory( pHandle + 0x1A8 )
            set pAddr2 = ReadRealMemory( pHandle + 0x1AC )

            if pAddr1 > 0 and pAddr2 > 0 then
                return ReadRealMemory( GetCAgentFromHash( pAddr1, pAddr2 ) + 0x28 )
            endif
        endif

        return 0xF
    endfunction

    function Init_MemHackPlayerAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then

        elseif PatchVersion == "1.26a" then

        elseif PatchVersion == "1.27a" then

        elseif PatchVersion == "1.27b" then

        elseif PatchVersion == "1.28f" then

            endif
        endif
    endfunction
endlibrary

library MemoryHackTimerAPI
    function TimerRestart takes timer tmr returns boolean
        local integer addr = LoadInteger( MemHackTable, StringHash( "CTimerWar3" ), StringHash( "Restart" ) )
        local integer data = ConvertHandle( tmr )

        if addr != 0 and data != 0 then
            return this_call_1( addr, data ) != 0
        endif

        return false
    endfunction    
    
    function TimerGetCallbackName takes timer tmr returns string
        return ""
    endfunction

    function Init_MemHackTimerAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CTimerWar3" ), StringHash( "Restart" ), pGameDLL + 0x3F7480 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CTimerWar3" ), StringHash( "Restart" ), pGameDLL + 0x3F6940 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CTimerWar3" ), StringHash( "Restart" ), pGameDLL + 0x2227C0 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CTimerWar3" ), StringHash( "Restart" ), pGameDLL + 0x2403F0 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CTimerWar3" ), StringHash( "Restart" ), pGameDLL + 0x272900 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackAbilityAddressAPI
    // CAbility API
    function GetAbilityBaseDataByAddress takes integer pAbil returns integer
        if pAbil > 0 then
            return ReadRealMemory( pAbil + 0x54 )
        endif

        return 0
    endfunction

    function GetAddressAbilityTypeId takes integer pAbil returns integer
        if pAbil != 0 then
            return ReadRealMemory( pAbil + 0x34 )
        endif

        return 0
    endfunction
    
    function GetAddressAbilityBaseTypeId takes integer pAbil returns integer
        local integer base = 0

        if pAbil > 0 then
            set base = GetAbilityBaseDataByAddress( pAbil )

            if base > 0 then
                return ReadRealMemory( base + 0x34 )
            endif
        endif

        return 0
    endfunction
    
    function GetAddressAbilityBaseId takes integer pAbil returns integer
        local integer base = 0

        if pAbil > 0 then
            set base = GetAbilityBaseDataByAddress( pAbil )

            if base > 0 and ReadRealMemory( pAbil + 0x6C ) > 0 then
                return ReadRealMemory( base + 0x30 )
            endif
        endif

        return 0
    endfunction

    function GetAddressAbilityOrderId takes integer pAbil returns integer
        local integer pOffset2 = 0
        local integer base     = 0

        if pAbil > 0 then
            set base = GetAbilityBaseDataByAddress( pAbil )

            if base > 0 then
                set base = ReadRealMemory( base + 0x30 )

                if base > 0 then
                    if base == 'ANcl' then
                        return ReadRealMemory( pAbil + 0x124 )
                    else
                        return c_call_1( ReadRealMemory( ReadRealMemory( pAbil ) + 0x308 ), 0 )
                    endif
                endif
            endif
        endif

        return 0
    endfunction

    function IsAddressAbilityOnCooldown takes integer pAbil returns boolean
        if pAbil > 0 then
            return IsFlagBitSet( ReadRealMemory( pAbil + 0x20 ), 512 )
        endif

        return false
    endfunction
    
    function IsAddressAbilitySafe takes integer pAbil returns boolean
        local integer base  = GetAddressAbilityBaseId( pAbil )
        local integer order = 0

        if base > 0 then
            if base == 'ANcl' then
                set order = ReadRealMemory( pAbil + 0x124 )
            else
                set order = GetAddressAbilityOrderId( pAbil )
            endif

            if base == 'AOre' or base == 'Aexh' then
                return true
            endif

            return order > 0 and base != 'ANeg'
        endif

        return false
    endfunction

    function IsAddressAbilityUsable takes integer pAbil returns boolean // Always false for ANcl
        if pAbil > 0 then
            return this_call_1( ReadRealMemory( ReadRealMemory( pAbil ) + 0x1D8 ), pAbil ) == 1 or ( ReadRealMemory( pAbil + 0x6C ) != 0 and GetAddressAbilityBaseId( pAbil ) == 'ANcl' ) 
        endif

        return false
    endfunction

    function GetAddressAbilityCastTime takes integer pAbil returns real
        if pAbil > 0 then
            set pAbil = ReadRealMemory( pAbil + 0x84 )

            if pAbil > 0 then
                return GetRealFromMemory( ReadRealMemory( pAbil ) )
            endif
        endif

        return 0.
    endfunction

    function SetAddressAbilityCastTime takes integer pAbil, real r returns nothing
        if pAbil > 0 then
            set pAbil = ReadRealMemory( pAbil + 0x84 )

            if pAbil > 0 then
                call WriteRealMemory( pAbil, SetRealIntoMemory( r ) )
            endif
        endif
    endfunction
    
    function GetAddressAbilityCastpoint takes integer pAbil returns real
        if pAbil > 0 then
            return GetRealFromMemory( ReadRealMemory( pAbil + 0x8C ) )
        endif

        return 0.
    endfunction

    function SetAddressAbilityCastpoint takes integer pAbil, real dur returns nothing
        if pAbil > 0 then
            call WriteRealMemory( pAbil + 0x8C, SetRealIntoMemory( dur ) )
        endif
    endfunction

    function GetAddressAbilityBackswing takes integer pAbil returns real
        if pAbil > 0 then
            return GetRealFromMemory( ReadRealMemory( pAbil + 0x94 ) )
        endif

        return 0.
    endfunction

    function SetAddressAbilityBackswing takes integer pAbil, real dur returns nothing
        if pAbil > 0 then
            call WriteRealMemory( pAbil + 0x94, SetRealIntoMemory( dur ) )
        endif
    endfunction

    function GetAddressAbilityDefaultCooldown takes integer pAbil returns real
        if pAbil > 0 then
            return GetRealFromMemory( ReadRealMemory( pAbil + 0xB4 ) )
        endif

        return 0.
    endfunction

    function SetAddressAbilityDefaultCooldown takes integer pAbil, real dur returns nothing
        if pAbil > 0 then
            call WriteRealMemory( pAbil + 0xB4, SetRealIntoMemory( dur ) )
        endif
    endfunction
    
    function GetAddressAbilityManaCost takes integer pAbil, integer level returns integer
        if pAbil > 0 then
            set pAbil = GetAbilityBaseDataByAddress( pAbil )

            if pAbil > 0 then
                return ReadRealMemory( pAbil + level * 0x68 )
            endif
        endif

        return 0
    endfunction
    
    function SetAddressAbilityManaCost takes integer pAbil, integer level, integer mc returns nothing
        if pAbil > 0 then
            set pAbil = GetAbilityBaseDataByAddress( pAbil )

            if pAbil > 0 then
                call WriteRealMemory( pAbil + level * 0x68, mc )
            endif
        endif
    endfunction

    function GetAddressAbilityCooldownStamp takes integer pAbil returns real
        if pAbil > 0 then
            set pAbil = ReadRealMemory( pAbil + 0xDC )
            
            if pAbil > 0 then
                return GetRealFromMemory( ReadRealMemory( pAbil + 0x4 ) )
            endif
        endif

        return 0.
    endfunction
    
    function GetAddressAbilityCurrentCooldown takes integer pAbil returns real
        local real cd = 0.

        if pAbil > 0 then
            set pAbil = ReadRealMemory( pAbil + 0xDC )

            if pAbil > 0 then
                set cd    = GetRealFromMemory( ReadRealMemory( pAbil + 0x4 ) )
                set pAbil = ReadRealMemory( pAbil + 0xC )

                if pAbil > 0 then
                    set pAbil = ReadRealMemory( pAbil + 0x40 )
                    
                    if pAbil > 0 then
                        return cd - GetRealFromMemory( pAbil )
                    endif
                endif
            endif
        endif

        return .0
    endfunction
    
    function SetAddressAbilityCooldown takes integer pAbil, real seconds, string mode returns nothing
        local real cd = 0.

        if pAbil != 0 then
            set pAbil = ReadRealMemory( pAbil + 0xDC )
 
            if pAbil != 0 then
                set cd = ReadRealFloat( pAbil + 0x4 )

                if mode == "+" then
                    set seconds = cd + seconds
            elseif mode == "-" then
                    set seconds = cd - seconds
                endif

                call WriteRealMemory( pAbil + 0x4, SetRealIntoMemory( seconds ) )
            endif
        endif
    endfunction
    
    function StartAddressAbilityCooldown takes integer pAbil, real cd returns boolean
        local integer addr = LoadInteger( MemHackTable, StringHash( "CAbility" ), StringHash( "StartCooldown" ) )
        local integer arg  = LoadInteger( MemHackTable, StringHash( "PointerArray" ), 0 )

        if addr != 0 and pAbil != 0 and arg != 0 and IsAddressAbilitySafe( pAbil ) then
            call WriteRealFloat( arg + 0x0, cd )
            call this_call_2( addr, pAbil, arg + 0x0 )
            return IsAddressAbilityOnCooldown( pAbil )
        endif

        return false
    endfunction

    function SetAddressAbilityDisabled takes integer pAbil, integer count returns nothing
        if pAbil > 0 then
            call WriteRealMemory( pAbil + 0x3C, count )
        endif
    endfunction

    function GetAddressAbilityDisabled takes integer pAbil returns integer
        return ReadRealMemory( pAbil + 0x3C )
    endfunction

    function SetAddressAbilityHidden takes integer pAbil, integer count returns nothing
        if pAbil > 0 then
            call WriteRealMemory( pAbil + 0x40, count )
        endif
    endfunction

    function AddAddressAbilityHidden takes integer pAbil, integer d returns nothing
        call WriteRealMemory( pAbil + 0x40, ReadRealMemory( pAbil + 0x40 ) + d )
    endfunction

    function GetAddressAbilityDisabledEx takes integer pAbil returns integer
        if pAbil > 0 then
            return ReadRealMemory( pAbil + 0x44 ) 
        endif
        
        return 0
    endfunction

    function SetAddressAbilityDisabledEx takes integer pAbil, integer count returns nothing
        if pAbil > 0 then
            call WriteRealMemory( pAbil + 0x44, count )
        endif
    endfunction

    function ShowAddressAbility takes integer pAbil, boolean flag returns nothing
        if pAbil > 0 then
            if ReadRealMemory( pAbil ) > 0 then
                call WriteRealMemory( pAbil + 0x40, B2I( not flag ) )
            endif
        endif
    endfunction

    function SilenceAddressAbility takes integer pAbil returns nothing
        local integer addr = LoadInteger( MemHackTable, StringHash( "CAbility" ), StringHash( "Silence" ) )

        if addr != 0 and pAbil != 0 then
            call this_call_3( addr, pAbil, 0, 1 )
        endif
    endfunction

    function UnsilenceAddressAbility takes integer pAbil returns nothing
        local integer addr = LoadInteger( MemHackTable, StringHash( "CAbility" ), StringHash( "Unsilence" ) )

        if addr != 0 and pAbil != 0 then
            call this_call_3( addr, pAbil, 0, 1 )
        endif
    endfunction
    //===========================================

    // Buff API
    function GetAddressBuffLevel takes integer pBuff returns integer
        if pBuff > 0 then
            return ReadRealMemory( pBuff + 0xB0 ) + 1
        endif

        return -1 // Ensure we failed
    endfunction
    //===========================================

    function Init_MemHackAbilityAddressAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CAbility" ), StringHash( "StartCooldown" ), pGameDLL + 0x0518B0 )
                call SaveInteger( MemHackTable, StringHash( "CAbility" ), StringHash( "Silence" ), pGameDLL + 0x0538A0 )
                call SaveInteger( MemHackTable, StringHash( "CAbility" ), StringHash( "Unsilence" ), pGameDLL + 0x053900 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CAbility" ), StringHash( "StartCooldown" ), pGameDLL + 0x050B70 )
                call SaveInteger( MemHackTable, StringHash( "CAbility" ), StringHash( "Silence" ), pGameDLL + 0x052B60 )
                call SaveInteger( MemHackTable, StringHash( "CAbility" ), StringHash( "Unsilence" ), pGameDLL + 0x052BC0 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CAbility" ), StringHash( "StartCooldown" ), pGameDLL + 0x418D20 )
                call SaveInteger( MemHackTable, StringHash( "CAbility" ), StringHash( "Silence" ), pGameDLL + 0x3E9FA0 )
                call SaveInteger( MemHackTable, StringHash( "CAbility" ), StringHash( "Unsilence" ), pGameDLL + 0x3EE3C0 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CAbility" ), StringHash( "StartCooldown" ), pGameDLL + 0x436460 )
                call SaveInteger( MemHackTable, StringHash( "CAbility" ), StringHash( "Silence" ), pGameDLL + 0x4076E0 )
                call SaveInteger( MemHackTable, StringHash( "CAbility" ), StringHash( "Unsilence" ), pGameDLL + 0x40BB00 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CAbility" ), StringHash( "StartCooldown" ), pGameDLL + 0x46A570 )
                call SaveInteger( MemHackTable, StringHash( "CAbility" ), StringHash( "Silence" ), pGameDLL + 0x43B7C0 )
                call SaveInteger( MemHackTable, StringHash( "CAbility" ), StringHash( "Unsilence" ), pGameDLL + 0x43FBE0 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackAbilityBaseAPI
    // Base Ability Data/UI Data by Id API
    function GetAbilityBaseDataById takes integer aid returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CAbilityBase" ), StringHash( "GetDataNode" ) )

        if addr != 0 and aid != 0 then
           return this_call_1( addr, aid )
        endif

        return 0
    endfunction

    function GetAbilityBaseDataByIdCaching takes integer aid returns integer
        // DEF_ADR_ABILITY_DATA = 0
        local integer pAbil = 0

        if HaveSavedInteger( htObjectDataPointers, 0, aid ) then 
            return LoadInteger( htObjectDataPointers, 0, aid )
        endif

        set pAbil = GetAbilityBaseDataById( aid )
        if pAbil != 0 then
            call SaveInteger( htObjectDataPointers, 0, aid, pAbil )
        endif

        return pAbil
    endfunction

    function GetAbilityBaseUIById takes integer aid returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CAbilityBase" ), StringHash( "GetUINode" ) )

        if addr != 0 and aid != 0 then
            return this_call_1( addr, aid )
        endif

        return 0
    endfunction

    function GetAbilityBaseUIByIdCaching takes integer aid returns integer
        // DEF_ADR_ABILITY_UI = 1
        local integer pAbil = 0

        if HaveSavedInteger( htObjectDataPointers, 1, aid ) then
            return LoadInteger( htObjectDataPointers, 1, aid )
        endif

        set pAbil = GetAbilityBaseUIById( aid )
        if pAbil != 0 then
            call SaveInteger( htObjectDataPointers, 1, aid, pAbil )
        endif

        return pAbil
    endfunction

    function GetAbilityBaseMaxLevelById takes integer aid returns integer
        local integer pAbil

        if aid != 0 then
            set pAbil = GetAbilityBaseDataByIdCaching( aid )

            if pAbil != 0 then
                return ReadRealMemory( pAbil + 0x50 )
            endif
        endif

        return 0
    endfunction
    //===========================================

    // Base Ability Parameters API
    function SetAbilityBaseHotkeyParam takes integer aid, integer off, integer newVal returns nothing
        local integer pAbil = GetAbilityBaseUIByIdCaching( aid )

        if pAbil > 0 then
            call WriteRealMemory( ReadRealMemory( pAbil + off ), newVal )
        endif
    endfunction

    function GetAbilityBaseHotkeyParam takes integer aid, integer off returns integer
        local integer pData = GetAbilityBaseUIByIdCaching( aid )

        if pData > 0 then
            set pData = ReadRealMemory( pData + off )

            if pData > 0 then
                return ReadRealMemory( pData )
            endif
        endif

        return 0
    endfunction

    function SetAbilityBaseUIIntegerParam takes integer aid, integer off, integer newVal returns nothing
        local integer pData = GetAbilityBaseUIByIdCaching( aid )

        if pData > 0 then
            call WriteRealMemory( pData + off, newVal )
        endif
    endfunction

    function GetAbilityBaseUIIntegerParam takes integer aid, integer off returns integer
        local integer pData = GetAbilityBaseUIByIdCaching( aid )

        if pData > 0 then
            return ReadRealMemory( pData + off )
        endif

        return 0
    endfunction

    function SetAbilityBaseUIRealParam takes integer aid, integer off, real newVal returns nothing
        local integer pData = GetAbilityBaseUIByIdCaching( aid )

        if pData > 0 then
            call WriteRealMemory( pData + off, SetRealIntoMemory( newVal ) )
        endif
    endfunction

    function GetAbilityBaseUIRealParam takes integer aid, integer off returns real
        local integer pData = GetAbilityBaseUIByIdCaching( aid )

        if pData > 0 then
            return ReadRealFloat( pData + off )
        endif

        return 0.
    endfunction

    function SetAbilityBaseUIBoolParam takes integer aid, integer off, boolean flag returns nothing
        local integer pData = GetAbilityBaseUIByIdCaching( aid )

        if pData > 0 then
            call WriteRealMemory( pData + off, B2I( flag ) )
        endif
    endfunction

    function GetAbilityBaseUIBoolParam takes integer aid, integer off returns boolean
        local integer pData = GetAbilityBaseUIByIdCaching( aid )

        if pData > 0 then
            return ReadRealMemory( pData + off ) > 0
        endif

        return false
    endfunction

    function GetAbilityBaseUIPStringParam takes integer aid, integer off returns string
        local integer pData = GetAbilityBaseUIByIdCaching( aid )

        if pData > 0 then
            set pData = ReadRealMemory( pData + off )

            if pData > 0 then
                return ToJString( ReadRealMemory( pData ) )
            endif
        endif

        return null
    endfunction

    function SetAbilityBaseUIPStringParam takes integer aid, integer off, string newVal returns nothing
        local integer pData = GetAbilityBaseUIByIdCaching( aid )

        if pData > 0 then
            set pData = ReadRealMemory( pData + off )

            if pData > 0 then
                call WriteRealMemory( pData, GetStringAddress( newVal ) )
            endif
        endif
    endfunction
    
    function GetAbilityBaseUIStringParam takes integer aid, integer off returns string
        local integer pData = GetAbilityBaseUIByIdCaching( aid )
        
        if pData > 0 then
            set pData = ReadRealMemory( pData + off )

            if pData > 0 then
                return ToJString( pData )
            endif
        endif

        return null
    endfunction

    function SetAbilityBaseUIStringParam takes integer aid, integer off, string newVal returns nothing
        local integer pData = GetAbilityBaseUIByIdCaching( aid )

        if pData > 0 then
            call WriteRealMemory( pData + off, GetStringAddress( newVal ) )
        endif
    endfunction

    function GetAbilityBaseUIStringParam2 takes integer aid, integer off, integer level returns string
        local integer pData = GetAbilityBaseUIByIdCaching( aid )

        if pData != 0 then
            set pData = ReadRealMemory( pData + off )
            set level = level - 1

            if level >= 0 and level < GetAbilityBaseMaxLevelById( aid ) then
                if pData != 0 then
                    set pData = ReadRealMemory( pData + level * 0x4 )

                    if pData != 0 then
                        return ToJString( pData )
                    endif
                endif
            endif
        endif

        return null
    endfunction

    function SetAbilityBaseUIStringParam2 takes integer aid, integer off, string newVal, integer level returns nothing
        local integer pData = GetAbilityBaseUIByIdCaching( aid )

        if pData != 0 then
            set pData = ReadRealMemory( pData + off )
            set level = level - 1

            if level >= 0 and level < GetAbilityBaseMaxLevelById( aid ) then
                if pData != 0 then
                    call WriteRealMemory( pData + level * 0x4, GetStringAddress( newVal ) )
                endif
            endif
        endif
    endfunction
    //===========================================
    
    // Ability Base Data API by Id
    
    //  CAbilityDef
	//	uint32_t	 unk_0;			// 0x0 | void**
	//	uint32_t	 unk_4;			// 0x4
	//	float		 nDuration;		// 0x8 | heroDuration
	//	float		 hDuration;		// 0xC | normalDuration
	//	int32_t		 manaCost;		// 0x10
	//	float		 cooldown;		// 0x14
	//	float		 aoe;			// 0x18
	//	float		 range;			// 0x1C
	//	float		 dataA;			// 0x20
	//	float		 dataB;			// 0x24
	//	float		 dataC;			// 0x28 | backswing
	//	float		 dataD;			// 0x2C | width
	//	float		 dataE;			// 0x30
	//	float		 dataF;			// 0x34
	//	uint32_t	 unk_38;		// 0x38
	//	uint32_t	 unk_3C;		// 0x3C
	//	uint32_t	 unk_40;		// 0x40
	//	uint32_t	 summonedUnit;	// 0x44
	//	VariousText	 buffIds;		// 0x48 - 0x50
	//	uint32_t	 unk_50;		// 0x50
	//	VariousText	 effectIds;		// 0x58 - 0x60
	//	uint32_t	 effectId;		// 0x64 | if effect id is sungular
    //  sizeof = 0x68
    
    function GetAbilityBaseDefData takes integer aid, integer level returns integer
        local integer pAbil = GetAbilityBaseDataByIdCaching( aid )

        if level > 0 then
            set level = level - 1
        endif

        if pAbil != 0 and level >= 0 and level < GetAbilityBaseMaxLevelById( aid ) then
            set pAbil = ReadRealMemory( pAbil + 0x54 )

            if pAbil != 0 then
                return pAbil + level * 0x68
            endif
        endif

        return 0
    endfunction

    function GetAbilityBaseNormalDurationById takes integer aid, integer level returns real
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            return ReadRealFloat( pAbil + 0x8 )
        endif

        return .0
    endfunction

    function SetAbilityBaseNormalDurationById takes integer aid, integer level, real duration returns nothing
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            call WriteRealFloat( pAbil + 0x8, duration )
        endif
    endfunction

    function GetAbilityBaseHeroDurationById takes integer aid, integer level returns real
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            return ReadRealFloat( pAbil + 0xC )
        endif

        return .0
    endfunction

    function SetAbilityBaseHeroDurationById takes integer aid, integer level, real duration returns nothing
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            call WriteRealFloat( pAbil + 0xC, duration )
        endif
    endfunction

    function GetAbilityBaseManaCostById takes integer aid, integer level returns integer
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            return ReadRealMemory( pAbil + 0x10 )
        endif

        return 0
    endfunction

    function SetAbilityBaseManaCostById takes integer aid, integer level, integer cost returns nothing
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            call WriteRealMemory( pAbil + 0x10, cost )
        endif
    endfunction

    function GetAbilityBaseCooldownById takes integer aid, integer level returns real
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            return ReadRealFloat( pAbil + 0x14 )
        endif

        return .0
    endfunction

    function SetAbilityBaseCooldownById takes integer aid, integer level, real cool returns nothing
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            call WriteRealFloat( pAbil + 0x14, cool )
        endif
    endfunction

    function GetAbilityBaseAoEById takes integer aid, integer level returns real
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            return ReadRealFloat( pAbil + 0x18 )
        endif

        return .0
    endfunction

    function SetAbilityBaseAoEById takes integer aid, integer level, real aoe returns nothing
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            call WriteRealFloat( pAbil + 0x18, aoe )
        endif
    endfunction

    function GetAbilityBaseRangeById takes integer aid, integer level returns real
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            return ReadRealFloat( pAbil + 0x1C )
        endif

        return .0
    endfunction

    function SetAbilityBaseRangeById takes integer aid, integer level, real range returns nothing
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            call WriteRealFloat( pAbil + 0x1C, range )
        endif
    endfunction

    function GetAbilityBaseDataAById takes integer aid, integer level returns real
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            return ReadRealFloat( pAbil + 0x20 )
        endif

        return .0
    endfunction

    function SetAbilityBaseDataAById takes integer aid, integer level, real dataA returns nothing
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            call WriteRealFloat( pAbil + 0x20, dataA )
        endif
    endfunction

    function GetAbilityBaseDataBById takes integer aid, integer level returns real
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            return ReadRealFloat( pAbil + 0x24 )
        endif

        return .0
    endfunction

    function SetAbilityBaseDataBById takes integer aid, integer level, real dataB returns nothing
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            call WriteRealFloat( pAbil + 0x24, dataB )
        endif
    endfunction

    function GetAbilityBaseDataCById takes integer aid, integer level returns real
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            return ReadRealFloat( pAbil + 0x28 )
        endif

        return .0
    endfunction

    function SetAbilityBaseDataCById takes integer aid, integer level, real dataC returns nothing
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            call WriteRealFloat( pAbil + 0x28, dataC )
        endif
    endfunction

    function GetAbilityBaseDataDById takes integer aid, integer level returns real
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            return ReadRealFloat( pAbil + 0x2C )
        endif

        return .0
    endfunction

    function SetAbilityBaseDataDById takes integer aid, integer level, real dataD returns nothing
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            call WriteRealFloat( pAbil + 0x2C, dataD )
        endif
    endfunction

    function GetAbilityBaseDataEById takes integer aid, integer level returns real
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            return ReadRealFloat( pAbil + 0x30 )
        endif

        return .0
    endfunction

    function SetAbilityBaseDataEById takes integer aid, integer level, real dataE returns nothing
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            call WriteRealFloat( pAbil + 0x30, dataE )
        endif
    endfunction

    function GetAbilityBaseDataFById takes integer aid, integer level returns real
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            return ReadRealFloat( pAbil + 0x34 )
        endif

        return .0
    endfunction

    function SetAbilityBaseDataFById takes integer aid, integer level, real dataF returns nothing
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            call WriteRealFloat( pAbil + 0x34, dataF )
        endif
    endfunction

    function GetAbilityBaseSummonedUnitById takes integer aid, integer level returns integer
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            return ReadRealMemory( pAbil + 0x44 )
        endif

        return 0
    endfunction

    function SetAbilityBaseSummonedUnitById takes integer aid, integer level, integer uid returns nothing
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            call WriteRealMemory( pAbil + 0x44, uid )
        endif
    endfunction

    function GetAbilityBaseEffectIdById takes integer aid, integer level returns integer
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            return ReadRealMemory( pAbil + 0x64 )
        endif

        return 0
    endfunction

    function SetAbilityBaseEffectIdById takes integer aid, integer level, integer eid returns nothing
        local integer pAbil = GetAbilityBaseDefData( aid, level )

        if pAbil != 0 then
            call WriteRealMemory( pAbil + 0x64, eid )
        endif
    endfunction
    //===========================================

    // Ability Base UI Data API by Id
    function GetAbilityBaseEffectSoundById takes integer aid returns string
        return GetAbilityBaseUIStringParam( aid, 0x30 )
    endfunction
    
    function SetAbilityBaseEffectSoundById takes integer aid, string s returns nothing
        call SetAbilityBaseUIStringParam( aid, 0x30, s )
    endfunction

    function GetAbilityBaseEffectSoundLoopedById takes integer aid returns string
        return GetAbilityBaseUIStringParam( aid, 0x34 )
    endfunction
    
    function SetAbilityBaseEffectSoundLoopedById takes integer aid, string s returns nothing
        call SetAbilityBaseUIStringParam( aid, 0x34, s )
    endfunction

    function GetAbilityBaseMissingIconById takes integer aid returns string
        return GetAbilityBaseUIStringParam( aid, 0x38 )
    endfunction
    
    function SetAbilityBaseMissingIconById takes integer aid, string s returns nothing
        call SetAbilityBaseUIStringParam( aid, 0x38, s )
    endfunction

    function GetAbilityBaseCurrentIconById takes integer aid returns string
        return GetAbilityBaseUIStringParam( aid, 0x3C )
    endfunction
    
    function SetAbilityBaseCurrentIconById takes integer aid, string s returns nothing
        call SetAbilityBaseUIStringParam( aid, 0x3C, s )
    endfunction

    function GetAbilityBaseCursorTextureById takes integer aid returns string
        return GetAbilityBaseUIStringParam( aid, 0x44 )
    endfunction
    
    function SetAbilityBaseCursorTextureById takes integer aid, string s returns nothing
        call SetAbilityBaseUIStringParam( aid, 0x44, s )
    endfunction

    function GetAbilityBaseGlobalMessageById takes integer aid returns string
        return GetAbilityBaseUIStringParam( aid, 0x48 )
    endfunction

    function SetAbilityBaseGlobalMessageById takes integer aid, string s returns nothing
        call SetAbilityBaseUIStringParam( aid, 0x48, s )
    endfunction
    
    function GetAbilityBaseGlobalSoundById takes integer aid returns string
        return GetAbilityBaseUIStringParam( aid, 0x4C )
    endfunction
    
    function SetAbilityBaseGlobalSoundById takes integer aid, string s returns nothing
        call SetAbilityBaseUIStringParam( aid, 0x4C, s )
    endfunction
    
    function GetAbilityBaseButtonXById takes integer aid returns integer
        return GetAbilityBaseUIIntegerParam( aid, 0x50 )
    endfunction
    
    function SetAbilityBaseButtonXById takes integer aid, integer newX returns nothing
        call SetAbilityBaseUIIntegerParam( aid, 0x50, newX )
    endfunction
    
    function GetAbilityBaseButtonYById takes integer aid returns integer
        return GetAbilityBaseUIIntegerParam( aid, 0x54 )
    endfunction
    
    function SetAbilityBaseButtonYById takes integer aid, integer newY returns nothing
        call SetAbilityBaseUIIntegerParam( aid, 0x54, newY )
    endfunction
    
    function GetAbilityBaseUnButtonXById takes integer aid returns integer
        return GetAbilityBaseUIIntegerParam( aid, 0x58 )
    endfunction
    
    function SetAbilityBaseUnButtonXById takes integer aid, integer newX returns nothing
        call SetAbilityBaseUIIntegerParam( aid, 0x58, newX )
    endfunction
    
    function GetAbilityBaseUnButtonYById takes integer aid returns integer
        return GetAbilityBaseUIIntegerParam( aid, 0x5C )
    endfunction
    
    function SetAbilityBaseUnButtonYById takes integer aid, integer newY returns nothing
        call SetAbilityBaseUIIntegerParam( aid, 0x5C, newY )
    endfunction
    
    function GetAbilityBaseResearchButtonXById takes integer aid returns integer
        return GetAbilityBaseUIIntegerParam( aid, 0x60 )
    endfunction
    
    function SetAbilityBaseResearchButtonXById takes integer aid, integer newX returns nothing
        call SetAbilityBaseUIIntegerParam( aid, 0x60, newX )
    endfunction
    
    function GetAbilityBaseResearchButtonYById takes integer aid returns integer
        return GetAbilityBaseUIIntegerParam( aid, 0x64 )
    endfunction
    
    function SetAbilityBaseResearchButtonYById takes integer aid, integer newY returns nothing
        call SetAbilityBaseUIIntegerParam( aid, 0x64, newY )
    endfunction
    
    function GetAbilityBaseMissileSpeedById takes integer aid returns real
        return GetAbilityBaseUIRealParam( aid, 0x68 )
    endfunction
    
    function SetAbilityBaseMissileSpeedById takes integer aid, real speed returns nothing
        call SetAbilityBaseUIRealParam( aid, 0x68, speed )
    endfunction
    
    function GetAbilityBaseMissileArcById takes integer aid returns real
        return GetAbilityBaseUIRealParam( aid, 0x6C )
    endfunction
    
    function SetAbilityBaseMissileArcById takes integer aid, real arc returns nothing
        call SetAbilityBaseUIRealParam( aid, 0x6C, arc )
    endfunction
    
    function IsAbilityMissileHomingById takes integer aid returns boolean
        return GetAbilityBaseUIBoolParam( aid, 0x70 )
    endfunction
    
    function SetAbilityBaseMissileHomingById takes integer aid, boolean homing returns nothing
        call SetAbilityBaseUIBoolParam( aid, 0x70, homing )
    endfunction
    
    function GetAbilityBaseSpellDetailsById takes integer aid returns integer
        return GetAbilityBaseUIIntegerParam( aid, 0x74 )
    endfunction
    
    function SetAbilityBaseSpellDetailsById takes integer aid, integer det returns nothing
        call SetAbilityBaseUIIntegerParam( aid, 0x74, det )
    endfunction
    
    function GetAbilityBaseHotkeyIdById takes integer aid returns integer
        return GetAbilityBaseHotkeyParam( aid, 0x84 )
    endfunction
    
    function SetAbilityBaseHotkeyIdById takes integer aid, integer newVal returns nothing
        call SetAbilityBaseHotkeyParam( aid, 0x84, newVal )
    endfunction
    
    function GetAbilityBaseUnHotkeyIdById takes integer aid returns integer
        return GetAbilityBaseHotkeyParam( aid, 0x90 )
    endfunction
    
    function SetAbilityBaseUnHotkeyIdById takes integer aid, integer newVal returns nothing
        call SetAbilityBaseHotkeyParam( aid, 0x90, newVal )
    endfunction
    
    function GetAbilityBaseResearchHotkeyIdById takes integer aid returns integer
        return GetAbilityBaseHotkeyParam( aid, 0x9C )
    endfunction
    
    function SetAbilityBaseResearchHotkeyIdById takes integer aid, integer newVal returns nothing
        call SetAbilityBaseHotkeyParam( aid, 0x9C, newVal )
    endfunction

    function GetAbilityBaseNameById takes integer aid returns string
        return GetAbilityBaseUIPStringParam( aid, 0xA8 )
    endfunction
    
    function SetAbilityBaseNameById takes integer aid, string s returns nothing
        call SetAbilityBaseUIPStringParam( aid, 0xA8, s )
    endfunction

    function GetAbilityBaseIconById takes integer aid returns string
        return GetAbilityBaseUIPStringParam( aid, 0xB4 )
    endfunction
    
    function SetAbilityBaseIconById takes integer aid, string s returns nothing
        call SetAbilityBaseUIPStringParam( aid, 0xB4, s )
    endfunction

    function GetAbilityBaseMissileArtById takes integer aid returns string
        return GetAbilityBaseUIPStringParam( aid, 0xF0 )
    endfunction
    
    function SetAbilityBaseMissileArtById takes integer aid, string s returns nothing
        call SetAbilityBaseUIPStringParam( aid, 0xF0, s )
    endfunction

    function GetAbilityBaseResearchTipById takes integer aid, integer lvl returns string
        return GetAbilityBaseUIStringParam2( aid, 0x12C, lvl )
    endfunction
    
    function SetAbilityBaseResearchTipById takes integer aid, string s, integer lvl returns nothing
        call SetAbilityBaseUIStringParam2( aid, 0x12C, s, lvl )
    endfunction

    function GetAbilityBaseTipById takes integer aid, integer lvl returns string
        return GetAbilityBaseUIStringParam2( aid, 0x138, lvl )
    endfunction
    
    function SetAbilityBaseTipById takes integer aid, integer lvl, string s returns nothing
        call SetAbilityBaseUIStringParam2( aid, 0x138, s, lvl )
    endfunction
    
    function GetAbilityBaseUnTipById takes integer aid, integer lvl returns string
        return GetAbilityBaseUIStringParam2( aid, 0x144, lvl )
    endfunction
    
    function SetAbilityBaseUnTipById takes integer aid, string s, integer lvl returns nothing
        call SetAbilityBaseUIStringParam2( aid, 0x144, s, lvl )
    endfunction
    
    function GetAbilityBaseResearchUberTipById takes integer aid, integer lvl returns string
        return GetAbilityBaseUIStringParam2( aid, 0x150, lvl )
    endfunction
    
    function SetAbilityBaseResearchUberTipById takes integer aid, string s, integer lvl returns nothing
        call SetAbilityBaseUIStringParam2( aid, 0x150, s, lvl )
    endfunction
    
    function GetAbilityBaseUbertipById takes integer aid, integer lvl returns string
        return GetAbilityBaseUIStringParam2( aid, 0x15C, lvl )
    endfunction
    
    function SetAbilityBaseUbertipById takes integer aid, integer lvl, string s returns nothing
        call SetAbilityBaseUIStringParam2( aid, 0x15C, s, lvl )
    endfunction

    function GetAbilityBaseResearchUnUberTipById takes integer aid, integer lvl returns string
        return GetAbilityBaseUIStringParam2( aid, 0x168, lvl )
    endfunction

    function SetAbilityBaseResearchUnUberTipById takes integer aid, string s, integer lvl returns nothing
        call SetAbilityBaseUIStringParam2( aid, 0x168, s, lvl )
    endfunction

    function SetAbilityBaseHotkeyCommonById takes integer aid, integer newVal returns nothing
        call SetAbilityBaseHotkeyIdById( aid, newVal )
        call SetAbilityBaseUnHotkeyIdById( aid, newVal )
        call SetAbilityBaseResearchHotkeyIdById( aid, newVal )
    endfunction
    //===========================================
    
    // Base Ability Data/UI Data API
    function GetAbilityTypeId takes ability a returns integer
        return GetAddressAbilityTypeId( ConvertHandle( a ) )
    endfunction

    function GetAbilityBaseId takes ability abil returns integer
        return GetAddressAbilityBaseId( ConvertHandle( abil ) )
    endfunction
    
    function GetAbilityBaseData takes ability abil returns integer
        return GetAbilityBaseDataById( GetAbilityTypeId( abil ) )
    endfunction

    function GetAbilityBaseDataCaching takes ability abil returns integer
        return GetAbilityBaseDataByIdCaching( GetAbilityBaseDataById( GetAbilityTypeId( abil ) ) )
    endfunction

    function GetAbilityBaseUI takes ability abil returns integer
        return GetAbilityBaseUIById( GetAbilityTypeId( abil ) )
    endfunction

    function GetAbilityBaseUICaching takes ability abil returns integer
        return GetAbilityBaseUIByIdCaching( GetAbilityTypeId( abil ) )
    endfunction
    //===========================================
    
    // Base Ability Data Data API
    function GetAbilityBaseMaxLevel takes ability abil returns integer
        return GetAbilityBaseMaxLevelById( GetAbilityTypeId( abil ) )
    endfunction

    function GetAbilityBaseHeroDuration takes ability abil, integer level returns real
        return GetAbilityBaseHeroDurationById( GetAbilityTypeId( abil ), level )
    endfunction

    function SetAbilityBaseHeroDuration takes ability abil, integer level, real duration returns nothing
        call SetAbilityBaseHeroDurationById( GetAbilityTypeId( abil ), level, duration )
    endfunction

    function GetAbilityBaseNormalDuration takes ability abil, integer level returns real
        return GetAbilityBaseNormalDurationById( GetAbilityTypeId( abil ), level )
    endfunction

    function SetAbilityBaseNormalDuration takes ability abil, integer level, real duration returns nothing
        call SetAbilityBaseNormalDurationById( GetAbilityTypeId( abil ), level, duration )
    endfunction

    function GetAbilityBaseManaCost takes ability abil, integer level returns integer
        return GetAbilityBaseManaCostById( GetAbilityTypeId( abil ), level )
    endfunction

    function SetAbilityBaseManaCost takes ability abil, integer level, integer cost returns nothing
        call SetAbilityBaseManaCostById( GetAbilityTypeId( abil ), level, cost )
    endfunction

    function GetAbilityBaseCooldown takes ability abil, integer level returns real
        return GetAbilityBaseCooldownById( GetAbilityTypeId( abil ), level )
    endfunction

    function SetAbilityBaseCooldown takes ability abil, integer level, real cool returns nothing
        call SetAbilityBaseCooldownById( GetAbilityTypeId( abil ), level, cool )
    endfunction

    function GetAbilityBaseAoE takes ability abil, integer level returns real
        return GetAbilityBaseAoEById( GetAbilityTypeId( abil ), level )
    endfunction

    function SetAbilityBaseAoE takes ability abil, integer level, real aoe returns nothing
        call SetAbilityBaseAoEById( GetAbilityTypeId( abil ), level, aoe )
    endfunction

    function GetAbilityBaseRange takes ability abil, integer level returns real
        return GetAbilityBaseRangeById( GetAbilityTypeId( abil ), level )
    endfunction

    function SetAbilityBaseRange takes ability abil, integer level, real range returns nothing
        call SetAbilityBaseRangeById( GetAbilityTypeId( abil ), level, range )
    endfunction

    function GetAbilityBaseDataA takes ability abil, integer level returns real
        return GetAbilityBaseDataAById( GetAbilityTypeId( abil ), level )
    endfunction

    function SetAbilityBaseDataA takes ability abil, integer level, real dataA returns nothing
        call SetAbilityBaseDataAById( GetAbilityTypeId( abil ), level, dataA )
    endfunction

    function GetAbilityBaseDataB takes ability abil, integer level returns real
        return GetAbilityBaseDataBById( GetAbilityTypeId( abil ), level )
    endfunction

    function SetAbilityBaseDataB takes ability abil, integer level, real dataB returns nothing
        call SetAbilityBaseDataBById( GetAbilityTypeId( abil ), level, dataB )
    endfunction

    function GetAbilityBaseDataC takes ability abil, integer level returns real
        return GetAbilityBaseDataCById( GetAbilityTypeId( abil ), level )
    endfunction

    function SetAbilityBaseDataC takes ability abil, integer level, real dataC returns nothing
        call SetAbilityBaseDataCById( GetAbilityTypeId( abil ), level, dataC )
    endfunction

    function GetAbilityBaseDataD takes ability abil, integer level returns real
        return GetAbilityBaseDataDById( GetAbilityTypeId( abil ), level )
    endfunction

    function SetAbilityBaseDataD takes ability abil, integer level, real dataD returns nothing
        call SetAbilityBaseDataDById( GetAbilityTypeId( abil ), level, dataD )
    endfunction

    function GetAbilityBaseDataE takes ability abil, integer level returns real
        return GetAbilityBaseDataEById( GetAbilityTypeId( abil ), level )
    endfunction

    function SetAbilityBaseDataE takes ability abil, integer level, real dataE returns nothing
        call SetAbilityBaseDataEById( GetAbilityTypeId( abil ), level, dataE )
    endfunction

    function GetAbilityBaseDataF takes ability abil, integer level returns real
        return GetAbilityBaseDataFById( GetAbilityTypeId( abil ), level )
    endfunction

    function SetAbilityBaseDataF takes ability abil, integer level, real dataF returns nothing
        call SetAbilityBaseDataFById( GetAbilityTypeId( abil ), level, dataF )
    endfunction

    function GetAbilityBaseSummonedUnit takes ability abil, integer level returns integer
        return GetAbilityBaseSummonedUnitById( GetAbilityTypeId( abil ), level )
    endfunction

    function SetAbilityBaseSummonedUnit takes ability abil, integer level, integer uid returns nothing
        call SetAbilityBaseSummonedUnitById( GetAbilityTypeId( abil ), level, uid )
    endfunction

    function GetAbilityBaseEffectId takes ability abil, integer level returns integer
        return GetAbilityBaseEffectIdById( GetAbilityTypeId( abil ), level )
    endfunction

    function SetAbilityBaseEffectId takes ability abil, integer level, integer eid returns nothing
        call SetAbilityBaseEffectIdById( GetAbilityTypeId( abil ), level, eid )
    endfunction
    //===========================================

    // Base Ability UI Data API
    function GetAbilityBaseEffectSound takes ability abil returns string
        return GetAbilityBaseEffectSoundById( GetAbilityTypeId( abil ) )
    endfunction
    
    function SetAbilityBaseEffectSound takes ability abil, string s returns nothing
        call SetAbilityBaseEffectSoundById( GetAbilityTypeId( abil ), s )
    endfunction

    function GetAbilityBaseEffectSoundLooped takes ability abil returns string
        return GetAbilityBaseEffectSoundLoopedById( GetAbilityTypeId( abil ) )
    endfunction
    
    function SetAbilityBaseEffectSoundLooped takes ability abil, string s returns nothing
        call SetAbilityBaseEffectSoundLoopedById( GetAbilityTypeId( abil ), s )
    endfunction

    function GetAbilityBaseMissingIcon takes ability abil returns string
        return GetAbilityBaseMissingIconById( GetAbilityTypeId( abil ) )
    endfunction
    
    function SetAbilityBaseMissingIcon takes ability abil, string s returns nothing
        call SetAbilityBaseMissingIconById( GetAbilityTypeId( abil ), s )
    endfunction

    function GetAbilityBaseCurrentIcon takes ability abil returns string
        return GetAbilityBaseCurrentIconById( GetAbilityTypeId( abil ) )
    endfunction
    
    function SetAbilityBaseCurrentIcon takes ability abil, string s returns nothing
        call SetAbilityBaseCurrentIconById( GetAbilityTypeId( abil ), s )
    endfunction

    function GetAbilityBaseCursorTexture takes ability abil returns string
        return GetAbilityBaseCursorTextureById( GetAbilityTypeId( abil ) )
    endfunction
    
    function SetAbilityBaseCursorTexture takes ability abil, string s returns nothing
        call SetAbilityBaseCursorTextureById( GetAbilityTypeId( abil ), s )
    endfunction

    function GetAbilityBaseGlobalMessage takes ability abil returns string
        return GetAbilityBaseGlobalMessageById( GetAbilityTypeId( abil ) )
    endfunction

    function SetAbilityBaseGlobalMessage takes ability abil, string s returns nothing
        call SetAbilityBaseGlobalMessageById( GetAbilityTypeId( abil ), s )
    endfunction
    
    function GetAbilityBaseGlobalSound takes ability abil returns string
        return GetAbilityBaseGlobalSoundById( GetAbilityTypeId( abil ) )
    endfunction
    
    function SetAbilityBaseGlobalSound takes ability abil, string s returns nothing
        call SetAbilityBaseGlobalSoundById( GetAbilityTypeId( abil ), s )
    endfunction
    
    function GetAbilityBaseButtonX takes ability abil returns integer
        return GetAbilityBaseButtonXById( GetAbilityTypeId( abil ) )
    endfunction
    
    function SetAbilityBaseButtonX takes ability abil, integer newX returns nothing
        call SetAbilityBaseButtonXById( GetAbilityTypeId( abil ), newX )
    endfunction
    
    function GetAbilityBaseButtonY takes ability abil returns integer
        return GetAbilityBaseButtonYById( GetAbilityTypeId( abil ) )
    endfunction
    
    function SetAbilityBaseButtonY takes ability abil, integer newY returns nothing
        call SetAbilityBaseButtonYById( GetAbilityTypeId( abil ), newY )
    endfunction
    
    function GetAbilityBaseUnButtonX takes ability abil returns integer
        return GetAbilityBaseUnButtonXById( GetAbilityTypeId( abil ) )
    endfunction
    
    function SetAbilityBaseUnButtonX takes ability abil, integer newX returns nothing
        call SetAbilityBaseUnButtonXById( GetAbilityTypeId( abil ), newX )
    endfunction
    
    function GetAbilityBaseUnButtonY takes ability abil returns integer
        return GetAbilityBaseUnButtonYById( GetAbilityTypeId( abil ) )
    endfunction
    
    function SetAbilityBaseUnButtonY takes ability abil, integer newY returns nothing
        call SetAbilityBaseUnButtonYById( GetAbilityTypeId( abil ), newY )
    endfunction
    
    function GetAbilityBaseResearchButtonX takes ability abil returns integer
        return GetAbilityBaseResearchButtonXById( GetAbilityTypeId( abil ) )
    endfunction
    
    function SetAbilityBaseResearchButtonX takes ability abil, integer newX returns nothing
        call SetAbilityBaseResearchButtonXById( GetAbilityTypeId( abil ), newX )
    endfunction
    
    function GetAbilityBaseResearchButtonY takes ability abil returns integer
        return GetAbilityBaseResearchButtonYById( GetAbilityTypeId( abil ) )
    endfunction
    
    function SetAbilityBaseResearchButtonY takes ability abil, integer newY returns nothing
        call SetAbilityBaseResearchButtonYById( GetAbilityTypeId( abil ), newY )
    endfunction
    
    function GetAbilityBaseMissileSpeed takes ability abil returns real
        return GetAbilityBaseMissileSpeedById( GetAbilityTypeId( abil ) )
    endfunction
    
    function SetAbilityBaseMissileSpeed takes ability abil, real speed returns nothing
        call SetAbilityBaseMissileSpeedById( GetAbilityTypeId( abil ), speed )
    endfunction
    
    function GetAbilityBaseMissileArc takes ability abil returns real
        return GetAbilityBaseMissileArcById( GetAbilityTypeId( abil ) )
    endfunction
    
    function SetAbilityBaseMissileArc takes ability abil, real arc returns nothing
        call SetAbilityBaseMissileArcById( GetAbilityTypeId( abil ), arc )
    endfunction
    
    function IsAbilityMissileHoming takes ability abil returns boolean
        return IsAbilityMissileHomingById( GetAbilityTypeId( abil ) )
    endfunction
    
    function SetAbilityBaseMissileHoming takes ability abil, boolean homing returns nothing
        call SetAbilityBaseMissileHomingById( GetAbilityTypeId( abil ), homing )
    endfunction
    
    function GetAbilityBaseSpellDetails takes ability abil returns integer
        return GetAbilityBaseSpellDetailsById( GetAbilityTypeId( abil ) )
    endfunction
    
    function SetAbilityBaseSpellDetails takes ability abil, integer det returns nothing
        call SetAbilityBaseSpellDetailsById( GetAbilityTypeId( abil ), det )
    endfunction
    
    function GetAbilityBaseHotkeyId takes ability abil returns integer
        return GetAbilityBaseHotkeyIdById( GetAbilityTypeId( abil ) )
    endfunction
    
    function SetAbilityBaseHotkeyId takes ability abil, integer newVal returns nothing
        call SetAbilityBaseHotkeyIdById( GetAbilityTypeId( abil ), newVal )
    endfunction
    
    function GetAbilityBaseUnHotkeyId takes ability abil returns integer
        return GetAbilityBaseUnHotkeyIdById( GetAbilityTypeId( abil ) )
    endfunction
    
    function SetAbilityBaseUnHotkeyId takes ability abil, integer newVal returns nothing
        call SetAbilityBaseUnHotkeyIdById( GetAbilityTypeId( abil ), newVal )
    endfunction
    
    function GetAbilityBaseResearchHotkeyId takes ability abil returns integer
        return GetAbilityBaseResearchHotkeyIdById( GetAbilityTypeId( abil ) )
    endfunction
    
    function SetAbilityBaseResearchHotkeyId takes ability abil, integer newVal returns nothing
        call SetAbilityBaseResearchHotkeyIdById( GetAbilityTypeId( abil ), newVal )
    endfunction

    function GetAbilityBaseName takes ability abil returns string
        return GetAbilityBaseNameById( GetAbilityTypeId( abil ) )
    endfunction
    
    function SetAbilityBaseName takes ability abil, string s returns nothing
        call SetAbilityBaseNameById( GetAbilityTypeId( abil ), s )
    endfunction

    function GetAbilityBaseIcon takes ability abil returns string
        return GetAbilityBaseIconById( GetAbilityTypeId( abil ) )
    endfunction
    
    function SetAbilityBaseIcon takes ability abil, string s returns nothing
        call SetAbilityBaseIconById( GetAbilityTypeId( abil ), s )
    endfunction

    function GetAbilityBaseMissileArt takes ability abil returns string
        return GetAbilityBaseMissileArtById( GetAbilityTypeId( abil ) )
    endfunction
    
    function SetAbilityBaseMissileArt takes ability abil, string s returns nothing
        call SetAbilityBaseMissileArtById( GetAbilityTypeId( abil ), s )
    endfunction

    function GetAbilityBaseResearchTip takes ability abil, integer lvl returns string
        return GetAbilityBaseResearchTipById( GetAbilityTypeId( abil ), lvl )
    endfunction
    
    function SetAbilityBaseResearchTip takes ability abil, string s, integer lvl returns nothing
        call SetAbilityBaseResearchTipById( GetAbilityTypeId( abil ), s, lvl )
    endfunction

    function GetAbilityBaseTip takes ability abil, integer lvl returns string
        return GetAbilityBaseTipById( GetAbilityTypeId( abil ), lvl )
    endfunction
    
    function SetAbilityBaseTip takes ability abil, integer lvl, string s returns nothing
        call SetAbilityBaseTipById( GetAbilityTypeId( abil ), lvl, s )
    endfunction
    
    function GetAbilityBaseUnTip takes ability abil, integer lvl returns string
        return GetAbilityBaseUnTipById( GetAbilityTypeId( abil ), lvl )
    endfunction
    
    function SetAbilityBaseUnTip takes ability abil, string s, integer lvl returns nothing
        call SetAbilityBaseUnTipById( GetAbilityTypeId( abil ), s, lvl )
    endfunction
    
    function GetAbilityBaseResearchUberTip takes ability abil, integer lvl returns string
        return GetAbilityBaseResearchUberTipById( GetAbilityTypeId( abil ), lvl )
    endfunction
    
    function SetAbilityBaseResearchUberTip takes ability abil, string s, integer lvl returns nothing
        call SetAbilityBaseResearchUberTipById( GetAbilityTypeId( abil ), s, lvl )
    endfunction
    
    function GetAbilityBaseUbertip takes ability abil, integer lvl returns string
        return GetAbilityBaseUbertipById( GetAbilityTypeId( abil ), lvl )
    endfunction
    
    function SetAbilityBaseUbertip takes ability abil, integer lvl, string s returns nothing
        call SetAbilityBaseUbertipById( GetAbilityTypeId( abil ), lvl, s )
    endfunction

    function GetAbilityBaseResearchUnUberTip takes ability abil, integer lvl returns string
        return GetAbilityBaseResearchUnUberTipById( GetAbilityTypeId( abil ), lvl )
    endfunction

    function SetAbilityBaseResearchUnUberTip takes ability abil, string s, integer lvl returns nothing
        call SetAbilityBaseResearchUnUberTipById( GetAbilityTypeId( abil ), s, lvl )
    endfunction

    function SetAbilityBaseHotkeyCommon takes ability abil, integer newVal returns nothing
        call SetAbilityBaseHotkeyCommonById( GetAbilityTypeId( abil ), newVal )
    endfunction
    //===========================================
    
    function Init_MemHackAbilityBaseAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CAbilityBase" ), StringHash( "GetDataNode" ), pGameDLL + 0x2669E0 )
                call SaveInteger( MemHackTable, StringHash( "CAbilityBase" ), StringHash( "GetUINode" ), pGameDLL + 0x32D420 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CAbilityBase" ), StringHash( "GetDataNode" ), pGameDLL + 0x265ED0 )
                call SaveInteger( MemHackTable, StringHash( "CAbilityBase" ), StringHash( "GetUINode" ), pGameDLL + 0x32C8E0 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CAbilityBase" ), StringHash( "GetDataNode" ), pGameDLL + 0x68EDF0 )
                call SaveInteger( MemHackTable, StringHash( "CAbilityBase" ), StringHash( "GetUINode" ), pGameDLL + 0x322C30 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CAbilityBase" ), StringHash( "GetDataNode" ), pGameDLL + 0x6AC530 )
                call SaveInteger( MemHackTable, StringHash( "CAbilityBase" ), StringHash( "GetUINode" ), pGameDLL + 0x340380 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CAbilityBase" ), StringHash( "GetDataNode" ), pGameDLL + 0x6E06E0 )
                call SaveInteger( MemHackTable, StringHash( "CAbilityBase" ), StringHash( "GetUINode" ), pGameDLL + 0x374340 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackAbilityNormalAPI
    // jAbility API
    function GetAbilityOrderId takes ability a returns integer
        return GetAddressAbilityOrderId( ConvertHandle( a ) )
    endfunction

    function IsAbilityOnCooldown takes ability a returns boolean
        return IsAddressAbilityOnCooldown( ConvertHandle( a ) )
    endfunction

    function IsAbilitySafe takes ability a returns boolean
        return IsAddressAbilitySafe( ConvertHandle( a ) )
    endfunction

    function IsAbilityUsable takes ability a returns boolean
        return IsAddressAbilityUsable( ConvertHandle( a ) )
    endfunction

    function GetAbilityCastpoint takes ability a returns real
        return GetAddressAbilityCastpoint( ConvertHandle( a ) )
    endfunction

    function SetAbilityCastpoint takes ability a, real dur returns nothing
        call SetAddressAbilityCastpoint( ConvertHandle( a ), dur )
    endfunction

    function GetAbilityBackswing takes ability a returns real
        return GetAddressAbilityBackswing( ConvertHandle( a ) )
    endfunction

    function SetAbilityBackswing takes ability a, real dur returns nothing
        call SetAddressAbilityBackswing( ConvertHandle( a ), dur )
    endfunction

    function GetAbilityManaCost takes ability a, integer level returns integer
        return GetAddressAbilityManaCost( ConvertHandle( a ), level )
    endfunction

    function SetAbilityManaCost takes ability a, integer level, integer mc returns nothing
        call SetAddressAbilityManaCost( ConvertHandle( a ), level, mc )
    endfunction

    function GetAbilityCooldownStamp takes ability a returns real
        //This actually returns the timestamp, not the cooldown. To get the real cooldown you need to subtract this from the current game time.
        return GetAddressAbilityCooldownStamp( ConvertHandle( a ) )
    endfunction

    function GetAbilityCurrentCooldown takes ability a returns real
        //This value holds the base cooldown of the ability at the last time it was casted. It’s used to calculate the % of elapsed cooldown.
        //This is completely irrelevant for the gameplay, it’s used only to determine which frame of the cooldown model will be displayed.
        return GetAddressAbilityCurrentCooldown( ConvertHandle( a ) )
    endfunction

    function SetAbilityCooldown takes ability a, real seconds, string mode returns nothing
        call SetAddressAbilityCooldown( ConvertHandle( a ), seconds, mode )
    endfunction

    function AddAbilityCooldown takes ability a, real seconds returns nothing
        call SetAbilityCooldown( a, seconds, "+" )
    endfunction

    function ReduceAbilityCooldown takes ability a, real seconds returns nothing
        call SetAbilityCooldown( a, seconds, "-" )
    endfunction

    function ResetAbilityCooldown takes ability a returns nothing
        call SetAbilityCooldown( a, -1., "" )
    endfunction

    function StartAbilityCooldown takes ability a, real cd returns nothing
        call StartAddressAbilityCooldown( ConvertHandle( a ), cd )
    endfunction

    function GetAbilityCastTime takes ability a returns real
        return GetAddressAbilityCastTime( ConvertHandle( a ) )
    endfunction

    function SetAbilityCastTime takes ability a, real r returns nothing
        call SetAddressAbilityCastTime( ConvertHandle( a ), r )
    endfunction

    function SetAbilityDisabled takes ability a, integer count returns nothing
        // not safe unless used with PauseUnit. Button will be blacked, but current casts of that ability won’t be interrupted.
        call SetAddressAbilityDisabled( ConvertHandle( a ), count )
    endfunction

    function GetAbilityDisabled takes ability a returns integer
        return GetAddressAbilityDisabled( ConvertHandle( a ) )
    endfunction

    function SetAbilityHidden takes ability a, integer count returns nothing
        // This one is 100% safe. This hides the ability button, and order can’t be issued.
        call SetAddressAbilityHidden( ConvertHandle( a ), count ) // -1 = unhide | 1 = hide
    endfunction

    function AddAbilityHidden takes ability a, integer count returns nothing
        call AddAddressAbilityHidden( ConvertHandle( a ), count )
    endfunction

    function GetAbilityDisabledEx takes ability a returns integer
        // This one is used by Orb of Slow. Button is blacked, but cooldown is stil displayed.
        return GetAddressAbilityDisabledEx( ConvertHandle( a ) )
    endfunction

    function SetAbilityDisabledEx takes ability a, integer count returns nothing
        // This one is used by Orb of Slow. Button is blacked, but cooldown is stil displayed.
        call SetAddressAbilityDisabledEx( ConvertHandle( a ), count ) // -1 = unhide | 1 = hide
    endfunction

    function SilenceAbility takes ability a returns nothing
        call SilenceAddressAbility( ConvertHandle( a ) )
    endfunction

    function UnsilenceAbility takes ability a returns nothing
        call UnsilenceAddressAbility( ConvertHandle( a ) )
    endfunction

    function ShowAbility takes ability a, boolean flag returns nothing
        call ShowAddressAbility( ConvertHandle( a ), flag )
    endfunction
    //===========================================

    // Buff API
    function GetBuffLevel takes buff b returns integer
        return GetAddressBuffLevel( ConvertHandle( b ) )
    endfunction
    //===========================================

    function Init_MemHackAbilityNormalAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
        elseif PatchVersion == "1.26a" then
        elseif PatchVersion == "1.27a" then
        elseif PatchVersion == "1.27b" then
        elseif PatchVersion == "1.28f" then
            endif
        endif
    endfunction
endlibrary

library MemoryHackAbilityUnitAPI
    // CUnit Ability API
    function GetUnitAbilityReal takes integer pUnit, integer aid, integer unk1, integer unk2, integer unk3, integer unk4 returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CAbilityUnit" ), StringHash( "GetAbility" ) )

        if addr != 0 and pUnit > 0 and aid > 0 then
            return this_call_6( addr, pUnit, aid, unk1, unk2, unk3, unk4 )
        endif

        return 0
    endfunction

    function CUnitAddAbility takes integer pUnit, integer aid returns boolean
        local integer addr = LoadInteger( MemHackTable, StringHash( "CAbilityUnit" ), StringHash( "AddAbility" ) )

        if addr != 0 and pUnit != 0 and aid != 0 then
            return fast_call_5( addr, pUnit, aid, 0, 0, 0 ) > 0
        endif

        return false
    endfunction

    function CUnitRemoveAbility takes integer pUnit, integer pAbil returns boolean
        local integer addr = LoadInteger( MemHackTable, StringHash( "CAbilityUnit" ), StringHash( "RemoveAbility" ) )

        if addr != 0 and pUnit != 0 and pAbil != 0 then
            call this_call_2( addr, pUnit, pAbil )
            return true
        endif

        return false
    endfunction

    function CUnitRemoveAbilityById takes integer pUnit, integer aid returns boolean
        local integer pAbil = 0

        if pUnit != 0 and aid != 0 then
            set pAbil = GetUnitAbilityReal( pUnit, aid, 0, 1, 1, 1 )

            if pAbil != 0 then
                return CUnitRemoveAbility( pUnit, pAbil )
            endif
        endif

        return false
    endfunction
    //===========================================
    
    // jUnit Ability API
    function GetUnitAbilityData takes unit u, integer aid, integer flag returns integer
        local integer pUnit

        if u != null and aid > 0 then
            set pUnit = ConvertHandle( u )

            if pUnit > 0 then
                return GetUnitAbilityReal( pUnit, aid, 0, flag, 1, 1 )
            endif
        endif

        return 0
    endfunction

    function GetUnitAbility takes unit u, integer aid returns integer
        if GetUnitAbilityLevel( u, aid ) > 0 then
            return GetUnitAbilityData( u, aid, 1 )
        endif

        return 0
    endfunction

    function GetUnitAbilityByIndex takes unit u, integer index returns ability
        local integer pData = ConvertHandle( u )
        local integer pAbil = 0
        local integer i = 0

        if pData != 0 then
            set pAbil = GetCAgentFromHashGroup( pData + 0x1DC )

            if pAbil != 0 then
                loop
                    exitwhen pAbil == 0 or i == index
                    set pAbil = GetCAgentFromHashGroup( pAbil + 0x24 )
                    set i = i + 1
                endloop

                if pAbil != 0 then
                    return ObjectToAbility( pAbil )
                endif
            endif
        endif

        return null
    endfunction

    function GetUnitJAbility takes unit u, integer aid returns ability
        return ObjectToAbility( GetUnitAbility( u, aid ) )
    endfunction

    function AddUnitAbility takes unit u, integer aid returns boolean
        return CUnitAddAbility( ConvertHandle( u ), aid )
    endfunction

    function RemoveUnitAbility takes unit u, integer aid, boolean removeduplicates returns nothing
        call CUnitRemoveAbility( ConvertHandle( u ), aid )
    endfunction

    function GetUnitAbilityBase takes unit u, integer aid returns integer
        return GetUnitAbilityData( u, aid, 0 )
    endfunction

    function GetUnitAbilityOrderId takes unit u, integer aid returns integer
        return GetAddressAbilityOrderId( GetUnitAbility( u, aid ) )
    endfunction

    function IsUnitAbilityOnCooldown takes unit u, integer aid returns boolean
        return IsAddressAbilityOnCooldown( GetUnitAbility( u, aid ) )
    endfunction

    function IsUnitAbilitySafe takes unit u, integer aid returns boolean
        return IsAddressAbilitySafe( GetUnitAbility( u, aid ) )
    endfunction

    function IsUnitAbilityUsable takes unit u, integer aid returns boolean
        return IsAddressAbilityUsable( GetUnitAbility( u, aid ) )
    endfunction

    function GetUnitAbilityCastpoint takes unit u, integer aid returns real
        return GetAddressAbilityCastpoint( GetUnitAbility( u, aid ) )
    endfunction

    function SetUnitAbilityCastpoint takes unit u, integer aid, real dur returns nothing
        call SetAddressAbilityCastpoint( GetUnitAbility( u, aid ), dur )
    endfunction

    function GetUnitAbilityBackswing takes unit u, integer aid returns real
        return GetAddressAbilityBackswing( GetUnitAbility( u, aid ) )
    endfunction

    function SetUnitAbilityBackswing takes unit u, integer aid, real dur returns nothing
        call SetAddressAbilityBackswing( GetUnitAbility( u, aid ), dur )
    endfunction

    function GetUnitAbilityManaCost takes unit u, integer aid, integer level returns integer
        return GetAddressAbilityManaCost( GetUnitAbility( u, aid ), level )
    endfunction

    function SetUnitAbilityManaCost takes unit u, integer aid, integer level, integer mc returns nothing
        call SetAddressAbilityManaCost( GetUnitAbility( u, aid ), level, mc )
    endfunction

    function GetUnitAbilityCooldownStamp takes unit u, integer aid returns real
        //This actually returns the timestamp, not the cooldown. To get the real cooldown you need to subtract this from the current game time.
        return GetAddressAbilityCooldownStamp( GetUnitAbility( u, aid ) )
    endfunction

    function GetUnitAbilityCurrentCooldown takes unit u, integer aid returns real
        //This value holds the base cooldown of the ability at the last time it was casted. It’s used to calculate the % of elapsed cooldown.
        //This is completely irrelevant for the gameplay, it’s used only to determine which frame of the cooldown model will be displayed.
        return GetAddressAbilityCurrentCooldown( GetUnitAbility( u, aid ) )
    endfunction

    function SetUnitAbilityCooldown takes unit u, integer aid, real seconds, string mode returns nothing
        call SetAddressAbilityCooldown( GetUnitAbility( u, aid ), seconds, mode )
    endfunction

    function AddUnitAbilityCooldown takes unit u, integer aid, real seconds returns nothing
        call SetUnitAbilityCooldown( u, aid, seconds, "+" )
    endfunction

    function ReduceUnitAbilityCooldown takes unit u, integer aid, real seconds returns nothing
        call SetUnitAbilityCooldown( u, aid, seconds, "-" )
    endfunction

    function ResetUnitAbilityCooldown takes unit u, integer aid returns nothing
        call SetUnitAbilityCooldown( u, aid, -1., "" )
    endfunction

    function StartUnitAbilityCooldown takes unit u, integer aid, real cd returns nothing
        call StartAddressAbilityCooldown( GetUnitAbility( u, aid ), cd )
    endfunction

    function GetUnitAbilityCastTime takes unit u, integer aid returns real
        return GetAddressAbilityCastTime( GetUnitAbility( u, aid ) )
    endfunction

    function SetUnitAbilityCastTime takes unit u, integer aid, real r returns nothing
        call SetAddressAbilityCastTime( GetUnitAbility( u, aid ), r )
    endfunction

    function SetUnitAbilityDisabled takes unit u, integer aid, integer count returns nothing
        // not safe unless used with PauseUnit. Button will be blacked, but current casts of that ability won’t be interrupted.
        call SetAddressAbilityDisabled( GetUnitAbility( u, aid ), count )
    endfunction

    function GetUnitAbilityDisabled takes unit u, integer aid returns integer
        return GetAddressAbilityDisabled( GetUnitAbility( u, aid ) )
    endfunction

    function SetUnitAbilityHidden takes unit u, integer aid, integer count returns nothing
        // This one is 100% safe. This hides the ability button, and order can’t be issued.
        call SetAddressAbilityHidden( GetUnitAbility( u, aid ), count ) // -1 = unhide | 1 = hide
    endfunction

    function AddUnitAbilityHidden takes unit u, integer aid, integer count returns nothing
        call AddAddressAbilityHidden( GetUnitAbility( u, aid ), count )
    endfunction

    function GetUnitAbilityDisabledEx takes unit u, integer aid returns integer
        // This one is used by Orb of Slow. Button is blacked, but cooldown is stil displayed.
        return GetAddressAbilityDisabledEx( GetUnitAbility( u, aid ) )
    endfunction

    function SetUnitAbilityDisabledEx takes unit u, integer aid, integer count returns nothing
        // This one is used by Orb of Slow. Button is blacked, but cooldown is stil displayed.
        call SetAddressAbilityDisabledEx( GetUnitAbility( u, aid ), count ) // -1 = unhide | 1 = hide
    endfunction

    function SilenceUnitAbility takes unit u, integer aid returns nothing
        call SilenceAddressAbility( GetUnitAbility( u, aid ) )
    endfunction

    function UnsilenceUnitAbility takes unit u, integer aid returns nothing
        call UnsilenceAddressAbility( GetUnitAbility( u, aid ) )
    endfunction

    function ShowUnitAbility takes unit u, integer aid, boolean flag returns nothing
        call ShowAddressAbility( GetUnitAbility( u, aid ), flag )
    endfunction
    //===========================================

    // Buff API
    function GetUnitBuffLevel takes unit u, integer bid returns integer
        return GetAddressBuffLevel( GetUnitAbility( u, bid ) )
    endfunction
    //===========================================
    
    function Init_MemHackAbilityUnitAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CAbilityUnit" ), StringHash( "GetAbility" ), pGameDLL + 0x079400 )
                call SaveInteger( MemHackTable, StringHash( "CAbilityUnit" ), StringHash( "AddAbility" ), pGameDLL + 0x24D900 )
                call SaveInteger( MemHackTable, StringHash( "CAbilityUnit" ), StringHash( "RemoveAbility" ), pGameDLL + 0x07A8F0 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CAbilityUnit" ), StringHash( "GetAbility" ), pGameDLL + 0x0787D0 )
                call SaveInteger( MemHackTable, StringHash( "CAbilityUnit" ), StringHash( "AddAbility" ), pGameDLL + 0x24CDF0 )
                call SaveInteger( MemHackTable, StringHash( "CAbilityUnit" ), StringHash( "RemoveAbility" ), pGameDLL + 0x079CC0 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CAbilityUnit" ), StringHash( "GetAbility" ), pGameDLL + 0x46F440 )
                call SaveInteger( MemHackTable, StringHash( "CAbilityUnit" ), StringHash( "AddAbility" ), pGameDLL + 0x454EB0 )
                call SaveInteger( MemHackTable, StringHash( "CAbilityUnit" ), StringHash( "RemoveAbility" ), pGameDLL + 0x471160 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CAbilityUnit" ), StringHash( "GetAbility" ), pGameDLL + 0x48CB80 )
                call SaveInteger( MemHackTable, StringHash( "CAbilityUnit" ), StringHash( "AddAbility" ), pGameDLL + 0x4725F0 )
                call SaveInteger( MemHackTable, StringHash( "CAbilityUnit" ), StringHash( "RemoveAbility" ), pGameDLL + 0x48E8A0 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CAbilityUnit" ), StringHash( "GetAbility" ), pGameDLL + 0x4C0C90 )
                call SaveInteger( MemHackTable, StringHash( "CAbilityUnit" ), StringHash( "AddAbility" ), pGameDLL + 0x4A6700 )
                call SaveInteger( MemHackTable, StringHash( "CAbilityUnit" ), StringHash( "RemoveAbility" ), pGameDLL + 0x4C29B0 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackCastAbility
    function CastAbilityBasic takes integer pAbil returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CAbility" ), StringHash( "Cast" ) )

        if addr != 0 and pAbil != 0 then
            return this_call_1( addr, pAbil )
        endif

        return 0
    endfunction
    
    function CastAbilityPosition takes integer aid, unit source, real targX, real targY returns nothing
        // Fits for non-target spells, i.e. Was Stomp and such...
        local integer pData = ConvertHandle( source )

        if pData > 0 then
            set pData = GetUnitAbility( source, aid )

            if pData > 0 then
                call WriteRealMemory( pData + 0xF8, SetRealIntoMemory( targX ) )
                call WriteRealMemory( pData + 0x100, SetRealIntoMemory( targY ) )
                call WriteRealMemory( pData + 0x20, 0x9800 )
                set pData = CastAbilityBasic( pData )
            endif
        endif
    endfunction

    function CastAbilityTarget takes integer aid, unit source, widget target returns nothing
        // Due to memory issues requires std/this calls to use different memory allocation
        // else spells which deals damage immediately on cast will interference with damage-related functions
        // hence why we use separate memory addresses for each unique stdcall and such.
        local integer pData  = 0
        local integer unitHashA = 0
        local integer unitHashB = 0
        local integer flags  = 0

        if GetUnitAbilityLevel( source, aid ) > 0 and target != null then
            set pData = ConvertHandle( target )

            if pData > 0 then
                set unitHashA = ReadRealMemory( pData + 0x0C )
                set unitHashB = ReadRealMemory( pData + 0x10 )

                if unitHashA > 0 and unitHashB > 0 then
                    set pData = ConvertHandle( source )

                    if pData > 0 then
                        set pData = GetUnitAbility( source, aid )

                        if pData > 0 then
                            // Widget is saved via HashGroup, hence we grab our units HashA and HashB and save them to TargetHashGroup
                            call WriteRealMemory( pData + 0xE4, unitHashA )
                            call WriteRealMemory( pData + 0xE8, unitHashB )
                            set flags = ReadRealMemory( pData + 0x20 )

                            if not IsFlagBitSet( flags, 0x10000 ) then
                                // 0x19804 stands for "target", 0x1F020 stands for "target item", 0x9800 stands for point target
                                call WriteRealMemory( pData + 0x20, flags + 0x10000 )
                                set flags = flags + 0x10000
                                if not IsFlagBitSet( flags, 0x1 ) then
                                    call WriteRealMemory( pData + 0x20, flags + 0x1 )
                                endif
                            endif

                            set pData = CastAbilityBasic( pData ) // If value > 0 then cast has been successful.
                        endif
                    endif
                endif
            endif
        endif
    endfunction

    function CastAbilityTargetGround takes integer aid, unit source, integer lvl, real targX, real targY, boolean remove returns nothing
        call UnitAddAbility( source, aid )

        if lvl > 1 then
            call SetUnitAbilityLevel( source, aid, lvl )
        endif

        call CastAbilityPosition( aid, source, targX, targY )
        if remove then
            // Note: channeled abilities stop as soon as ability is removed!
            // This Applies to Chain Lightning and such.
            call UnitRemoveAbility( source, aid )
        endif
    endfunction

    function CastAbilityTargetWidget takes integer aid, unit source, widget target, integer lvl, boolean remove returns nothing
        call UnitAddAbility( source, aid )

        if lvl > 1 then
            call SetUnitAbilityLevel( source, aid, lvl )
        endif

        call CastAbilityTarget( aid, source, target )
        if remove then
            // Note: channeled abilities stop as soon as ability is removed!
            // This Applies to Chain Lightning and such.
            call UnitRemoveAbility( source, aid )
        endif
    endfunction

    function CastAbilityTargetSelf takes integer aid, unit source, integer lvl returns nothing
        call CastAbilityTargetWidget( aid, source, source, lvl, true )
    endfunction
    
    function Init_MemHackCastAbility takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CAbility" ), StringHash( "Cast" ), pGameDLL + 0x05CFD0 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CAbility" ), StringHash( "Cast" ), pGameDLL + 0x05C3A0 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CAbility" ), StringHash( "Cast" ), pGameDLL + 0x3ECB70 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CAbility" ), StringHash( "Cast" ), pGameDLL + 0x40A2B0 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CAbility" ), StringHash( "Cast" ), pGameDLL + 0x43E390 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackCWidgetBaseAPI
    // Widget API Engine
    function GetWidgetTypeId takes widget w returns integer
        local integer pWidget = 0
        
        if w != null then
            set pWidget = ConvertHandle( w )
            
            if pWidget != 0 then
                return ReadRealMemory( pWidget + 0x30 )
            endif
        endif

        return 0
    endfunction

    function GetWidgetBaseDataById takes integer pDataNode, integer wid returns integer
        return GetAgileDataNodeById( pDataNode, wid )
    endfunction
    
    function GetWidgetBaseUIDataById takes integer id returns integer
        return GetWidgetUIDefById( id )
    endfunction

    function GetWidgetBaseData takes integer pDataNode, widget w returns integer
        return GetAgileDataNodeById( pDataNode, GetWidgetTypeId( w ) )
    endfunction

    function GetWidgetBaseDataByIdCachingEx takes integer pDataNode, integer index, integer id, integer mode returns integer
        local integer pData = 0

        if id > 0 then
            if HaveSavedInteger( htObjectDataPointers, index, id ) then 
                return LoadInteger( htObjectDataPointers, index, id )
            endif

            if mode == 0 then
                set pData = GetWidgetBaseDataById( pDataNode, id )
            elseif mode == 1 then
                set pData = GetWidgetBaseUIDataById( id )
            endif

            if pData > 0 then
                call SaveInteger( htObjectDataPointers, index, id, pData )
            endif

            return pData
        endif

        return 0
    endfunction
    
    function GetWidgetBaseDataByIdCaching takes integer pDataNode, integer id returns integer
        return GetWidgetBaseDataByIdCachingEx( pDataNode, 2, id, 0 ) // DEF_ADR_UNIT_DATA = 2 | BaseData = 0
    endfunction

    function GetWidgetBaseDataCaching takes integer pDataNode, widget w returns integer
        return GetWidgetBaseDataByIdCaching( pDataNode, GetWidgetTypeId( w ) )
    endfunction

    function GetWidgetBaseUIData takes widget w returns integer
        return GetWidgetBaseUIDataById( GetWidgetTypeId( w ) )
    endfunction

    function GetWidgetBaseUIDataByIdCaching takes integer id returns integer
        return GetWidgetBaseDataByIdCachingEx( 0, 3, id, 1 ) // DEF_ADR_UNIT_UI = 3 | UI = 1
    endfunction

    function GetWidgetBaseUIDataCaching takes widget w returns integer
        return GetWidgetBaseUIDataByIdCaching( GetWidgetTypeId( w ) )
    endfunction
    //===========================================
    
    // Widget Base UI Data Engine
    function GetWidgetBaseUIIntegerParamById takes integer id, integer pointerlevel, integer offset returns integer
        local integer pData = 0

        if id > 0 then
            set pData = GetWidgetBaseUIDataByIdCaching( id )

            if pData > 0 then
                set pData = ReadRealMemory( pData + offset )

                if pData > 0 then
                    if pointerlevel == 0 then
                        return pData
                elseif pointerlevel == 1 then
                        return ReadRealMemory( pData )
                    endif
                endif
            endif
        endif
        
        return 0
    endfunction

    function SetWidgetBaseUIIntegerParamById takes integer id, integer pointerlevel, integer offset, integer val returns nothing
        local integer pData = 0

        if id > 0 then
            set pData = GetWidgetBaseUIDataByIdCaching( id )

            if pData > 0 then
                set pData = pData + offset

                if offset == 0x274 then
                    call WriteRealMemory( pData, pData - 0x4 )
                else
                    if pointerlevel == 0 then
                        call WriteRealMemory( pData, val )
                elseif pointerlevel == 1 then
                        if ReadRealMemory( pData ) == 0 then
                            call WriteRealMemory( pData, GetStringAddress( I2S( val ) ) )
                        endif
                        call WriteRealMemory( ReadRealMemory( pData ), val )
                    endif
                endif
            endif
        endif
    endfunction

    function GetWidgetBaseUIStringParamById takes integer id, integer pointerlevel, integer offset returns string
        local integer pData = 0

        if id > 0 then
            set pData = GetWidgetBaseUIDataByIdCaching( id )

            if pData > 0 then
                set pData = ReadRealMemory( pData + offset )

                if pData > 0 then
                    if pointerlevel == 1 then
                        set pData = ReadRealMemory( pData )
                    endif

                    if pData > 0 then
                        return ToJString( pData )
                    endif
                endif
            endif
        endif

        return null
    endfunction

    function SetWidgetBaseUIStringParamById takes integer id, integer pointerlevel, integer offset, string val returns nothing
        local integer pData = 0

        if id > 0 then
            set pData = GetWidgetBaseUIDataByIdCaching( id )

            if pData > 0 then
                set pData = pData + offset

                if pointerlevel == 0 then
                    call WriteRealMemory( pData, GetStringAddress( val ) )
            elseif pointerlevel == 1 then
                    if ReadRealMemory( pData ) == 0 then
                        call WriteRealMemory( pData, GetStringAddress( val ) )
                    endif
                    call WriteRealMemory( ReadRealMemory( pData ), GetStringAddress( val ) )
                endif
            endif
        endif
    endfunction
    
    function Init_MemHackCWidgetBaseAPI takes nothing returns nothing
        if PatchVersion != "" then

        endif
    endfunction
endlibrary

library MemoryHackCWidgetAPI
    function GetTerrainZ takes real axisX, real axisY returns real // Use at your own risk...
        local integer addr = LoadInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "GetAxisZ" ) )

        if addr != 0 then
            return GetRealFromMemory( fast_call_5( addr, -1, 0, SetRealIntoMemory( axisX ), SetRealIntoMemory( axisY ), 1 ) ) // Function returns double, probably can't handle it in Jass :\
        endif

        return 0.
    endfunction

    function SetCWidgetCoordinates takes integer pWidget, real x, real y returns integer
        // This does NOT work for destructables/doodads
        local integer addr = LoadInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "SetCoordinates" ) )
        local integer arg  = LoadInteger( MemHackTable, StringHash( "PointerArray" ), 0 )

        if addr != 0 and arg != 0 and pWidget != 0 then
            call WriteRealFloat( arg + 0x0, x )
            call WriteRealFloat( arg + 0x4, y )
            return this_call_12( addr, pWidget, arg + 0x0, arg + 0x4, 1, 1, -1, 0, 0, 0, 0, -1, 0 )
        endif

        return 0
    endfunction
    
    function GetCWidgetAgent takes integer pWidget returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "GetAgent" ) )

        if addr != 0 and pWidget != 0 then
            return this_call_1( addr, pWidget + 0x8C )
        endif

        return 0
    endfunction

    function GetCWidgetPresence takes integer pWidget returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "GetPresence" ) )

        if addr != 0 and pWidget != 0 then
            set pWidget = GetCWidgetAgent( pWidget )
            
            if pWidget != 0 then
                return fast_call_2( addr, ReadRealMemory( pWidget + 0xC ), ReadRealMemory( pWidget + 0x10 ) )
            endif
        endif

        return 0
    endfunction

    function UpdateCWidget takes integer pWidget returns nothing
        local integer addr   = LoadInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "UpdateAgent" ) )
        local integer pAgent = 0
        local integer pPres  = 0

        if addr != 0 and pWidget != 0 then
            set pAgent = GetCWidgetAgent( pWidget )
            
            if pAgent != 0 then
                set pPres = GetCWidgetPresence( pWidget )
                
                if pPres != 0 then
                    if ReadRealMemory( pPres + 0x0C ) == '+agl' and ReadRealMemory( pPres + 0x20 ) == 0 then
                        call this_call_2( addr, pAgent, pWidget )
                    endif
                endif
            endif
        endif
    endfunction

    function SetCWidgetPosition takes integer pWidget, real x, real y returns integer
        // Works for destructables/doodads/items/units
        local integer addr = LoadInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "SetPosition" ) )
        local integer arg  = LoadInteger( MemHackTable, StringHash( "PointerArray" ), 0 )

        if addr != 0 and arg != 0 and pWidget != 0 then
            if BitwiseAnd( ReadRealMemory( pWidget + 0x8C ), ReadRealMemory( pWidget + 0x90 ) ) != -1 then
                call UpdateCWidget( pWidget )
            endif

            call WriteRealFloat( arg + 0x0, x )
            call WriteRealFloat( arg + 0x4, y )
            return this_call_4( addr, pWidget, arg + 0x0, arg + 0x4, -1 )
        endif

        return 0
    endfunction    

    function GetWidgetTerrainZ takes widget Widget returns real
        if Widget != null then
            return GetTerrainZ( GetWidgetX( Widget ), GetWidgetY( Widget ) )
        endif

        return 0.
    endfunction
    
    function SetWidgetCoordinates takes widget Widget, real x, real y returns integer
        return SetCWidgetCoordinates( ConvertHandle( Widget ), x, y )
    endfunction
    
    function GetWidgetAgent takes widget Widget returns integer
        return GetCWidgetAgent( ConvertHandle( Widget ) )
    endfunction

    function GetWidgetPresence takes widget Widget returns integer
        return GetCWidgetPresence( ConvertHandle( Widget ) )
    endfunction

    function UpdateWidget takes widget Widget returns nothing
        call UpdateCWidget( ConvertHandle( Widget ) )
    endfunction    

    function SetWidgetPosition takes widget Widget, real x, real y returns integer
        return SetCWidgetPosition( ConvertHandle( Widget ), x, y )
    endfunction

    function SetDestructablePosition takes destructable dest, real x, real y returns integer
        return SetWidgetPosition( dest, x, y )
    endfunction
    
    function SetWidgetFacing takes widget Widget, real facing returns nothing
        local integer pWidget = ConvertHandle( Widget )

        if pWidget != 0 then
            call SetObjectFacing( pWidget, facing )
        endif
    endfunction

    function Init_MemHackCWidgetNormalAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "GetAxisZ" ), pGameDLL + 0x24FEF0 )
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "GetAgent" ), pGameDLL + 0x4791C0 )
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "GetPresence" ), pGameDLL + 0x040770 )
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "UpdateAgent" ), pGameDLL + 0x283960 )
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "SetPosition" ), pGameDLL + 0x2B7600 )
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "SetCoordinates" ), pGameDLL + 0x2E6EC0 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "GetAxisZ" ), pGameDLL + 0x24F3E0 )
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "GetAgent" ), pGameDLL + 0x4786B0 )
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "GetPresence" ), pGameDLL + 0x03FA30 )
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "UpdateAgent" ), pGameDLL + 0x282E40 )
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "SetPosition" ), pGameDLL + 0x2B6AE0 )
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "SetCoordinates" ), pGameDLL + 0x2AC220 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "GetAxisZ" ), pGameDLL + 0x6320B0 )
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "GetAgent" ), pGameDLL + 0x044150 )
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "GetPresence" ), pGameDLL + 0x037350 )
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "UpdateAgent" ), pGameDLL + 0x6775B0 )
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "SetPosition" ), pGameDLL + 0x63CC10 )
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "SetCoordinates" ), pGameDLL + 0x635DE0 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "GetAxisZ" ), pGameDLL + 0x64F7E0 )
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "GetAgent" ), pGameDLL + 0x061320 )
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "GetPresence" ), pGameDLL + 0x054530 )
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "UpdateAgent" ), pGameDLL + 0x694CE0 )
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "SetPosition" ), pGameDLL + 0x65A340 )
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "SetCoordinates" ), pGameDLL + 0x9D7AC0 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "GetAxisZ" ), pGameDLL + 0x683900 )
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "GetAgent" ), pGameDLL + 0x08AE90 )
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "GetPresence" ), pGameDLL + 0x07E090 )
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "UpdateAgent" ), pGameDLL + 0x6C8EA0 )
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "SetPosition" ), pGameDLL + 0x2B6AE0 )
                call SaveInteger( MemHackTable, StringHash( "CWidget" ), StringHash( "SetCoordinates" ), pGameDLL + 0x98CA60 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackEffectAPI
    function IsEffectHidden takes effect e returns boolean
        return IsObjectHidden( ConvertHandle( e ) )
    endfunction

    function ShowEffect takes effect e, boolean flag returns nothing
        call ShowObject( ConvertHandle( e ), flag )
    endfunction

    function SetEffectAlpha takes effect e, integer alpha returns nothing
        call SetObjectAlpha( ConvertHandle( e ), alpha )
    endfunction

    function GetEffectColour takes effect e returns integer
        return GetObjectColour( ConvertHandle( e ) )
    endfunction

    function SetEffectColour takes effect e, integer colour returns nothing
        call SetObjectColour( ConvertHandle( e ), colour )
    endfunction

    function SetEffectColourEx takes effect e, integer red, integer green, integer blue, integer alpha returns nothing
        call SetObjectColourEx( ConvertHandle( e ), red, green, blue, alpha )
    endfunction

    function SetEffectVertexColour takes effect e, integer red, integer green, integer blue, integer alpha returns nothing
        local integer pObject = ConvertHandle( e )

        if pObject > 0 then
            call SetObjectColourEx( pObject, red, green, blue, alpha )
            call SetObjectAlpha( pObject, alpha )
        endif
    endfunction

    function GetEffectColourA takes effect e returns integer
        return GetObjectColourA( ConvertHandle( e ) )
    endfunction

    function SetEffectColourA takes effect e, integer alpha returns nothing
        call SetObjectColourA( ConvertHandle( e ), alpha )
    endfunction

    function GetEffectColourR takes effect e returns integer
        return GetObjectColourR( ConvertHandle( e ) )
    endfunction

    function SetEffectColourR takes effect e, integer red returns nothing
        call SetObjectColourR( ConvertHandle( e ), red )
    endfunction

    function GetEffectColourG takes effect e returns integer
        return GetObjectColourG( ConvertHandle( e ) )
    endfunction

    function SetEffectColourG takes effect e, integer green returns nothing
        call SetObjectColourG( ConvertHandle( e ), green )
    endfunction

    function GetEffectColourB takes effect e returns integer
        return GetObjectColourB( ConvertHandle( e ) )
    endfunction

    function SetEffectColourB takes effect e, integer blue returns nothing
        call SetObjectColourB( ConvertHandle( e ), blue )
    endfunction

    function SetEffectModel takes effect e, string model, boolean flag returns nothing
        call SetObjectModel( ConvertHandle( e ), model, flag )
    endfunction

    function GetEffectX takes effect e returns real
        return GetObjectX( ConvertHandle( e ) )
    endfunction

    function SetEffectX takes effect e, real x returns nothing
        call SetObjectX( ConvertHandle( e ), x )
    endfunction

    function GetEffectY takes effect e returns real
        return GetObjectY( ConvertHandle( e ) )
    endfunction

    function SetEffectY takes effect e, real y returns nothing
        call SetObjectY( ConvertHandle( e ), y )
    endfunction

    function GetEffectZ takes effect e returns real
        return GetObjectZ( ConvertHandle( e ) )
    endfunction

    function SetEffectZ takes effect e, real z returns nothing
        call SetObjectZ( ConvertHandle( e ), z )
    endfunction

    function SetEffectPosition takes effect e, real x, real y, real z returns nothing
        call SetObjectPosition( ConvertHandle( e ), x, y, z )
    endfunction

    function GetEffectTimeScale takes effect e returns real
        return GetObjectTimeScale( ConvertHandle( e ) )
    endfunction

    function SetEffectTimeScale takes effect e, real speed returns nothing
        call SetObjectTimeScale( ConvertHandle( e ), speed )
    endfunction

    function GetEffectScale takes effect e returns real
        return GetObjectScale( ConvertHandle( e ) )
    endfunction

    function SetEffectScale takes effect e, real scale returns nothing
        call SetObjectScale( ConvertHandle( e ), scale )
    endfunction

    function SetEffectScaleEx takes effect e, real x, real y, real z returns nothing
        call SetObjectScaleEx( ConvertHandle( e ), x, y, z )
    endfunction

    function GetEffectRoll takes effect e returns real // X | returns Degrees!
        return GetObjectRoll( ConvertHandle( e ) )
    endfunction

    function SetEffectRoll takes effect e, real angle returns nothing
        call SetObjectRoll( ConvertHandle( e ), angle )
    endfunction

    function GetEffectPitch takes effect e returns real // Y | returns Degrees!
        return GetObjectPitch( ConvertHandle( e ) )
    endfunction

    function SetEffectPitch takes effect e, real angle returns nothing // Y | In Degrees!
        call SetObjectPitch( ConvertHandle( e ), angle )
    endfunction

    function GetEffectYaw takes effect e returns real // Z | Yaw | returns Degrees!
        return GetObjectYaw( ConvertHandle( e ) )
    endfunction
    
    function GetEffectFacing takes effect e returns real // Z | Yaw | returns Degrees!
        return GetObjectFacing( ConvertHandle( e ) )
    endfunction

    function SetEffectYaw takes effect e, real angle returns nothing // Z | Yaw | In Degrees!
        call SetObjectYaw( ConvertHandle( e ), angle )
    endfunction

    function SetEffectFacing takes effect e, real angle returns nothing // Z | Yaw | In Degrees!
        call SetObjectFacing( ConvertHandle( e ), angle )
    endfunction

    function SetEffectSpaceRotation takes effect e, real yaw, real pitch, real roll returns nothing
        call SetObjectSpaceRotation( ConvertHandle( e ), yaw, pitch, roll )
    endfunction

    function SetEffectOrientation takes effect e, real yaw, real pitch, real roll returns nothing
        call SetObjectOrientation( ConvertHandle( e ), yaw, pitch, roll )
    endfunction

    function ResetEffectMatrix takes effect e returns nothing
        call ResetObjectMatrix( ConvertHandle( e ) )
    endfunction

    function SetEffectAnimationByIndex takes effect e, integer index returns nothing
        call SetObjectAnimationByIndex( ConvertHandle( e ), index )
    endfunction

    function SetEffectAnimationByIndexWithRarity takes effect e, integer index, integer rarity returns nothing
        call SetObjectAnimationByIndexWithRarity( ConvertHandle( e ), index, rarity )
    endfunction
    
    function Init_MemHackEffectAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
        elseif PatchVersion == "1.26a" then
        elseif PatchVersion == "1.27a" then
        elseif PatchVersion == "1.27b" then
        elseif PatchVersion == "1.28f" then
            endif
        endif
    endfunction
endlibrary

library MemoryHackTrackableAPI
    globals
    
    endglobals

    function IsTrackableHidden takes trackable track returns boolean
        return IsObjectHidden( ConvertHandle( track ) )
    endfunction
    
    function ShowTrackable takes trackable track, boolean flag returns nothing
        call ShowObject( ConvertHandle( track ), flag )
    endfunction
    
    function SetTrackableAlpha takes trackable track, integer alpha returns nothing
        call SetObjectAlpha( ConvertHandle( track ), alpha )
    endfunction
    
    function GetTrackableColour takes trackable track returns integer
        return GetObjectColour( ConvertHandle( track ) )
    endfunction
    
    function SetTrackableColour takes trackable track, integer colour returns nothing
        call SetObjectColour( ConvertHandle( track ), colour )
    endfunction
    
    function SetTrackableColourEx takes trackable track, integer red, integer green, integer blue, integer alpha returns nothing
        call SetObjectColourEx( ConvertHandle( track ), red, green, blue, alpha )
    endfunction

    function SetTrackableVertexColour takes trackable track, integer red, integer green, integer blue, integer alpha returns nothing
        local integer pObject = ConvertHandle( track )

        if pObject > 0 then
            call SetObjectColourEx( pObject, red, green, blue, alpha )
            call SetObjectAlpha( pObject, alpha )
        endif
    endfunction

    function GetTrackableColourA takes trackable track returns integer
        return GetObjectColourA( ConvertHandle( track ) )
    endfunction

    function SetTrackableColourA takes trackable track, integer alpha returns nothing
        call SetObjectColourA( ConvertHandle( track ), alpha )
    endfunction

    function GetTrackableColourR takes trackable track returns integer
        return GetObjectColourR( ConvertHandle( track ) )
    endfunction

    function SetTrackableColourR takes trackable track, integer red returns nothing
        call SetObjectColourR( ConvertHandle( track ), red )
    endfunction
    
    function GetTrackableColourG takes trackable track returns integer
        return GetObjectColourG( ConvertHandle( track ) )
    endfunction

    function SetTrackableColourG takes trackable track, integer green returns nothing
        call SetObjectColourG( ConvertHandle( track ), green )
    endfunction

    function GetTrackableColourB takes trackable track returns integer
        return GetObjectColourB( ConvertHandle( track ) )
    endfunction

    function SetTrackableColourB takes trackable track, integer blue returns nothing
        call SetObjectColourB( ConvertHandle( track ), blue )
    endfunction

    function SetTrackableAnimationByIndex takes trackable track, integer index returns nothing
        call SetObjectAnimationByIndex( ConvertHandle( track ), index )
    endfunction
    
    function SetTrackableModel takes trackable track, string model, boolean flag returns nothing
        call SetObjectModel( ConvertHandle( track ), model, flag )
    endfunction

    function GetTrackableX takes trackable track returns real
        return GetObjectX( ConvertHandle( track ) )
    endfunction

    function SetTrackableX takes trackable track, real x returns nothing
        call SetObjectX( ConvertHandle( track ), x )
    endfunction

    function GetTrackableY takes trackable track returns real
        return GetObjectY( ConvertHandle( track ) )
    endfunction

    function SetTrackableY takes trackable track, real y returns nothing
        call SetObjectY( ConvertHandle( track ), y )
    endfunction

    function GetTrackableZ takes trackable track returns real
        return GetObjectZ( ConvertHandle( track ) )
    endfunction

    function SetTrackableZ takes trackable track, real z returns nothing
        call SetObjectZ( ConvertHandle( track ), z )
    endfunction

    function SetTrackablePosition takes trackable track, real x, real y, real z returns nothing
        call SetObjectPosition( ConvertHandle( track ), x, y, z )
    endfunction

    function GetTrackableTimeScale takes trackable track returns real
        return GetObjectTimeScale( ConvertHandle( track ) )
    endfunction

    function SetTrackableTimeScale takes trackable track, real speed returns nothing
        call SetObjectTimeScale( ConvertHandle( track ), speed )
    endfunction

    function GetTrackableScale takes trackable track returns real
        return GetObjectScale( ConvertHandle( track ) )
    endfunction

    function SetTrackableScale takes trackable track, real scale returns nothing
        call SetObjectScale( ConvertHandle( track ), scale )
    endfunction

    function SetTrackableScaleEx takes trackable track, real x, real y, real z returns nothing
        call SetObjectScaleEx( ConvertHandle( track ), x, y, z )
    endfunction

    function GetTrackableRoll takes trackable track returns real // X | returns Degrees!
        return GetObjectRoll( ConvertHandle( track ) )
    endfunction

    function SetTrackableRoll takes trackable track, real angle returns nothing
        call SetObjectRoll( ConvertHandle( track ), angle )
    endfunction

    function GetTrackablePitch takes trackable track returns real // Y | returns Degrees!
        return GetObjectPitch( ConvertHandle( track ) )
    endfunction

    function SetTrackablePitch takes trackable track, real angle returns nothing // Y | In Degrees!
        call SetObjectPitch( ConvertHandle( track ), angle )
    endfunction

    function GetTrackableYaw takes trackable track returns real // Z | Yaw | returns Degrees!
        return GetObjectYaw( ConvertHandle( track ) )
    endfunction
    
    function GetTrackableFacing takes trackable track returns real // Z | Yaw | returns Degrees!
        return GetObjectFacing( ConvertHandle( track ) )
    endfunction

    function SetTrackableYaw takes trackable track, real angle returns nothing // Z | Yaw | In Degrees!
        call SetObjectYaw( ConvertHandle( track ), angle )
    endfunction

    function SetTrackableFacing takes trackable track, real angle returns nothing // Z | Yaw | In Degrees!
        call SetObjectFacing( ConvertHandle( track ), angle )
    endfunction

    function SetTrackableSpaceRotation takes trackable track, real yaw, real pitch, real roll returns nothing
        call SetObjectSpaceRotation( ConvertHandle( track ), yaw, pitch, roll )
    endfunction

    function SetTrackableOrientation takes trackable track, real yaw, real pitch, real roll returns nothing
        call SetObjectOrientation( ConvertHandle( track ), yaw, pitch, roll )
    endfunction

    function ResetTrackableMatrix takes trackable track returns nothing
        call ResetObjectMatrix( ConvertHandle( track ) )
    endfunction

    function Init_MemHackTrackableAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
        elseif PatchVersion == "1.26a" then
        elseif PatchVersion == "1.27a" then
        elseif PatchVersion == "1.27b" then
        elseif PatchVersion == "1.28f" then
            endif
        endif
    endfunction
endlibrary

library MemoryHackItemBaseAPI
    // Item API Engine
    function GetItemBaseDataById takes integer iid returns integer
        return GetAgileDataNodeById( LoadInteger( MemHackTable, StringHash( "CItemBase" ), StringHash( "DataNode" ) ), iid )
    endfunction

    function GetItemBaseData takes item it returns integer
        return GetItemBaseDataById( GetItemTypeId( it ) )
    endfunction

    function GetItemBaseDataByIdCaching takes integer iid returns integer
        return GetWidgetBaseDataByIdCachingEx( LoadInteger( MemHackTable, StringHash( "CItemBase" ), StringHash( "DataNode" ) ), 2, iid, 0 ) // Base Item Data
    endfunction

    function GetItemBaseDataCaching takes item it returns integer
        return GetItemBaseDataByIdCaching( GetItemTypeId( it ) )
    endfunction

    function GetItemBaseUIDataById takes integer iid returns integer
        return GetWidgetBaseUIDataById( iid )
    endfunction

    function GetItemBaseUIData takes item it returns integer
        return GetItemBaseUIDataById( GetItemTypeId( it ) )
    endfunction

    function GetItemBaseUIDataByIdCaching takes integer iid returns integer
        return GetWidgetBaseDataByIdCachingEx( 0, 3, iid, 1 ) // Base Item UI Data | pUnitUIDataNode - no longer necessary
    endfunction

    function GetItemBaseUIDataCaching takes item it returns integer
        return GetItemBaseUIDataByIdCaching( GetItemTypeId( it ) )
    endfunction
    //===========================================

    // Item Base UI Data API by Id
    function GetItemBaseUIStringParamById takes integer iid, integer pointerlevel, integer offset returns string
        return GetWidgetBaseUIStringParamById( iid, pointerlevel, offset )
    endfunction
    
    function SetItemBaseUIStringParamById takes integer iid, integer pointerlevel, integer offset, string text returns nothing
        call SetWidgetBaseUIStringParamById( iid, pointerlevel, offset, text )
    endfunction

    function GetItemBaseNameById takes integer iid returns string
        return GetItemBaseUIStringParamById( iid, 1, 0x2C )
    endfunction

    function SetItemBaseNameById takes integer iid, string text returns nothing
        call SetItemBaseUIStringParamById( iid, 1, 0x2C, text )
    endfunction

    function GetItemBaseIconPathById takes integer iid returns string
        return GetItemBaseUIStringParamById( iid, 1, 0x24C )
    endfunction

    function SetItemBaseIconPathById takes integer iid, string text returns nothing
        call SetItemBaseUIStringParamById( iid, 1, 0x24C, text )
    endfunction
    
    function GetItemBaseTipById takes integer iid returns string
        return GetItemBaseUIStringParamById( iid, 1, 0x260 )
    endfunction

    function SetItemBaseTipById takes integer iid, string text returns nothing
        call SetItemBaseUIStringParamById( iid, 1, 0x260, text )
    endfunction

    function GetItemBaseUbertipById takes integer iid returns string
        return GetItemBaseUIStringParamById( iid, 1, 0x26C )
    endfunction

    function SetItemBaseUbertipById takes integer iid, string text returns nothing
        call SetItemBaseUIStringParamById( iid, 1, 0x26C, text )
    endfunction

    function GetItemBaseHotkeyById takes integer iid returns integer
        if iid > 0 then
            if GetWidgetBaseUIIntegerParamById( iid, 0, 0x270 ) > 0 or GetWidgetBaseUIIntegerParamById( iid, 0, 0x274 ) > 0 then
                return GetWidgetBaseUIIntegerParamById( iid, 1, 0x278 )
            endif
        endif
    
        return 0
    endfunction

    function SetItemBaseHotkeyById takes integer iid, integer key returns nothing
        if iid > 0 then
            call SetWidgetBaseUIIntegerParamById( iid, 0, 0x270,   1 )
            call SetWidgetBaseUIIntegerParamById( iid, 0, 0x274, key )
            call SetWidgetBaseUIIntegerParamById( iid, 1, 0x278, key )
        endif
    endfunction
    //===========================================
    
    // Item Base UI Data API
    function GetItemBaseUIStringParam takes item it, integer pointerlevel, integer offset returns string
        return GetItemBaseUIStringParamById( GetItemTypeId( it ), pointerlevel, offset )
    endfunction
    
    function SetItemBaseUIStringParam takes item it, integer pointerlevel, integer offset, string text returns nothing
        call SetItemBaseUIStringParamById( GetItemTypeId( it ), pointerlevel, offset, text )
    endfunction

    function GetItemBaseName takes item it returns string
        return GetItemBaseNameById( GetItemTypeId( it ) )
    endfunction

    function SetItemBaseName takes item it, string text returns nothing
        call SetItemBaseNameById( GetItemTypeId( it ), text )
    endfunction

    function GetItemBaseIconPath takes item it returns string
        return GetItemBaseIconPathById( GetItemTypeId( it ) )
    endfunction

    function SetItemBaseIconPath takes item it, string text returns nothing
        call SetItemBaseIconPathById( GetItemTypeId( it ), text )
    endfunction

    function GetItemBaseTip takes item it returns string
        return GetItemBaseTipById( GetItemTypeId( it ) )
    endfunction

    function SetItemBaseTip takes item it, string text returns nothing
        call SetItemBaseTipById( GetItemTypeId( it ), text )
    endfunction

    function GetItemBaseUbertip takes item it returns string
        return GetItemBaseUbertipById( GetItemTypeId( it ) )
    endfunction

    function SetItemBaseUbertip takes item it, string text returns nothing
        call SetItemBaseUbertipById( GetItemTypeId( it ), text )
    endfunction

    function GetItemBaseHotkey takes item it returns integer
        return GetItemBaseHotkeyById( GetItemTypeId( it ) )
    endfunction

    function SetItemBaseHotkey takes item it, integer key returns nothing
        call SetItemBaseHotkeyById( GetItemTypeId( it ), key )
    endfunction
    //===========================================
    
    // Item Base Data API by Id
    function GetItemBaseTypeIdById takes integer iid returns integer
        local integer pData = GetItemBaseDataById( iid )

        if pData > 0 then
            return ReadRealMemory( pData + 0x14 )
        endif

        return 0
    endfunction

    function GetItemBaseGoldCostById takes integer iid returns integer
        local integer pData = GetItemBaseDataById( iid )

        if pData > 0 then
            return ReadRealMemory( pData + 0x20 )
        endif

        return 0
    endfunction

    function SetItemBaseGoldCostById takes integer iid, integer cost returns nothing
        local integer pData = GetItemBaseDataById( iid )

        if pData > 0 then
            call WriteRealMemory( pData + 0x20, cost )
        endif
    endfunction

    function GetItemBaseLumberCostById takes integer iid returns integer
        local integer pData = GetItemBaseDataById( iid )

        if pData > 0 then
            return ReadRealMemory( pData + 0x24 )
        endif

        return 0
    endfunction

    function SetItemBaseLumberCostById takes integer iid, integer cost returns nothing
        local integer pData = GetItemBaseDataById( iid )

        if pData > 0 then
            call WriteRealMemory( pData + 0x24, cost )
        endif
    endfunction

    function GetItemBaseLevelById takes integer iid returns integer
        local integer pData = GetItemBaseDataById( iid )

        if pData > 0 then
            return ReadRealMemory( pData + 0x38 )
        endif

        return 0
    endfunction

    function SetItemBaseLevelById takes integer iid, integer level returns nothing
        local integer pData = GetItemBaseDataById( iid )

        if pData > 0 then
            call WriteRealMemory( pData + 0x38, level )
        endif
    endfunction

    function IsItemBaseSellableById takes integer iid returns boolean
        local integer pData = GetItemBaseDataById( iid )

        if pData > 0 then
            return ReadRealMemory( pData + 0x50 ) > 1
        endif

        return false
    endfunction

    function IsItemBasePawnableById takes integer iid returns boolean
        local integer pData = GetItemBaseDataById( iid )

        if pData > 0 then
            return ReadRealMemory( pData + 0x54 ) > 1
        endif

        return false
    endfunction

    function IsItemBaseDroppableById takes integer iid returns boolean
        local integer pData = GetItemBaseDataById( iid )

        if pData > 0 then
            return ReadRealMemory( pData + 0x60 ) > 1
        endif

        return false
    endfunction

    function IsItemBaseDroppedOnDeathById takes integer iid returns boolean
        local integer pData = GetItemBaseDataById( iid )

        if pData > 0 then
            return ReadRealMemory( pData + 0x64 ) > 1
        endif

        return false
    endfunction
    //===========================================

    // Item Base UI Data API
    function GetItemBaseTypeId takes item it returns integer
        return GetItemBaseTypeIdById( GetItemTypeId( it ) )
    endfunction

    function GetItemBaseGoldCost takes item it returns integer
        return GetItemBaseGoldCostById( GetItemTypeId( it ) )
    endfunction

    function SetItemBaseGoldCost takes item it, integer cost returns nothing
        call SetItemBaseGoldCostById( GetItemTypeId( it ), cost )
    endfunction

    function GetItemBaseLumberCost takes item it returns integer
        return GetItemBaseLumberCostById( GetItemTypeId( it ) )
    endfunction

    function SetItemBaseLumberCost takes item it, integer cost returns nothing
        call SetItemBaseLumberCostById( GetItemTypeId( it ), cost )
    endfunction

    function GetItemBaseLevel takes item it returns integer
        return GetItemBaseLevelById( GetItemTypeId( it ) )
    endfunction

    function SetItemBaseLevel takes item it, integer lvl returns nothing
        call SetItemBaseLevelById( GetItemTypeId( it ), lvl )
    endfunction

    function IsItemBaseSellable takes item it returns boolean
        return IsItemBaseSellableById( GetItemTypeId( it ) )
    endfunction

    function IsItemBasePawnable takes item it returns boolean
        return IsItemBasePawnableById( GetItemTypeId( it ) )
    endfunction

    function IsItemBaseDroppable takes item it returns boolean
        return IsItemBaseDroppableById( GetItemTypeId( it ) )
    endfunction

    function IsItemBaseDroppedOnDeath takes item it returns boolean
        return IsItemBaseDroppedOnDeathById( GetItemTypeId( it ) )
    endfunction
    //===========================================

    function Init_MemHackItemBaseAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CItemBase" ), StringHash( "DataNode" ), pGameDLL + 0xACBA24 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CItemBase" ), StringHash( "DataNode" ), pGameDLL + 0xAB4BCC )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CItemBase" ), StringHash( "DataNode" ), pGameDLL + 0xBEC238 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CItemBase" ), StringHash( "DataNode" ), pGameDLL + 0xD707A0 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CItemBase" ), StringHash( "DataNode" ), pGameDLL + 0xD385D8 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackItemNormalAPI
    function CItemGetAbilityByIndex takes integer pItem, integer index returns ability
        local integer pData = pItem
        local integer pAbil = 0
        local integer i = 0

        if pData != 0 then
            set pAbil = GetCAgentFromHashGroup( pData + 0x9C + 0x8 * index )

            if pAbil != 0 then
                return ObjectToAbility( pAbil )
            endif
        endif

        return null
    endfunction

    function CItemStartCooldown takes integer pUnit, integer pItem, real cd returns nothing
        local integer addr = LoadInteger( MemHackTable, StringHash( "CItem" ), StringHash( "StatCooldown" ) )
        local integer mem  = LoadInteger( MemHackTable, StringHash( "PointerArray" ), 0 )
        local integer pInv = 0

        if addr != 0 and mem != 0 and pUnit != 0 and pItem != 0 then
            set pInv = ReadRealMemory( pUnit + 0x1F8 )

            if pInv != 0 then
                call WriteRealFloat( mem, cd )
                call this_call_4( addr, pInv, pItem, mem, mem )
            endif
        endif
    endfunction

    function CItemSetTypeId takes integer pItem, integer id returns nothing
        local integer oldId   = 0

        if pItem > 0 then
            set oldId = ReadRealMemory( pItem + 0x30 )

            if oldId > 0 then
                call WriteRealMemory( pItem + 0x30, id )
            endif
        endif
    endfunction
    
    function CItemSetModel takes integer pItem, string model, boolean flag returns nothing
        call SetObjectModel( pItem, model, flag )
    endfunction
    
    function CItemGetLife takes integer pItem returns real
        if pItem > 0 then
            return GetRealFromMemory( ReadRealMemory( pItem + 0x58 ) )
        endif
        
        return 0.
    endfunction

    function CItemSetLife takes integer pItem, real life returns nothing
        if pItem > 0 then
            call WriteRealMemory( pItem + 0x58, SetRealIntoMemory( life ) )
        endif
    endfunction

    function CItemGetMaxLife takes integer pItem returns real
        if pItem > 0 then
            return GetRealFromMemory( ReadRealMemory( pItem + 0x60 ) )
        endif
        
        return 0.
    endfunction

    function CItemSetMaxLife takes integer pItem, real life returns nothing
        if pItem > 0 then
            call WriteRealMemory( pItem + 0x60, SetRealIntoMemory( life ) )
        endif
    endfunction
    //
    
    // jitem API
    function GetItemAbilityByIndex takes item it, integer index returns ability
        return CItemGetAbilityByIndex( ConvertHandle( it ), index )
    endfunction
    
    function StartItemCooldown takes unit u, item it, real cd returns nothing
        call CItemStartCooldown( ConvertHandle( u ), ConvertHandle( it ), cd )
    endfunction

    function SetItemIdType takes item it, integer id returns nothing
        call CItemSetTypeId( ConvertHandle( it ), id )
    endfunction
    
    function SetItemModel takes item it, string model, boolean flag returns nothing
        call CItemSetModel( ConvertHandle( it ), model, flag )
    endfunction
    
    function GetItemLife takes item it returns real
        return CItemGetLife( ConvertHandle( it ) )
    endfunction

    function SetItemLife takes item it, real life returns nothing
        call CItemSetLife( ConvertHandle( it ), life )
    endfunction

    function GetItemMaxLife takes item it returns real
        return CItemGetMaxLife( ConvertHandle( it ) )
    endfunction

    function SetItemMaxLife takes item it, real life returns nothing
        call CItemSetMaxLife( ConvertHandle( it ), life )
    endfunction

    function Init_MemHackItemNormalAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CItem" ), StringHash( "StatCooldown" ), pGameDLL + 0x0E4B50 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CItem" ), StringHash( "StatCooldown" ), pGameDLL + 0x0E3F30 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CItem" ), StringHash( "StatCooldown" ), pGameDLL + 0x54C2E0 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CItem" ), StringHash( "StatCooldown" ), pGameDLL + 0x569A40 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CItem" ), StringHash( "StatCooldown" ), pGameDLL + 0x59DB70 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackUnitBaseAPI
    // Unit API Engine
    function GetUnitBaseDataById takes integer uid returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CUnitBase" ), StringHash( "DataNode" ) )

        if addr != 0 and uid != 0 then
            return GetAgileDataNodeById( addr, uid )
        endif

        return 0
    endfunction

    function GetUnitBaseData takes unit u returns integer
        return GetUnitBaseDataById( GetUnitTypeId( u ) )
    endfunction

    function GetUnitBaseDataByIdCaching takes integer uid returns integer
        // DEF_ADR_UNIT_DATA = 2
        local integer pUnit = 0

        if uid > 0 then
            if HaveSavedInteger( htObjectDataPointers, 2, uid ) then 
                return LoadInteger( htObjectDataPointers, 2, uid )
            endif

            set pUnit = GetUnitBaseDataById( uid )

            if pUnit > 0 then
                call SaveInteger( htObjectDataPointers, 2, uid, pUnit )
            endif

            return pUnit
        endif

        return 0
    endfunction

    function GetUnitBaseDataCaching takes unit u returns integer
        return GetUnitBaseDataByIdCaching( GetUnitTypeId( u ) )
    endfunction

    function GetUnitBaseUIDataById takes integer uid returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CUnitBase" ), StringHash( "UINode" ) )

        if addr != 0 and uid != 0 then
            return GetWidgetUIDefById( uid )
        endif

        return 0
    endfunction

    function GetUnitBaseUIData takes unit u returns integer
        return GetUnitBaseUIDataById( GetUnitTypeId( u ) )
    endfunction

    function GetUnitBaseUIDataByIdCaching takes integer uid returns integer
        // DEF_ADR_UNIT_UI = 3
        local integer pUnit = 0

        if uid > 0 then
            if HaveSavedInteger( htObjectDataPointers, 3, uid ) then 
                return LoadInteger( htObjectDataPointers, 3, uid )
            endif

            set pUnit = GetUnitBaseUIDataById( uid )
            if pUnit > 0 then
                call SaveInteger( htObjectDataPointers, 3, uid, pUnit )
            endif

            return pUnit
        endif

        return 0
    endfunction

    function GetUnitBaseUIDataCaching takes unit u returns integer
        return GetUnitBaseUIDataByIdCaching( GetUnitTypeId( u ) )
    endfunction
    //===========================================

    // Unit Base UI Data Engine
    function GetUnitBaseUIIntegerParam takes integer uid, integer pointerlevel, integer offset returns integer
        return GetWidgetBaseUIIntegerParamById( uid, pointerlevel, offset )
    endfunction

    function SetUnitBaseUIIntegerParam takes integer uid, integer pointerlevel, integer offset, integer val returns nothing
        call SetWidgetBaseUIIntegerParamById( uid, pointerlevel, offset, val )
    endfunction

    function GetUnitBaseUIStringParam takes integer uid, integer pointerlevel, integer offset returns string
        return GetWidgetBaseUIStringParamById( uid, pointerlevel, offset )
    endfunction

    function SetUnitBaseUIStringParam takes integer uid, integer pointerlevel, integer offset, string val returns nothing
        call SetWidgetBaseUIStringParamById( uid, pointerlevel, offset, val )
    endfunction
    //===========================================
    
    // Unit Base UI Data API by Id
    function GetUnitBasePortraitById takes integer uid returns string
        local integer pData = 0

        if uid > 0 then
            set pData = GetUnitBaseUIDataByIdCaching( uid )

            if pData > 0 then
                set pData = ReadRealMemory( pData + 0x38 )

                if pData > 0 then
                    return ToJString( pData )
                endif
            endif
        endif

        return null
    endfunction

    function SetUnitBasePortraitById takes integer uid, string model returns nothing
        local integer pData = 0

        if uid > 0 then
            set pData = GetUnitBaseUIDataByIdCaching( uid )

            if pData > 0 then
                call WriteRealMemory( pData + 0x38, GetStringAddress( model ) )
            endif
        endif
    endfunction

    function GetUnitBaseMissileArtById takes integer uid, integer index returns string
        local integer pData = 0

        if uid > 0 then
            if index == 0 or index == 1 then
                set pData = GetUnitBaseUIDataByIdCaching( uid )
        
                if pData > 0 then
                    set pData = ReadRealMemory( pData + 0x44 )

                    if pData > 0 then
                        return ToJString( ReadRealMemory( pData + index * 4 ) )
                    endif
                endif
            endif
        endif

        return null
    endfunction

    function SetUnitBaseMissileArtById takes integer uid, string model, integer index returns nothing
        local integer pData = 0
    
        if uid > 0 then
            if index == 0 or index == 1 then
                set pData = GetUnitBaseUIDataByIdCaching( uid )

                if pData > 0 then
                    set pData = ReadRealMemory( pData + 0x44 )
        
                    if pData > 0 then
                        call WriteRealMemory( pData + index * 4, GetStringAddress( model ) )
                    endif
                endif
            endif
        endif
    endfunction

    function GetUnitBaseMissileSpeedById takes integer uid, integer index returns real
        local integer pData = 0

        if uid > 0 then
            if index == 0 or index == 1 then
                set pData = GetUnitBaseUIDataByIdCaching( uid )
    
                if pData > 0 then
                    set pData = ReadRealMemory( pData + 0x64 )
    
                    if pData > 0 then
                        return ReadRealFloat( pData + index * 4 )
                    endif
                endif
            endif
        endif

        return -1.
    endfunction

    function SetUnitBaseMissileSpeedById takes integer uid, integer index, real speed returns nothing
        local integer pData = 0

        if uid > 0 then
            if index == 0 or index == 1 then
                set pData = GetUnitBaseUIDataByIdCaching( uid )
    
                if pData > 0 then
                    set pData = ReadRealMemory( pData + 0x64 )
    
                    if pData > 0 then
                        call WriteRealMemory( pData + index * 4, SetRealIntoMemory( speed ) )
                    endif
                endif
            endif
        endif
    endfunction

    function GetUnitBaseMissileArcById takes integer uid, integer index returns real
        local integer pData = 0

        if uid > 0 then
            if index == 0 or index == 1 then
                set pData = GetUnitBaseUIDataByIdCaching( uid )
    
                if pData > 0 then
                    set pData = ReadRealMemory( pData + 0x70 )
    
                    if pData > 0 then
                        return ReadRealFloat( pData + index * 4 )
                    endif
                endif
            endif
        endif

        return -1.
    endfunction

    function SetUnitBaseMissileArcById takes integer uid, integer index, real arc returns nothing
        local integer pData = 0

        if uid > 0 then
            if index == 0 or index == 1 then
                set pData = GetUnitBaseUIDataByIdCaching( uid )
    
                if pData > 0 then
                    set pData = ReadRealMemory( pData + 0x70 )
    
                    if pData > 0 then
                        call WriteRealMemory( pData + index * 4, SetRealIntoMemory( arc ) )
                    endif
                endif
            endif
        endif
    endfunction
    
    function GetUnitBaseColorById takes integer uid returns integer
        local integer pData = 0
    
        if uid > 0 then
            set pData = GetUnitBaseUIDataByIdCaching( uid )
    
            if pData > 0 then
                return ReadRealMemory( pData + 0xAC )
            endif
        endif
    
        return 0
    endfunction

    function GetUnitBaseModelById takes integer uid returns string
        local integer pData = 0

        if uid > 0 then
            set pData = GetUnitBaseUIDataByIdCaching( uid )

            if pData > 0 then
                set pData = ReadRealMemory( pData + 0x34 )
    
                if pData > 0 then
                    return ToJString( pData )
                endif
            endif
        endif

        return ""
    endfunction

    function SetUnitBaseModelById takes integer uid, string model returns nothing
        local integer pData = 0
    
        if uid > 0 then
            set pData = GetUnitBaseUIDataByIdCaching( uid )
    
            if pData > 0 then
                call WriteRealMemory( pData + 0x34, GetStringAddress( model ) )
                //call WriteNullTerminatedString( model, pData + 0x34 )
            endif
        endif
    endfunction
    
    function GetUnitBaseIconPathById takes integer uid returns string
        return GetUnitBaseUIStringParam( uid, 1, 0x24C )
    endfunction

    function SetUnitBaseIconPathById takes integer uid, string iconpath returns nothing
        call SetUnitBaseUIStringParam( uid, 1, 0x24C, iconpath )
    endfunction
    
    function GetUnitBaseTipById takes integer uid returns string
        return GetUnitBaseUIStringParam( uid, 1, 0x260 )
    endfunction

    function SetUnitBaseTipById takes integer uid, string text returns nothing
        call SetUnitBaseUIStringParam( uid, 1, 0x260, text )
    endfunction

    function GetUnitBaseUbertipById takes integer uid returns string
        return GetUnitBaseUIStringParam( uid, 1, 0x26C )
    endfunction

    function SetUnitBaseUbertipById takes integer uid, string text returns nothing
        call SetUnitBaseUIStringParam( uid, 1, 0x26C, text )
    endfunction

    function GetUnitBaseHotkeyById takes integer uid returns integer
        if uid > 0 then
            if GetUnitBaseUIIntegerParam( uid, 0, 0x270 ) > 0 or GetUnitBaseUIIntegerParam( uid, 0, 0x274 ) > 0 then
                return GetUnitBaseUIIntegerParam( uid, 1, 0x278 )
            endif
        endif
    
        return 0
    endfunction

    function SetUnitBaseHotkeyById takes integer uid, integer key returns nothing
        if uid > 0 then
            call SetUnitBaseUIIntegerParam( uid, 0, 0x270,   1 )
            call SetUnitBaseUIIntegerParam( uid, 0, 0x274, key )
            call SetUnitBaseUIIntegerParam( uid, 1, 0x278, key )
        endif
    endfunction
    //===========================================

    // Unit Base UI Data API by Unit
    function GetUnitBaseModel takes unit u returns string
        return GetUnitBaseModelById( GetUnitTypeId( u ) )
    endfunction

    function SetUnitBaseModel takes unit u, string model returns nothing
        call SetUnitBaseModelById( GetUnitTypeId( u ), model )
    endfunction

    function GetUnitBasePortrait takes unit u returns string
        return GetUnitBasePortraitById( GetUnitTypeId( u ) )
    endfunction

    function SetUnitBasePortrait takes unit u, string model returns nothing
        call SetUnitBasePortraitById( GetUnitTypeId( u ), model )
    endfunction

    function GetUnitBaseMissileArt takes unit u, integer index returns string
        return GetUnitBaseMissileArtById( GetUnitTypeId( u ), index )
    endfunction

    function SetUnitBaseMissileArt takes unit u, string model, integer index returns nothing
        call SetUnitBaseMissileArtById( GetUnitTypeId( u ), model, index )
    endfunction

    function GetUnitBaseMissileSpeed takes unit u, integer index returns real
        return GetUnitBaseMissileSpeedById( GetUnitTypeId( u ), index )
    endfunction

    function SetUnitBaseMissileSpeed takes unit u, integer index, real speed returns nothing
        call SetUnitBaseMissileSpeedById( GetUnitTypeId( u ), index, speed )
    endfunction

    function GetUnitBaseColor takes unit u returns integer
        return GetUnitBaseColorById( GetUnitTypeId( u ) )
    endfunction

    function GetUnitBaseIconPath takes unit u returns string
        return GetUnitBaseIconPathById( GetUnitTypeId( u ) )
    endfunction
    
    function SetUnitBaseIconPath takes unit u, string iconpath returns nothing
        call SetUnitBaseIconPathById( GetUnitTypeId( u ), iconpath )
    endfunction
    
    function GetUnitBaseTip takes unit u returns string
        return GetUnitBaseTipById( GetUnitTypeId( u ) )
    endfunction

    function SetUnitBaseTip takes unit u, string text returns nothing
        call SetUnitBaseTipById( GetUnitTypeId( u ), text )
    endfunction

    function GetUnitBaseUbertip takes unit u returns string
        return GetUnitBaseUbertipById( GetUnitTypeId( u ) )
    endfunction

    function SetUnitBaseUbertip takes unit u, string text returns nothing
        call SetUnitBaseUbertipById( GetUnitTypeId( u ), text )
    endfunction

    function GetUnitBaseHotkey takes unit u returns integer
        return GetUnitBaseHotkeyById( GetUnitTypeId( u ) )
    endfunction

    function SetUnitBaseHotkey takes unit u, integer key returns nothing
        call SetUnitBaseHotkeyById( GetUnitTypeId( u ), key )
    endfunction
    //===========================================

    // Unit Base Data API by Id
    function GetUnitGoldCostById takes integer uid returns integer
        local integer pData = GetUnitBaseDataById( uid )

        if pData > 0 then
            return ReadRealMemory( pData + 0x20 )
        endif

        return -1
    endfunction
    
    function SetUnitGoldCostById takes integer uid, integer value returns nothing
        local integer pData = GetUnitBaseDataById( uid )

        if pData > 0 and value >= 0 then
            call WriteRealMemory( pData + 0x20, value )
        endif
    endfunction

    function GetUnitLumberCostById takes integer uid returns integer
        local integer pData = GetUnitBaseDataById( uid )

        if pData > 0 then
            return ReadRealMemory( pData + 0x24 )
        endif

        return -1
    endfunction
    
    function SetUnitLumberCostById takes integer uid, integer value returns nothing
        local integer pData = GetUnitBaseDataById( uid )

        if pData > 0 and value >= 0 then
            call WriteRealMemory( pData + 0x24, value )
        endif
    endfunction
    
    function GetUnitFoodCostById takes integer uid returns integer
        local integer pData = GetUnitBaseDataById( uid )

        if pData > 0 then
            return ReadRealMemory( pData + 0x5C )
        endif

        return -1
    endfunction
    
    function SetUnitFoodCostById takes integer uid, integer value returns nothing
        local integer pData = GetUnitBaseDataById( uid )

        if pData > 0 and value >= 0 then
            call WriteRealMemory( pData + 0x5C, value )
        endif
    endfunction
    
    function GetHeroBasePrimaryAttributeById takes integer uid returns integer
        local integer pData = GetUnitBaseDataById( uid )

        if pData > 0 then
            return ReadRealMemory( pData + 0x17C )
        endif

        return -1
    endfunction

    function SetHeroBasePrimaryAttributeById takes integer uid, integer index returns nothing
        local integer pData = GetUnitBaseDataById( uid )

        if pData > 0 then
            if index >= 0 and index <= 2 then
                call WriteRealMemory( pData + 0x17C, index )
            endif
        endif
    endfunction

    function GetUnitCollisionSizeById takes integer uid returns real
        local integer pData = GetUnitBaseDataById( uid )

        if pData > 0 then
            return GetRealFromMemory( ReadRealMemory( pData + 0x19C ) )
        endif

        return -1.234 // to ensure we failed
    endfunction
    //===========================================

    // Unit Base Data API by unit
    function GetUnitGoldCostEx takes unit u returns integer
        return GetUnitGoldCostById( GetUnitTypeId( u ) )
    endfunction
    
    function SetUnitGoldCostEx takes unit u, integer value returns nothing
        call SetUnitGoldCostById( GetUnitTypeId( u ), value )
    endfunction
    
    function GetUnitLumberCost takes unit u returns integer
        return GetUnitLumberCostById( GetUnitTypeId( u ) )
    endfunction
    
    function SetUnitLumberCost takes unit u, integer value returns nothing
        call SetUnitLumberCostById( GetUnitTypeId( u ), value )
    endfunction
    
    function GetUnitFoodCost takes unit u returns integer
        return GetUnitFoodCostById( GetUnitTypeId( u ) )
    endfunction
    
    function SetUnitFoodCost takes unit u, integer value returns nothing
        call SetUnitFoodCostById( GetUnitTypeId( u ), value )
    endfunction
    
    function GetHeroBasePrimaryAttribute takes unit u returns integer
        return GetHeroBasePrimaryAttributeById( GetUnitTypeId( u ) )
    endfunction

    function SetHeroBasePrimaryAttribute takes unit u, integer index returns nothing
        call SetHeroBasePrimaryAttributeById( GetUnitTypeId( u ), index )
    endfunction
    
    function GetUnitCollisionSize takes unit u returns real
        return GetUnitCollisionSizeById( GetUnitTypeId( u ) )
    endfunction
    //===========================================

    function Init_MemHackUnitBaseAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CUnitBase" ), StringHash( "DataNode" ),      pGameDLL + 0xACB2B4 )
                call SaveInteger( MemHackTable, StringHash( "CUnitBase" ), StringHash( "UINode" ),        pGameDLL + 0xACC72C )
                call SaveInteger( MemHackTable, StringHash( "CUnitBase" ), StringHash( "GetUnitUIData" ), pGameDLL + 0x32D3C0 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CUnitBase" ), StringHash( "DataNode" ),      pGameDLL + 0xAB445C )
                call SaveInteger( MemHackTable, StringHash( "CUnitBase" ), StringHash( "UINode" ),        pGameDLL + 0xAB58D4 )
                call SaveInteger( MemHackTable, StringHash( "CUnitBase" ), StringHash( "GetUnitUIData" ), pGameDLL + 0x32C880 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CUnitBase" ), StringHash( "DataNode" ),      pGameDLL + 0xBEC470 )
                call SaveInteger( MemHackTable, StringHash( "CUnitBase" ), StringHash( "UINode" ),        pGameDLL + 0xBE6114 )
                call SaveInteger( MemHackTable, StringHash( "CUnitBase" ), StringHash( "GetUnitUIData" ), pGameDLL + 0x327020 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CUnitBase" ), StringHash( "DataNode" ),      pGameDLL + 0xD709D8 )
                call SaveInteger( MemHackTable, StringHash( "CUnitBase" ), StringHash( "UINode" ),        pGameDLL + 0xBE6114 )
                call SaveInteger( MemHackTable, StringHash( "CUnitBase" ), StringHash( "GetUnitUIData" ), pGameDLL + 0x344760 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CUnitBase" ), StringHash( "DataNode" ),      pGameDLL + 0xD38810 )
                call SaveInteger( MemHackTable, StringHash( "CUnitBase" ), StringHash( "UINode" ),        pGameDLL + 0xD324B4 )
                call SaveInteger( MemHackTable, StringHash( "CUnitBase" ), StringHash( "GetUnitUIData" ), pGameDLL + 0x378720 )
            endif
        endif
    endfunction
    //===========================================
endlibrary

library MemoryHackUnitNormalAPI
    function CUnitApplyUpgrades takes integer pUnit returns nothing
        local integer addr = LoadInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "ApplyUpgrades" ) )

        if addr != 0 and pUnit != 0 then
            call this_call_1( addr, pUnit )
        endif
    endfunction

    function CUnitUnapplyUpgrades takes integer pUnit returns nothing
        local integer addr = LoadInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "UnapplyUpgrades" ) )

        if addr != 0 and pUnit != 0 then
            call this_call_1( addr, pUnit )
        endif
    endfunction

    function CUnitUpdateInfoBar takes integer pUnit returns nothing
        local integer addr = LoadInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "UpdateInfoBar" ) )

        if addr != 0 and pUnit != 0 then
            call this_call_1( addr, pUnit )
        endif
    endfunction

    function CUnitUpdateHeroBar takes integer pUnit, integer unk1 returns nothing
        local integer addr = LoadInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "UpdateHeroBar" ) )

        if addr != 0 and pUnit != 0 then
            call this_call_2( addr, pUnit, unk1 )
        endif
    endfunction
    
    function CUnitRefreshPortraitOnSelect takes integer pUnit, integer unk1 returns nothing
        local integer addr = LoadInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "RefreshPortraitOnSelect" ) )

        if addr != 0 and pUnit != 0 then
            call this_call_2( addr, pUnit, unk1 )
        endif
    endfunction
    
    function CUnitRefreshInfoBarOnSelect takes integer pUnit returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "RefreshInforBarOnSelect" ) )

        if addr != 0 and pUnit != 0 then
            return this_call_1( addr, pUnit )
        endif

        return 0
    endfunction

    function CUnitAddAbilityEx takes integer pUnit, integer aid, boolean checkduplicate returns nothing
        local boolean flag = false

        if pUnit != 0 and aid != 0 then
            if not ( checkduplicate and GetUnitAbilityReal( pUnit, aid, 0, 1, 1, 1 ) != 0 ) then
                call CUnitUnapplyUpgrades( pUnit )
                set flag = CUnitAddAbility( pUnit, aid )
                call CUnitApplyUpgrades( pUnit )
                
                if flag then
                    call CUnitUpdateInfoBar( pUnit )
                endif
            endif
        endif
    endfunction

    function CUnitRemoveAbilityEx takes integer pUnit, integer aid, boolean removeduplicates returns nothing
        local integer pAbil = 0
        local boolean flag = false

        if pUnit != 0 and aid != 0 then
            loop
                set pAbil = GetUnitAbilityReal( pUnit, aid, 0, 1, 1, 1 )

                if pAbil != 0 then
                    set flag = CUnitRemoveAbility( pUnit, pAbil )

                    if not removeduplicates then
                        set pAbil = 0
                    endif
                endif

                exitwhen pAbil == 0
            endloop

            if flag then
                call CUnitUpdateInfoBar( pUnit )
            endif
        endif
    endfunction

    function CUnitMorphToTypeIdEx takes integer pUnit, integer id, integer unk1, integer unk2, integer unk3, integer unk4, integer unk5, integer unk6, integer unk7, integer unk8, integer unk9 returns boolean
        // This function imitates spells like Metamorphosis etc, but without additional leaks.
        local integer addr = LoadInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "MorphToTypeId" ) )

        if addr != 0 and pUnit != 0 then
            if ReadRealMemory( pUnit + 0x30 ) != id then
                return this_call_11( addr, pUnit, id, unk1, unk2, unk3, unk4, unk5, unk6, unk7, unk8, unk9 ) != 0
            endif
        endif

        return false
    endfunction
    
    function CUnitMorphToTypeId takes integer pUnit, integer id returns boolean
        return CUnitMorphToTypeIdEx( pUnit, id, 1282, 0, 0, 2, 2, 1, 0, 0, 0 )
    endfunction
    //===========================================
    
    // jUnit API
    function GetUnitTypeIdReal takes unit u returns integer
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            return ReadRealMemory( pData + 0x30 )
        endif

        return 0
    endfunction

    function SetUnitTypeId takes unit u, integer i returns nothing
        // Note: This is simply change for portrait and some cosmetic stuff!
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            call WriteRealMemory( pData + 0x30, i )
        endif
    endfunction

    function MorphUnitToTypeId takes unit u, integer id returns boolean
        return CUnitMorphToTypeId( ConvertHandle( u ), id )
    endfunction
    
    function UpdateHeroBar takes unit u returns nothing
        call CUnitUpdateHeroBar( ConvertHandle( u ), 0 )
    endfunction
    
    function RefreshUnitPortraitOnSelect takes unit u returns nothing
        call CUnitRefreshPortraitOnSelect( ConvertHandle( u ), 1 )
    endfunction

    function RefreshUnitInfoBarOnSelect takes unit u returns nothing
        call CUnitRefreshInfoBarOnSelect( ConvertHandle( u ) )
    endfunction
    
    function MorphUnitToTypeIdEx takes unit u, integer id returns integer
        // This function imitates spells like Metamorphosis etc, but without additional leaks.
        local integer pUnit = ConvertHandle( u )

        if pUnit > 0 then
            if ReadRealMemory( pUnit + 0x30 ) != id then
                call CUnitMorphToTypeId( pUnit, id )
                call CUnitUpdateHeroBar( pUnit, 0 )
                call CUnitRefreshPortraitOnSelect( pUnit, 1 )
                return CUnitRefreshInfoBarOnSelect( pUnit )
            endif
        endif

        return 0
    endfunction

    function GetHeroNeededXPForLevel takes unit u, integer level returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "GetHeroNeededXP" ) )
        local integer pUnit = ConvertHandle( u )

        if addr != 0 and pUnit != 0 then
            if IsUnitType( u, UNIT_TYPE_HERO ) then
                return this_call_2( addr, pUnit, level )
            endif
        endif

        return 0
    endfunction

    function ApplyUnitUpgrades takes unit u returns nothing
        call CUnitApplyUpgrades( ConvertHandle( u ) )
    endfunction
    
    function UnapplyUnitUpgrades takes unit u returns nothing
        call CUnitUnapplyUpgrades( ConvertHandle( u ) )
    endfunction
    
    function UpdateUnitInfoBar takes unit u returns nothing
        call CUnitUpdateInfoBar( ConvertHandle( u ) )
    endfunction
    
    function AddUnitAbilityEx takes unit u, integer aid, boolean checkduplicate returns nothing
        call CUnitAddAbilityEx( ConvertHandle( u ), aid, checkduplicate )
    endfunction
    
    function RemoveUnitAbilityEx takes unit u, integer aid, boolean removeduplicates returns nothing
        call CUnitRemoveAbilityEx( ConvertHandle( u ), aid, removeduplicates )
    endfunction

    function GetHeroNeededXP takes unit u returns integer
        return GetHeroNeededXPForLevel( u, GetUnitLevel( u ) )
    endfunction

    function GetUnitVertexColour takes unit u returns integer
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            return ReadRealMemory( pData + 0x2D4 )
        endif

        return 0
    endfunction

    function GetUnitVertexColourA takes unit u returns integer
        return GetByteFromInteger( GetUnitVertexColour( u ), 1 )
    endfunction

    function GetUnitVertexColourR takes unit u returns integer
        return GetByteFromInteger( GetUnitVertexColour( u ), 2 )
    endfunction

    function GetUnitVertexColourG takes unit u returns integer
        return GetByteFromInteger( GetUnitVertexColour( u ), 3 )
    endfunction

    function GetUnitVertexColourB takes unit u returns integer
        return GetByteFromInteger( GetUnitVertexColour( u ), 4 )
    endfunction

    function SetUnitModel takes unit u, string model, boolean flag returns nothing
        call SetObjectModel( ConvertHandle( u ), model, flag )
    endfunction

    function SetUnitTexture takes unit u, string texturepath, integer textureId returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "SetReplaceableTexture" ) )
        local integer pUnit = ConvertHandle( u )
        local integer pTexture = 0

        if addr != 0 and pUnit != 0 then
            if texturepath != "" then
                set pTexture = LoadCBackDropFrameTexture( texturepath, false )

                if pTexture > 0 and textureId > 0 then
                    return fast_call_3( addr, ReadRealMemory( pUnit + 0x28 ), pTexture, textureId )
                endif
            endif
        endif

        return 0
    endfunction
    
    function GetUnitImpactZ takes unit u returns real
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            return ReadRealFloat( pData + 0x228 )
        endif

        return 0.
    endfunction

    function SetUnitImpactZ takes unit u, real impactZ returns nothing
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            call WriteRealFloat( pData + 0x228, impactZ )
        endif
    endfunction

    function RedrawUnit takes unit u returns nothing
        local integer addr = LoadInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Redraw" ) )
        local integer pData = ConvertHandle( u )

        if addr != 0 and pData != 0 then
            call this_call_1( addr, pData )
        endif
    endfunction

    function IsAttackDisabled takes unit u returns boolean
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            set pData = ReadRealMemory( pData + 0x1E8 )

            if pData > 0 then
                return ReadRealMemory( pData + 0x40 ) > 0
            endif
        endif

        return false
    endfunction

    function UnitDisableAttack takes unit u returns nothing
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            set pData = ReadRealMemory( pData + 0x1E8 )

            if pData > 0 then
                call WriteRealMemory( pData + 0x40, 0 )
            endif
        endif
    endfunction
    
    function UnitEnableAttack takes unit u returns nothing
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            set pData = ReadRealMemory( pData + 0x1E8 )

            if pData > 0 then
                call WriteRealMemory( pData + 0x40, 1 )
            endif
        endif
    endfunction

    function GetUnitCritterFlag takes unit u returns integer
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            // 0 - normal | 1 - critter
            return ReadRealMemory( pData + 0x60 )
        endif

        return -1
    endfunction

    function SetUnitCritterFlag takes unit u, integer id returns nothing
        // Acts similar to 'Amec', meaning if unit has flag equal to 1
        // then he is considered a creep and will be ignored by autoattacks.
        // However, an attack may still be forced with 'A' key or rightclick
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            if id >= 0 and id <= 1 then
                call WriteRealMemory( pData + 0x60, id )
            endif
        endif
    endfunction
    
    function GetUnitTimedLife takes unit u returns real
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            set pData = GetUnitAbility( u, 'BTLF' )

            if pData > 0 then
                set pData = ReadRealMemory( pData + 0x90 )

                if pData > 0 then
                    return ReadRealFloat( pData + 0x4 )
                endif
            endif
        endif

        return 0.
    endfunction

    function SetUnitTimedLife takes unit u, real dur returns nothing
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            set pData = GetUnitAbility( u, 'BTLF' )

            if pData > 0 then
                set pData = ReadRealMemory( pData + 0x90 )

                if pData > 0 then
                    call WriteRealFloat( pData + 0x4, dur )
                endif
            endif
        endif
    endfunction

    function SetUnitPhased takes unit u returns nothing
        // Must be used with a slight delay AFTER cast, the minimum is one frame after successful cast!
        local integer data  = GetUnitBaseDataById( GetUnitTypeId( u ) ) + 0x1AC
        local integer p1    = ReadRealMemory( data )
        local integer p2    = ReadRealMemory( data + 0x4 )

        call WriteRealMemory( data, 0x8 )
        call WriteRealMemory( data + 0x4, 0x10 )
        call SetUnitPathing( u, true )
        call WriteRealMemory( data, p1 )
        call WriteRealMemory( data + 0x4, p2 )
    endfunction

    function UnitApplySilence takes unit u, boolean flag returns nothing
        local integer addr = LoadInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Silence" ) )
        local integer pUnit = ConvertHandle( u )

        if addr != 0 and pUnit != 0 then
            call this_call_2( addr, pUnit, B2I( flag ) )
        endif
    endfunction

    function UnitDisableAbilities takes unit u, boolean flag returns nothing
        // Visually equal to pause: all skills are hidden and silenced
        local integer addr = LoadInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Pause" ) )
        local integer pUnit = ConvertHandle( u )

        if addr != 0 and pUnit != 0 then
            call this_call_5( addr, pUnit, 1, B2I( flag ), 0, 0 )
        endif
    endfunction
    
    function UnitSetStunFlag takes unit u, boolean add returns nothing
        local integer addr  = 0
        local integer pData = ConvertHandle( u )
        
        if pData > 0 then
            if add then
                set addr = LoadInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Stun" ) )

                if addr != 0 then
                    call this_call_2( addr, ConvertHandle( u ), ConvertHandle( u ) )
                endif
            else
                set addr = LoadInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Unstun" ) )

                if addr != 0 then
                    call this_call_1( addr, ConvertHandle( u ) )
                endif
            endif
        endif
    endfunction

    function IsUnitStunned takes unit u returns boolean
        local integer pHandle = ConvertHandle( u )
        
        if pHandle > 0 then
            return ReadRealMemory( pHandle + 0x198 ) > 0
        endif

        return false
    endfunction

    function UnitApplyStun takes unit u returns nothing // unsafe, do not use unless you tested it through
        local integer pHandle = ConvertHandle( u )

        if pHandle > 0 then
            call WriteRealMemory( pHandle + 0x198, 0 )
        endif
    endfunction

    function IsUnitMovementDisabled takes unit u returns boolean
        local integer pdata = GetHandleId( u )

        if pdata > 0 then
            set pdata = ConvertHandle( u )

            if pdata > 0 then
                set pdata = ReadRealMemory( pdata + 0x1EC )

                if pdata > 0 then
                    return ReadRealMemory( pdata + 0x7C ) > 0
                endif
            endif
        endif

        return false
    endfunction

    function SetUnitControl takes unit u, integer flagval, integer moveval, integer atackval, integer invval returns nothing
        local boolean isFlag = false
        local integer pUnit = ConvertHandle( u )
        local integer flags = 0
        local integer Amov  = 0
        local integer Aatk  = 0
        local integer AInv  = 0

        if pUnit > 0 then
            set flags  = ReadRealMemory( pUnit + 0x248 )
            set Aatk   = ReadRealMemory( pUnit + 0x1E8 )
            set Amov   = ReadRealMemory( pUnit + 0x1EC )
            set AInv   = ReadRealMemory( pUnit + 0x1F8 )
            set isFlag = not IsFlagBitSet( flags, absI( flagval ) ) // 512
            
            if flagval < 0 then
                set isFlag = not isFlag
            endif

            if isFlag then
                call WriteRealMemory( pUnit + 0x248, flags + flagval )
            endif
            
            if Amov > 0 then
                call WriteRealMemory( Amov + 0x40, ReadRealMemory( Amov + 0x40 ) + moveval )
            endif

            if Aatk > 0 then
                call WriteRealMemory( Aatk + 0x40, ReadRealMemory( Aatk + 0x40 ) + atackval )
            endif

            if AInv > 0 then
                call WriteRealMemory( AInv + 0x3C, ReadRealMemory( AInv + 0x3C ) + invval )
            endif
        endif
    endfunction

    function UnitDisableControl takes unit u returns nothing
        //Hides all command buttons and sets the Ward flag. Unit will keep its current order, and player can’t give new orders
        //Notice the the unit can’t be ordered with triggers as well. To issue an order you need to temporarily reenable control
        call SetUnitControl( u, 512, 1, 1, 1 )
    endfunction

    function UnitEnableControl takes unit u returns nothing
        //Removes the Ward flag and reenables Amov and Aatk
        call SetUnitControl( u, -512, -1, -1, -1 )
    endfunction

    function UnitRemoveMovementDisables takes unit u returns nothing
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            set pData = ReadRealMemory( pData + 0x1EC )

            if pData > 0 then
                call WriteRealMemory( ReadRealMemory( pData + 0x1EC ) + 0x7C, 0 )
            endif
        endif
    endfunction

    function SetUnitMovement takes integer pData, boolean flag returns nothing
        if pData > 0 then
            set pData = ReadRealMemory( pData + 0x1EC )

            if pData > 0 then
                call WriteRealMemory( pData + 0x7C, B2I( not flag ) ) //  ReadRealMemory( pdata ) + d
            endif
        endif
    endfunction

    function UnitEnableMovement takes unit u returns nothing
        if u == null then
            return
        endif

        call SetUnitMovement( ConvertHandle( u ), false )
    endfunction

    function UnitDisableMovement takes unit u returns nothing
        if u == null then
            return
        endif

        call SetUnitMovement( ConvertHandle( u ), true )
    endfunction

    function UnitDisableMovementEx takes unit u, boolean disable returns nothing
        local integer i = 2
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            if not disable then
                set i = 1
            endif

            call PauseUnit( u, true )
            set pData = ReadRealMemory( pData + 0x1EC )
            
            if pData > 0 then
                call SetAddressAbilityDisabled( pData, i ) //pointer to 'Amov' is located at offset 123 of unit object, Aatk is at offset 122, and AInv is offset 124
            endif

            call PauseUnit( u, false )
        endif
    endfunction

    function IsUnitInventoryDisabled takes unit u returns boolean
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            set pData = ReadRealMemory( pData + 0x1F8 )

            if pData > 0 then
                return I2B( ReadRealMemory( pData + 0x3C ) )
            endif
        endif
    
        return false
    endfunction
    
    function UnitEnableInventory takes unit u, boolean flag returns nothing
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            set pData = ReadRealMemory( pData + 0x1F8 )

            if pData > 0 then
                set pData = pData + 0x3C
                call WriteRealMemory( pData, B2I( not flag ) )
            endif
        endif
    endfunction

    function GetAddressLocustFlags takes integer pHash1, integer pHash2 returns integer
        local integer pObj = GetCObjectFromHash( pHash1, pHash2 )

        if pObj > 0 then
            return ReadRealMemory( pObj + 0x94 )
        endif

        return 0
    endfunction

    function SetLocustFlags takes unit u, integer i returns nothing //These flags can make unit immune to truesight
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            set pData = pData + 0x16C
            set pData = GetAddressLocustFlags( ReadRealMemory( pData ), ReadRealMemory( pData + 4 ) )

            if pData > 0 then
                call WriteRealMemory( pData + 0x34, i )
            endif
        endif
    endfunction

    function UnitEnableTruesightImmunity takes unit u returns nothing
        call SetLocustFlags( u, 0x08000000 ) //I don’t really know what other side effects may be caused by this, at least GroupEnum is not affected
    endfunction

    function UnitDisableTruesightImmunity takes unit u returns nothing
        call SetLocustFlags( u, 0 )
    endfunction

    function GetUnitFlags takes unit u returns integer
        local integer pData = ConvertHandle( u )
        
        if pData > 0 then
            return ReadRealMemory( pData + 0x20 )
        endif

        return 0
    endfunction

    function SetUnitFlags takes unit u, integer i returns nothing
        local integer pData = ConvertHandle( u )
        
        if pData > 0 then
            call WriteRealMemory( pData + 0x20, i )
        endif
    endfunction

    function AddUnitFlags takes unit u, integer i returns nothing
        call SetUnitFlags( u, GetUnitFlags( u ) + i )
    endfunction
    
    function GetUnitFlags_2 takes unit u returns integer
        local integer pData = ConvertHandle( u )
        
        if pData > 0 then
            return ReadRealMemory( pData + 0x5C )
        endif

        return 0
    endfunction

    function SetUnitFlags_2 takes unit u, integer i returns nothing
        local integer pData = ConvertHandle( u )
        
        if pData > 0 then
            call WriteRealMemory( pData + 0x5C, i )
        endif
    endfunction

    function AddUnitFlags_2 takes unit u, integer i returns nothing
        call SetUnitFlags_2( u, GetUnitFlags_2( u ) + i )
    endfunction

    function GetUnitVisibilityClass takes unit u returns integer
        local integer a = ConvertHandle( u )
        local integer res = 0

        if a > 0 then
            set res = ReadRealMemory( a + 0x130 )

            if res > 0 then
                set res = GetCAgentFromHash( res, ReadRealMemory( a + 0x134 ) )
            endif
        endif

        return res
    endfunction

    function SetUnitVisibleByPlayer takes unit u, player p, integer c returns nothing
        local integer a = GetUnitVisibilityClass( u )

        if a > 0 then
            call WriteRealMemory( a + 0x2C + 4 * GetPlayerId( p ), c )
            if c > 0 and not IsFlagBitSet( ReadRealMemory( a + 0x24 ), Player2Flag( p ) ) then
                call WriteRealMemory( a + 0x24, ReadRealMemory( a + 0x24 ) + Player2Flag( p ) )
            elseif c==0 and IsFlagBitSet( ReadRealMemory( a + 0x24 ), Player2Flag( p ) ) then
                call WriteRealMemory( a + 0x24, ReadRealMemory( a + 0x24 ) - Player2Flag( p ) )
            endif
        endif
    endfunction

    function IsUnitInvulnerable takes unit u returns boolean
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            return IsFlagBitSet( ReadRealMemory( pData + 0x20 ), 8 )
        endif

        return false
    endfunction

    function GetUnitInvulnerableCounter takes unit u returns integer
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            return ReadRealMemory( pData + 0xE8 )
        endif

        return 0
    endfunction

    function SetUnitInvulnerableCounter takes unit u, integer i returns nothing
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            call WriteRealMemory( pData + 0xE8, i )
        endif
    endfunction

    function ModifyInvulnerableCounter takes unit u, integer diff returns nothing
        if u != null then
            call SetUnitInvulnerableCounter( u, GetUnitInvulnerableCounter( u ) + diff )
        endif
    endfunction

    function IsUnitInvulnerable2 takes unit u returns boolean
        return GetUnitInvulnerableCounter( u ) > 0
    endfunction

    function SetUnitFacingEx takes unit u, real facing, boolean isinstant returns nothing
        local integer pObject   = ConvertHandle( u )
        local integer vtable    = 0
        local integer pSmartPos = 0
        local integer pPosPos   = 0
        local integer arg       = LoadInteger( MemHackTable, StringHash( "PointerArray" ), 0 )

        if pObject != 0 and arg != 0 then
            set vtable = ReadRealMemory( pObject )

            if vtable != 0 then
                set pSmartPos = this_call_1( ReadRealMemory( vtable + 0xB8 ), pObject )

                if pSmartPos != 0 then
                    set pPosPos = GetCObjectFromHashGroup( pSmartPos + 0x08 )
                    
                    if pPosPos != 0 then
                        set vtable = ReadRealMemory( pPosPos )
                        
                        if vtable != 0 then
                            set facing = Deg2Rad( facing )
                            call WriteRealFloat( arg + 0x0, facing )
                            call this_call_2( ReadRealMemory( vtable + 0x4C ), pPosPos, arg + 0x0 )

                            if isinstant then
                                call this_call_1( ReadRealMemory( vtable + 0x58 ), pPosPos )
                            endif
                        endif
                    endif
                endif
            endif
        endif
    endfunction

    function SetUnitFacingInstantOld takes unit u, real angle returns nothing
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            set pData = GetCObjectFromHashGroup( pData + 0xA0 )

            if pData > 0 then
                set pData = ReadRealMemory( pData + 0x28 )

                if pData > 0 then
                    call SetUnitFacing( u, angle )
                    call WriteRealFloat( pData + 0xA4, Deg2Rad( angle ) )
                endif
            endif
        endif
    endfunction

    function GetUnitMoveType takes unit u returns integer
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            set pData = GetCObjectFromHashGroup( pData + 0x16C )

            if pData > 0 then
                set pData = ReadRealMemory( pData + 0xA8 )

                if pData > 0 then
                    return ReadRealMemory( pData + 0x9C )
                endif
            endif
        endif

        return 0
    endfunction

    function SetUnitMoveType takes unit u, integer m_type returns nothing
        // foot = 33554434 | fly = 67108868 | amph = -2147483520
        // This method only properly works if unit has FLY movement as default, els.
        // Meaning only a unit with default move type of flying can lose flying pathing and gain it back.
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            set pData = GetCObjectFromHashGroup( pData + 0x16C )

            if pData > 0 then
                set pData = ReadRealMemory( pData + 0xA8 )

                if pData > 0 then
                    call WriteRealMemory( pData + 0x9C, m_type )
                endif
            endif
        endif
    endfunction

    function GetHeroPrimaryAttribute takes unit u returns integer //1 = str, 2 = int, 3 = agi
        local integer a = ConvertHandle( u )

        if a > 0 then
            set a = ReadRealMemory( a + 0x1F0 )

            if a > 0 then
                return ReadRealMemory( a + 0xCC )
            endif
        endif

        return 0
    endfunction

    function SetHeroPrimaryAttribute takes unit u, integer i returns nothing
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            if IsUnitIdType( GetUnitTypeId( u ), UNIT_TYPE_HERO ) then
                set pData = ReadRealMemory( pData + 0x1F0 )

                if pData > 0 then
                    call WriteRealMemory( pData + 0xCC, i )
                endif
            endif
        endif
    endfunction

    function GetUnitAttackAbility takes unit u returns integer
        local integer pData = ConvertHandle( u )
        
        if pData > 0 then
            return ReadRealMemory( pData + 0x1E8 )
        endif
        
        return 0
    endfunction

    function SetUnitAttackAbility takes unit u, integer pAddr returns nothing
        local integer pData = ConvertHandle( u )
        
        if pData > 0 then
            call WriteRealMemory( pData + 0x1E8, pAddr )
        endif
    endfunction
    
    function GetUnitAttackOffsetValue takes unit u, integer pOff returns integer
        local integer pData = GetUnitAttackAbility( u )

        if pData > 0 then
            return ReadRealMemory( pData + pOff )
        endif

        return 0
    endfunction

    function GetUnitNextAttackTimestamp takes unit u returns real
        local integer pData = GetUnitAttackAbility( u )

        if pData > 0 then
            set pData = ReadRealMemory( pData + 0x1E4 )

            if pData > 0 then
                return ReadRealFloat( pData + 0x4 )
            endif
        endif

        return -1.
    endfunction

    function UnitResetAttackCooldown takes unit u returns boolean
        local integer pData = GetUnitAttackAbility( u )

        if pData > 0 then
            set pData = ReadRealMemory( pData + 0x1E4 )

            if pData > 0 then
                call WriteRealMemory( pData + 0x1E4, 0 )
                return true
            endif
        endif

        return false
    endfunction

    function UnitNullifyCurrentAttack takes unit u returns string
        local integer pData = GetUnitAttackAbility( u )

        if pData > 0 then
            set pData = ReadRealMemory( pData + 0x1F4 )

            if pData > 0 then
                call WriteRealMemory( pData + 0x1F4, 0 )
                return "nulled"
            else
                return "already empty"
            endif
        else
            return "cannot attack"
        endif

        return "no attack has been found"
    endfunction

    function AddUnitExtraAttack takes unit u returns boolean
        local integer pData = GetUnitAttackAbility( u )
        local real attackdelay

        if pData > 0 then
            set pData = ReadRealMemory( pData + 0x1E4 )

            if pData > 0 then
                set attackdelay = CleanReal( IndexToReal( ReadRealMemory( pData + 0x8 )  ) )

                if attackdelay > 0 then
                    call WriteRealMemory( pData + 0x4, CleanInt( RealToIndex( GetUnitNextAttackTimestamp( u ) - attackdelay ) ) )
                    return true
                endif
            endif
        endif

        return false
    endfunction

    function GetUnitAttackTypeByIndex takes unit u, integer index returns integer
        if index == 0 or index == 1 then
            return GetUnitAttackOffsetValue( u, 0xF4 + 4 * index )
        endif

        return -1
    endfunction

    function GetUnitAttackType1 takes unit u returns integer
        return GetUnitAttackTypeByIndex( u, 0 )
    endfunction

    function GetUnitAttackType2 takes unit u returns integer
        return GetUnitAttackTypeByIndex( u, 1 )
    endfunction

    function SetUnitAttackOffsetValue takes unit u, integer offset, integer val returns nothing
        local integer pData = GetUnitAttackAbility( u )

        if pData > 0 then
            call WriteRealMemory( pData + offset, val )
        endif
    endfunction
    
    function SetUnitAttackTypeByIndex takes unit u, integer i, integer attacknum returns nothing
        //6 = hero, 5 = chaos, 4 = magic, 3 = siege, 2 = piercing, 1 = normal, 0 = spell?
        //values over 6 takes incorrect multipliers from nearby memory, do not use them
        call SetUnitAttackOffsetValue( u, 0xF4 + 4 * attacknum, i )
    endfunction

    function SetUnitAttackType1 takes unit u, integer i returns nothing
        call SetUnitAttackTypeByIndex( u, i, 0 )
    endfunction

    function SetUnitAttackType2 takes unit u, integer i returns nothing
        call SetUnitAttackTypeByIndex( u, i, 1 )
    endfunction

    function GetUnitWeaponSound takes unit u returns integer
        return GetUnitAttackOffsetValue( u, 0xE8 )
    endfunction

    function SetUnitWeaponSound takes unit u, integer i returns nothing
        call SetUnitAttackOffsetValue( u, 0xE8, i )
    endfunction
    
    function GetUnitWeaponType takes unit u returns integer
        return GetUnitAttackOffsetValue( u, 0xDC )
    endfunction
    
    function SetUnitWeaponType takes unit u, integer i returns nothing
        // unit's weapon type is melee, ranged, splash, artillery, etc -> 0 = melee, 1 = instant, 2 = ranger, 5 = splash, 6 = mbounce | up to 8
        call SetUnitAttackOffsetValue( u, 0xDC, i )
    endfunction

    function GetUnitBaseDamage takes unit u returns integer
        return GetUnitAttackOffsetValue( u, 0xA0 )
    endfunction

    function SetUnitBaseDamage takes unit u, integer i returns nothing
        call SetUnitAttackOffsetValue( u, 0xA0, i )
    endfunction

    function AddUnitBaseDamage takes unit u, integer bonus returns nothing
        call SetUnitBaseDamage( u, GetUnitBaseDamage( u ) + bonus )
    endfunction

    function GetUnitBonusDamage takes unit u returns integer
        return GetUnitAttackOffsetValue( u, 0xAC )
    endfunction

    function SetUnitBonusDamage takes unit u, integer i returns nothing
        //setting green bonus automatically adjusts base damage to fit
        call SetUnitAttackOffsetValue( u, 0xAC, i )
    endfunction

    function AddUnitBonusDamage takes unit u, integer i returns nothing
        call SetUnitBonusDamage( u, GetUnitBonusDamage( u ) + i )
    endfunction

    function GetUnitTotalDamage takes unit u returns integer
        return GetUnitBaseDamage( u ) + GetUnitBonusDamage( u )
    endfunction

    function GetUnitBaseAttributeDamage takes unit u returns integer
        return GetUnitAttackOffsetValue( u, 0xA4 )
    endfunction

    function SetUnitBaseAttributeDamage takes unit u, integer i returns nothing
        call SetUnitAttackOffsetValue( u, 0xA4, i )
    endfunction

    function GetUnitDamageDicesSideCount takes unit u returns integer
        return GetUnitAttackOffsetValue( u, 0x94 )
    endfunction

    function SetUnitDamageDicesSideCount takes unit u, integer i returns nothing
        call SetUnitAttackOffsetValue( u, 0x94, i )
    endfunction

    function GetUnitDamageDicesCount takes unit u returns integer
        return GetUnitAttackOffsetValue( u, 0x88 )
    endfunction
    
    function SetUnitDamageDicesCount takes unit u, integer i returns nothing
        call SetUnitAttackOffsetValue( u, 0x88, i )
    endfunction

    function GetUnitAttackRangeByIndex takes unit u, integer index returns real
        if index == 0 or index == 1 then
            return GetRealFromMemory( GetUnitAttackOffsetValue( u, 0x258 + 0x24 * index ) )
        endif

        return 0.
    endfunction

    function SetUnitAttackRangeByIndex takes unit u, integer index, real range returns nothing
        if index == 0 or index == 1 then
            call SetUnitAttackOffsetValue( u, 0x258 + 0x24 * index, SetRealIntoMemory( range ) )
        endif
    endfunction
    
    function GetUnitAttackRange1 takes unit u returns real
        return GetUnitAttackRangeByIndex( u, 0 )
    endfunction 

    function SetUnitAttackRange1 takes unit u, real range returns nothing
        call SetUnitAttackRangeByIndex( u, 0, range )
    endfunction

    function GetUnitAttackRange2 takes unit u returns real
        return GetUnitAttackRangeByIndex( u, 1 )
    endfunction

    function SetUnitAttackRange2 takes unit u, real range returns nothing
       call SetUnitAttackRangeByIndex( u, 1, range )
    endfunction

    function GetUnitBATByIndex takes unit u, integer index returns real
        if index == 0 or index == 1 then
            return GetRealFromMemory( GetUnitAttackOffsetValue( u, 0x158 + 0x8 * index ) )
        endif

        return 0.
    endfunction

    function SetUnitBATByIndex takes unit u, integer index, real baseas returns nothing
        if index == 0 or index == 1 then
            call SetUnitAttackOffsetValue( u, 0x158 + 0x8 * index, SetRealIntoMemory( baseas ) )
        endif
    endfunction

    function GetUnitBAT1 takes unit u returns real
        return GetUnitBATByIndex( u, 0 )
    endfunction

    function SetUnitBAT1 takes unit u, real baseas returns nothing
        call SetUnitBATByIndex( u, 0, baseas )
    endfunction

    function GetUnitBAT2 takes unit u returns real
        return GetUnitBATByIndex( u, 1 )
    endfunction
    
    function SetUnitBAT2 takes unit u, real baseas returns nothing
        call SetUnitBATByIndex( u, 1, baseas )
    endfunction

    function GetUnitAttackPointByIndex takes unit u, integer index returns real
        if index == 0 or index == 1 then
            return GetRealFromMemory( GetUnitAttackOffsetValue( u, 0x16C + 0x10 * index ) )
        endif

        return 0.
    endfunction

    function SetUnitAttackPointByIndex takes unit u, integer index, real atckpoint returns nothing
        if index == 0 or index == 1 then
            call SetUnitAttackOffsetValue( u, 0x16C + 0x10 * index, SetRealIntoMemory( atckpoint ) )
        endif
    endfunction
    
    function GetUnitAttackPoint1 takes unit u returns real
        return GetUnitAttackPointByIndex( u, 0 )
    endfunction
    
    function SetUnitAttackPoint1 takes unit u, real atckpoint returns nothing
        call SetUnitAttackPointByIndex( u, 0, atckpoint )
    endfunction

    function GetUnitAttackPoint2 takes unit u returns real
        return GetUnitAttackPointByIndex( u, 1 )
    endfunction

    function SetUnitAttackPoint2 takes unit u, real atckpoint returns nothing
        call SetUnitAttackPointByIndex( u, 1, atckpoint )
    endfunction

    function GetUnitAttackEnabledIndex takes unit u returns integer
        return GetUnitAttackOffsetValue( u, 0x104 )
    endfunction

    function GetUnitAttackBackswing takes unit u returns real
        return GetRealFromMemory( GetUnitAttackOffsetValue( u, 0x190 ) )
    endfunction 

    function SetUnitAttackBackswing takes unit u, real backswing returns nothing
        call SetUnitAttackOffsetValue( u, 0x190, SetRealIntoMemory( backswing ) )
    endfunction

    function GetUnitAttackSpeed takes unit u returns real
        return GetRealFromMemory( GetUnitAttackOffsetValue( u, 0x1B0 ) )
    endfunction
    
    function SetUnitAttackSpeed takes unit u, real atckspeed returns nothing
        call SetUnitAttackOffsetValue( u, 0x1B0, SetRealIntoMemory( atckspeed ) )
    endfunction

    function AddUnitAttackSpeed takes unit u, real atckspeed returns nothing
        call SetUnitAttackSpeed( u, GetUnitAttackSpeed( u ) + atckspeed )
    endfunction

    function GetUnitAttackDamage takes unit u returns real
        local integer dmg = GetUnitDamageDicesCount( u )
        local integer spread = GetRandomInt( dmg, dmg * GetUnitDamageDicesSideCount( u ) )

        return I2R( GetUnitBaseDamage( u ) + GetUnitBonusDamage( u ) + spread )
    endfunction
    
    function GetUnitArmourType takes unit u returns integer
        //armor types: 0 - Light; 1 - Medium; 2 - Heavy; 3 - Fortified; 4 - Normal; 5 - Hero; 6 - Divine; 7 - unarmored; | rest seems to have Light properties
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            return ReadRealMemory( pData + 0xE4 )
        endif

        return 0
    endfunction

    function SetUnitArmourType takes unit u, integer id returns nothing
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            call WriteRealMemory( pData + 0xE4, id )
        endif
    endfunction

    function GetUnitArmour takes unit u returns real
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            return ReadRealFloat( pData + 0xE0 )
        endif
        
        return 0.
    endfunction

    function SetUnitArmour takes unit u, real armour returns nothing
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            call WriteRealFloat( pData + 0xE0, armour )
        endif
    endfunction

    function AddUnitArmour takes unit u, real value returns nothing
        call SetUnitArmour( u, GetUnitArmour( u ) + value )
    endfunction

    function GetUnitTimeScale takes unit u returns real
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            return ReadRealFloat( pData + 0x300 )
        endif

        return 0.
    endfunction

    function GetUnitBaseMoveSpeed takes unit u returns real
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            set pData = ReadRealMemory( pData + 0x1EC ) //Amov
            
            if pData > 0 then
                return ReadRealFloat( pData + 0x70 )
            endif
        endif

        return 0.
    endfunction

    function GetUnitBonusMoveSpeed takes unit u returns real
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            set pData = ReadRealMemory( pData + 0x1EC ) //Amov
            
            if pData > 0 then
                return ReadRealFloat( pData + 0x78 )
            endif
        endif

        return -1000. // To ensure we failed to get Bonus MoveSpeed.
    endfunction

    function SetUnitBonusMoveSpeed takes unit u, real bonusms returns boolean
        local integer pData = ConvertHandle( u )

        if pData > 0 then
            set pData = ReadRealMemory( pData + 0x1EC ) //Amov
            
            if pData > 0 then
                call WriteRealFloat( pData + 0x78, bonusms )
                call SetUnitMoveSpeed( u, ReadRealFloat( pData + 0x70 ) ) //required to update ms instantly
                return true
            endif
        endif

        return false
    endfunction

    function AddUnitBonusMovespeed takes unit u, real bonusms returns nothing
        call SetUnitBonusMoveSpeed( u, GetUnitBonusMoveSpeed( u ) + bonusms )
    endfunction

    function GetUnitCurrentSight takes unit u returns real
        local integer pData = ConvertHandle( u )
        
        if pData > 0 then
            set pData = GetCObjectFromHashGroup( pData + 0x104 )

            if pData > 0 then
                return ReadRealFloat( pData + 0x78 )
            endif
        endif

        return 0.
    endfunction

    function SetUnitCurrentSight takes unit u, real newsight returns nothing
        local integer pData = ConvertHandle( u )
        
        if pData > 0 then
            set pData = GetCObjectFromHashGroup( pData + 0x104 )

            if pData > 0 then
                call UnitAddAbility( u, 'AIsi' )
                call UnitRemoveAbility( u, 'AIsi' )
                call WriteRealFloat( pData + 0x78, newsight )
            endif
        endif
    endfunction
    
    function SetUnitMaxLife takes unit u, real newhp returns nothing
        local integer pData = ConvertHandle( u )
        
        if pData > 0 then
            set pData = GetCObjectFromHashGroup( pData + 0xA0 )

            if pData > 0 then
                call WriteRealFloat( pData + 0x84, newhp )
            endif
        endif
    endfunction

    function AddUnitMaxLife takes unit u, real value returns nothing
        call SetUnitMaxLife( u, GetUnitState( u, UNIT_STATE_MAX_LIFE ) + value )
    endfunction

    function SetUnitMaxMana takes unit u, real newmp returns nothing
        local integer pData = ConvertHandle( u )
        
        if pData > 0 then
            set pData = GetCObjectFromHashGroup( pData + 0xC0 )

            if pData > 0 then
                call WriteRealFloat( pData + 0x84, newmp )
            endif
        endif
    endfunction

    function AddUnitMaxMana takes unit u, real value returns nothing
        call SetUnitMaxMana( u, GetUnitState( u, UNIT_STATE_MAX_MANA ) + value )
    endfunction

    function GetWidgetLifeRegen takes widget u returns real
        local integer pData = ConvertHandle( u )
        
        if pData > 0 then
            set pData = GetCObjectFromHashGroup( pData + 0xA0 )

            if pData > 0 then
                return ReadRealFloat( pData + 0x7C )
            endif
        endif

        return 0.
    endfunction

    function GetUnitLifeRegen takes unit u returns real
        return GetWidgetLifeRegen( u )
    endfunction

    function SetUnitLifeRegen takes unit u, real regen returns nothing
        local integer pData = ConvertHandle( u )
        local real curhp    = GetWidgetLife( u )

        if pData > 0 then
            if curhp > 0 then
                set pData = GetCObjectFromHashGroup( pData + 0xA0 )

                if pData > 0 then
                    call WriteRealFloat( pData + 0x7C, regen )
                    call SetWidgetLife( u, curhp )
                endif
            endif
        endif
    endfunction

    function AddUnitLifeRegen takes unit u, real regen returns nothing
        call SetUnitLifeRegen( u, GetUnitLifeRegen( u ) + regen )
    endfunction

    function GetUnitManaRegen takes unit u returns real
        local integer pData = ConvertHandle( u )
        
        if pData > 0 then
            set pData = GetCObjectFromHashGroup( pData + 0xC0 )

            if pData > 0 then
                return ReadRealFloat( pData + 0x7C )
            endif
        endif

        return 0.
    endfunction

    function SetUnitManaRegen takes unit u, real regen returns nothing
        local integer pData = ConvertHandle( u )
        local real curmp = GetUnitState( u, UNIT_STATE_MANA )

        if pData > 0 then
            if curmp > 0 then
                set pData = GetCObjectFromHashGroup( pData + 0xC0 )

                if pData > 0 then
                    call WriteRealFloat( pData + 0x7C, regen )
                    call SetUnitState( u, UNIT_STATE_MANA, curmp )
                endif
            endif
        endif
    endfunction

    function AddUnitManaRegen takes unit u, real regen returns nothing
        call SetUnitManaRegen( u, GetUnitManaRegen( u ) + regen )
    endfunction
    
    function GetUnitMagicResistEx takes unit u, integer resistType returns real
        local integer pData = ConvertHandle( u )
        local integer pAbil = 0
        local integer pDefData = 0
        local integer baseid = 0
        local real r_temp = 0.
        local real runic_resist = 0.
        local real elune_resist = 0.
        local real total_resist = 0.

        if pData != 0 then
            set pAbil = GetCAgentFromHashGroup( pData + 0x1DC )

            if pAbil != 0 then
                loop
                    exitwhen pAbil == 0

                    if pAbil != 0 then
                        set pData = ReadRealMemory( pAbil + 0x54 )
                        
                        if pData != 0 then
                            set baseid = ReadRealMemory( pData + 0x30 )

                            if baseid == 'AIdd' or baseid == 'AIsr' then
                                set pDefData = GetAbilityBaseDefData( ReadRealMemory( pAbil + 0x34 ), ReadRealMemory( pAbil + 0x50 ) )
                                
                                if baseid == 'AIdd' then
                                    if elune_resist == 0. then
                                        set elune_resist = ReadRealFloat( pDefData + 0x30 )
                                    else
                                        set elune_resist = elune_resist * ReadRealFloat( pDefData + 0x30 )
                                    endif
                            elseif baseid == 'AIsr' then
                                    set r_temp = ReadRealFloat( pDefData + 0x24 )

                                    if r_temp > runic_resist then
                                        set runic_resist = r_temp
                                    endif
                                endif
                            endif
                        endif
                    endif

                    set pAbil = GetCAgentFromHashGroup( pAbil + 0x24 )
                endloop
            endif
        endif
        
        if elune_resist > 0. then
            if runic_resist > 0. then
                set total_resist = 1. - ( elune_resist ) * ( 1. - runic_resist )
            else
                set total_resist = 1. - elune_resist
            endif
        else
            if runic_resist > 0 then
                set total_resist = runic_resist
            endif
        endif

        if resistType == 1 then
            return runic_resist
    elseif resistType == 2 then
            return 1. - elune_resist
        endif

        return total_resist
    endfunction
    
    function GetUnitMagicResist takes unit u returns real
        return GetUnitMagicResistEx( u, 0 )
    endfunction
    //===========================================

    function Init_MemHackUnitNormalAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "vtable" ), pGameDLL + 0x943A94 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Redraw" ), pGameDLL + 0x285350 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Silence" ), pGameDLL + 0x0773A0 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Pause" ), pGameDLL + 0x077420 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Stun" ), pGameDLL + 0x270420 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Unstun" ), pGameDLL + 0x283650 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "SetReplaceableTexture" ), pGameDLL + 0x4D3DE0 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "GetHeroNeededXP" ), pGameDLL + 0x208270 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "UpdateInfoBar" ), pGameDLL + 0x333370 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "MorphToTypeId" ), pGameDLL + 0x2A2A40 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "UpdateHeroBar" ), pGameDLL + 0x270970 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "ApplyUpgrades" ), pGameDLL + 0x2B3FC0 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "UnapplyUpgrades" ), pGameDLL + 0x2B3FF0 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "RefreshPortraitOnSelect" ), pGameDLL + 0x270930 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "RefreshInforBarOnSelect" ), pGameDLL + 0x270940 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "vtable" ), pGameDLL + 0x931934 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Redraw" ), pGameDLL + 0x284830 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Silence" ), pGameDLL + 0x076770 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Pause" ), pGameDLL + 0x0767F0 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Stun" ), pGameDLL + 0x2A6440 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Unstun" ), pGameDLL + 0x282B30 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "SetReplaceableTexture" ), pGameDLL + 0x4D32E0 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "GetHeroNeededXP" ), pGameDLL + 0x26EB50 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "UpdateInfoBar" ), pGameDLL + 0x332830 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "MorphToTypeId" ), pGameDLL + 0x2A1F20 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "UpdateHeroBar" ), pGameDLL + 0x26FE50 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "ApplyUpgrades" ), pGameDLL + 0x2B34A0 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "UnapplyUpgrades" ), pGameDLL + 0x2B34D0 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "RefreshPortraitOnSelect" ), pGameDLL + 0x26FE10 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "RefreshInforBarOnSelect" ), pGameDLL + 0x26FE20 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "vtable" ), pGameDLL + 0xA4A704 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Redraw" ), pGameDLL + 0x67FB00 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Silence" ), pGameDLL + 0x471C40 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Pause" ), pGameDLL + 0x46F180 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Stun" ), pGameDLL + 0x66B600 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Unstun" ), pGameDLL + 0x65AE60 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "SetReplaceableTexture" ), pGameDLL + 0x186F40 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "GetHeroNeededXP" ), pGameDLL + 0x668050 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "UpdateInfoBar" ), pGameDLL + 0x3598C0 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "MorphToTypeId" ), pGameDLL + 0x653220 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "UpdateHeroBar" ), pGameDLL + 0x67FA80 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "ApplyUpgrades" ), pGameDLL + 0x6AA8E0 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "UnapplyUpgrades" ), pGameDLL + 0x6AD4E0 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "RefreshPortraitOnSelect" ), pGameDLL + 0x676610 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "RefreshInforBarOnSelect" ), pGameDLL + 0x676600 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "vtable" ), pGameDLL + 0xB77EB0 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Redraw" ), pGameDLL + 0x69D240 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Silence" ), pGameDLL + 0x48F380 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Pause" ), pGameDLL + 0x48C8C0 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Stun" ), pGameDLL + 0x688D30 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Unstun" ), pGameDLL + 0x678590 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "SetReplaceableTexture" ), pGameDLL + 0x1A4C60 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "GetHeroNeededXP" ), pGameDLL + 0x685780 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "UpdateInfoBar" ), pGameDLL + 0x377060 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "MorphToTypeId" ), pGameDLL + 0x670950 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "UpdateHeroBar" ), pGameDLL + 0x69D1C0 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "ApplyUpgrades" ), pGameDLL + 0x6C8020 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "UnapplyUpgrades" ), pGameDLL + 0x6CAC20 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "RefreshPortraitOnSelect" ), pGameDLL + 0x693D40 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "RefreshInforBarOnSelect" ), pGameDLL + 0x693D30 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "vtable" ), pGameDLL + 0xB68914 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Redraw" ), pGameDLL + 0x6D13F0 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Silence" ), pGameDLL + 0x4C3490 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Pause" ), pGameDLL + 0x4C09D0 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Stun" ), pGameDLL + 0x6BCEC0 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "Unstun" ), pGameDLL + 0x6AC6C0 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "SetReplaceableTexture" ), pGameDLL + 0x1D74F0 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "GetHeroNeededXP" ), pGameDLL + 0x6B9910 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "UpdateInfoBar" ), pGameDLL + 0x3AB170 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "MorphToTypeId" ), pGameDLL + 0x6A4A80 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "UpdateHeroBar" ), pGameDLL + 0x6D1370 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "ApplyUpgrades" ), pGameDLL + 0x6FC1D0 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "UnapplyUpgrades" ), pGameDLL + 0x6FEDD0 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "RefreshPortraitOnSelect" ), pGameDLL + 0x6C7F00 )
                call SaveInteger( MemHackTable, StringHash( "CUnit" ), StringHash( "RefreshInforBarOnSelect" ), pGameDLL + 0x6C7EF0 )
            endif
        endif
    endfunction
endlibrary

library MemoryHackGroupAPI
    function GetAddressGroupUnitCount takes integer pObj returns integer
        if pObj > 0 then
            return ReadRealMemory( pObj + 0x34 )
        endif
        
        return 0
    endfunction

    function GetAddressGroupAddressUnitByIndex takes integer pObj, integer index returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CGroup" ), StringHash( "GetUnitByIndex" ) )

        if addr != 0 and pObj != 0 then
            return this_call_2( addr, pObj + 0x24, index )
        endif

        return 0
    endfunction

    function GetGroupUnitCount takes group g returns integer
        return GetAddressGroupUnitCount( ConvertHandle( g ) )
    endfunction
    
    function GetUnitFromGroupByIndex takes group g, integer index returns unit
        local integer pObj = GetAddressGroupAddressUnitByIndex( ConvertHandle( g ), index )

        if pObj != 0 then
            set pObj = ObjectToHandleId( pObj )

            if pObj != 0 then
                return I2U( pObj )
            endif
        endif

        return null
    endfunction
    
    function GetRandomUnitFromGroup takes group g returns unit
        local integer pObj  = ConvertHandle( g )
        local integer count = 0
        
        if pObj != 0 then
            set count = GetAddressGroupUnitCount( pObj )

            if count != 0 then
                set pObj  = GetAddressGroupAddressUnitByIndex( pObj, GetRandomInt( 0, count - 1 ) )

                if pObj != 0 then
                    set pObj = ObjectToHandleId( pObj )
                    
                    if pObj != 0 then
                        return I2U( pObj )
                    endif
                endif
            endif
        endif

        return null
    endfunction
    
    function ForEach takes group g returns unit
        local integer iterator = LoadInteger( MemHackTable, StringHash( "CGroup" ), StringHash( "Iterator" ) )
        local integer pObj = GetAddressGroupAddressUnitByIndex( ConvertHandle( g ), iterator )

         if pObj != 0 then
            call SaveInteger( MemHackTable, StringHash( "CGroup" ), StringHash( "Iterator" ), iterator + 1 )
            set pObj = ObjectToHandleId( pObj )

            if pObj != 0 then
                return I2U( pObj )
            endif
        else
            call SaveInteger( MemHackTable, StringHash( "CGroup" ), StringHash( "Iterator" ), 0 )
        endif

        return null
    endfunction

    function Init_MemHackGroupAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CGroup" ), StringHash( "GetUnitByIndex" ), pGameDLL + 0x422560 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CGroup" ), StringHash( "GetUnitByIndex" ), pGameDLL + 0x421A20 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CGroup" ), StringHash( "GetUnitByIndex" ), pGameDLL + 0x272910 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CGroup" ), StringHash( "GetUnitByIndex" ), pGameDLL + 0x290570 )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CGroup" ), StringHash( "GetUnitByIndex" ), pGameDLL + 0x230AA0 )
            endif

            call SaveInteger( MemHackTable, StringHash( "CGroup" ), StringHash( "Iterator" ), 0 )
        endif
    endfunction
endlibrary

library MemoryHackMouseAPI
    function GetCMouseEvent takes nothing returns integer
        return LoadInteger( MemHackTable, StringHash( "CMouse" ), StringHash( "Event" ) )
    endfunction

    function GetCursorX takes nothing returns integer
        local integer pMouse = GetCursorPosStruct( )
        
        if pMouse != 0 then
            return ReadRealMemory( pMouse + 0x0 )
        endif

        return 0
    endfunction

    function GetCursorY takes nothing returns integer
        local integer pMouse = GetCursorPosStruct( )
        
        if pMouse != 0 then
            return ReadRealMemory( pMouse + 0x4 )
        endif

        return 0
    endfunction
    
    function GetCursorRelativeAxis takes nothing returns integer
        local integer window = LoadInteger( MemHackTable, StringHash( "GameWindowAPI" ), StringHash( "Window" ) )
        local integer pMouse = 0

        if window != 0 then
            set pMouse = GetCursorPosStruct( )

            if pMouse != 0 then
                if ScreenToClient( window, pMouse ) > 0 then
                    return pMouse
                endif
            endif
        endif

        return 0
    endfunction

    function GetCursorXRelative takes nothing returns integer
        local integer pMouse = GetCursorRelativeAxis( )

        if pMouse != 0 then
            return ReadRealMemory( pMouse + 0x0 )
        endif

        return 0
    endfunction

    function GetCursorYRelative takes nothing returns integer
        local integer pMouse = GetCursorRelativeAxis( )

        if pMouse != 0 then
            return ReadRealMemory( pMouse + 0x4 )
        endif

        return 0
    endfunction

    function GetMouseWorldEnv takes nothing returns integer
        local integer addr = LoadInteger( MemHackTable, StringHash( "CMouse" ), StringHash( "CGameUIObject" ) )

        if addr != 0 then
            set addr = ReadRealMemory( addr )

            if addr != 0 then
                set addr = ReadRealMemory( addr + 0x3BC )

                if addr != 0 then
                    return addr + 0x310
                endif
            endif
        endif

        return 0
    endfunction

    function GetMouseWorldAxis takes integer offset returns real
        local integer addr = GetMouseWorldEnv( )

        if addr != 0 then
            return ReadRealFloat( GetMouseWorldEnv( ) + offset )
        endif

        return 0.
    endfunction

    function GetMouseWorldX takes nothing returns real
        return GetMouseWorldAxis( 0x0 )
    endfunction

    function GetMouseWorldY takes nothing returns real
        return GetMouseWorldAxis( 0x4 )
    endfunction

    function GetMouseWorldZ takes nothing returns real
        return GetMouseWorldAxis( 0x8 )
    endfunction
    
    function Init_MemHackMouseAPI takes nothing returns nothing
        if PatchVersion != "" then
            if PatchVersion == "1.24e" then
                call SaveInteger( MemHackTable, StringHash( "CMouse" ), StringHash( "CGameUIObject" ), pGameDLL + 0xACBDD8 )
                call SaveInteger( MemHackTable, StringHash( "CMouse" ), StringHash( "Event" ),         pGameDLL + 0xAB0454 )
        elseif PatchVersion == "1.26a" then
                call SaveInteger( MemHackTable, StringHash( "CMouse" ), StringHash( "CGameUIObject" ), pGameDLL + 0xAB4F80 )
                call SaveInteger( MemHackTable, StringHash( "CMouse" ), StringHash( "Event" ),         pGameDLL + 0xA9A434 )
        elseif PatchVersion == "1.27a" then
                call SaveInteger( MemHackTable, StringHash( "CMouse" ), StringHash( "CGameUIObject" ), pGameDLL + 0xBE6350 )
                call SaveInteger( MemHackTable, StringHash( "CMouse" ), StringHash( "Event" ),         pGameDLL + 0xB66308 )
        elseif PatchVersion == "1.27b" then
                call SaveInteger( MemHackTable, StringHash( "CMouse" ), StringHash( "CGameUIObject" ), pGameDLL + 0xD6A8B8 )
                call SaveInteger( MemHackTable, StringHash( "CMouse" ), StringHash( "Event" ),         pGameDLL + 0xCE3A8C )
        elseif PatchVersion == "1.28f" then
                call SaveInteger( MemHackTable, StringHash( "CMouse" ), StringHash( "CGameUIObject" ), pGameDLL + 0xD326F0 )
                call SaveInteger( MemHackTable, StringHash( "CMouse" ), StringHash( "Event" ),         pGameDLL + 0xCB1AD4 )
            endif
        endif
    endfunction
endlibrary

library HeroProperName126 requires APIMemory, APIMemoryGameData, APIMemoryHStormDLL, APIMemoryAllCalls, APIBasicUtils
    // Проверено для Game.dll 1.26.0.6401. Исходные строки и массив не меняем.
    globals
        private constant string TAG = "HeroProperName126"
        private constant integer EXTRA = 64
        private hashtable types = InitHashtable()
        private hashtable heroes = InitHashtable()
        private constant integer UI = 1
        private constant integer ORIGINAL = 2
        private constant integer SIZE = 3
        private constant integer VECTOR = 4
        private constant integer USED = 5
        private constant integer LIMIT = 6
        private constant integer TYPE_ID = 1
        private constant integer ABILITY = 2
        private constant integer SAVED = 3
        private constant integer INDEX = 4
        private constant integer BUFFER = 5
    endglobals

    private function ByteAt takes integer p returns integer
        local integer base = p / 4 * 4
        return GetByteFromInteger(ReadRealMemory(base), 4 - (p - base))
    endfunction

    private function CopyName takes string s returns integer
        local integer n = StringLength(s)
        local integer src = GetStringAddress(s)
        local integer dst
        local integer j = 0
        if n < 1 or n > 96 or src <= 0 or ByteAt(src+n) != 0 then
            return 0
        endif
        set dst = StormAllocateMemory(n+1, TAG, 0, 0)
        if dst <= 0 then
            return 0
        endif
        // Последняя итерация записывает проверенный ноль. Никаких SubString по одному байту.
        loop
            exitwhen j > n
            if CopyMemory(dst+j, src+j, 1) != dst+j or ByteAt(dst+j) != ByteAt(src+j) then
                call StormFreeMemory(dst, TAG, 0, 0)
                return 0
            endif
            set j = j + 1
        endloop
        return dst
    endfunction

    private function ValidTable takes integer id, integer uiAddr returns boolean
        return uiAddr != 0 and uiAddr == LoadInteger(types,id,UI) and ReadRealMemory(uiAddr+0xF8) == LoadInteger(types,id,VECTOR) and ReadRealMemory(uiAddr+0xF4) == LoadInteger(types,id,LIMIT)
    endfunction

    private function MakeTable takes integer id, integer uiAddr returns boolean
        local integer n = ReadRealMemory(uiAddr+0xF4)
        local integer old = ReadRealMemory(uiAddr+0xF8)
        local integer vec
        if HaveSavedInteger(types,id,UI) then
            return ValidTable(id,uiAddr)
        endif
        if n < 1 or n > 4096 or old <= 0 then
            return false
        endif
        set vec = StormAllocateMemory(4*(n+EXTRA), TAG, 0, 0)
        if vec <= 0 then
            return false
        endif
        if CopyMemory(vec,old,4*n) != vec then
            call StormFreeMemory(vec,TAG,0,0)
            return false
        endif
        call SaveInteger(types,id,UI,uiAddr)
        call SaveInteger(types,id,ORIGINAL,old)
        call SaveInteger(types,id,SIZE,n)
        call SaveInteger(types,id,VECTOR,vec)
        call SaveInteger(types,id,LIMIT,n)
        call WriteRealMemory(uiAddr+0xF8,vec)
        return ValidTable(id,uiAddr)
    endfunction

    function HasHeroName126 takes unit u returns boolean
        return HaveSavedInteger(heroes,GetHandleId(u),TYPE_ID)
    endfunction

    function ResetHeroName126 takes unit u returns boolean
        local integer h = GetHandleId(u)
        local integer id = LoadInteger(heroes,h,TYPE_ID)
        local integer uiAddr
        local integer vec
        local integer a
        local integer ix
        local integer restored
        local integer remaining
        local integer buf
        if id == 0 then
            return true
        endif
        set uiAddr = GetWidgetUIDefById(id)
        if not ValidTable(id,uiAddr) then
            return false
        endif
        set vec = LoadInteger(types,id,VECTOR)
        set ix = LoadInteger(heroes,h,INDEX)
        set buf = LoadInteger(heroes,h,BUFFER)
        if ReadRealMemory(vec+4*ix) != buf then
            return false
        endif
        // Удалённый юнит нельзя разыменовывать. Его запись всё ещё принадлежит нам.
        if GetUnitTypeId(u) != 0 then
            set a = ConvertHandle(u)
            if a <= 0 then
                return false
            endif
            set a = ReadRealMemory(a+0x1F0)
            if a != 0 and a == LoadInteger(heroes,h,ABILITY) and ReadRealMemory(a+0xE8) == 65536+ix then
                set restored = LoadInteger(heroes,h,SAVED)
                call WriteRealMemory(a+0xE8,restored)
                if ReadRealMemory(a+0xE8) != restored then
                    return false
                endif
            endif
        endif
        set remaining = LoadInteger(types,id,USED)-1
        if remaining == 0 then
            call WriteRealMemory(uiAddr+0xF4,LoadInteger(types,id,SIZE))
            call WriteRealMemory(uiAddr+0xF8,LoadInteger(types,id,ORIGINAL))
            if ReadRealMemory(uiAddr+0xF8) != LoadInteger(types,id,ORIGINAL) then
                return false
            endif
            call StormFreeMemory(vec,TAG,0,0)
            call FlushChildHashtable(types,id)
        else
            call WriteRealMemory(vec+4*ix,0)
            call SaveInteger(types,id,USED,remaining)
        endif
        call StormFreeMemory(buf,TAG,0,0)
        call FlushChildHashtable(heroes,h)
        return true
    endfunction

    function SetHeroName126 takes unit u, integer unitAddr, string s returns boolean
        local integer h = GetHandleId(u)
        local integer id = GetUnitTypeId(u)
        local integer uiAddr
        local integer a
        local integer vec
        local integer ix
        local integer n
        local integer limit
        local integer buf
        local integer old
        local integer saved
        if PatchVersion != "1.26a" or iGameVersion != 0x4F6E60 or unitAddr <= 0 or not IsUnitType(u,UNIT_TYPE_HERO) or IsUnitIllusion(u) then
            return false
        endif
        set a = ReadRealMemory(unitAddr+0x1F0)
        if a <= 0 or ReadRealMemory(a+0x30) != unitAddr or ReadRealMemory(unitAddr+0x30) != id then
            return false
        endif
        set uiAddr = GetWidgetUIDefById(id)
        if uiAddr <= 0 then
            return false
        endif
        set saved = ReadRealMemory(a+0xE8)
        if HasHeroName126(u) then
            set ix = LoadInteger(heroes,h,INDEX)
            set old = LoadInteger(heroes,h,BUFFER)
            if id != LoadInteger(heroes,h,TYPE_ID) or a != LoadInteger(heroes,h,ABILITY) or saved != 65536+ix or not ValidTable(id,uiAddr) then
                return false
            endif
            set vec = LoadInteger(types,id,VECTOR)
            if ReadRealMemory(vec+4*ix) != old then
                return false
            endif
            set buf = CopyName(s)
            if buf <= 0 then
                return false
            endif
            call WriteRealMemory(vec+4*ix,buf)
            if ReadRealMemory(vec+4*ix) != buf or GetHeroProperName(u) != s then
                call WriteRealMemory(vec+4*ix,old)
                call StormFreeMemory(buf,TAG,0,0)
                return false
            endif
            call SaveInteger(heroes,h,BUFFER,buf)
            call StormFreeMemory(old,TAG,0,0)
            return true
        endif
        set buf = CopyName(s)
        if buf <= 0 then
            return false
        endif
        if not MakeTable(id,uiAddr) then
            call StormFreeMemory(buf,TAG,0,0)
            return false
        endif
        set vec = LoadInteger(types,id,VECTOR)
        set n = LoadInteger(types,id,SIZE)
        set limit = LoadInteger(types,id,LIMIT)
        set ix = n
        loop
            exitwhen ix >= limit or ReadRealMemory(vec+4*ix) == 0
            set ix = ix+1
        endloop
        if ix >= n+EXTRA then
            call StormFreeMemory(buf,TAG,0,0)
            return false
        endif
        call WriteRealMemory(vec+4*ix,buf)
        if ix == limit then
            call WriteRealMemory(uiAddr+0xF4,limit+1)
            call SaveInteger(types,id,LIMIT,limit+1)
        endif
        call SaveInteger(heroes,h,TYPE_ID,id)
        call SaveInteger(heroes,h,ABILITY,a)
        call SaveInteger(heroes,h,SAVED,saved)
        call SaveInteger(heroes,h,INDEX,ix)
        call SaveInteger(heroes,h,BUFFER,buf)
        call SaveInteger(types,id,USED,LoadInteger(types,id,USED)+1)
        // Младшее слово — индекс. Старшее 1 исключает суффикс повторного имени.
        call WriteRealMemory(a+0xE8,65536+ix)
        if ReadRealMemory(a+0xE8) != 65536+ix or GetHeroProperName(u) != s then
            call ResetHeroName126(u)
            return false
        endif
        return true
    endfunction
endlibrary

library UnitRenameCommand initializer Init requires HeroProperName126, APIMemoryFrameData, MemoryHackCSimpleFontAPI
    // Только одиночная карта. Имя относится к экземпляру, а панель у всех общая.
    globals
        private constant integer MAX_BYTES = 96
        private constant real PERIOD = 0.25
        private hashtable indexes = null
        private group selection = null
        private unit picked = null
        private timer refresh = null
        private timer pending = null
        private string shown = null
        private unit array owners
        private string array names
        private integer count = 0
        private integer cursor = 0
        private texttag label = null
    endglobals

    private function SingleSelection takes player p returns unit
        call GroupClear(selection)
        call GroupEnumUnitsSelected(selection, p, null)
        set picked = FirstOfGroup(selection)
        if picked != null then
            call GroupRemoveUnit(selection, picked)
            if FirstOfGroup(selection) != null then
                set picked = null
            endif
        endif
        call GroupClear(selection)
        return picked
    endfunction

    private function NameFrame takes nothing returns integer
        local integer frame
        if PatchVersion != "1.26a" then
            return 0
        endif
        set frame = GetCSimpleFontByName("SimpleNameValue", 0)
        if frame > 0 and GetFrameTypeName(frame) == "CSimpleFontString" then
            return frame
        endif
        return 0
    endfunction

    private function OriginalName takes unit u returns string
        local string s
        if IsUnitType(u, UNIT_TYPE_HERO) then
            set s = GetHeroProperName(u)
            if s != null and s != "" then
                return s
            endif
        endif
        return GetUnitName(u)
    endfunction

    private function IndexOf takes unit u returns integer
        local integer k
        if u == null or indexes == null then
            return 0
        endif
        set k = LoadInteger(indexes, 0, GetHandleId(u))
        if k > 0 and owners[k] == u then
            return k
        endif
        return 0
    endfunction

    function GetUnitDisplayNameMemHack takes unit u returns string
        local integer k = IndexOf(u)
        if u == null or GetUnitTypeId(u) == 0 then
            return ""
        endif
        if k > 0 then
            return names[k]
        endif
        return OriginalName(u)
    endfunction

    private function Drop takes integer k returns nothing
        if HasHeroName126(owners[k]) and not ResetHeroName126(owners[k]) then
            return
        endif
        call RemoveSavedInteger(indexes, 0, GetHandleId(owners[k]))
        if k != count then
            set owners[k] = owners[count]
            set names[k] = names[count]
            call SaveInteger(indexes, 0, GetHandleId(owners[k]), k)
        endif
        set owners[count] = null
        set names[count] = null
        set count = count - 1
        if count == 0 then
            call PauseTimer(refresh)
        endif
    endfunction

    private function HideLabel takes nothing returns nothing
        if label != null then
            call DestroyTextTag(label)
            set label = null
        endif
    endfunction

    private function Draw takes nothing returns nothing
        local unit u = SingleSelection(GetLocalPlayer())
        local integer k = IndexOf(u)
        local integer frame
        set picked = null
        if u == null or GetUnitTypeId(u) == 0 or not IsUnitSelected(u,GetLocalPlayer()) then
            call HideLabel()
        elseif k == 0 then
            call HideLabel()
            // Если интерфейс сохранил прежний заголовок, снимаем только свой текст.
            if shown != null then
                set frame = NameFrame()
                if frame != 0 and GetCSimpleFontTextByName("SimpleNameValue",0) == shown then
                    call SetCSimpleFontText(frame,OriginalName(u))
                endif
                set shown = null
            endif
        else
            set frame = NameFrame()
            if frame != 0 then
                call HideLabel()
                if GetCSimpleFontTextByName("SimpleNameValue",0) != names[k] then
                    call SetCSimpleFontText(frame,names[k])
                endif
                set shown = names[k]
            else
                if label == null then
                    set label = CreateTextTag()
                endif
                if label != null then
                    call SetTextTagText(label, names[k], 0.023)
                    call SetTextTagPosUnit(label, u, 60.)
                endif
            endif
        endif
        set u = null
    endfunction

    private function SelectionChanged takes nothing returns nothing
        // Один отложенный вызов после всей серии deselect/select, без записи из фонового таймера.
        if count > 0 or shown != null then
            call TimerStart(pending,0.04,false,function Draw)
        endif
    endfunction

    private function Tick takes nothing returns nothing
        // За один такт проверяем одного юнита. Погибший герой сохраняет имя.
        if count > 0 then
            set cursor = cursor + 1
            if cursor > count then
                set cursor = 1
            endif
            if GetUnitTypeId(owners[cursor]) == 0 then
                call Drop(cursor)
            endif
        endif
        if label != null then
            call Draw()
        endif
    endfunction

    function ResetUnitNameMemHack takes unit u returns nothing
        local integer k = IndexOf(u)
        if k == 0 then
            return
        endif
        call Drop(k)
        call Draw()
    endfunction

    function SetUnitNameMemHack takes unit u, string newName returns boolean
        local integer unitAddr
        local integer k
        if u == null or GetUnitTypeId(u) == 0 or indexes == null then
            return false
        endif
        if newName == null or newName == "" or StringLength(newName) > MAX_BYTES then
            return false
        endif
        if PatchVersion == "1.26a" then
            set unitAddr = ConvertHandle(u)
            if unitAddr == 0 then
                return false
            endif
        endif
        set k = IndexOf(u)
        if k == 0 and count >= 8190 then
            return false
        endif
        if PatchVersion == "1.26a" and IsUnitType(u, UNIT_TYPE_HERO) then
            if not SetHeroName126(u,unitAddr,newName) then
                return false
            endif
        endif
        if k == 0 then
            set count = count + 1
            set k = count
            set owners[k] = u
            call SaveInteger(indexes, 0, GetHandleId(u), k)
            if count == 1 then
                call TimerStart(refresh, PERIOD, true, function Tick)
            endif
        endif
        // Указатель на память JASS в CUnit не передаётся.
        set names[k] = newName
        call Draw()
        return true
    endfunction

    private function Init takes nothing returns nothing
        local trigger changed = CreateTrigger()
        set indexes = InitHashtable()
        set selection = CreateGroup()
        set refresh = CreateTimer()
        set pending = CreateTimer()
        call TriggerRegisterPlayerUnitEvent(changed,GetLocalPlayer(),EVENT_PLAYER_UNIT_SELECTED,null)
        call TriggerRegisterPlayerUnitEvent(changed,GetLocalPlayer(),EVENT_PLAYER_UNIT_DESELECTED,null)
        call TriggerAddAction(changed,function SelectionChanged)
        set changed = null
    endfunction
endlibrary
