"""Workshop recipe. Run via python -m workshop.saga_build <project.json> <workspace> <edition>."""
import json
import sys
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from struct import pack
from core.new_map import create_map
from core.mpq import MPQ, open_mpyq_archive
from core.mpq_writer import write_mpq
from core.campaign import build_campaign,patch,candidates
from core.director import Chapter,Campaign,dump_project,load_project
from core.trigger_project import verify_game_script,read_wct,read_wtg
from core.map_to_db import parse_w3i,WtsResolver,parse_object_file
from core.scenario import update_scenario_script
from core.regions import sync_region_globals
from core.release_optimizer import read_import_table,write_import_table
from core.scene_map import read_w3c
from core.icon_frames import variants
from core.voice_dialogue import subtitles
from core.scene_timeline import montage
from core.terrain import Terrain,Placements
from workshop.saga_story import STORY,tracks,render,chapters as validate_book,read_book
from core.campaign_assets import asset
from workshop.saga_cast import CLANS,divide,places,perform
from workshop.saga_land import paint
from workshop.saga_game import STATE,quest,orders,function

TOOLS=Path(__file__).resolve().parents[1]/'assets/toolchain/jasshelper'
SCRIPTS={'common':TOOLS/'common.j','blizzard':TOOLS/'Blizzard.j'}
TITLE='Рунерот · Цена переправы'

def checked(path,content):
    (path/'war3map.j').write_bytes(content)
    verify_game_script(path,TOOLS/'pjass.exe',SCRIPTS)

def string(text):
    return text.encode()+b'\0'

def settings(n,slots,book=STORY):
    title,_,goal=book[n][:3]
    raw=pack('<3I',25,1,6059)+string(title)+string('Эвиал')+string(goal)+string('1')
    edge=5120
    raw+=pack('<8f4i3I',-edge,-edge,edge,edge,-edge,edge,edge,-edge,8,8,8,8,80,80,0x60)
    raw+=b'N'+pack('<i',-1)+bytes(1)+string(goal)+string(title)+string(f'Глава {n+1} · Рунерот')
    raw+=bytes(8)+pack('<ifff',1,1350,5700,.25)+bytes([175,205,232,255])+bytes(5)+b'N'+bytes([158,199,235,255])
    raw+=pack('<I',len(slots))
    for i,((x,y),name) in enumerate(zip(slots,[*CLANS,'Чёрный парус'],strict=True)):
        raw+=pack('<4I',i,2 if i else 1,1,1)+string(name)+pack('<ffII',x,y,0,0)
    raw+=pack('<3I',2,9,63)+string('Шесть родов')+pack('<II',0,64)+string('Дружина Вейда')+bytes(16)
    scenario=parse_w3i(raw,WtsResolver({}))
    assert len(scenario['players'])==7 and scenario['info']['tileset']=='N'
    return raw,scenario

def trigger_files(data,code):
    body=string(code)
    data['war3map.wtg']=(pack('<4sIII',b'WTG!',7,1,1)+string(TITLE)+pack('<4I',0,2,0,1)+
                        string('SixOars')+string('Рунерот · постановка, события и цели главы')+pack('<7I',0,1,1,0,0,1,0))
    data['war3map.wct']=pack('<IBIII',1,0,0,1,len(body))+body
    assert len(read_wtg(data['war3map.wtg'],{})[1])==len(read_wct(data['war3map.wct'])[-1])==1

