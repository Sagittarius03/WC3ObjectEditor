"""Import W3F menu entries and edit chapters without discarding shared W3N data."""
import re
import shutil
from pathlib import Path
from struct import unpack_from, pack
from tempfile import TemporaryDirectory, mkdtemp
from core.director import Campaign, Chapter, dump_project
from core.mpq import MPQ, open_mpyq_archive
from core.trigger_blocks import decode


def descriptor(data):
    if not data or len(data) < 50 or len(data)>16*1024**2 or unpack_from('<I',data)[0]!=1:
        raise ValueError('Нужен классический заголовок war3campaign.w3f версии 1.')
    pos=12
    def string():
        nonlocal pos
        start=pos
        pos=data.index(b'\0',pos)+1
        return decode(data[start:pos-1])
    def number():
        nonlocal pos
        if pos+4>len(data):raise ValueError('Неполное меню W3N.')
        pos+=4
        return unpack_from('<I',data,pos-4)[0]
    info=[string() for _ in range(4)]
    start=pos
    pos+=8
    string()
    string()
    pos+=4
    string()
    pos+=24
    size=number()
    if not 0<size<=512:raise ValueError('Не найдены кнопки глав W3N.')
    middle=data[start:pos]
    rows=[]
    for i in range(size):
        flag=number()
        label,title,name=string(),string(),string()
        if not re.fullmatch(r'[^:*?"<>|\x00-\x1f]+\.w3[xm]',name,re.I) or any(
                x in ('','.','..') for x in re.split(r'[\\/]',name)):
            raise ValueError('Недопустимый путь главы W3N.')
        rows.append((flag,label,title,name))
    return info,middle,rows,data[pos:]


def import_campaign(path,folder):
    path=Path(path).resolve()
    dest=Path(mkdtemp(prefix='Campaign_',dir=folder))
    try:
        source=dest/'Original.w3n'
        shutil.copyfile(path,source)
        chapters=[Chapter('Отдельная карта')]
        with open_mpyq_archive(source) as ar:
            info,_,rows,_=descriptor(ar.read_file('war3campaign.w3f'))
            title,difficulty,author,description=info
            campaign=Campaign(title or path.stem,author,description,difficulty,
                              automatic=False,container=str(source))
            campaign.validate()
            saved={}
            for i,(_,label,text,name) in enumerate(rows,1):
                if name not in saved:
                    target=dest/f'Mission{i:03d}{Path(name).suffix.lower()}'
                    entry=ar.get_hash_table_entry(name)
                    if not entry or ar.block_table[entry.block_table_index].size>1024**3:
                        raise ValueError('Проверьте карту '+name)
                    payload=ar.read_file(name)
                    if not payload or not payload.startswith((b'HM3W',b'MPQ\x1a')):
                        raise ValueError('Не удалось прочитать '+name)
                    target.write_bytes(payload)
                    saved[name]=target
                chapters.append(Chapter(text or label or f'Глава {i}',saved[name],member=name))
        project=dest/'Campaign.json'
        project.write_text(dump_project(chapters,dest,campaign),encoding='utf8')
        return project
    except Exception:
        shutil.rmtree(dest,ignore_errors=True)
        raise


def rebuild(chapters,campaign,output,progress):
    source=Path(campaign.container).resolve()
    if source==output.resolve() or source.suffix.lower()!='.w3n':
        raise ValueError('Выберите новое имя для копии W3N.')
    if campaign.automatic or campaign.variables or campaign.locked or any(
            c.heroes or c.condition or c.ai_start_ms is not None for c in chapters):
        raise ValueError('У импортированной кампании свои переходы и триггеры. Для автогенерации создайте новый проект.')
    with TemporaryDirectory(dir=output.parent) as tmp:
        work=Path(tmp)
        target=work/'Edited.w3n'
        shutil.copyfile(source,target)
        changes={}
        with open_mpyq_archive(source) as ar:
            raw=ar.read_file('war3campaign.w3f')
            old,middle,rows,tail=descriptor(raw)
            if [c.member for c in chapters]!=[row[3] for row in rows]:
                raise ValueError('Сохраните порядок и состав глав исходной W3N. Заменять карты можно.')
            fields=[campaign.title,campaign.difficulty,campaign.author,campaign.description]
            def string(text):
                if '\0' in text:raise ValueError('Недопустимое имя главы.')
                return text.encode('utf8')+b'\0'
            buf=bytearray(raw[:12]+b''.join(map(string,fields))+middle)
            dirty=fields!=old
            for i,(ch,(flag,label,title,name)) in enumerate(zip(chapters,rows),1):
                progress(f'Проверяю главу {i} · {ch.title}')
                if ch.path.resolve()==output.resolve() or ch.path.suffix.lower()!=Path(name).suffix.lower():
                    raise ValueError('Проверьте формат заменяемой главы.')
                if name in changes and changes[name]!=ch.path:
                    raise ValueError('Два разных файла для одной главы.')
                if ar.read_file(name)!=ch.path.read_bytes():changes[name]=ch.path
                dirty |= ch.title!=(title or label or f'Глава {i}')
                buf+=pack('<I',flag)+string(label)+string(ch.title)+string(name)
            if dirty:
                desc=work/'war3campaign.w3f'
                desc.write_bytes(buf+tail)
                changes[desc.name]=desc
        for name,path in changes.items():
            progress('Запись · '+name)
            if not MPQ(target).add(path,name,verbose=False):
                raise ValueError('Не удалось обновить '+name)
        with open_mpyq_archive(target) as ar:
            for name,path in changes.items():
                if ar.read_file(name)!=path.read_bytes():raise ValueError('Ошибка записи '+name)
        if campaign.compact:
            from core.campaign_assets import compact
            compact(target,progress)
        target.replace(output)
    return []

