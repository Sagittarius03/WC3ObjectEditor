"""Entry point for the editor. Run in the Workshop runtime, with Assistant as cwd."""
import json
import shutil
import sys
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile

KIT = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.insert(0, str(Path.cwd()))

import factions
import map_care
import warcraft as war
import wc3_objects as wc
from warcraft import Archive, need

def progress(text):
    print(text, flush=True)

class CopyJob:
    status = staticmethod(progress)
    stop = threading.Event()

    @staticmethod
    def ask(title, details):
        # Only called for the two steps in the confirmed, copy-only profile.
        progress(title.rstrip("?"))

def prepare(src, folder):
    """Give the AI a private workspace containing both a map copy and editable files."""
    path = folder / src.name
    shutil.copyfile(src, path)
    files = folder / "files"
    progress(war.unpack(path, files))
    lines = [war.info(path), "", "Таблицы объектов"]
    with Archive(path) as archive:
        # The legacy unpacker skips these World Editor sections.
        for name in ('war3map.w3c','war3map.w3r','war3map.w3s','war3map.w3f','war3map.w3v',
                     'war3map.w3o','war3map.w3p','war3map.w3b','war3map.w3d','war3map.w3h'):
            if archive.exists(name) and not (files/name).exists():
                (files/name).write_bytes(archive.read(name))
        for ext, title in wc.LABELS.items():
            if archive.exists("war3map." + ext):
                try:
                    rows = wc.gettable(archive, ext).rows
                    lines.append(f"{title} — {len(rows)}, своих — {sum(r.custom for r in rows)}")
                except ValueError as exc:
                    lines.append(f"{title} — {exc}")
        lines.append("\nФайлы архива\n" + "\n".join(wc.resources(archive)))
    lines.append("\nТриггеры")
    try:
        lines.append(war.triggers(files))
    except (ValueError, OSError, KeyError, IndexError) as exc:
        lines.append(f"WTG/WCT недоступны. {exc}")
    script = next((p for p in (files/'war3map.j', files/'scripts/war3map.j') if p.is_file()), None)
    if script:
        ok, log = war.pjass(script)
        lines.append("pJASS — " + ("успешно" if ok else log))
    lines.append("\nПравьте триггеры в files через инструмент triggers. Для сборки выберите папку files и новое имя карты.")
    (folder/'Map.txt').write_text('\n'.join(lines), encoding='utf-8-sig')
    return path

def hero_script(heroes):
    # Different recovery for each hero. No reward for allies, summons or buildings.
    cases = []
    notes = []
    for i, hero in enumerate(heroes):
        hp, mana = 35 - i*2, 3 + i
        code = wc.cod(hero['id'])
        cases.append(f"""    if id == '{code}' then
        call SetUnitState(k, UNIT_STATE_LIFE, GetUnitState(k, UNIT_STATE_LIFE) + {hp}.)
        call SetUnitState(k, UNIT_STATE_MANA, GetUnitState(k, UNIT_STATE_MANA) + {mana}.)
    endif""")
        notes.append(f"- {hero['fields']['unam']} ({code}) — {hp} здоровья и {mana} маны.")
    return """function RunerotEcho takes nothing returns nothing
    local unit k = GetKillingUnit()
    local unit v = GetTriggerUnit()
    local integer id = GetUnitTypeId(k)
    if k != null and GetWidgetLife(k) > 0.405 and not IsUnitIllusion(k) and IsUnitEnemy(v, GetOwningPlayer(k)) and not IsUnitIllusion(v) and not IsUnitType(v, UNIT_TYPE_SUMMONED) and not IsUnitType(v, UNIT_TYPE_STRUCTURE) then
""" + '\n'.join(cases) + """
    endif
    set k = null
    set v = null
endfunction

""", notes

