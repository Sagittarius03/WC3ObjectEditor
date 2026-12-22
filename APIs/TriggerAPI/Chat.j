// TriggerAPI Chat for Warcraft III 1.26a. Compile with JassHelper.
// Standalone. Do not install alongside a second chat controller.
// Use synchronized triggers for all API calls. See APIs/README.md.
// Ordinary text is global by default, even when the native input says Allies.
// Interface masking is cosmetic and does not make network traffic private.
library TriggerAPIChat initializer Setup requires optional TriggerAPIMultiplayer

private function RPAlive takes unit u returns boolean
    return u!=null and GetUnitTypeId(u)!=0 and GetWidgetLife(u)>.405 and not IsUnitType(u,UNIT_TYPE_DEAD)
endfunction

private function ActorName takes unit u returns string
    static if LIBRARY_TriggerAPIMultiplayer then
        return TAUnitName(u)
    else
        return GetUnitName(u)
    endif
endfunction

private function RPText takes player p,string s returns nothing
    call DisplayTimedTextToPlayer(p,0,0,14,s)
endfunction

private function find takes string s,string token returns integer
    local integer i=0
    local integer width=StringLength(token)
    loop
        exitwhen i+width>StringLength(s)
        if SubString(s,i,i+width)==token then
            return i
        endif
        set i=i+1
    endloop
    return -1
endfunction

private function GetWord takes string s returns string
    local integer i=find(s," ")
    if i<0 then
        return s
    endif
    return SubString(s,0,i)
endfunction

private function GetArgs takes string s returns string
    local integer i=find(s," ")
    if i<0 then
        return ""
    endif
    return SubString(s,i+1,StringLength(s))
endfunction

// One draft per player. Keep the original fragments intact to avoid splitting
// UTF-8 sequences or building strings larger than the classic client's limit.
globals
    private string array channel
    private string array ink
    private string array pending
    private unit array subject
    private string array fragment
    private integer array pieces
    private integer array used
    private string array previous
    private string array previousMode
    private integer array previousCount
    private hashtable journal=InitHashtable()
    private integer array serial
    private integer array cursor
    private integer array recipient
    private integer array previousRecipient
    private integer array correspondent
    private integer array duration
    private boolean array timestamps
    private boolean array ignored
    private hashtable filters=InitHashtable()
    private integer elapsed=0
    private player moderator=null
    private unit array speaker
    private trigger listenerTrigger=null
    private boolean array RPMuted
endglobals

private function Hint takes player p,string body returns nothing
    call RPText(p,"|cff86DCCDЧат|r |cff8194A8·|r |cffDBE6EF"+body+"|r")
endfunction

private function IsSpeech takes string mode returns boolean
    return mode=="say" or mode=="me" or mode=="do" or mode=="try" or mode=="whisper" or mode=="shout"
endfunction

private function IsChannel takes string mode returns boolean
    return IsSpeech(mode) or mode=="allies" or mode=="global" or mode=="ooc" or mode=="gm"
endfunction

private function Caption takes string mode returns string
    if mode=="me" then
        return "|cffD8AAFAДействие|r"
    elseif mode=="do" then
        return "|cff8FDFCAСцена|r"
    elseif mode=="try" then
        return "|cffE8BC86Попытка|r"
    elseif mode=="whisper" then
        return "|cffA4B4DCШёпот|r"
    elseif mode=="shout" then
        return "|cffFF997CКрик|r"
    elseif mode=="global" then
        return "|cff83C9FFМир|r"
    elseif mode=="ooc" then
        return "|cffABBDCDВне роли|r"
    elseif mode=="gm" then
        return "|cffFFCE69Ведущий|r"
    elseif mode=="off" then
        return "|cffABBACAТолько команды|r"
    elseif mode=="allies" then
        return "|cff7BE0CCСоюзники|r"
    elseif mode=="pm" then
        return "|cffD2AAF7Личное|r"
    endif
    return "|cff97DCACРечь|r"
endfunction

