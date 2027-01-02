"""Six clans in the object editor; camera blocking and timed performances."""
from dataclasses import asdict
from struct import pack
from core.db_to_map import _write_object_block
from core.map_to_db import parse_object_file, WtsResolver
from core.scene_map import Camera, append_camera
from core.scene_timeline import Key, montage
from core.voice_map import scene_action
from core.terrain import Placements
from workshop.saga_story import CAST, STORY
from workshop.saga_land import world, HAVENS, LAYOUT

CLANS=['Люди Рун','Врайкулы','Тауриены','Мамонусы','Беорны','Тускарлы']
HALLS=['or01','or05','z053','or09','z046','z039']
SUPPORT=['z093','or13','or16','or22','or17','or14']

def clan(obj):
    raw=obj['id']
    model=obj['fields']['umdl'].lower()
    if raw in HALLS:return HALLS.index(raw)
    if 'tuscar' in model or 'tuskar' in model or raw in ('z047','z048'):return 5
    if 'mammoth' in model or 'yeti' in model or raw in ('z020','z022','z045'):return 3
    if 'furbolg' in model or 'beorn' in model:return 4
    if 'tauren' in model or 'taurien' in model or raw in ('z025','z042','z043'):return 2
    if 'vraikul' in model or 'thunderlord' in model or raw in ('z044','z021'):return 1
    return 0

# The roster is pinned to Runerot_Union. MDX hero glow + Dissipate, plus
# Tagar's separate circular ground mesh. Team-coloured weapons are not a halo.
PROMOTE = {'or20':'Hs20', **{'z%03d'%i:'R%03d'%i for i in (
    1,19,26,28,83,97,108,110,111,112,*range(119,125),*range(131,143),
    148,153,155,158,160,181,183,204,206,209)}}
VOICES = {
    'OrH3':'Jaina','OrH4':'Grom','OrH1':'Tyrande','OrH2':'Thrall',
    'z019':'Cairne','Z014':'Muradin','Z207':'EvilArthas',
    'or20':'Sorceress','z110':'Sorceress','z111':'Sorceress','z112':'Sorceress',
    'Z074':'Jaina','Z086':'Jaina','Z080':'Huntress','Z088':'Huntress',
    'z094':'Sorceress','z097':'Archer','z144':'Tyrande','z169':'Tyrande',
    'z170':'Tyrande','z209':'Huntress','z143':'Huntress',
    'z093':'Footman','or15':'Rifleman','z204':'Footman','z083':'Footman',
    'z195':'Wolf','z200':'Wolf','z206':'Grom','z212':'Grunt',
    'z160':'Cairne','z153':'Cairne','z155':'Cairne','z158':'Cairne',
    **{'z%03d'%i:'Cairne' for i in [*range(119,125),*range(131,143)]},
}
WINTER = {'or20':('Стражница мерзлоты','Эйра'), 'z110':('Хранительница инея','Хельга'),
          'z111':('Чародейка полярной ночи','Йорунн'), 'z112':('Заклинательница метелей','Сигрид')}


# Order doubles as button position on the build palette.
BUILDINGS={
    'or01':('Стан первопроходцев',300,90,30,'Принимает золото и древесину. Нанимает зодчих.', 'z096'),
    'or07':('Тёплый полог',70,20,12,'Жильё для десяти человек.',''),
    'or05':('Двор щитов',150,50,22,'Здесь обучают ополченцев, стрелков и воинов союзных родов.','z093,or15,or13,or16'),
    'or06':('Кузня синей жилы',130,50,18,'Улучшает оружие и доспехи дружины.',''),
    'or10':('Сторожевая башня',95,35,16,'Обстреливает отряды на подступах к стану.',''),
    'z056':('Лесопилка',120,40,18,'Рядом с лесом сюда можно быстрее сдавать древесину.',''),
    'z039':('Корабельная мастерская',180,75,25,'Здесь вяжут снасти для флота. Можно нанять лекарей.','z094'),
}
RECRUITS={'z096':('Зодчий',60,0,8),'z093':('Ополченец',85,0,9),'or15':('Стрелок',105,10,11),
          'or13':('Рубака',120,5,12),'or16':('Следопыт',145,15,14),'z094':('Лекарь',125,20,13)}