def maps(project,root,out,plan_only=False,progress=print):
    source=root/'Source'
    if not source.exists():
        src=project.with_name('Runerot_Union.w3x')
        if not MPQ(src).extract_all(source,verbose=False):raise ValueError(src)
    document=read_book(root)
    book=validate_book(document)
    audio=root/'Production'
    folder=audio/'Voice'
    folder.mkdir(exist_ok=True,parents=True)
    if not (folder/'voices.json').exists() and (root/'Voiced/Voice/voices.json').is_file():
        shutil.copyfile(root/'Voiced/Voice/voices.json',folder/'voices.json')
    if not plan_only:
        progress('Сверяю роли, тексты и дубли Qwen…')
        render(audio,book)
    if not (audio/'Voice/voices.json').exists():
        raise ValueError("Сначала подготовьте профили Qwen для семи ролей.")
    if not (audio/'Voice/0.wav').exists():render(audio,book)
    lines=list(tracks(audio,book))
    out.mkdir(exist_ok=False)
    for i,part in enumerate(lines):
        (audio/'Voice'/f'{i//3+1:02}_{i%3+1}.srt').write_text(subtitles(part),encoding='utf8')
    cuts=out/'Scenes'
    cuts.mkdir()
    objects=json.loads(project.read_text(encoding='utf-8-sig'))
    units,roster=divide((source/'war3map.w3u').read_bytes(),objects)
    (out/'Clans.json').write_text(json.dumps(roster,indent=2,ensure_ascii=False),encoding='utf8')
    intro=(source/'war3map.j').read_text(encoding='utf-8-sig')
    echo=intro[intro.index('function RunerotEcho'):intro.index('endfunction')+11]
    version,items=read_import_table(source/'war3map.imp')
    imported={name:source/name for flag,name in items}
    for name,file in imported.items():
        if not file.resolve().is_relative_to(source.resolve()) or not file.is_file():raise ValueError(name)
    models={o['object_id']:{v['field_id']:v['value_text'] for v in o['fields'] if v['field_id']=='uico'}
            for o in parse_object_file((source/'war3map.w3u').read_bytes(),'w3u',WtsResolver({}))['custom']}
    icons=out/'Icons'
    icons.mkdir()
    for png in sorted((root/'Voiced/Portraits').glob('*.png')):
        unit=models[png.stem]
        for target,blob in variants(png,Path(unit['uico']).stem[3:],['BTN'],'ClassicSD',(64,64),'BLP',ready=False):
            key=str(target)
            if key not in imported:raise ValueError(key)
            icon=icons/target.name
            icon.write_bytes(blob)
            imported[key]=icon
    for raw in ['or20','OrH3','OrH4','OrH1','OrH2','z019','Z014','Z207','z110','z111','z112']:
        assert imported[models[raw]['uico']].parent==icons,raw
    (out/'Сценарий.json').write_text(json.dumps(document,ensure_ascii=False,indent=2),encoding='utf8')
    common={k:v for k,v in imported.items() if asset(k)}
    unexpected=set(imported)-set(common)-{'war3map.db'}
    if unexpected:raise ValueError('Проверьте импорты '+str(unexpected))
    manifest=out/'war3campaign.imp'
    write_import_table(manifest,1,[(13,name) for name in common])
    library=out/'Resources.mpq'
    write_mpq([*common.items(),('war3campaign.imp',manifest)],library)
    from core.campaign_assets import catalogue,slk_index
    (out/'Resources.slk').write_bytes(slk_index(catalogue(library)))
    progress(f'Общая библиотека кампании · {len(common)} файлов')
    items=[]
    imported={}
    for ext in ['w3a','w3q','wts']:
        name='war3map.'+ext
        imported[name]=source/name
    chapters=[Chapter('Отдельная карта')]+[Chapter(row[0],out/f'Oar{i+1:02}.w3x') for i,row in enumerate(book)]
    campaign=Campaign(TITLE,author='Эвиал',description='Шесть родов делят последний путь сквозь лёд. Проведите Гриду к морю и соберите флот для похода на Эвиал.',locked=True,shared=str(library),variables={'udg_Oars':'integer','udg_Aid':'integer'})
    entries=[]
    with TemporaryDirectory(dir=root) as temp:
        work=Path(temp)
        base=work/'Winter.w3x'
        create_map(base,TITLE,'N',96,96)
        with open_mpyq_archive(base) as ar:
            original={f:ar.read_file(f) for f in ['war3map.j','war3map.w3e','war3map.shd','war3map.doo','war3mapUnits.doo','war3map.wpm']}
        for n,ch in enumerate(chapters[1:]):
            data=original.copy()
            data['war3map.w3u']=units
            t,regions,count=paint(data,n)
            h,marks,slots,declarations,create=places(data,t,n,book)
            trees=[]
            for tree in Placements(data['war3map.doo'],False).entries:
                if tree.rawcode=='NTtw':
                    a,b=tree.xy
                    trees.append(f"call CreateDestructable('NTtw',{a:.2f},{b:.2f},{tree.angle:.1f},{tree.scale:.3f},{tree.variation})")
            create+='\n'+'\n'.join(trees)
            data['war3map.w3i'],scenario=settings(n,slots,book)
            script=update_scenario_script(data['war3map.j'],scenario).decode()
            script=script.replace('globals\nendglobals','globals\n'+STATE+'\n'+declarations+'\nendglobals')
            script=script.replace('function InitGlobals',function('CreateAllUnits',create)+'\nfunction InitGlobals',1)
            story,voices,stage,record=perform(n,lines[3*n:3*n+3],h,marks,data,book)
            (cuts/f'{n+1:02}.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf8')
            data[r'Voice\Scenes.json']=json.dumps(record,ensure_ascii=False).encode()
            code=echo+'\n\n'+story+'\n'+quest(n,h,stage,montage(lines[3*n+2])[-1][-1],book)
            trigger_files(data,code)
            script=script.replace('function InitCustomTriggers takes nothing returns nothing',code+'\nfunction InitCustomTriggers takes nothing returns nothing\n    call InitTrig_SixOars()',1)
            hero=h['Грида']
            script=script.replace('    call InitGlobals()',f'''    call CreateAllUnits()
    call InitGlobals()
    call SetFloatGameState(GAME_STATE_TIME_OF_DAY, {16+n%3}.)
    call SetUnitInvulnerable({hero}, false)
    call SetUnitPathing({hero}, true)
    call SetCameraPosition({slots[0][0]}.,{slots[0][1]}.)''')
            script=script.replace(f'call SetMapName("{TITLE}")',f'call SetMapName("{ch.title}")')
            data['war3map.j']=sync_region_globals(script.encode(),regions)
            assert hero in candidates(data['war3map.j'].decode())
            ch.heroes={'Грида':hero}
            orders(n,ch)
            checked(work,data['war3map.j'])
            (cuts/f'{n+1:02}.j').write_bytes(data['war3map.j'])
            manifest=work/'war3map.imp'
            write_import_table(manifest,version,items+[(13,k) for k in voices]+[(13,r'Voice\Scenes.json')])
            data['war3map.imp']=manifest.read_bytes()
            entries.append((data,voices))
            progress(f'Глава {n+1} · {ch.title} · {count} объектов · {len(voices)} реплик')
        path=out/'SixOars.json'
        path.write_text(dump_project(chapters,out,campaign),encoding='utf8')
        missions,options=load_project(path,with_campaign=True)
        assert missions==chapters and options==campaign
        names=[c.path.name for c in chapters[1:]]
        for i,(data,voices) in enumerate(entries):
            code,warning=patch(data['war3map.j'].decode('latin1'),campaign,chapters[1:],names,i)
            assert not warning,warning
            checked(work,code.encode('latin1'))
        if plan_only:return
        for i,(data,voices) in enumerate(entries):
            ch=chapters[i+1]
            files={**imported,**voices}
            for name,content in data.items():
                (work/name).parent.mkdir(exist_ok=True)
                (work/name).write_bytes(content)
                files[name]=work/name
            payload=write_mpq(files.items(),work/f'{i}.mpq')
            with ch.path.open('xb') as target,payload.open('rb') as src:
                target.write((b'HM3W'+bytes(4)+string(ch.title)+pack('<II',0x60,7)).ljust(512,b'\0'))
                shutil.copyfileobj(src,target)
            progress(f'Упакована {ch.path.name}')
        campaign_file=out/'SixOars.w3n'
        warnings=build_campaign(chapters,campaign,campaign_file,progress)
        progress('Проверка переходов, карт и звуков W3N…')
        audit(campaign_file,entries,chapters,work)