def hook(archive, folder, heroes):
    for name in ('war3map.j', 'war3map.wtg', 'war3map.wct'):
        (folder/name).write_bytes(archive.read(name))
    t = war.trigger_project(folder)
    function, notes = hero_script(heroes)
    src = t.source[0]
    anchor = 'local trigger gallery = CreateTrigger()'
    need(src.count(anchor) == 1, 'Не удалось найти точку запуска Рунерота.')
    edits = dict(t.source)
    edits[0] = function + src.replace(anchor, anchor + """
    local trigger echo = CreateTrigger()
    call TriggerRegisterAnyUnitEventBJ(echo, EVENT_PLAYER_UNIT_DEATH)
    call TriggerAddAction(echo, function RunerotEcho)
    set echo = null""")
    script, _ = t.assemble(edits)
    changes = {'war3map.j': script.encode(), 'war3map.wct': t.serialize(edits),
               'war3map.wtg': t.serialize_wtg()}
    for name, data in changes.items():
        (folder/name).write_bytes(data)
    need('function RunerotEcho' in war.trigger_project(folder).source[0], 'Ошибка WCT.')
    return changes, notes

def finish(src, dest, units, folder):
    heroes = [o for o in units if o['id'][0].isupper()]
    with Archive(src) as a, ZipFile(KIT/'runerot.blp.zip') as art:
        changes, notes = hook(a, folder, heroes)
        paths = {}
        table = wc.gettable(a, 'w3u')
        for o in units:
            code = o['id']
            name, = [n for n in art.namelist() if n.startswith('BTNWorkshop_'+code+'_')]
            btn, dis = map_care.paths(code, Path(name).stem.split('_')[-1])
            for n in (btn, dis):
                paths[n] = art.read(Path(n).name)
            wc.typed('w3u', table.byid(code), 'uico', btn)
        need(len(set(paths.values())) == 2*len(units), 'Обнаружены повторяющиеся иконки.')
        changes.update(paths)
        changes['war3map.imp'] = map_care.extend_imp(a, list(paths))
        changes['war3map.w3u'] = table.dump()
        if a.exists('war3map.db'):
            changes['war3map.db'] = wc.update_db(a.read('war3map.db'), {'w3u':table}, changes, wc.wts_of(a))
    wc.assemble_copy(src, dest, changes, progress)
    return notes

def runerot(src, folder):
    ref = src.with_name('Lizzard.w3x')
    lore = src.with_name('runerot_lore.md')
    need(src.name.lower() == 'runerot.w3x' and ref.is_file() and lore.is_file(),
         'Выберите исходную Runerot.w3x рядом с Lizzard.w3x и runerot_lore.md.')
    profile = KIT/'north_all.json'
    p = json.loads(profile.read_bytes())
    units = [o for o in p['objects'] if o['table']=='w3u']
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        tmp = Path(tmp)
        # Temporary balance reports and proposed map stay inside this job.
        map_care.BASE = tmp
        _, base = factions.build(src, ref, lore, CopyJob.ask, progress, profile, tmp/'base')
        balanced, _, reports = map_care.balance(CopyJob(), base, ref, True)
        shutil.copyfile(reports/'balance.txt', folder/'balance.txt')
        if balanced:
            patches = json.loads((reports/'changes.json').read_bytes())['patches']
            lookup = {o['id']:o for o in units}
            for patch in patches:
                lookup[patch['id']]['fields'].update(patch['fields'])
            profile = tmp/'balanced.json'
            profile.write_text(json.dumps(p, ensure_ascii=False, indent=2), encoding='utf8')
            _, base = factions.build(src, ref, lore, CopyJob.ask, progress, profile, tmp/'priced')
        progress('Встраиваю иконки и триггер «Эхо клятвы»…')
        result = folder/'Runerot_Union.w3x'
        notes = finish(base, tmp/result.name, units, tmp)
        for name in ('resources.json','project.json'):
            shutil.copyfile(base.parent/name, folder/name)
        report = (base.parent/'Report.md').read_text(encoding='utf8').replace(base.name, result.name)
        report = report.replace('Герои наследуют навыки стандартных героев Орды.',
                                'У героев разные наборы из четырёх изучаемых навыков.')
        report += '\n\n## Эхо клятвы\n\nКаждый род оставил на берегу по камню. Перед походом герои дали клятву вернуть имена павших домой. Когда герой убивает врага, камень отвечает ему теплом. Здания, иллюзии и призванные существа не учитываются.\n\n'
        report += '\n'.join(notes) + '\n\nСборка через проект JSON воспроизводит базовое дерево. Иконки и Эхо относятся к архивной сборке Рунерота.\n'
        (folder/'Report.md').write_text(report, encoding='utf8')
        with Archive(src) as old, Archive(tmp/result.name) as new:
            for name in wc.resources(old):
                if name.lower().endswith(('.mdx','.mdl','.blp','.dds','.tga','.w3e','.doo','.wpm')):
                    need(new.read(name)==old.read(name), 'Изменён исходный ресурс '+name)
            tables = {k:wc.gettable(new,k) for k in ('w3u','w3a','w3q')}
            rows = [tables[o['table']].byid(o['id']) for o in p['objects']]
            wc.validate_refs(tables,rows)
            factions.check_tree(p,rows)
            need('RunerotEcho' in new.read('war3map.j').decode(), 'Нет триггера Эха.')
        (tmp/result.name).rename(result)
    return result

