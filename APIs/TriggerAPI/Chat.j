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
    call DisplayTimedTextToPlayer(p,0,0,14,"|cffDBE6EF"+s+"|r")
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
    private string array roomName
    private integer array room
    private integer array radiusBonus
    private string array tongue
    private boolean array bubblesOff
    private string pinned=""
    private integer array speechLang
    private string array draftGroup
    private texttag array bubble
    private integer array bubbleUntil
    private hashtable bio=InitHashtable()
    private string array previousGroup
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
    return IsSpeech(mode) or mode=="room" or mode=="faction" or mode=="nation" or mode=="allies" or mode=="global" or mode=="ooc" or mode=="gm"
endfunction

private function Caption takes string mode returns string
    if mode=="room" then
        return "|cff91E5DEКанал|r"
    elseif mode=="faction" then
        return "|cffC1DFA7Фракция|r"
    elseif mode=="nation" then
        return "|cffF0BE77Государство|r"
    elseif mode=="me" then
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
    local integer j
    local integer first
    if serial[i]==0 then
        call Hint(p,"В истории пока нет реплик.")
        return
    endif
    set n=IMaxBJ(IMaxBJ(1,serial[i]-29),IMinBJ(n,serial[i]))
    set cursor[i]=n
    set first=IMaxBJ(IMaxBJ(1,serial[i]-29),n-4)
    loop
        exitwhen first>n
        set k=LogKey(i,first)
        set j=0
        loop
            exitwhen not HaveSavedString(journal,k,j)
            call RPText(p,"|cff91A8BB(История)|r "+LoadStr(journal,k,j))
            set j=j+1
        endloop
        set first=first+1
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

private function GroupName takes integer i,string mode returns string
    local integer k=GetHandleId(speaker[i])
    if mode=="room" and room[i]>0 then
        return roomName[room[i]]
    elseif RPAlive(speaker[i]) and GetOwningPlayer(speaker[i])==Player(i) then
        if mode=="nation" and HaveSavedString(bio,k,15) then
            return LoadStr(bio,k,15)
        elseif mode=="faction" and HaveSavedString(bio,k,4) then
            return LoadStr(bio,k,4)
        endif
    endif
    return ""
endfunction

private function Understand takes integer i,integer j returns boolean
    return i==j or speechLang[i]==0 or (RPAlive(speaker[j]) and GetOwningPlayer(speaker[j])==Player(j) and LoadBoolean(bio,GetHandleId(speaker[j]),30+speechLang[i]))
endfunction

private function Gibberish takes integer lang returns string
    if lang==1 then
        return "Ael tharis ven alora…"
    elseif lang==2 then
        return "Khaz duran barak…"
    endif
    return "Lok gar mok tar…"
endfunction

private function VisibleTo takes integer i,integer j,string mode,unit u,real radius returns boolean
    if i==j then
        return true
    endif
    if not Online(j) or ignored[j*12+i] or LoadBoolean(filters,j,StringHash(mode)) then
        return false
    endif
    if mode=="room" then
        return room[i]>0 and room[j]==room[i]
    elseif mode=="faction" or mode=="nation" then
        return GroupName(j,mode)==draftGroup[i]
    elseif mode=="pm" then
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
    if not Understand(i,listener) then
        set output=header+"|cffA1B4C9"+Gibberish(speechLang[i])+"|r"
        call SaveStr(journal,k,0,output)
        call DisplayTimedTextToPlayer(Player(listener),0,0,duration[listener],output)
        return
    endif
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

private function RollLine takes player p,string result returns nothing
    local integer i=GetPlayerId(p)
    local integer j=0
    local integer k
    local string line
    local string label=GetPlayerName(p)
    if RPAlive(speaker[i]) and GetOwningPlayer(speaker[i])==p then
        set label=ActorName(speaker[i])+" ("+label+")"
    endif
    loop
        exitwhen j==12
        if VisibleTo(i,j,"global",null,0.) then
            set line="|cffA7D8ECБросок|r  |cffEBC990"+label+"|r  |cffDBE6EF"+result+"|r"
            if timestamps[j] then
                set line="|cff91A8BB["+TwoDigits(elapsed/60)+":"+TwoDigits(ModuloInteger(elapsed,60))+"]|r "+line
            endif
            set serial[j]=serial[j]+1
            set k=LogKey(j,serial[j])
            call FlushChildHashtable(journal,k)
            call SaveStr(journal,k,0,line)
            call DisplayTimedTextToPlayer(Player(j),0,0,duration[j],line)
        endif
        set j=j+1
    endloop
endfunction

private function RollDice takes player p,string args returns nothing
    local integer d=IMaxBJ(0,find(args,"d"))
    local integer n=S2I(SubString(args,0,d))
    local integer sides=S2I(SubString(args,d+1,StringLength(args)))
    local integer total=0
    local integer r
    local string s=""
    if d<1 or args!=I2S(n)+"d"+I2S(sides) or n<1 or n>20 or sides<2 or sides>1000 then
        call RPText(p,"/dice 2d6 • до 20 кубиков, от 2 до 1000 граней")
        return
    endif
    loop
        exitwhen n==0
        set r=GetRandomInt(1,sides)
        set total=total+r
        set s=s+" "+I2S(r)
        set n=n-1
    endloop
    call RollLine(p,args+" •"+s+" = |cffFFDA85"+I2S(total)+"|r")
