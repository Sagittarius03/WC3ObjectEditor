"""Рунерот. Шесть вёсел — сценарий и партия для редактора озвучки."""
import json
import subprocess
from dataclasses import asdict
from pathlib import Path
from core.voice_studio import Voice, dialogue, studio_root, interpreter, SCRIPTS
from core.voice_dialogue import Line, subtitles

CAST = {
    'Грида': ('OrH3', 'ekaterina', 99, -1, 'clean'),
    'Хальв': ('OrH4', 'igor', 101, -2, 'helmet'),
    'Ирса': ('OrH1', 'oksana', 96, -2, 'clean'),
    'Урм': ('z019', 'eduard', 88, -4, 'golem'),
    'Медун': ('OrH2', 'bogdan', 93, -3, 'clean'),
    'Сив': ('Z014', 'roman', 105, 1, 'clean'),
    'Вейд': ('Z207', 'dmitriy', 95, -1, 'herald'),
}
import re

def read_book(root=None):
    script = root/'Production/Сценарий.json' if root else None
    source=script if script and script.is_file() else Path(__file__).with_name('chronicle.json')
    return json.loads(source.read_text('utf-8-sig'))

def chapters(book):
    if len(book)!=12:raise ValueError('Для маршрута шести родов нужны 12 глав.')
    story=[]
    for n,row in enumerate(book):
        prefix=f'Глава {n+1}. '
        chief=row['ally']
        if chief not in CAST or chief in ('Вейд','Грида'):raise ValueError(prefix+'Проверьте имя союзника.')
        for field in ('title','objective','before','after'):
            if not row[field].strip() or any(c in row[field] for c in ('"',chr(92),chr(10),chr(13),chr(0))):
                raise ValueError(prefix+'Заполните поля одной строкой. Для цитат используйте «ёлочки».')
        if len(row['scenes'])!=3:raise ValueError(prefix+'Нужны три сцены.')
        for k,scene in enumerate(row['scenes']):
            allowed=set(CAST) if n==11 else {'Грида',chief}
            if k!=0:allowed.discard('Вейд')
            roles=set()
            for line in scene.strip().splitlines():
                if not line.strip():continue
                match=re.fullmatch(r'\[([^\]]+)\]\s*(.+)',line.strip())
                if not match or not match[2].strip() or match[1] not in allowed:
                    raise ValueError(prefix+f'Сцена {k+1}. Проверьте «{line[:65]}». В кадре '+', '.join(sorted(allowed)))
                roles.add(match[1])
            if 'Грида' not in roles or len(roles)<2:
                raise ValueError(prefix+f'Сцена {k+1}. Нужны Грида и собеседник.')
        story.append((row['title'],chief,row['objective'],*row['scenes']))
    return story

STORY=chapters(read_book())

def scenes(profiles=None,story=STORY):
    profiles = profiles or [Voice(name, 'ru_'+speaker, speed=speed, pitch=pitch, effect=fx, effect_amount=30)
                for name, (_,speaker,speed,pitch,fx) in CAST.items()]
    return profiles, [dialogue(part,profiles[0],profiles) for row in story for part in row[3:]]

def selected_takes(root,scripts):
    """Match a studio variant by the full line signature, even after reordering."""
    from core.voice_dialogue import signature
    choices=root/'Voice/choices.json'
    if not choices.is_file():return scripts
    variants=json.loads(choices.read_text(encoding='utf-8-sig'))
    for part in scripts:
        for task in part:
            variant=variants.get(signature(task))
            if task.get('engine')=='clone' and type(variant)==int and 1<=variant<=999999:
                task["seed"]=variant
    return scripts


def render(root,story=STORY):
    folder = root/'Voice'
    folder.mkdir(parents=True, exist_ok=True)
    source = folder/'voices.json'
    profiles, scripts = scenes([Voice(**p) for p in json.loads(source.read_text('utf8'))] if source.exists() else None,story)
    (folder/'voices.json').write_text(json.dumps([asdict(v) for v in profiles],ensure_ascii=False,indent=2),encoding='utf8')
    tasks = sum(selected_takes(root,scripts),[])
    for task in tasks:
        task['reuse'] = True
    store = studio_root()
    proc = subprocess.run([str(interpreter(store,any(t.get("engine")=="clone" for t in tasks))), '-B', str(SCRIPTS/'worker.py'), str(store), str(folder)],
                          input=json.dumps(tasks).encode(),check=True,stdout=subprocess.PIPE,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    for line in proc.stdout.splitlines():
        if not line.startswith(b'{'):continue
        result=json.loads(line)
        if 'error' in result:
            raise ValueError(result)
    if not all((folder/f'{i}.wav').is_file() for i in range(len(tasks))):raise ValueError('Не все реплики готовы.')
    for i,lines in enumerate(tracks(root,story)):
        (folder/f'{i//3+1:02}_{i%3+1}.srt').write_text(subtitles(lines),encoding='utf8')

def tracks(root,story=STORY):
    index=0
    profiles = [Voice(**p) for p in json.loads((root/'Voice/voices.json').read_text('utf8'))]
    for part in selected_takes(root,scenes(profiles,story)[1]):
        lines=[]
        for task in part:
            line=Line(task,pause=task.get('pause_ms',440),subtitle=task.get('original',task['text']))
            line.bind(root/'Voice'/f'{index}.wav')
            lines.append(line)
            index+=1
        lines[-1].pause=lines[-1].task.get('pause_ms',800)
        yield lines