private function BodyColor takes integer i,string mode returns string
    if mode=="gm" then
        return "|cffFFE2A6"
    elseif ink[i]!="" then
        return "|cff"+ink[i]
    elseif mode=="pm" then
        return "|cffEAD3FF"
    elseif mode=="allies" then
        return "|cffC5EFE5"
    elseif mode=="whisper" or mode=="ooc" then
        return "|cffBECCE1"
    elseif mode=="me" or mode=="try" then
        return "|cffE3CCF4"
    elseif mode=="do" then
        return "|cffB8EAD8"
    elseif mode=="shout" then
        return "|cffFFCCAC"
    elseif mode=="global" then
        return "|cffC5E4FA"
    endif
    return "|cffF2E8D3"
endfunction

private function SetInk takes player p,string hexValue returns nothing
    local integer i=GetPlayerId(p)
    local integer j=0
    if hexValue=="reset" then
        set ink[i]=""
        call Hint(p,"Восстановлены цвета каналов.")
        return
    endif
    if SubString(hexValue,0,1)=="#" then
        set hexValue=SubString(hexValue,1,StringLength(hexValue))
    endif
    set hexValue=StringCase(hexValue,true)
    loop
        exitwhen j==6 or find("0123456789ABCDEF",SubString(hexValue,j,j+1))<0
        set j=j+1
    endloop
    if StringLength(hexValue)!=6 or j!=6 then
        call Hint(p,"-ink #A8E6CF  •  -ink reset")
        return
    endif
    set ink[i]=hexValue
    call RPText(p,"|cff86DCCDЦвет реплик|r  |cff"+hexValue+"#"+hexValue+"  Пример текста|r")
endfunction

private function ResetDraft takes integer i returns nothing
    set pending[i]=""
    set pieces[i]=0
    set used[i]=0
    set subject[i]=null
endfunction

private function RPBusy takes integer i returns boolean
    return pending[i]!=""
endfunction

private function LogKey takes integer i,integer n returns integer
    return i*30+ModuloInteger(n,30)
endfunction

private function Browse takes player p,integer n returns nothing
    local integer i=GetPlayerId(p)
    local integer k
    local integer j=0
    if serial[i]==0 then
        call Hint(p,"В истории пока нет реплик.")
        return
    endif
    set n=IMaxBJ(IMaxBJ(1,serial[i]-29),IMinBJ(n,serial[i]))
    set cursor[i]=n
    set k=LogKey(i,n)
    call RPText(p,"|cff86DCCDИстория|r |cffB7C8DA"+I2S(serial[i]-n+1)+" / "+I2S(IMinBJ(30,serial[i]))+"   -older  ·  -newer|r")
    loop
        exitwhen not HaveSavedString(journal,k,j)
        call RPText(p,LoadStr(journal,k,j))
        set j=j+1
    endloop
endfunction

private function ChatSlot takes string token returns integer
    local integer n=S2I(token)
    if n<1 or n>12 or I2S(n)!=token then
        return -1
    endif
    return n-1
endfunction

private function Online takes integer i returns boolean
    return i>=0 and i<12 and GetPlayerController(Player(i))==MAP_CONTROL_USER and GetPlayerSlotState(Player(i))==PLAYER_SLOT_STATE_PLAYING
endfunction

private function TwoDigits takes integer n returns string
    if n<10 then
        return "0"+I2S(n)
    endif
    return I2S(n)
endfunction

private function VisibleTo takes integer i,integer j,string mode,unit u,real radius returns boolean
    if i==j then
        return true
    endif
    if not Online(j) or ignored[j*12+i] or LoadBoolean(filters,j,StringHash(mode)) then
        return false
    endif
    if mode=="pm" then
        return recipient[i]==j
    elseif mode=="allies" then
        return IsPlayerAlly(Player(i),Player(j)) and IsPlayerAlly(Player(j),Player(i))
    elseif IsSpeech(mode) then
        return RPAlive(speaker[j]) and GetOwningPlayer(speaker[j])==Player(j) and IsUnitInRange(u,speaker[j],radius)
    endif
    return true
endfunction

