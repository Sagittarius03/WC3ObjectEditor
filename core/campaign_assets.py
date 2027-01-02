"""A shared Warcraft campaign import table. Leave triggers and object tables local."""
import hashlib
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from core.mpq import open_mpyq_archive
from core.mpq_writer import write_mpq
from core.release_optimizer import read_import_table,write_import_table

ART={'.mdx','.mdl','.blp','.tga','.dds','.wav','.mp3'}
IMP='war3campaign.imp'


def asset(name):
    return (Path(name).suffix.lower() in ART and not name.lower().startswith(
        ('war3map','war3campaign','scripts\\','voice\\','units\\','ui\\')) and
        not any(p in ('','.','..') for p in name.split('\\')) and
        not any(c in name for c in '/:*?"<>|\0'))


def contents(ar):
    """Require full listfile coverage before repacking, including unnamed files."""
    raw=ar.read_file('(listfile)')
    if not raw:raise ValueError('Архив без списка файлов. Отключите объединение ресурсов.')
    names={n.lower():n for n in raw.decode('utf-8-sig').splitlines() if n}
    names.pop('(listfile)',None)
    if '(signature)' in names or ar.get_hash_table_entry('(signature)'):
        raise ValueError('Подписанный архив нельзя уплотнить.')
    index={i for i,b in enumerate(ar.block_table) if b.flags & 0x80000000}
    found=set()
    for name in [*names,'(listfile)']:
        e=ar.get_hash_table_entry(name)
        if not e or e.locale or e.platform or e.block_table_index in found:
            raise ValueError('Нестандартный список файлов MPQ. Отключите объединение ресурсов.')
        found.add(e.block_table_index)
    if index!=found or '(attributes)' in names:
        raise ValueError('Есть неизвестные файлы или атрибуты. Отключите объединение ресурсов.')
    return names


def read(ar,name):
    entry=ar.get_hash_table_entry(name)
    if not entry:raise ValueError('Нет файла '+name)
    size=ar.block_table[entry.block_table_index].size
    if size>1024**3:raise ValueError('Слишком большой файл '+name)
    value=ar.read_file(name) or b''
    if len(value)!=size:raise ValueError('Ошибка чтения '+name)
    return value


def shared_files(path,work):
    with open_mpyq_archive(path) as ar:
        names=contents(ar)
        files=[]
        for i,name in enumerate(names.values()):
            if not asset(name) and name!=IMP:raise ValueError('Посторонний файл в общей библиотеке '+name)
            dest=work/f'shared{i}'
            dest.write_bytes(read(ar,name))
            files.append((name,dest))
        if IMP not in names:raise ValueError('Нет таблицы общих ресурсов.')
    return files


def archive_files(path,work):
    with open_mpyq_archive(path) as ar:
        names=contents(ar)
        files=[]
        for i,name in enumerate(names.values()):
            dest=work/(str(i)+('.w3x' if name.lower().endswith(('.w3x','.w3m')) else '.bin'))
            dest.write_bytes(read(ar,name))
            files.append((name,dest))
    return files


def pack_verified(files,output,header,work):
    payload=write_mpq(files,work/'resources.mpq')
    with output.open('wb') as stream,payload.open('rb') as src:
        stream.write(header)
        shutil.copyfileobj(src,stream)
    with open_mpyq_archive(output) as ar:
        for name,path in files:
            if read(ar,name)!=path.read_bytes():raise ValueError('Не пройдена проверка '+name)