def divide(raw,project):
    units={x['id']:x for x in project['objects'] if x['table']=='w3u'}
    roster={k:[] for k in CLANS}
    parsed=parse_object_file(raw,'w3u',WtsResolver({}))
    names={row[0]:name for name,row in CAST.items()}
    assert set(PROMOTE)<=units.keys() and not set(PROMOTE.values()).intersection(units)
    for item in parsed['custom']:
        code=item['object_id']
        if code not in units:continue
        f=units[code]['fields']
        group=CLANS[clan(units[code])]
        fields={v['field_id']:v for v in item['fields']}
        def change(k,v):
            fields[k]={'field_id':k,'value_type':3 if isinstance(v,str) else 0,
                       'value_int':v,'value_text':v,'field_flags':0}
        for field in ('utra','uupt','ureq','ubui','usei','usui','umki','urva','udep'):
            if f.get(field):
                change(field,','.join(PROMOTE.get(v,v) for v in f[field].split(',')))
        change('unsf','('+group+')')
        change('utub','|cffade4ff'+group+'|r|n'+f.get('utub',f['unam']))
        if code in VOICES:change('usnd',VOICES[code])
        if code in PROMOTE:
            item['object_id']=PROMOTE[code]
            caster=item['origin_id'] in ('ospw','oshm','odoc')
            archer=code in ('z097','z209')
            item['origin_id']='Hamg' if caster else 'Ewar' if archer else 'Otch'
            change('uhab','AHbz,AHwe,AHab,AHmt' if caster else
                   'AEfk,AEbl,AEsh,AEsv' if archer else 'AOsh,AOws,AOae,AOre')
            change('uabi',','.join(dict.fromkeys(['AInv',*filter(None,f.get('uabi','').split(','))])))
            change('upro',f['unam'].split('«')[-1].rstrip('»'))
            change('upru',1)
            change('urva','or04')
            change('udty','hero')
            change('ua1t','hero')
            change('uhpm',max(100,int(f['uhpm'])-375))
            if caster:change('umpm',0)
        if code in names:
            change('upro',names[code])
            change('upru',1)
        if code in WINTER:
            title,name=WINTER[code]
            change('unam',title)
            change('upro',name)
            change('utip',title+' · '+name)
            change('utub','|cffade4ff'+group+'|r|n'+name+' носит посох с головой ворона. Когда вьюга скрывает тропы, она ведёт отряд по шёпоту льда.|n|cffffdc94Героиня · магия холода и призыв.|r')
        if code=='OrH3':
            change('unam','Чтица бурь')
            change('urac','human')
        if code=='z019':change('unam','Хранитель сердца')
        if code=='Z014':change('unam','Кормчий ледяного моря')
        if code=='Z207':change('unam','Ярл Чёрного паруса')
        if code in HALLS:
            change('utra','')
            change('uupt','')
            change('ures','')
        if code in BUILDINGS or code in RECRUITS:
            building=code in BUILDINGS
            name,gold,lumber,seconds,*extra=(BUILDINGS if building else RECRUITS)[code]
            slot=list(BUILDINGS).index(code) if building else max(0,list(RECRUITS).index(code)-1)%4
            desc=extra[0] if building else ('Добывает золото, рубит деревья, строит и ремонтирует здания.' if code=='z096' else f['utub'])
            if code=='z096':
                item['origin_id']='hpea'
                change('ubui',','.join(BUILDINGS))
                change('uabi','Ahar,Ahrp')
                change('usnd','Peasant')
            if building:
                change('utra',extra[1])
                change('uupt','')
                change('ures','Rr01,Rr02,Rr03,Rr04' if code=='or06' else '')
                change('udep','')
                if code=='or01':change('ufma',30)
                if code=='or10':change('uhpm',980)
            for k,v in dict(unam=name,utip=name,utub=desc,urac='human',ureq='',urqa='',ugol=gold,ulum=lumber,
                            ubld=seconds,ubpx=slot%4,ubpy=slot//4,uhot='QWERASDF'[slot]).items():
                change(k,v)
        if code=='or04':change('unam','Камень сердец')
        roster[group].append([item['object_id'],fields['unam']['value_text'],f['umdl']])
        item['fields']=list(fields.values())
    assert sum(map(len,roster.values()))==len(units)
    out=bytearray(pack('<I',parsed['version']))
    for block in ['original','custom']:
        out+=pack('<I',len(parsed[block]))
        _write_object_block(out,parsed[block],False)
    assert len(parse_object_file(bytes(out),'w3u',WtsResolver({}))['custom'])==len(parsed['custom'])
    return bytes(out),roster

def places(data,t,n,book=STORY):
    pts=world(n)
    x,y=pts[0]
    entries=Placements(data['war3mapUnits.doo'],True)
    entries.entries.clear()
    declarations=[]
    actions=[]
    handles={}
    marks={}
    def add(raw,owner,x,y,angle=270,protected=False,role=None):
        raw=PROMOTE.get(raw,raw)
        e=entries.add(raw,x,y,t.height_at(x,y),angle,1,owner)
        if raw=='sloc':return
        h=f'gg_unit_{raw}_{e.id:04d}'
        declarations.append('unit '+h+' = null')
        actions.append(f"set {h} = CreateUnit(Player({owner}), '{raw}', {x}.0, {y}.0, {angle}.0)")
        if protected:actions.append(f'call SetUnitInvulnerable({h}, true)')
        if role:
            handles[role]=h
            marks[role]=(x,y)
        return h
    # Starts and player colours are also exported in W3I.
    slots=[pts[0],*((x+128*(k-3),y-500) for k in range(1,6)),pts[-2]]
    for i,pt in enumerate(slots):add('sloc',i,*pt)
    roles=['Грида',book[n][1]] if n<11 else list(CAST)
    for j,role in enumerate(roles):
        who=list(CAST).index(role)
        dx,dy=[(-145,0),(148,0),(-355,135),(360,165),(-270,-170),(270,-170),(0,362)][j]
        add(CAST[role][0],who,x+dx,y+dy,0 if dx<0 else 180,role!='Грида' and n!=1,role)
    base=n in (0,2,5,10,11)
    if n==11:
        actions.append('call SetUnitVertexColor('+handles['Вейд']+', 165, 215, 255, 155)')
        actions.append('call PauseUnit('+handles['Вейд']+', true)')
    if base:
        handles['camp']=add('or01',0,x+512,y-512)
        mine=add('ngol',15,x+1024,y+384)
        actions.append(f'call SetResourceAmount({mine},30000)')
        for i in range(5):
            worker=add('z096',0,x-192+155*i,y+352,90)
            if i>=3:actions.append(f'call IssueTargetOrder({worker},"harvest",{mine})')
        if n in (2,11):
            handles['hold']=add('or04' if n==2 else 'z039',0,x-640,y-256)
        if n==11:add('or05',0,x-512,y-795)
    army=['or15','or15'] if n==0 else ['z093']*(2 if base else 4)+['or15']*3+['or20']
    for i,raw in enumerate(army):add(raw,0,x-320+(i%4)*128,y-375-(i//4)*145,90)
    for i in range(1,min(5,n)+1):
        handles['escort',i]=add(SUPPORT[i],i,x-820,y+i*117,90)
    if n<5:
        a,b=HAVENS[n]
        add('z046',n+1,a*128-444,b*128+110,305,True)
        for j in range(3):add(['z195','or13','z212'][j],6,a*128-150+j*150,b*128-250)
    if n==8:
        for i in range(3):
            handles['sled',i]=add('or22',3,x-278+i*265,y+471)
    for k,(a,b) in enumerate(pts[1:],1):
        if n in (0,2,5,10):continue
        if n==1 and k==2:
            handles['son']=add('or16',2,a,b,270,True)
            actions.append(f"call PauseUnit({handles['son']},true)")
        if n==3:
            if k==1:handles['keeper']=add('z206',6,a,b)
            else:
                cage=add('or17' if k==2 else 'z011',4,a,b,270,True)
                handles[k]=cage
                actions.append(f'call PauseUnit({cage},true)')
        if n==6:
            if k!=2:
                add('or07' if k==1 else 'or05',2,a+438,b,270,True)
                continue
            add('z041',2,a+426,b,270,True)
        if n in (7,9,11) and k<=2:handles[k]=add('or10',6,a,b)
        if n==7 and k==3:
            handles['smith']=add('or17',4,a,b,270,True)
            continue
        if n==9 and k==4:
            handles['light']=add('or10',5,a+250,b,270,True)
            continue
        if n==11 and k==3:
            handles['boss']=add('Z207',6,a,b)
            actions.append('call SetHeroLevel('+handles['boss']+',7,false)')
            for ability in ('AOhx','AOsw'):actions.append(f"call SelectHeroSkill({handles['boss']}, '{ability}')")
        if n in (4,11) and k==4:
            add('z039',5,a+440,b,210,True)
            continue
        count=5 if n==6 else 2+(k+n)%3
        for i in range(count):
            guard=add(('or13','z212','z195','or13','z212')[i],6,a-265+(i%4)*162,b+242+155*(i//4),220)
            if n==6:handles['watch',i]=guard
    data['war3mapUnits.doo']=entries.encode()
    return handles,marks,slots,'\n'.join(declarations),'\n'.join(actions)

def perform(n,parts,handles,marks,data,book=STORY):
    """Compose directly with the same keys, poses, camera presets and WAVs as SceneDialog."""
    cams={}
    scripts=[]
    assets={}
    record=[]
    pts=world(n)
    endpos={}
    for section,lines in enumerate(parts):
        actors={line.task['role']:(handles[line.task['role']],'') for line in lines}
        times=montage(lines)
        keys=[]
        looks=[]
        end=section==2
        x,y=pts[0] if not end or n in (0,2,5,6,7,10) else pts[-1]
        if end:
            for j,name in enumerate(actors):
                dx,dy=[(-147,0),(156,0),(-319,110),(318,133),(-312,-160),(322,-156)][j]
                endpos[name]=(x+dx,y+dy)
                keys.append(Key(0,'place',name,x=x+dx,y=y+dy))
        poses=endpos if end else marks
        for i,line in enumerate(lines):
            role=line.task['role']
            other=next(r for r in actors if r!=role)
            if role!='Грида':other='Грида'
            start,stop,_=times[i]
            if section==1:
                looks.append((None,'head'))
                continue
            looks.append((actors[other][0],'body'))
            px,py=poses[role]
            name=('Финал' if end else 'Встреча')+f' {i+1:02} · '+role
            if i==0:
                cam=Camera(x,y,82,76+5*n,328,1330 if n!=11 else 1660,0,59,6600)
            elif i==len(lines)-1:
                if n==11 and end:
                    cam=Camera(120,3890,94,87,317,2410,0,63,7900)
                elif not end:
                    a,b=pts[1]
                    cam=Camera(a,b,60,104,323,1440,0,62,7000)
                else:cam=Camera(x,y,98,112,334,1600,0,63,6600)
            else:
                cam=Camera(px,py,{'Урм':144,'Ирса':163,'Медун':106}.get(role,87),52 if px>x else 126,343 if i%2 else 338,
                           {'Урм':1070,'Ирса':1130,'Медун':820}.get(role,669+42*(i%3)),0,51,5400)
            cams[name]=cam
            keys.append(Key(start,'preset',value=name,duration=0 if i==0 else (2610 if n==11 and end else 1460) if i==len(lines)-1 else 540,
                            smooth=i>0 and i%2==1))
            if i==0 and n!=11:
                keys.append(Key(start+150,'move',role,x=px+(-62 if px>x else 62),y=py+33))
            elif i==len(lines)-2:
                keys.append(Key(start+140,'animation',role,'spell'))
                keys.append(Key(min(stop-10,start+1270),'animation',role,'reset'))
        prefix=f'Scene_Ice{n+1}_{section+1}'
        code,files=scene_action(lines,actors,prefix,keys=keys,cameras=cams,looks=looks,
                                sources=[('global',0,0)]*len(lines),skip=section!=1)
        assets.update({f'Voice\\{v}':k for k,v in files.items()})
        record.append(dict(name=prefix,title=['Встреча','В пути','Финал'][section]+' · '+book[n][0],
                           skip=section!=1,actors=actors,keys=[asdict(k) for k in keys],looks=looks,
                           clips=[dict(file=files[l.path],text=l.subtitle,role=l.task['role'],pause=l.pause,
                                       start=t[0],end=t[1]) for l,t in zip(lines,times)]))
        scripts.append('function '+['Opening','InField','Farewell'][section]+' takes nothing returns nothing\n'+code+'\nendfunction\n')
    raw=None
    for name,cam in cams.items():raw=append_camera(raw,name,cam)
    data['war3map.w3c']=raw
    return '\n'.join(scripts),assets,endpos,record