endfunction

private function Roll takes player p,string args returns nothing
    local integer low=0
    local integer high=12
    if find(args,"d")>=0 then
        call RollDice(p,args)
        return
    elseif StringLength(args)>0 then
        set low=1
        set high=S2I(GetWord(args))
        if GetArgs(args)!="" then
            set low=high
            set high=S2I(GetArgs(args))
            if args!=I2S(low)+" "+I2S(high) then
                set high=0
            endif
        elseif args!=I2S(high) then
            set high=0
        endif
        if low<0 or high<1 or high<low or high>1000000 then
            call Hint(p,"-roll • -roll 100 • -roll 5 20 • -roll 2d6")
            return
        endif
    endif
    call RollLine(p,"["+I2S(low)+"–"+I2S(high)+"]  |cffFFDA85"+I2S(GetRandomInt(low,high))+"|r")
endfunction

private function ShowBubble takes integer i,unit u,real radius returns nothing
    local integer j=GetPlayerId(GetLocalPlayer())
    local string s=fragment[i*32]
    if bubble[i]!=null then
        call DestroyTextTag(bubble[i])
    endif
    set bubble[i]=CreateTextTag()
    set bubbleUntil[i]=elapsed+5
    if bubble[i]!=null then
        call SetTextTagPosUnit(bubble[i],u,68)
        call SetTextTagVelocity(bubble[i],0,.018)
        if not Understand(i,j) then
            set s=Gibberish(speechLang[i])
        elseif pieces[i]>1 then
            set s=s+"…"
        endif
        call SetTextTagText(bubble[i],BodyColor(i,pending[i])+s+"|r",.020)
        call SetTextTagVisibility(bubble[i],j<12 and not bubblesOff[j] and VisibleTo(i,j,pending[i],u,radius) and IsUnitVisible(u,GetLocalPlayer()))
    endif
endfunction

private function Publish takes player p returns nothing
    local integer i=GetPlayerId(p)
    local integer j=0
    local string mode=pending[i]
    local unit u=subject[i]
    local real radius=1200.
    local string name=GetPlayerName(p)
    local string tint="EBC990"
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
    set speechLang[i]=0
    if mode=="room" or mode=="faction" or mode=="nation" then
        if StringLength(draftGroup[i])==0 or draftGroup[i]!=GroupName(i,mode) then
            call Hint(p,"Нет доступа к группе. Проверьте роль и канал. Для отмены — -cancel.")
            set u=null
            return
        endif
        set name=draftGroup[i]+" • "+name
    endif
    if IsSpeech(mode) then
        if not RPAlive(u) or GetOwningPlayer(u)!=p then
            call Hint(p,"Персонаж недоступен. Назначьте другого через -actor и введите -send.")
            set u=null
            return
        endif
        set speaker[i]=u
        set name=ActorName(u)
        if HaveSavedString(bio,GetHandleId(u),16) then
            set tint=LoadStr(bio,GetHandleId(u),16)
        endif
        set speechLang[i]=LoadInteger(bio,GetHandleId(u),17)
        if speechLang[i]>0 then
            set name=tongue[speechLang[i]]+" • "+name
        endif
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
    if IsSpeech(mode) then
        set radius=RMaxBJ(100,radius+radiusBonus[i])
        call ShowBubble(i,u,radius)
    endif
    set header=Caption(mode)+"  |cff"+tint+name+"|r |cff8194A8·|r "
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
    set previousGroup[i]=draftGroup[i]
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
    set draftGroup[i]=GroupName(i,mode)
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
        call RPText(p,"|cff86DCCDЧат|r\n|cffEBC990-chat global / allies / say / me / do / try / whisper / shout / ooc / room / faction / nation / off|r\n|cffDBE6EF-actor назначает персонажа. + продолжает текст, ++ оставляет плюс.\n-pm 2 текст  ·  -reply текст  ·  -gm текст\n-draft  ·  -undo  ·  -send  ·  -cancel  ·  -repeat\n-history [номер]  ·  -older  ·  -newer  ·  -clear  ·  -roll 2d6\n-ink #A8E6CF  ·  -timestamp  ·  -duration 18  ·  -help filters|r")
        call Hint(p,"Адресатов определяет карта. Маскировка не защищает переписку в сети и повторах.")
    elseif cmd=="help" and args=="filters" then
        call Hint(p,"-ignore 2 / -unignore 2 • -filter ooc переключает канал, -filter reset снимает фильтры каналов.\n-mute 2 / -unmute 2 — только ведущий. -clear history удаляет историю.\n-timestamp — время партии. -duration 3–60 — секунды показа реплик.")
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
            call Hint(p,"-chat global / allies / say / me / do / try / whisper / shout / ooc / room / faction / nation / off")
        endif
    elseif cmd=="ink" then
        call SetInk(p,args)
    elseif cmd=="history" then
        set n=IMaxBJ(1,S2I(args))
        call Browse(p,serial[i]-n+1)
    elseif cmd=="older" then
        if cursor[i]==0 then
            call Browse(p,serial[i])
        elseif cursor[i]-5<IMaxBJ(1,serial[i]-29) then
            call Hint(p,"Это начало истории.")
        else
            call Browse(p,cursor[i]-5)
        endif
    elseif cmd=="newer" then
        call Browse(p,cursor[i]+5)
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
            set draftGroup[i]=previousGroup[i]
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