// A single short message is one display call. Long messages wrap only between
// submitted fragments, with one header, one roll and one history entry.
private function Deliver takes integer i,integer listener,string header,string suffix returns nothing
    local integer k
    local integer j=0
    local integer line=0
    local string color=BodyColor(i,pending[i])
    local string body=""
    local string part
    local string output
    if timestamps[listener] then
        set header="|cff91A8BB["+TwoDigits(elapsed/60)+":"+TwoDigits(ModuloInteger(elapsed,60))+"]|r "+header
    endif
    if pending[i]=="pm" and listener!=i then
        set correspondent[listener]=i+1
    endif
    set serial[listener]=serial[listener]+1
    set k=LogKey(listener,serial[listener])
    call FlushChildHashtable(journal,k)
    loop
        exitwhen j==pieces[i]
        set part=fragment[i*32+j]
        if StringLength(body)+StringLength(part)>460 then
            set output=header+color+body+"|r"
            call SaveStr(journal,k,line,output)
            call DisplayTimedTextToPlayer(Player(listener),0,0,duration[listener],output)
            set header="|cff8499AE   › |r"
            set body=""
            set line=line+1
        endif
        if body!="" then
            set body=body+" "
        endif
        set body=body+part
        set j=j+1
    endloop
    set output=header+color+body+"|r"+suffix
    call SaveStr(journal,k,line,output)
    call DisplayTimedTextToPlayer(Player(listener),0,0,duration[listener],output)
endfunction

private function Publish takes player p returns nothing
    local integer i=GetPlayerId(p)
    local integer j=0
    local string mode=pending[i]
    local unit u=subject[i]
    local real radius=1200.
    local string name=GetPlayerName(p)
    local string result=""
    local string header
    if pieces[i]==0 then
        call Hint(p,"Нет текста для отправки.")
        set u=null
        return
    endif
    if RPMuted[i] then
        call Hint(p,"Ведущий запретил отправку сообщений.")
        set u=null
        return
    endif
    if mode=="pm" and (not Online(recipient[i]) or not VisibleTo(i,recipient[i],mode,null,0)) then
        call Hint(p,"Сообщение не доставлено. Черновик сохранён. -cancel для отмены.")
        set u=null
        return
    endif
    if mode=="gm" and (p!=moderator) then
        call Hint(p,"Объявления доступны действующему ведущему.")
        call ResetDraft(i)
        set u=null
        return
    endif
    if IsSpeech(mode) then
        if not RPAlive(u) or GetOwningPlayer(u)!=p then
            call Hint(p,"Персонаж недоступен. Назначьте другого через -actor и введите -send.")
            set u=null
            return
        endif
        set speaker[i]=u
        set name=ActorName(u)
        if mode=="whisper" then
            set radius=350.
        elseif mode=="shout" then
            set radius=3000.
        elseif mode=="try" then
            if GetRandomInt(0,1)==0 then
                set result="  |cffF29D91[неудача]|r"
            else
                set result="  |cff90D9A1[успех]|r"
            endif
        endif
    endif
    if mode=="pm" then
        set name=name+" → "+GetPlayerName(Player(recipient[i]))
    endif
    set header=Caption(mode)+"  |cffEBC990"+name+"|r |cff8194A8·|r "
    loop
        exitwhen j==12
        if VisibleTo(i,j,mode,u,radius) then
            call Deliver(i,j,header,result)
        endif
        set j=j+1
    endloop
    set previousCount[i]=pieces[i]
    set previousMode[i]=mode
    set previousRecipient[i]=recipient[i]
    set j=0
    loop
        exitwhen j==pieces[i]
        set previous[i*32+j]=fragment[i*32+j]
        set j=j+1
    endloop
    call ResetDraft(i)
    set u=null
endfunction

private function AppendText takes player p,string part returns nothing
    local integer i=GetPlayerId(p)
    local integer n=StringLength(part)
    local integer cap=2000
    local boolean more=false
    loop
        exitwhen n==0 or SubString(part,n-1,n)!=" "
        set n=n-1
    endloop
    if n>0 and SubString(part,n-1,n)=="+" then
        set n=n-1
        set more=n==0 or SubString(part,n-1,n)!="+"
        loop
            exitwhen n==0 or SubString(part,n-1,n)!=" "
            set n=n-1
        endloop
    endif
    set part=SubString(part,0,n)
    if n==0 or find(part,"|")>=0 or n>400 then
        call Hint(p,"Введите текст без символа |cffFFB699вертикальной черты|r. Отмена — -cancel.")
        return
    endif
    if pieces[i]>0 then
        set n=n+1
    endif
    if used[i]+n>cap or pieces[i]>=32 then
        call Hint(p,"Фрагмент не принят. Лимит "+I2S(cap)+" байт и 32 строки. -send или -undo.")
        return
    endif
    set fragment[i*32+pieces[i]]=part
    set used[i]=used[i]+n
    set pieces[i]=pieces[i]+1
    if more then
        call Hint(p,"Черновик "+I2S(used[i])+"/"+I2S(cap)+" байт. Продолжайте без команды. -send • -cancel")
    else
        call Publish(p)
    endif