def audit(output,entries,chapters,work):
    with open_mpyq_archive(output) as archive:
        for i,(data,voices) in enumerate(entries):
            m=chapters[i+1]
            path=work/'check.w3x'
            path.write_bytes(archive.read_file(m.path.name))
            with open_mpyq_archive(path) as ar:
                for name in ('war3map.w3u','war3map.w3c','war3map.w3r','war3map.wtg','war3map.wct',
                             'war3map.w3e','war3map.wpm','war3map.doo','war3mapUnits.doo','war3map.imp'):
                    if ar.read_file(name)!=data[name]:raise IOError(name)
                assert ar.read_file(r'Voice\Scenes.json')==data[r'Voice\Scenes.json']
                for name,wav in voices.items():
                    if ar.read_file(name)!=wav.read_bytes():raise IOError(name)
                script=ar.read_file('war3map.j')
                checked(work,script)
                assert script.count(b'call EvialChapterAIInit()')==1
                if i+1<len(entries):assert chapters[i+2].path.name.encode() in script and b'StoreUnit(' in script
                if i:assert b'RestoreUnit(' in script
                assert script.count(b'call SetCinematicScene(')==len(voices)
                assert b'call SagaSail()' in script and b'function SagaVictory' in script

if __name__=='__main__':
    root=Path(sys.argv[2]).resolve()
    maps(Path(sys.argv[1]).resolve(),root,root/sys.argv[3],'--check' in sys.argv)

