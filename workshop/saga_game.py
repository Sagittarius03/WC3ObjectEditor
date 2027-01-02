"""Playable objectives for the Six Oars chapters. Output is classic editable JASS."""
from workshop.saga_land import world,NAMES,HAVENS,LAYOUT
from workshop.saga_story import STORY
from workshop.saga_cast import CLANS,SUPPORT

def orders(n,chapter):
    pts=world(n)
    # The first defence is scripted to its timer. Other chapters have different patrols.
    a,b=pts[1]
    x,y=pts[0] if n in (0,2,5,11) else pts[2]
    chapter.ai_start_ms=145000+4000*n
    chapter.steps=[
        dict(action='recruit',squad='Чёрный парус',player=7,unit='z212',count=2 if n<7 else 3,x=a,y=b),
        dict(action='attack' if n in (5,11) else 'patrol',squad='Чёрный парус',x=x,y=y)]
    for k in range([0,1,0,2,1,1,0,1,3,0,2,4][n]):
        a,b=pts[1+k%2]
        x,y=pts[0] if n in (5,10,11) else pts[3]
        chapter.waves.append(list(map(str,[35000+k*37000,7,['z195','or13','z212'][k%3],2,a,b,'attack',x,y])))

def function(name,body):
    return f'function {name} takes nothing returns nothing\n{body}\nendfunction\n'

