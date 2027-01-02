"""Continuity notes and local Qwen suggestions for the Workshop scene editor."""
import http.client
import json
import re
import socket
import subprocess
import time

from core.mpq import open_mpyq_archive

STAGES=('Встреча','По ходу задания','Развязка')


def draft(chapters):
    book=[]
    for ch in chapters:
        scenes=[]
        try:
            with open_mpyq_archive(ch.path) as ar:
                raw=ar.read_file(r'Voice\Scenes.json')
                if raw:
                    for scene in json.loads(raw)[:3]:
                        scenes.append('\n'.join(f"[{clip['role']}] {clip['text']}" for clip in scene['clips']))
        except (OSError,ValueError,KeyError,TypeError,AttributeError):
            pass
        book.append(dict(title=ch.title,objective='',before='',after='',scenes=(scenes+['']*3)[:3]))
    return book


def scene_context(book,n,k):
    chapter=book[n]
    earlier=book[n-1]['after'] if n else 'Первая встреча. Представь героев через действия.'
    later=book[n+1]['before'] if n+1<len(book) else 'Разреши конфликт. Покажи цену решения.'
    before=chapter['scenes'][k-1] if k else (book[n-1]['scenes'][2] if n else '')
    after=chapter['scenes'][k+1] if k<2 else (book[n+1]['scenes'][0] if n+1<len(book) else '')
    return f"""Глава {n+1} «{chapter['title']}». Сцена «{STAGES[k]}».
Из прошлой главы. {earlier}
В начале главы. {chapter['before']}
Игровое задание. {chapter['objective']}
К концу главы. {chapter['after']}
В следующей главе. {later}
Последние слова перед сценой
{before[-650:]}
Первые слова после сцены
{after[:550]}"""


def prompt(book,n,k,note):
    scene=book[n]['scenes'][k]
    roles=list(dict.fromkeys(re.findall(r'(?m)^\s*\[([^\]]+)\]',scene)))
    speakers=', '.join(roles) or 'выбери по замыслу автора'
    return f"""Напиши по-русски одну сцену для сюжетной стратегии. Действующие лица — {speakers}.
У каждого своя цель и свой способ говорить. Покажи, что персонаж знает, чего добивается и чего боится.
Первая реплика подхватывает предыдущую сцену, каждая следующая отвечает на вопрос или действие.
Дай конкретную причину спора. Пусть герой изменит решение из-за увиденного или услышанного.
Во вступлении объясни цену задания, в пути открой новый факт, в развязке покажи результат и следующий шаг.
Отработай только выбранную сцену. Сохрани имена, числа, факты, мотивы, место и порядок событий.
Не выдавай будущие открытия раньше времени. Избегай афоризмов, лозунгов, пересказа правил игроку и повторов.
{scene_context(book,n,k)}
Перед написанием проверь для себя, кто что знает в этой точке истории. Не пиши план.
Бери факты и имена только из текста. Сохраняй смысл каждой детали. Изменяй лишь то, чего просит автор.
Не давай разным героям одинаковых реплик. Сделай последнюю фразу причиной следующего поступка.
Текущий диалог
{scene}
Пожелание автора
{note[:1800]}
Верни только диалог. Сохрани близкое к исходному число реплик. Одна строка на реплику, до 180 символов. Формат [Имя] Текст. Без заголовков и ремарок."""


def repetitions(scene):
    from difflib import SequenceMatcher
    prior=[]
    for i,line in enumerate(scene.splitlines(),1):
        value=re.sub(r"^\s*\[[^]]+\]\s*","",line)
        value=" ".join(re.findall(r"\w+",value.lower().replace("ё","е")))
        for j,other in prior[-5:]:
            if min(len(value),len(other))>28 and SequenceMatcher(None,value,other).ratio()>.87:
                yield j,i
        prior.append((i,value))


def propose(root,text,stop=lambda:False,model="qwen3.5:4b"):
    from ui.workshop_setup import spawn,has_model
    if model not in ('gemma4:12b','qwen3.5:4b'):raise ValueError(model)
    exe=root/'Ollama/ollama.exe'
    if not exe.is_file() or not has_model(root,model):
        raise ValueError("В «Компонентах» Мастерской установите Ollama и выбранную модель.")
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]
    host=f'127.0.0.1:{port}'
    env=dict(OLLAMA_MODELS=str(root/'models'),OLLAMA_HOST=host,OLLAMA_NO_CLOUD='1')
    proc=spawn([exe,'serve'],env=env,cwd=exe.parent,stdout=subprocess.DEVNULL,stderr=subprocess.STDOUT)
    try:
        for _ in range(100):
            if stop():return ''
            if proc.poll() is not None:raise RuntimeError('Не удалось запустить локальный сервер Ollama.')
            try:
                with socket.create_connection(('127.0.0.1',port),timeout=.3):break
            except OSError:time.sleep(.15)
        request=dict(model=model,stream=True,think=False,keep_alive=0,prompt=text,
                     options=dict(num_ctx=6144,num_predict=1350,temperature=.42))
        conn=http.client.HTTPConnection('127.0.0.1',port,timeout=120)
        try:
            conn.request('POST','/api/generate',json.dumps(request).encode(),{'Content-Type':'application/json'})
            reply=conn.getresponse()
            result=[]
            for line in reply:
                if stop():return ''
                item=json.loads(line)
                if item.get('error'):raise ValueError(item['error'])
                result.append(item.get('response',''))
                if item.get('done'):break
            answer=''.join(result).strip()
            if not answer:raise ValueError('Пустой ответ Qwen. Уточните задачу.')
            return answer
        finally:
            conn.close()
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=12)