// The host map governs private membership. Pass zero to leave a room.
function TAChatSetRoom takes player p,integer id,string label returns boolean
    local integer i=GetPlayerId(p)
    if i>=12 or id<0 or id>12 or (id!=0 and (StringLength(label)==0 or StringLength(label)>48 or find(label,"|")>=0)) then
        return false
    endif
    set room[i]=id
    if id!=0 then
        set roomName[id]=label
    elseif channel[i]=="room" then
        set channel[i]="off"
    endif
    return true
endfunction

function TAChatSetAffiliation takes unit u,string faction,string nation returns boolean
    if u==null or find(faction,"|")>=0 or find(nation,"|")>=0 or StringLength(faction)>48 or StringLength(nation)>48 then
        return false
    endif
    call SaveStr(bio,GetHandleId(u),4,faction)
    call SaveStr(bio,GetHandleId(u),15,nation)
    return true
endfunction

function TAChatSetNameColor takes unit u,string rgb returns boolean
    local integer i=0
    if u==null then
        return false
    endif
    if rgb=="" then
        call RemoveSavedString(bio,GetHandleId(u),16)
        return true
    endif
    if SubString(rgb,0,1)=="#" then
        set rgb=SubString(rgb,1,StringLength(rgb))
    endif
    set rgb=StringCase(rgb,true)
    if StringLength(rgb)!=6 then
        return false
    endif
    loop
        exitwhen i==6
        if find("0123456789ABCDEF",SubString(rgb,i,i+1))<0 then
            return false
        endif
        set i=i+1
    endloop
    call SaveStr(bio,GetHandleId(u),16,rgb)
    return true
endfunction

function TAChatSetLanguage takes unit u,integer lang,boolean known,boolean speak returns boolean
    local integer k=GetHandleId(u)
    if u==null or lang<0 or lang>3 or (speak and not known) then
        return false
    endif
    if lang>0 then
        call SaveBoolean(bio,k,30+lang,known)
    endif
    if speak then
        call SaveInteger(bio,k,17,lang)
    elseif not known and LoadInteger(bio,k,17)==lang then
        call SaveInteger(bio,k,17,0)
    endif
    return true
endfunction

function TAChatSetSpeech takes player p,integer bonus,boolean overhead returns nothing
    set radiusBonus[GetPlayerId(p)]=IMaxBJ(-250,IMinBJ(2400,bonus))
    set bubblesOff[GetPlayerId(p)]=not overhead
endfunction

function TAChatPin takes string msg returns boolean
    if StringLength(msg)>180 or find(msg,"|")>=0 then
        return false
    endif
    set pinned=msg
    if msg!="" then
        call DisplayTimedTextToForce(bj_FORCE_ALL_PLAYERS,18,"|cffFFCE69Объявление • |r"+msg)
    endif
    return true
endfunction

private function ForgetActor takes unit u returns nothing
    call FlushChildHashtable(bio,GetHandleId(u))
endfunction
hook RemoveUnit ForgetActor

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
    if RPMuted[i] and (IsChannel(cmd) or cmd=="pm" or cmd=="reply" or cmd=="roll" or cmd=="dice") then
        call Hint(p,"Ведущий запретил отправку сообщений.")
    elseif cmd=="pinned" then
        if pinned!="" then
            call RPText(p,"|cffFFCE69Объявление • |r"+pinned)
        else
            call Hint(p,"Нет закреплённого объявления.")
        endif
    elseif cmd=="pin" and p==moderator and not RPMuted[i] then
        if args=="-" then
            set args=""
        endif
        if not TAChatPin(args) then
            call Hint(p,"Введите до 180 байт без цветовых кодов.")
        endif
    elseif cmd=="roll" then
        call Roll(p,args)
    elseif cmd=="dice" then
        call RollDice(p,args)
    elseif cmd=="actor" then
        call SelectActor(p)
    elseif IsChannel(cmd) then
        call StartText(p,cmd,speaker[i],args)
    else
        call ChatControl(p,cmd,args)
    endif
endfunction

private function Tick takes nothing returns nothing
    local integer i=0
    set elapsed=elapsed+1
    loop
        exitwhen i>=12
        if bubble[i]!=null and elapsed>=bubbleUntil[i] then
            call DestroyTextTag(bubble[i])
            set bubble[i]=null
        endif
        set i=i+1
    endloop
endfunction

private function Setup takes nothing returns nothing
    local integer i=0
    set tongue[0]="Общий"
    set tongue[1]="Эльфийский"
    set tongue[2]="Гномий"
    set tongue[3]="Орочий"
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