def draft(src, folder):
    data = json.loads(sys.stdin.readline())
    path = prepare(src, folder)
    lines = [data['prompt'], '', 'Основная карта — '+path.name, 'Извлечённые файлы — files. Отчёт — Map.txt.']
    for key, label in [('donor','Карта ресурсов'), ('reference','Эталон')]:
        if data[key]:
            original = Path(data[key])
            need(original.is_file() and original.suffix.lower() in ('.w3x','.w3m'), 'Нужна карта.')
            copy = folder/(key+original.suffix)
            if copy==path:
                copy=folder/(key+'_extra'+original.suffix)
            shutil.copyfile(original,copy)
            lines.append(label+' — '+copy.name)
    imports = Path(data['root'])/'Imports'
    if imports.is_dir() and imports.resolve().is_relative_to(Path(data['root']).resolve()):
        total=0
        for source in imports.rglob('*'):
            if not source.is_file() or source.suffix.lower() not in ('.blp','.mdx','.tga','.dds'):
                continue
            total+=source.stat().st_size
            need(total<512*1024**2 and source.resolve().is_relative_to(imports.resolve()),'Проверьте Imports.')
            target=folder/'Imports'/source.relative_to(imports)
            target.parent.mkdir(exist_ok=True,parents=True)
            shutil.copyfile(source,target)
        if total:
            lines.append('Материалы проекта — Imports.')
    (folder/'Brief.txt').write_text('\n'.join(lines),encoding='utf8')
    return path

def portrait_copy(src,folder):
    import portrait_batch
    data=json.loads(sys.stdin.readline())
    source=Path(data['images'])
    units=portrait_batch.read_units(src)
    plan=dict(source=str(src),sha256=wc.hfile(src),engine="MDX Portrait",units=[])
    for code,unit in units.items():
        if not code.isalnum():continue
        image=source/(code+'.png')
        if not image.is_file():continue
        if max(portrait_batch.ImageStat.Stat(portrait_batch.picture(image)).stddev[:3])<9:continue
        name=folder/(code+'_SDXL.png')
        shutil.copyfile(image,name)
        files=portrait_batch.icons(name,folder,'Workshop_'+code+'_'+wc.hfile(name)[:8])
        plan['units'].append(dict(unit,image=name.name,files=files))
    need(plan['units'],'Нет подходящих портретов с камерой MDX.')
    portrait_batch.store_log(folder,plan)
    return map_care.assign(CopyJob(),src,folder)

def main(action, src):
    need(src.is_file() and src.suffix.lower() in ('.w3m','.w3x'), 'Нужна карта W3M или W3X.')
    if action == 'draft':
        job = draft
    elif action == 'project':
        sys.path.insert(1, str(KIT))
        if not (KIT/'terrain.py').is_file():
            sys.path.append(str(KIT.parent/'core'))
        from project_job import build_project
        job = build_project
    else:
        job = {'runerot':runerot, 'prepare':prepare, 'portrait':portrait_copy}[action]
    folder = war.BASE/'Workspace'/(action+'_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
    folder.mkdir(parents=True)
    result = job(src, folder)
    progress('RESULT '+str(result))

if __name__ == '__main__':
    main(sys.argv[1], Path(sys.argv[2]).resolve())