endfunction

private function StartText takes player p,string mode,unit u,string body returns nothing
    local integer i=GetPlayerId(p)
    if RPBusy(i) then
        call Hint(p,"Завершите ввод или введите -cancel.")
        return
    endif
    if mode=="gm" and (p!=moderator) then
        call Hint(p,"Только ведущий может делать объявления.")
        return
    endif
    if IsSpeech(mode) and (not RPAlive(u) or GetOwningPlayer(u)!=p) then
        call Hint(p,"Выберите своего персонажа и введите -actor.")
        return
    endif
    set pending[i]=mode
    set subject[i]=u
    if body=="" then
        call Hint(p,Caption(mode)+"  Следующая строка — текст. Для отмены отправьте -")
    else
        call AppendText(p,body)
    endif
endfunction

private function RPPlain takes player p,string text returns nothing
    local integer i=GetPlayerId(p)
    if i>=12 then
        return
    endif
    if RPMuted[i] and text!="-" then
        call Hint(p,"Ведущий запретил отправку сообщений.")
    elseif RPBusy(i) then
        if text=="-" then
            call ResetDraft(i)
            call Hint(p,"Черновик удалён.")
        else
            call AppendText(p,text)
        endif
    elseif channel[i]!="off" and text!="-" then
        call StartText(p,channel[i],speaker[i],text)
    elseif text!="-" then
        call Hint(p,"Включены только команды. Для обычных строк выберите -chat global или -chat allies.")
    endif
endfunction

private function PreviewDraft takes player p returns nothing
    local integer i=GetPlayerId(p)
    local integer j=0
    if not RPBusy(i) then
        call Hint(p,"Нет черновика.")
        return
    endif
    call Hint(p,Caption(pending[i])+"  "+I2S(used[i])+" байт • -undo • -send • -cancel")
    loop
        exitwhen j==pieces[i]
        call RPText(p,"|cffB6C8DF"+I2S(j+1)+"  |r|cffEDE3CF"+fragment[i*32+j]+"|r")
        set j=j+1
    endloop
endfunction