def compact(path,progress):
    """Move only byte-identical explicit imports found on at least two maps."""
    path=Path(path)
    with TemporaryDirectory(dir=path.parent) as tmp:
        work=Path(tmp)
        entries=archive_files(path,work)
        maps=[p for name,p in entries if name.lower().endswith(('.w3x','.w3m'))]
        if len(maps)<2:return 0
        taken={n.lower() for n,p in entries}
        seen={}
        refused=set()
        tables={}
        table=work/'table'
        for i,p in enumerate(maps):
            progress(f'Сравнение импортов · {i+1} / {len(maps)}')
            with open_mpyq_archive(p) as ar:
                names=contents(ar)
                if 'war3map.imp' in names:
                    table.write_bytes(read(ar,names['war3map.imp']))
                    tables[p]=read_import_table(table)
                version,rows=tables.get(p,(1,[]))
                imported={n.lower() for flag,n in rows if flag==13}
                for key,name in names.items():
                    if not asset(name) or key in taken:continue
                    if key not in imported:
                        refused.add(key)
                        continue
                    digest=hashlib.sha256(read(ar,name)).digest()
                    old=seen.setdefault(key,[digest,0])
                    if old[0]!=digest:refused.add(key)
                    old[1]+=1
        keep={k for k,(h,n) in seen.items() if n>=2}-refused
        if not keep:
            progress('Подходящих повторов нет.')
            return 0
        common={}
        for i,p in enumerate(maps):
            with open_mpyq_archive(p) as ar:
                names=contents(ar)
                if not (keep & names.keys()):continue
                version,rows=tables[p]
                local=[]
                for j,(key,name) in enumerate(names.items()):
                    if key in keep:
                        if key not in common:
                            out=work/f'asset-{len(common)}'
                            out.write_bytes(read(ar,name))
                            common[key]=(name,out)
                        continue
                    out=work/f'local-{j}'
                    if key=='war3map.imp':
                        write_import_table(out,version,[(f,n) for f,n in rows if n.lower() not in keep])
                    else:out.write_bytes(read(ar,name))
                    local.append((name,out))
            progress(f'Перенос ресурсов · {i+1} / {len(maps)}')
            pack_verified(local,p,prefix(p),work)
        manifest=next((p for n,p in entries if n.lower()==IMP),None)
        if manifest:
            version,rows=read_import_table(manifest)
        else:
            version,rows=1,[]
            manifest=work/'shared.imp'
            entries.append((IMP,manifest))
        write_import_table(manifest,version,rows+[(13,n) for n,p in common.values()])
        target=work/'Packed.w3n'
        pack_verified(entries+list(common.values()),target,prefix(path),work)
        if target.stat().st_size>=path.stat().st_size:raise ValueError('Уплотнение не уменьшило архив.')
        progress(f'Общих ресурсов · {len(common)}. Освобождено {(path.stat().st_size-target.stat().st_size)/1048576:.1f} МБ')
        target.replace(path)
        return len(common)


def prefix(path):
    with path.open('rb') as f:
        head=f.read(516)
    if head[:4]==b'MPQ\x1a':return b''
    if head[:4]!=b'HM3W' or head[512:]!=b'MPQ\x1a':raise ValueError('Нестандартный заголовок карты.')
    return head[:512]



def catalogue(path):
    """Read the declared MPQ paths and file lengths, without decompressing the library."""
    if not path or not Path(path).is_file():return []
    with open_mpyq_archive(path) as ar:
        raw=ar.read_file('(listfile)') or b''
        rows=[]
        for name in dict.fromkeys(raw.decode('utf-8-sig',errors='replace').splitlines()):
            if not asset(name):continue
            entry=ar.get_hash_table_entry(name)
            if entry:
                block=ar.block_table[entry.block_table_index]
                rows.append((name,Path(name).suffix.upper()[1:],block.size))
        return sorted(rows,key=lambda row:row[0].casefold())


def slk_index(rows):
    lines=['ID;PWXL;N;E','B;Y%d;X3'%(len(rows)+1)]
    for i,row in enumerate([('File','Type','Bytes'),*rows],1):
        for j,cell in enumerate(row,1):
            if isinstance(cell,str):
                value='"'+cell.replace(';',';;').replace('"','""').replace('\r',' ').replace('\n',' ')+'"'
            else:value=str(int(cell))
            lines.append(f'C;X{j};Y{i};K{value}')
    return ('\r\n'.join([*lines,'E',''])).encode('utf-8')

def with_library(folder,archives):
    """Make local campaign resources available to nested model and icon pickers."""
    if not folder:return archives
    root=Path(folder).resolve()
    work=root.parent if root.name.lower()=="extracted" else root
    if work.suffix.lower()!=".work":return archives
    location=work.parent
    for name,project in (("Original.w3n","Campaign.json"),("Resources.mpq","SixOars.json")):
        library=location/name
        if (location/project).is_file() and library.is_file():
            return list(dict.fromkeys([library,*archives]))
    return archives