def quest(n,h,positions,closing_ms,book=STORY):
    pts=world(n)
    title,chief,objective=book[n][:3]
    hero=h['Грида']
    ox,oy=pts[0]
    def near(x,y,dist=410,u=hero):
        return f'IsUnitInRangeXY({u}, {x}.0, {y}.0, {dist}.0)'
    def ping(i):
        x,y=pts[i]
        return f'call PingMinimapEx({x}.0, {y}.0, 5., 255, 192, 65, false)'
    def text(line,sec=7):
        return f'call DisplayTimedTextToPlayer(Player(0),0.,0.,{sec}., "{line}")'
    def spawn(code,owner,x,y,a,b):
        return f'''call IssuePointOrder(CreateUnit(Player({owner}), '{code}', {x}.0, {y}.0, 270.), "attack", {a}.0, {b}.0)'''
    def raid(i,count):
        x,y=pts[i]
        return '\n'.join(f'''call IssuePointOrder(CreateUnit(Player(6), '{["or13","z212","z212","z195"][k%4]}', {x+120*(k%3)-120}.0, {y+675}.0, 270.), "attack", GetUnitX({hero}), GetUnitY({hero}))''' for k in range(count))
    def protect(u,reason):
        return f'''if GetWidgetLife({u}) <= 0.405 then
set sagaDone = true
call CustomDefeatBJ(Player(0), "{reason}")
return
endif'''
    fail=protect(hero,'Погибла Грида. Роды остались без проводника.')
    intro=[]
    update=[]
    hint=[]
    goals=[]
    def when(condition,*actions):
        return '\n'.join([f'if {condition} then',*actions,'endif'])
    def goal(label,condition,*actions,site=None,requires="true",field=False):
        i=len(goals)+1
        goals.append(label)
        available=f'not sagaFree[{i}] and ({requires})'
        if site is not None:hint.append(when(available,ping(site)))
        update.append(when(available+' and ('+condition+')',
            f'set sagaFree[{i}] = true','set sagaStep = sagaStep + 1',
            f'call QuestItemSetCompleted(sagaItem[{i}],true)',text('|cff94efaeГотово · '+label+'|r',5),
            *actions,*(['call ExecuteFunc("SagaField")'] if field else [])))
    def clock(ticks,label):
        return ['set sagaHold = sagaHold + 1',when('ModuloInteger(sagaHold,10)==1',
            f'call DisplayTimedTextToPlayer(Player(0),0.,0.,6.,"{label} · осталось "+I2S({ticks}-sagaHold)+" с")')]
    def home(raw,dx,dy):
        return f"call CreateUnit(Player(0),'{raw}',{ox+dx}.,{oy+dy}.,90.)"
    def dead(u):return f'GetWidgetLife({u}) <= 0.405'
    def move(u,i):
        x,y=pts[i]
        return f'call IssuePointOrder({u},"move",{x}.,{y}.)'
    def auto_follow(who):
        return when(f'not IsUnitInRange({who},{hero},325.) and ModuloInteger(sagaTime,2)==1',
                    f'call IssuePointOrder({who},"move",GetUnitX({hero}),GetUnitY({hero}))')
    def resource(name):return 'GetPlayerState(Player(0),PLAYER_STATE_RESOURCE_'+name+')'
    build_ids=['or07','or05','z056','z039','or10']
    def buildings(raw,count):
        return f"sagaBuilt[{build_ids.index(raw)}] >= {count}"
    register=function('SagaBuild', chr(10).join(when(f"GetUnitTypeId(GetConstructedStructure())=='{raw}'",
        f'set sagaBuilt[{i}]=sagaBuilt[{i}]+1') for i,raw in enumerate(build_ids)))
    if n in (0,2,5,10,11):
        gold,lumber={0:(630,175),2:(640,220),5:(890,230),10:(700,170),11:(750,260)}[n]
        intro.extend([f'call SetPlayerState(Player(0),PLAYER_STATE_RESOURCE_GOLD,{gold})',
                      f'call SetPlayerState(Player(0),PLAYER_STATE_RESOURCE_LUMBER,{lumber})',
                      text('Зодчие умеют строить, добывать золото и рубить лес. Новых зодчих можно нанять в стане.',20)])
        fail+='\n'+protect(h['camp'],'Разрушен стан первопроходцев.')
    if n>=7:
        for value,raw,label in [(1,'z094','Из лазарета пришли лекари.'),(2,'or15','Стрелки вернули долг за хлеб.')]:
            intro.append(when(f'udg_Aid == {value}',home(raw,-448,235),home(raw,-565,235),text(label,12)))
    if n==0:
        goal('Построить два тёплых полога',buildings('or07',2),field=True)
        goal('Закончить Двор щитов',buildings('or05',1))
        goal('Обучить трёх ополченцев','sagaTrained >= 3',text('Смена готова. Дозор возвращается с севера.'))
        update.append(when('sagaStep == 3',*clock(24,'До возвращения дозора'),
                           when('sagaHold==2',spawn('z195',6,ox+60,oy+1650,ox,oy),spawn('z195',6,ox+280,oy+1740,ox,oy))))
        goal('Дождаться дозора','sagaHold >= 24',spawn('or15',0,ox,oy+890,ox,oy))
    elif n==1:
        ir,son=h[chief],h['son']
        fail+='\n'+protect(ir,'Ирса погибла на переправе.')
        hint.append(when('not sagaFree[1]',ping(1)))
        update.extend([auto_follow(ir),when(near(*pts[1])+' and not sagaFree[10] and not sagaFree[1]',
            'set sagaFree[10] = true',text('Свежие следы ведут на запад. Проверьте вторую стоянку.'),ping(2))])
        goal('Найти Тора',near(*pts[2],520)+' and '+near(*pts[2],890,ir),f'call PauseUnit({son},false)',ping(3),site=2,field=True)
        update.append(when('sagaFree[1]',auto_follow(son)))
        goal('Дойти втроём до переправы',' and '.join(near(*pts[3],680,u) for u in [hero,ir,son]),site=3,requires='sagaFree[1]')
    elif n==2:
        fail+='\n'+protect(h['hold'],'Разрушен камень сердец.')
        update.extend(clock(120,'До конца эвакуации'))
        for i,place in enumerate(['запад','север','восток'],1):
            x,y=pts[i]
            update.append(when(f'sagaTime == {i*35-22}',ping(i),text('Набег · '+place),
                *(spawn(['or13','z212','z195'][k%3],6,x+100*k-220,y,ox-640,oy-256) for k in range(i+2))))
        goal('Удержать западный склон','sagaTime>=40',field=True)
        goal('Пережить северный набег','sagaTime>=80')
        goal('Сохранить камень до конца эвакуации','sagaTime>=120')
    elif n==3:
        goal('Забрать ключи надзирателя',dead(h['keeper']),ping(2),ping(3),field=True,site=1)
        for i,label in [(2,'Освободить охотника'),(3,'Освободить кузнеца')]:
            u=h[i]
            goal(label,near(*pts[i]),f'call PauseUnit({u},false)',f'call SetUnitOwner({u},Player(0),true)',
                 f'call SetUnitInvulnerable({u},false)',site=i,requires='sagaFree[1]')
    elif n==4:
        for i in range(1,5):
            if i in (2,3):
                update.append(when(f'sagaStep < {i-1} and not sagaFree[{i+10}] and '+near(*pts[i]),
                    f'set sagaFree[{i+10}]=true',raid(i,3),text('Нарушен порядок сигналов. С берега выслали дозор.')))
            goal(NAMES[n][i],near(*pts[i]),*([ping(i+1)] if i<4 else []),site=i,requires=f'sagaStep=={i-1}',field=i==3)
    elif n==5:
        goal('Завершить лесопилку',buildings('z056',1),field=True)
        goal('Построить две корабельные мастерские',buildings('z039',2))
        goal('Сдать 450 древесины на мачты',resource('LUMBER')+' >= 450',
             'call SetPlayerState(Player(0), PLAYER_STATE_RESOURCE_LUMBER,'+resource('LUMBER')+'-450)',requires='sagaStep==2')
        update.append(when('ModuloInteger(sagaTime,65)==42',raid(1,3),text('От северной опушки идут грабители!')))
    elif n==6:
        goal('Уничтожить стражу хлебного склада',' and '.join(dead(h['watch',i]) for i in range(5)),
             ping(1),ping(3),site=2,field=True)
        update.append(when('sagaFree[1] and udg_Aid==0',when(near(*pts[1],550),'set udg_Aid = 1',text('Первыми получат хлеб раненые.')),
                           when(near(*pts[3],550),'set udg_Aid = 2',text('Первыми получат хлеб часовые.'))))
        hint.append(when('sagaFree[1]',ping(1),ping(3)))
        goal('Отвести сани на запад или восток','udg_Aid != 0',requires='sagaFree[1]')
    elif n in (7,9,11):
        if n==11:
            intro.append(f"call ShowUnit({h['Вейд']},false)")
            fail+='\n'+protect(h['hold'],'Последняя верфь сгорела.')
        for i in [1,2]:
            goal(NAMES[n][i],dead(h[i]),when('sagaStep==1' if n!=9 else 'sagaStep==2','call ExecuteFunc("SagaField")'),site=i)
        if n==7:
            smith=h['smith']
            fail+='\n'+protect(smith,'Кузнец погиб. Некому снять цепи.')
            goal('Забрать кузнеца из мастерской',near(*pts[3],600),f'call SetUnitInvulnerable({smith},false)',
                 ping(0),raid(2,3),site=3,requires='sagaStep==2')
            update.append(when('sagaFree[3] and ModuloInteger(sagaTime,3)==0',move(smith,0)))
            goal('Прикрыть кузнеца до выхода',near(ox,oy,540,smith),site=0,requires='sagaFree[3]')
        elif n==9:
            light=h['light']
            fail+='\n'+protect(light,'Маяк погас. Корабли разбились о рифы.')
            goal('Зажечь огонь на причале',near(*pts[4],615),f'call SetUnitInvulnerable({light},false)',site=4,requires='sagaStep==2')
            x,y=pts[4]
            update.append(when('sagaFree[3]',*clock(45,'Оборона маяка'),
                when('ModuloInteger(sagaHold,16)==1',*(spawn('z212',6,x+110*k,y-1300,x+250,y) for k in range(4)))))
            goal('Продержаться 45 секунд','sagaHold >= 45')
        else:
            goal('Победить Вейда',dead(h['boss']),ping(4),site=3,requires='sagaFree[1] and sagaFree[2]')
            goal('Дойти до сходней',near(*pts[4],550),site=4,requires='sagaFree[3]')
    elif n==8:
        sleds=[h['sled',j] for j in range(3)]
        lost=' or '.join('('+dead(a)+' and '+dead(b)+')' for a,b in zip(sleds,sleds[1:]+sleds[:1]))
        fail+='\n'+when(lost,'set sagaDone = true','call CustomDefeatBJ(Player(0),"Потеряны две упряжки.")','return')
        for i in range(1,4):
            for u in sleds:
                update.append(when(f'sagaStep=={i-1} and GetWidgetLife({u})>0.405',
                   f'if IsUnitInRange({u},{hero},990.) then',move(u,i),'else',f'call IssueImmediateOrder({u},"stop")','endif'))
            present=[f'(GetWidgetLife({u})>0.405 and {near(*pts[i],580,u)})' for u in sleds]
            pairs=' or '.join(f'({a} and {b})' for a,b in zip(present,present[1:]+present[:1]))
            goal(NAMES[n][i]+' · две упряжки',pairs,site=i,requires=f'sagaStep=={i-1}',field=i==2)
    elif n==10:
        for label,condition,actions,i in [
                ('Обучить четырёх ополченцев','sagaTrained>=4',[],None),
                ('Поставить две башни',buildings('or10',2),[],None),
                ('Передать 300 золота восточному лагерю',near(*pts[3],535)+' and '+resource('GOLD')+' >= 300',
                 ['call SetPlayerState(Player(0),PLAYER_STATE_RESOURCE_GOLD,'+resource('GOLD')+'-300)'],3)]:
            goal(label,condition,*actions,when('sagaStep==1','call ExecuteFunc("SagaField")'),site=i)
    target=len(goals)
    if not target:raise ValueError(n)

    # A personal objective carries forward through the campaign cache.
    if n<5:
        a,b=(v*128 for v in HAVENS[n])
        intro.extend(['set sagaMemory = CreateQuest()',
            'call QuestSetTitle(sagaMemory,"Память берега")',
            'call QuestSetDescription(sagaMemory,"У зелёного огня остались семьи без лодок. Подведите Гриду к могилам. Каждый спасённый род даст бойца в последней битве.")',
            'call QuestSetIconPath(sagaMemory,"ReplaceableTextures\\\\CommandButtons\\\\BTNRune.blp")',
            'call QuestSetRequired(sagaMemory,false)','call QuestSetEnabled(sagaMemory,true)',
            'call QuestSetDiscovered(sagaMemory,true)'])
        update.append(f"""if not sagaRescued then
if ModuloInteger(sagaTime,32)==7 then
call PingMinimapEx({a}.,{b}.,5.,90,255,142,false)
{text("Память берега · зелёная метка. Выживших можно забрать до конца главы.",5)}
endif
if {near(a,b,440)} then
set sagaRescued = true
set udg_Oars = udg_Oars + 1
call QuestSetCompleted(sagaMemory,true)
call CreateUnit(Player(0),'{SUPPORT[n+1]}',{a+90}.,{b}.,90.)
{text("На весле вырезано ещё одно имя. Спасённые придут к последнему бою.")}
endif
endif""")
    elif n==11:
        for j in range(1,6):
            intro.append(f"""if udg_Oars >= {j} then
call CreateUnit(Player(0),'{SUPPORT[j]}',{ox+j*145-480}.,{oy-703}.,90.)
endif""")
        intro.append('call DisplayTimedTextToPlayer(Player(0),0.,0.,10.,"Воины с берега · "+I2S(udg_Oars))')
        update.append(f"""if ModuloInteger(sagaTime,14) == 0 and GetWidgetLife({h['boss']}) > 0.405 then
if IsUnitInRange({hero},{h['boss']},650.) then
call IssueTargetOrder({h['boss']},"hex",{hero})
else
call IssuePointOrder({h['boss']},"serpentward",GetUnitX({h['boss']}),GetUnitY({h['boss']})-190.)
endif
endif""")
    for j in range(1,min(5,n)+1):
        escort=h['escort',j]
        update.append(f"""if ModuloInteger(sagaTime,6)==1 and GetWidgetLife({escort}) > 0.405 and not IsUnitInRange({escort},{hero},610.) then
call IssuePointOrder({escort},"attack",GetUnitX({hero}),GetUnitY({hero}))
endif""")
    # First completion transitions from combat to the closing scene exactly once.
    finished=[]
    for name,(x,y) in positions.items():
        u=h[name]
        if name!='Грида':
            finished.append(f'if GetWidgetLife({u}) <= 0.405 then\ncall ReviveHero({u},{x}.,{y}.,false)\nendif')
        finished.extend([f'call SetUnitInvulnerable({u},true)',f'call SetUnitPathing({u},false)',
                         f'call SetUnitPosition({u},{x}.,{y}.)',f'call PauseUnit({u},false)'])
    # Independent timer handles a stalled scene. Normal completion and Esc use
    # the same guarded exit. Never leave the army paused at the victory screen.
    gameover=function('SagaVictory','\n'.join([
        'if sagaWon then','return','endif','set sagaWon = true',
        'call PauseTimer(sagaExit)','call DestroyTimer(sagaExit)','set sagaExit = null',
        'call EndCinematicScene()','call ForceCinematicSubtitles(false)',
        'call CinematicModeBJ(false,GetPlayersAll())','call ResetToGameCamera(0.1)',
        'call PauseAllUnitsBJ(false)',
        f'call SetUnitInvulnerable({hero},false)',f'call SetUnitPathing({hero},true)',
        'call EnableUserControl(true)','call EnableUserUI(true)',
        'call CustomVictoryBJ(Player(0), false, false)' if n<11 else 'call CustomVictoryBJ(Player(0), true, false)']))
    gameover+=function('SagaSail','\n'.join([
        'set sagaExit = CreateTimer()',
        f'call TimerStart(sagaExit, {closing_ms/1000+10:.3f}, false, function SagaVictory)',
        'call QuestSetCompleted(sagaQuest,true)','call PauseAllUnitsBJ(true)',
        'call CinematicModeBJ(true,GetPlayersAll())',*finished,'call TriggerSleepAction(0.6)','call Farewell()',
        'call TriggerSleepAction(1.2)','call SagaVictory()']))
    field=function('SagaField',"""set sagaSpeaking = true
call InField()
set sagaSpeaking = false""")
    trained=function('SagaRecruit',"""if GetUnitTypeId(GetTrainedUnit()) == 'z093' then
set sagaTrained=sagaTrained+1
call DisplayTimedTextToPlayer(Player(0),0.,0.,4.,"Обучено ополченцев · "+I2S(sagaTrained))
endif""")
    tick=function('SagaTick','\n'.join(['if sagaDone then\nreturn\nendif',fail,'set sagaTime = sagaTime + 1',*update,
         'if ModuloInteger(sagaTime,24) == 1 then',*hint,'endif',
         f'''if sagaStep >= {target} and not sagaSpeaking then
set sagaDone = true
call DisableTrigger(GetTriggeringTrigger())
call SagaSail()
endif''']))
    sub=[]
    for i,label in enumerate(goals,1):
        sub.extend([f'set sagaItem[{i}] = QuestCreateItem(sagaQuest)',f'call QuestItemSetDescription(sagaItem[{i}],"{label}")'])
    begin=function('SagaBegin','\n'.join(['local trigger watch = CreateTrigger()','local trigger train = CreateTrigger()','local trigger building = CreateTrigger()',
        'call TriggerRegisterPlayerUnitEvent(building,Player(0),EVENT_PLAYER_UNIT_CONSTRUCT_FINISH,null)',
        'call TriggerAddAction(building,function SagaBuild)','set building = null',
        'call TriggerRegisterPlayerUnitEvent(train,Player(0),EVENT_PLAYER_UNIT_TRAIN_FINISH,null)',
        'call TriggerAddAction(train,function SagaRecruit)','set train = null',
        'call CinematicModeBJ(true,GetPlayersAll())','call Opening()','call CinematicModeBJ(false,GetPlayersAll())',
        'call ResetToGameCamera(0.3)',f'call PanCameraToTimed({ox}.,{oy}.,0.35)',
        f'call SelectUnitSingle({hero})',f'call SetWidgetLife({hero},GetUnitState({hero},UNIT_STATE_MAX_LIFE))',
        'set sagaQuest = CreateQuest()',f'call QuestSetTitle(sagaQuest,"{title}")',
        f'call QuestSetDescription(sagaQuest,"{objective}|n|nПоражение при гибели Гриды.")',
        'call QuestSetIconPath(sagaQuest,"ReplaceableTextures\\\\CommandButtons\\\\BTNScroll.blp")',
        'call QuestSetRequired(sagaQuest,true)','call QuestSetDiscovered(sagaQuest,true)','call QuestSetEnabled(sagaQuest,true)',*sub,
        text('|cffffce76'+title+'|r|n'+objective,18),*intro,
        'call TriggerRegisterTimerEvent(watch,1.,true)','call TriggerAddAction(watch,function SagaTick)','set watch = null']))
    triggers=function('InitTrig_SixOars','''local trigger echo = CreateTrigger()
set gg_trg_SixOars = CreateTrigger()
call TriggerRegisterAnyUnitEventBJ(echo, EVENT_PLAYER_UNIT_DEATH)
call TriggerAddAction(echo, function RunerotEcho)
call TriggerRegisterTimerEvent(gg_trg_SixOars, 1., false)
call TriggerAddAction(gg_trg_SixOars, function SagaBegin)
set echo = null''')
    return register+gameover+field+trained+tick+begin+triggers

STATE="""trigger gg_trg_SixOars = null
quest sagaQuest = null
quest sagaMemory = null
boolean sagaRescued = false
integer udg_Oars = 0
integer udg_Aid = 0
integer sagaTrained = 0
integer array sagaBuilt
boolean sagaSpeaking = false
questitem array sagaItem
timer sagaExit = null
boolean sagaWon = false
boolean sagaDone = false
boolean array sagaFree
integer sagaTime = 0
integer sagaHold = 0
integer sagaStep = 0"""