private function ChatControl takes player p,string cmd,string args returns boolean
    local integer i=GetPlayerId(p)
    local integer j=0
    local integer n
    if cmd=="help" and args=="chat" then
        call RPText(p,"|cff86DCCDЧат|r|n|cffEBC990-chat global / allies / say / me / do / try / whisper / shout / ooc / off|r|n|cffDBE6EF-actor назначает персонажа. + продолжает текст, ++ оставляет плюс.|n-pm 2 текст  ·  -reply текст  ·  -gm текст|n-draft  ·  -undo  ·  -send  ·  -cancel  ·  -repeat|n-history [номер]  ·  -older  ·  -newer  ·  -clear|n-ink #A8E6CF  ·  -timestamp  ·  -duration 18  ·  -help filters|r")
        call Hint(p,"Адресатов определяет карта. Маскировка не защищает переписку в сети и повторах.")
    elseif cmd=="help" and args=="filters" then
        call Hint(p,"-ignore 2 / -unignore 2 • -filter ooc переключает канал, -filter reset снимает фильтры каналов.|n-mute 2 / -unmute 2 — только ведущий. -clear history удаляет историю.|n-timestamp — время партии. -duration 3–60 — секунды показа реплик.")
    elseif cmd=="pm" or cmd=="reply" then
        if RPBusy(i) then
            call Hint(p,"Завершите ввод или введите -cancel.")
            return true
        endif
        if cmd=="pm" then
            set n=ChatSlot(GetWord(args))
            set args=GetArgs(args)
        else
            set n=correspondent[i]-1
        endif
        if not Online(n) or n==i then
            call Hint(p,"Нет доступного собеседника. Пример: -pm 2 Привет")
        else
            set recipient[i]=n
            call StartText(p,"pm",null,args)
        endif
    elseif cmd=="mute" or cmd=="unmute" or cmd=="ignore" or cmd=="unignore" then
        set n=ChatSlot(args)
        if n<0 or n==i or not Online(n) then
            call Hint(p,"Укажите номер другого игрока от 1 до 12.")
        elseif cmd=="ignore" or cmd=="unignore" then
            set ignored[i*12+n]=cmd=="ignore"
            if ignored[i*12+n] then
                call Hint(p,"Скрыты реплики игрока "+GetPlayerName(Player(n))+".")
            else
                call Hint(p,"Снова видны реплики игрока "+GetPlayerName(Player(n))+".")
            endif
        elseif p!=moderator then
            call Hint(p,"Управление чатом доступно ведущему.")
        else
            set RPMuted[n]=cmd=="mute"
            if RPMuted[n] then
                call Hint(Player(n),"Ведущий запретил отправку сообщений.")
                call Hint(p,"Запрет установлен для "+GetPlayerName(Player(n))+".")
            else
                call Hint(Player(n),"Ведущий разрешил отправку сообщений.")
                call Hint(p,"Запрет снят для "+GetPlayerName(Player(n))+".")
            endif
        endif
    elseif cmd=="filter" then
        if args=="reset" then
            call FlushChildHashtable(filters,i)
            call Hint(p,"Включены все каналы.")
        elseif IsChannel(args) or args=="pm" then
            set n=StringHash(args)
            if LoadBoolean(filters,i,n) then
                call RemoveSavedBoolean(filters,i,n)
                call Hint(p,Caption(args)+"  •  включён")
            else
                call SaveBoolean(filters,i,n,true)
                call Hint(p,Caption(args)+"  •  скрыт")
            endif
        else
            call Hint(p,"-filter global / allies / pm / gm / ooc / say / me / do / try / whisper / shout / reset")
        endif
    elseif cmd=="timestamp" then
        set timestamps[i]=not timestamps[i]
        if timestamps[i] then
            call Hint(p,"Время партии включено.")
        else
            call Hint(p,"Время партии скрыто.")
        endif
    elseif cmd=="duration" then
        set n=S2I(args)
        if n>=3 and n<=60 and args==I2S(n) then
            set duration[i]=n
        endif
        call Hint(p,"Показ реплик • "+I2S(duration[i])+" сек. Допустимо от 3 до 60.")
    elseif cmd=="clear" then
        if args=="history" then
            loop
                exitwhen j==30
                call FlushChildHashtable(journal,i*30+j)
                set j=j+1
            endloop
            set serial[i]=0
            set cursor[i]=0
            set previousCount[i]=0
            set correspondent[i]=0
        endif
        if GetLocalPlayer()==p then
            call ClearTextMessages()
        endif
    elseif cmd=="chat" then
        if args=="" then
            call Hint(p,Caption(channel[i])+"  •  -help chat")
        elseif args=="off" or (IsChannel(args) and args!="gm") then
            set channel[i]=args
            call Hint(p,Caption(args)+"  •  адресатов задаёт -chat, независимо от режима Enter.")
        else
            call Hint(p,"-chat global / allies / say / me / do / try / whisper / shout / ooc / off")
        endif
    elseif cmd=="ink" then
        call SetInk(p,args)
    elseif cmd=="history" then
        set n=IMaxBJ(1,S2I(args))
        call Browse(p,serial[i]-n+1)
    elseif cmd=="older" then
        if cursor[i]==0 then
            set cursor[i]=serial[i]+1
        endif
        call Browse(p,cursor[i]-1)
    elseif cmd=="newer" then
        call Browse(p,cursor[i]+1)
    elseif cmd=="draft" then
        call PreviewDraft(p)
    elseif cmd=="cancel" then
        call ResetDraft(i)
        call Hint(p,"Ввод отменён.")
    elseif cmd=="send" then
        call Publish(p)
    elseif cmd=="undo" then
        if pieces[i]>0 then
            set pieces[i]=pieces[i]-1
            set used[i]=IMaxBJ(0,used[i]-StringLength(fragment[i*32+pieces[i]])-1)
        endif
        call PreviewDraft(p)
    elseif cmd=="repeat" then
        if RPBusy(i) or previousCount[i]==0 then
            call Hint(p,"Нет прошлой реплики или уже идёт ввод.")
        else
            set pending[i]=previousMode[i]
            set recipient[i]=previousRecipient[i]
            set subject[i]=speaker[i]
            set pieces[i]=previousCount[i]
            set used[i]=pieces[i]-1
            loop
                exitwhen j==pieces[i]
                set fragment[i*32+j]=previous[i*32+j]
                set used[i]=used[i]+StringLength(fragment[i*32+j])
                set j=j+1
            endloop
            call PreviewDraft(p)
        endif
    else
        return false
    endif
    return true
