"""Classic campaign packaging. Only private copies receive generated JASS."""

import hashlib
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory

from core.mpq import MPQ, open_mpyq_archive
from core.mpq_writer import write_mpq
from core.placement_script import _CREATE, _GENERATOR, _rawcode
from core.trigger_project import FUNCTION, verify_game_script


def _key(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _string(text):
    if not text.strip() or "\0" in text:
        raise ValueError("Проверьте название главы.")
    return text.encode() + b"\0"


def info(campaign, maps, names):
    campaign.validate()
    if not maps or len(names) != len(maps):
        raise ValueError("Добавьте хотя бы одну главу.")
    data = bytearray(pack("<iii", 1, 1, 6059))
    for text in (
        campaign.title,
        campaign.difficulty,
        campaign.author,
        campaign.description,
    ):
        data.extend(text.encode() + b"\0")
    # Fixed difficulty, preset background, no ambient track or fog, human UI.
    data.extend(
        pack("<ii", 2 if any(n.lower().endswith(".w3x") for n in names) else 0, 0)
    )
    data.extend(b"\0\0" + pack("<i", 0) + b"\0")
    data.extend(pack("<ifffIii", 0, 0, 5000, 0, 0, 0, len(maps)))
    for i, (m, name) in enumerate(zip(maps, names, strict=True)):
        data.extend(pack("<i", int(not i or not campaign.locked)))
        data.extend(_string(f"Глава {i + 1}") + _string(m.title) + _string(name))
    data.extend(pack("<i", len(names)))
    for name in names:
        data.extend(b"\0" + _string(name))
    return bytes(data)


@dataclass(frozen=True)
class Hero:
    code: str
    variable: str
    position: int
    label: str


def candidates(script):
    """Only static placements. Never capture units spawned by gameplay triggers."""
    result = {}
    for fn in FUNCTION.finditer(script):
        if not _GENERATOR.fullmatch(fn[1]):
            continue
        for row in re.finditer(r"(?m)^[^\n]+", fn[0]):
            m = _CREATE.fullmatch(row[0])
            if not m or not m["unit"] or not m["handle"]:
                continue
            code = _rawcode(m["raw"])
            if not re.fullmatch("[A-Z][A-Za-z0-9]{3}", code):
                continue
            var = m["handle"]
            # A local handle may be reused. Bind it to this exact placement.
            token = (
                var
                if var.startswith("gg_unit_")
                else fn[1] + "_" + _key(row[0].strip())
            )
            label = f"{code}  ·  {m['x']}, {m['y']}  ·  {var}"
            if token in result:
                result[token] = None
            else:
                result[token] = Hero(code, var, fn.start() + row.end(), label)
    return {k: v for k, v in result.items() if v}


def read_script(path):
    with open_mpyq_archive(path) as archive:
        if not all(
            archive.get_hash_table_entry(n) for n in ("war3map.w3i", "war3map.w3e")
        ):
            raise ValueError("Отсутствуют данные карты или ландшафт.")
        for name in ("war3map.j", r"Scripts\war3map.j"):
            if script := archive.read_file(name):
                # Latin-1 is a reversible byte mapping. All injected syntax is ASCII.
                return name, script.decode("latin1")
    raise ValueError("В карте не найден игровой JASS.")


def variables(script):
    return {
        name: kind
        for kind, name in re.findall(
            r"(?m)^[ \t]*(boolean|integer)[ \t]+(udg_[a-zA-Z0-9_]+)\b", script
        )
    }


def _load_values(cache, edge, values):
    lines = [
        "function EvialCampaignValues takes nothing returns nothing",
        f'local gamecache gc = InitGameCache("{cache}")',
    ]
    for var, kind in values.items():
        key = _key("var:" + var)
        lines.extend(
            [
                f'if HaveStored{kind.title()}(gc, "{edge}", "{key}") then',
                f'set {var} = GetStored{kind.title()}(gc, "{edge}", "{key}")',
                "endif",
            ]
        )
    return lines + ["set gc = null", "endfunction"]


def _restore(cache, edge, heroes):
    lines = [
        "function EvialCampaignRestore takes nothing returns nothing",
        f'local gamecache gc = InitGameCache("{cache}")',
        "local unit restored = null",
    ]
    for slot, var in heroes.items():
        key = _key(slot)
        lines.extend(
            [
                f'if {var} != null and HaveStoredUnit(gc, "{edge}", "{key}") then',
                f'set restored = RestoreUnit(gc, "{edge}", "{key}", GetOwningPlayer({var}), GetUnitX({var}), GetUnitY({var}), GetUnitFacing({var}))',
                "if restored != null then",
                f"if GetUnitTypeId(restored) == GetUnitTypeId({var}) then",
                # RestoreUnit can displace the hero around the still-present placeholder.
                f"call SetUnitX(restored, GetUnitX({var}))",
                f"call SetUnitY(restored, GetUnitY({var}))",
                f"call RemoveUnit({var})",
                f"set {var} = restored",
                "else",
                "call RemoveUnit(restored)",
                "endif",
                "endif",
                "endif",
            ]
        )
    return lines + ["set restored = null", "set gc = null", "endfunction"]


def _victory(cache, edge, heroes, name, button, values, *, reset=False):
    lines = [
        "function EvialCampaignVictory takes player victor, boolean showDialog, boolean scores returns nothing"
    ]
    if heroes or values or reset:
        lines.extend(
            [
                f'local gamecache gc = InitGameCache("{cache}")',
                "local boolean ok = gc != null",
                "if ok then",
            ]
        )
        lines.append(f'call FlushStoredMission(gc, "{edge}")')
        for var, kind in values.items():
            lines.append(
                f'call Store{kind.title()}(gc, "{edge}", "{_key("var:" + var)}", {var})'
            )
        for slot, var in heroes.items():
            lines.extend(
                [
                    f"if {var} == null or not IsUnitType({var}, UNIT_TYPE_HERO) then",
                    "set ok = false",
                    f'elseif not StoreUnit(gc, "{edge}", "{_key(slot)}", {var}) then',
                    "set ok = false",
                    "endif",
                ]
            )
        lines.extend(
            [
                # Cache failure must not strand the player in a completed, paused mission.
                "if not SaveGameCache(gc) then",
                "set ok = false",
                "endif",
                "endif",
                "set gc = null",
                "if not ok then",
                'call DisplayTimedTextToPlayer(victor, 0., 0., 12., "Campaign: progress may not be saved. Continuing to the next chapter.")',
                "endif",
            ]
        )
    return lines + [
        f'call SetNextLevelBJ("{name}")',
        f"call SetCustomCampaignButtonVisible({button}, true)",
        "call CustomVictoryBJ(victor, showDialog, scores)",
        "endfunction",
    ]


def branch_target(maps, index):
    """Resolve the true branch just as the W3N builder will. None means victory."""
    chapter = maps[index]
    if index + 1 >= len(maps) or not re.fullmatch(r"udg_[a-zA-Z0-9_]+", chapter.condition):
        raise ValueError(f"«{chapter.title}» · проверьте условие перехода и порядок глав.")
    if chapter.destination == "@end":
        return None
    matches = [i for i, m in enumerate(maps) if m.path.name == chapter.destination]
    if len(matches) != 1 or matches[0] <= index + 1:
        raise ValueError(f"«{chapter.title}» · выберите в «Сюжете» одну главу после следующей.")
    return matches[0]


def preview_route(maps, true_at_victory):
    """A flag can change between victories, so inputs are indexed by chapter."""
    alternatives = {i: branch_target(maps, i) for i, m in enumerate(maps) if m.condition}
    route = []
    i = 0
    while i is not None and i < len(maps):
        route.append(i)
        i = alternatives[i] if i in alternatives and i in true_at_victory else i + 1
    return route


def install_chapter_ai(script, chapter):
    """A one-shot event gives waits a trigger thread, separate from map setup."""
    if chapter.ai_start_ms is None:
        return script
    from core.director import ai_plan, order_body

    delay = chapter.ai_start_ms
    if type(delay) is not int or not 0 <= delay <= 86400000:
        raise ValueError("Задержка старта ИИ должна быть от 0 до 86 400 000 мс.")
    if not chapter.steps and not chapter.waves:
        raise ValueError("Добавьте команды или волны, либо отключите запуск ИИ.")
    if re.search(r"\bEvialChapterAI(?:Init)?\b", script):
        raise ValueError("В карте уже есть функции запуска ИИ главы.")
    mains = [m for m in FUNCTION.finditer(script) if m[1] == "main"]
    if len(mains) != 1 or re.search(r"(?m)^[ \t]*return\b", mains[0][0]):
        raise ValueError("Для запуска ИИ нужна одна функция main без досрочного выхода.")
    main = mains[0]
    triggers = set(re.findall(r"(?m)^[ \t]*trigger[ \t]+(gg_trg_\w+)\b", script))
    plan = ai_plan(chapter.waves, chapter.steps, triggers)
    helpers = "\n".join([
        "", "function EvialChapterAI takes nothing returns nothing",
        *plan.declarations, order_body(plan),
        "call DestroyTrigger(GetTriggeringTrigger())", "endfunction", "",
        "function EvialChapterAIInit takes nothing returns nothing",
        "local trigger t = CreateTrigger()",
        "call TriggerAddAction(t, function EvialChapterAI)",
        f"call TriggerRegisterTimerEvent(t, {delay / 1000:.3f}, false)",
        "set t = null", "endfunction", "",
    ])
    end = re.search(r"(?m)^[ \t]*endfunction\b", main[0]).start()
    return (script[:main.start()] + helpers + main[0][:end]
            + "    call EvialChapterAIInit()\n" + main[0][end:] + script[main.end():])



def patch(script, campaign, maps, names, index):
    """Link adjacent chapters. A lone binding or a changed hero type is an error."""
    chapter = maps[index]
    prev = maps[index - 1].heroes if index else {}
    following = maps[index + 1].heroes if index + 1 < len(maps) else {}
    if not campaign.automatic:
        if chapter.heroes or campaign.locked or campaign.variables or chapter.condition:
            raise ValueError("Для переноса и открытия глав включите автопереходы.")
        return install_chapter_ai(script, chapter), None
    campaign.validate()
    declared = variables(script)
    for name, kind in campaign.variables.items():
        if declared.get(name) != kind:
            raise ValueError(f"В карте требуется {kind} {name}.")
    alt = None
    if chapter.condition:
        if declared.get(chapter.condition) != "boolean":
            raise ValueError("Проверьте условие перехода и порядок глав.")
        alt = branch_target(maps, index)
    if "function EvialCampaign" in script:
        raise ValueError("Используйте исходную карту без внедрённого кода кампании.")
    available = candidates(script) if chapter.heroes else {}
    captures = []
    globals_ = []
    incoming = {}
    outgoing = {}
    if len(set(chapter.heroes.values())) != len(chapter.heroes):
        raise ValueError("Герой назначен дважды.")
    for slot, token in chapter.heroes.items():
        hero = available.get(token)
        if not hero:
            raise ValueError(f"Не найден герой «{slot}». Повторите привязку.")
        if slot not in prev and slot not in following:
            raise ValueError(f"Назначьте «{slot}» также в соседней главе.")
        var = hero.variable
        if not var.startswith("gg_unit_"):
            var = "EvialHero" + _key(slot)
            globals_.append(f"unit {var} = null")
            captures.append((hero.position, f"\nset {var} = {hero.variable}"))
        if slot in prev:
            incoming[slot] = var
        if slot in following:
            outgoing[slot] = var
    for pos, line in sorted(captures, reverse=True):
        script = script[:pos] + line + script[pos:]
    if globals_:
        script, n = re.subn(
            r"(?m)^[ \t]*endglobals\b",
            "\n".join([*globals_, "endglobals"]),
            script,
            count=1,
        )
        if not n:
            raise ValueError("Не найден блок globals.")
    helpers = []
    warning = None
    cache = "Evial" + campaign.cache_id + ".w3v"

    def edge(i):
        return _key(maps[i].path.name + "|" + maps[i + 1].path.name)

    if index and campaign.variables:
        main = next((m for m in FUNCTION.finditer(script) if m[1] == "main"), None)
        init = (
            re.search(r"(?m)^[ \t]*call[ \t]+InitGlobals\s*\(\s*\)[^\n]*\n", main[0])
            if main
            else None
        )
        if not init:
            raise ValueError("Для загрузки переменных нужен вызов InitGlobals().")
        pos = main.start() + init.end()
        script = script[:pos] + "    call EvialCampaignValues()\n" + script[pos:]
        helpers.extend(_load_values(cache, edge(index - 1), campaign.variables))
    if incoming:
        main = next((m for m in FUNCTION.finditer(script) if m[1] == "main"), None)
        init = (
            re.search(
                r"(?m)^[ \t]*call[ \t]+(?:InitGlobals|InitCustomTriggers|RunInitializationTriggers)\s*\(",
                main[0],
            )
            if main
            else None
        )
        if not init:
            raise ValueError(
                "Не найдено место для восстановления героев перед инициализацией триггеров."
            )
        if not any(
            _GENERATOR.fullmatch(name)
            for name in re.findall(
                r"(?m)^[ \t]*call[ \t]+(\w+)\s*\(", main[0][: init.start()]
            )
        ):
            raise ValueError(
                "Не найдена расстановка героев перед инициализацией триггеров."
            )
        pos = main.start() + init.start()
        script = script[:pos] + "    call EvialCampaignRestore()\n" + script[pos:]
        helpers.extend(_restore(cache, edge(index - 1), incoming))
    if index + 1 < len(maps):
        script, n = re.subn(
            r"(?m)^([ \t]*call[ \t]+)CustomVictoryBJ(?=[ \t]*\()",
            r"\1EvialCampaignVictory",
            script,
        )
        if n:
            standard = _victory(
                cache,
                edge(index),
                outgoing,
                names[index + 1],
                index + 1,
                campaign.variables,
            )
            if chapter.condition:
                standard[0] = standard[0].replace(
                    "EvialCampaignVictory", "EvialCampaignDefault"
                )
                helpers.extend(standard)
                if alt is not None:
                    passed = {
                        slot: v
                        for slot, v in outgoing.items()
                        if all(slot in m.heroes for m in maps[index + 1 : alt + 1])
                    }
                    alternative = _victory(
                        cache,
                        edge(alt - 1),
                        passed,
                        names[alt],
                        alt,
                        campaign.variables,
                        reset=bool(maps[alt].heroes),
                    )
                    alternative[0] = alternative[0].replace(
                        "EvialCampaignVictory", "EvialCampaignOther"
                    )
                    helpers.extend(alternative)
                helpers.extend(
                    [
                        "function EvialCampaignVictory takes player victor, boolean showDialog, boolean scores returns nothing",
                        f"if {chapter.condition} then",
                    ]
                )
                if alt is None:
                    helpers.extend(
                        [
                            'call SetNextLevelBJ("")',
                            "call CustomVictoryBJ(victor, showDialog, scores)",
                        ]
                    )
                else:
                    helpers.append(
                        "call EvialCampaignOther(victor, showDialog, scores)"
                    )
                helpers.extend(
                    [
                        "else",
                        "call EvialCampaignDefault(victor, showDialog, scores)",
                        "endif",
                        "endfunction",
                    ]
                )
            else:
                helpers.extend(standard)
        elif outgoing or campaign.locked or campaign.variables or chapter.condition:
            raise ValueError(
                "В действия победы добавьте вызов CustomVictoryBJ. Не найдено место для автоперехода."
            )
        else:
            warning = "Нет CustomVictoryBJ. Следующую главу можно открыть из меню."
    if helpers:
        end = re.search(r"(?m)^[ \t]*endglobals\b[^\n]*\n", script)
        if not end:
            raise ValueError("Не найден блок globals.")
        script = script[: end.end()] + "\n".join(helpers) + "\n" + script[end.end() :]
    return install_chapter_ai(script, chapter), warning


def _install(path, member, data, work, warnings):
    from utils.settings import AppSettings

    settings = AppSettings()
    helper = settings.trigger_compiler_path("jass")
    scripts = {k: settings.trigger_script_path(k) for k in ("common", "blizzard")}
    local = work / "war3map.j"
    local.write_bytes(data)
    if (
        not helper
        or not Path(helper).with_name("pjass.exe").is_file()
        or not all(v and Path(v).is_file() for v in scripts.values())
    ):
        warnings.append("pJass недоступен. Проверена только структура JASS.")
        helper = None
    verify_game_script(work, helper, scripts)
    if not MPQ(path).add(local, member, verbose=False):
        raise ValueError("MPQEditor не смог обновить копию карты.")
    with open_mpyq_archive(path) as archive:
        if archive.read_file(member) != data:
            raise ValueError("Ошибка проверки записанного скрипта.")


def build_campaign(chapters, campaign, output, progress=lambda msg: None):
    output = Path(output)
    maps = chapters[1:]
    campaign.validate()
    if not maps:
        raise ValueError("Добавьте хотя бы одну карту.")
    if output.suffix.lower() != ".w3n" or any(
        m.path.resolve() == output.resolve() for m in maps
    ):
        raise ValueError("Выберите отдельный файл .w3n.")
    if campaign.container:
        from core.campaign_archive import rebuild
        return rebuild(maps,campaign,output,progress)
    names = []
    for i, m in enumerate(maps, 1):
        if not m.path.is_file() or m.path.suffix.lower() not in (".w3x", ".w3m"):
            raise ValueError(f"Глава {i}. Карта не найдена: {m.path}")
        name = m.path.name
        if not re.fullmatch(
            r"[A-Za-z0-9_ ()-][A-Za-z0-9_. ()-]{0,110}\.w3[xm]",
            name,
            re.IGNORECASE | re.ASCII,
        ):
            if not campaign.automatic:
                raise ValueError(
                    "Для ручных переходов используйте имена карт латиницей."
                )
            name = f"Chapter{i:03d}" + m.path.suffix.lower()
        names.append(name)
    if len({n.casefold() for n in names}) != len(names):
        raise ValueError("Имена карт в архиве должны быть уникальны.")
    manifest = info(campaign, maps, names)
    warnings = []
    with TemporaryDirectory(dir=output.parent) as temp:
        root = Path(temp)
        descriptor = root / "war3campaign.w3f"
        descriptor.write_bytes(manifest)
        files = [(descriptor.name, descriptor)]
        if campaign.shared:
            from core.campaign_assets import shared_files
            files.extend(shared_files(campaign.shared,root))
        previous = {}
        for i, m in enumerate(maps):
            progress(f"Глава {i + 1} из {len(maps)} · {m.title}")
            path = root / f"mission{i}{m.path.suffix.lower()}"
            shutil.copyfile(m.path, path)
            try:
                member, script = read_script(path)
                choices = candidates(script) if m.heroes else {}
                current = {
                    k: choices[t].code for k, t in m.heroes.items() if t in choices
                }
                for slot, code in current.items():
                    if previous.get(slot, code) != code:
                        raise ValueError(
                            f"У «{slot}» разные ID героев в соседних главах."
                        )
                previous = current
                modified, warning = patch(script, campaign, maps, names, i)
                if warning:
                    warnings.append(f"{m.title} · {warning}")
                if modified != script:
                    _install(path, member, modified.encode("latin1"), root, warnings)
                files.append((names[i], path))
            except Exception as exc:
                raise ValueError(f"Глава {i + 1} · {m.title}\n{exc}") from exc
        progress("Упаковка карт и проверка содержимого…")
        if sum(path.stat().st_size for _, path in files) + 65536 >= 2**32:
            raise ValueError("Кампания слишком велика для MPQ v0 (4 ГиБ).")
        archive = write_mpq(files, root / "data.mpq", compress=bool(campaign.shared))
        result = root / "campaign.w3n"
        with result.open("wb") as stream, archive.open("rb") as payload:
            header = b"HM3W" + bytes(4) + _string(campaign.title) + pack("<II", 0, 1)
            stream.write(header.ljust(512, b"\0"))
            shutil.copyfileobj(payload, stream)
        with open_mpyq_archive(result) as check:
            for name, path in files:
                # Raw MPQ entries can be checked blockwise, including large chapters.
                entry = check.get_hash_table_entry(name)
                if entry is None:
                    raise ValueError(f"Отсутствует файл кампании: {name}")
                if campaign.shared:
                    if check.read_file(name)!=path.read_bytes():
                        raise ValueError("Не совпадает ресурс кампании "+name)
                    continue
                block = check.block_table[entry.block_table_index]
                if (
                    block.size != path.stat().st_size
                    or block.archived_size != block.size
                ):
                    raise ValueError(f"Неверный размер файла: {name}")
                check.file.seek(check.header["offset"] + block.offset)
                with path.open("rb") as source:
                    if any(
                        check.file.read(len(chunk)) != chunk
                        for chunk in iter(lambda: source.read(1024 * 1024), b"")
                    ):
                        raise ValueError(f"Ошибка проверки архива: {name}")
                if name == descriptor.name and check.read_file(name) != manifest:
                    raise ValueError(f"Ошибка проверки архива: {name}")
        if campaign.compact:
            from core.campaign_assets import compact
            compact(result,progress)
        result.replace(output)
    return list(dict.fromkeys(warnings))