endfunction

// No moderator is assigned until the map explicitly grants this role.
function TAChatSetModerator takes player p returns nothing
    set moderator=p
    if p!=null then
        set RPMuted[GetPlayerId(p)]=false
    endif
endfunction

function TAChatSetMuted takes player p,boolean state returns nothing
    set RPMuted[GetPlayerId(p)]=state
endfunction

function TAChatSetActor takes player p,unit u returns boolean
    local integer i=GetPlayerId(p)
    if u!=null and (not RPAlive(u) or GetOwningPlayer(u)!=p) then
        return false
    endif
    set speaker[i]=u
    if IsSpeech(pending[i]) and (not RPAlive(subject[i]) or GetOwningPlayer(subject[i])!=p) then
        set subject[i]=u
    endif
    return true
endfunction

function TAChatSetChannel takes player p,string mode returns boolean
    if mode!="off" and (not IsChannel(mode) or mode=="gm") then
        return false
    endif
    set channel[GetPlayerId(p)]=mode
    return true
endfunction

function TAChatSetEnabled takes boolean enabled returns nothing
    if enabled then
        call EnableTrigger(listenerTrigger)
    else
        call DisableTrigger(listenerTrigger)
    endif
endfunction

private function SelectActor takes player p returns nothing
    local group g=GetUnitsSelectedAll(p)
    local unit u=FirstOfGroup(g)
    if u!=null then
        call GroupRemoveUnit(g,u)
    endif
    if u!=null and FirstOfGroup(g)==null and TAChatSetActor(p,u) then
        call Hint(p,"Роль • "+ActorName(u))
    else
        call Hint(p,"Выберите одного своего живого юнита.")
    endif
    call DestroyGroup(g)
    set g=null
    set u=null
endfunction

private function Receive takes nothing returns nothing
    local player p=GetTriggerPlayer()
    local integer i=GetPlayerId(p)
    local string text=GetEventPlayerChatString()
    local string prefix=SubString(text,0,1)
    local string cmd
    local string args
    if (prefix!="-" and prefix!="/") or text=="-" then
        call RPPlain(p,text)
        return
    endif
    set text=SubString(text,1,StringLength(text))
    set cmd=GetWord(text)
    set args=GetArgs(text)
    if RPMuted[i] and (IsChannel(cmd) or cmd=="pm" or cmd=="reply") then
        call Hint(p,"Ведущий запретил отправку сообщений.")
    elseif cmd=="actor" then
        call SelectActor(p)
    elseif IsChannel(cmd) then
        call StartText(p,cmd,speaker[i],args)
    else
        call ChatControl(p,cmd,args)
    endif
endfunction

private function Tick takes nothing returns nothing
    set elapsed=elapsed+1
endfunction

private function Setup takes nothing returns nothing
    local integer i=0
    set listenerTrigger=CreateTrigger()
    loop
        exitwhen i==12
        set duration[i]=18
        set channel[i]="global"
        set ink[i]=""
        call ResetDraft(i)
        call TriggerRegisterPlayerChatEvent(listenerTrigger,Player(i),"",false)
        set i=i+1
    endloop
    call TriggerAddAction(listenerTrigger,function Receive)
    call TimerStart(CreateTimer(),1,true,function Tick)
endfunction

endlibrary
