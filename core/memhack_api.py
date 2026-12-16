"""MemHack 1.7 gameplay catalogue and vJASS linking for compatible maps."""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from core.jass_diagnostics import DECL
from utils.i18n import tr


ROOT = Path(__file__).resolve().parents[1] / "assets" / "toolchain" / "memhack"
MODULE = re.compile(r"(?ms)^library[ \t]+(\w+)\b.*?^endlibrary\b")
LIBRARY = re.compile(r"(?m)^[ \t]*library(?:_once)?[ \t]+(\w+)")
LITERALS = re.compile(
    r'//[^\n]*|/\*[\s\S]*?(?:\*/|\Z)|"(?:[^"\\\n]|\\.)*(?:"|$)|'
    r"'(?:[^'\\\n]|\\.)*(?:'|$)", re.M)
REFERENCE = re.compile(r"(?<![\w.])([A-Za-z_]\w*)\s*\(|\bfunction\s+(\w+)\b(?!\s+takes\b)")
EXECUTE = re.compile(r'\bExecuteFunc\s*\(\s*"(\w+)"\s*\)')
HOST = {"APIMemory", "APIMemoryGameData", "APIMemoryAllCalls", "APIMemoryHStormDLL", "APIBasicUtils"}


@dataclass(frozen=True)
class Entry:
    library: str
    signature: str
    parameters: tuple[str, ...]


@lru_cache(maxsize=1)
def modules():
    return {m[1]: m[0] for m in MODULE.finditer((ROOT / "gameplay.j").read_text(encoding="utf-8"))}


def protect_vjass(code):
    """Keep stock vJASS modules out of AdicHelper's cJASS dependency pass."""
    # The original map omits nocjass on APIMemoryFrameData. AdicHelper adds
    # cjLib dependencies there, moving it below all the frame consumers.
    sections = re.compile(r"(?ms)^[ \t]*//![ \t]*nocjass\b.*?^[ \t]*//![ \t]*endnocjass\b"
                          r"|^library[ \t]+(\w+)\b.*?^endlibrary\b")

    def guard(match):
        original = modules().get(match[1])
        if original is None or original.split() != match[0].split():
            return match[0]
        return "//! nocjass\n" + match[0] + "\n//! endnocjass"

    return sections.sub(guard, code)


@lru_cache(maxsize=1)
def catalogue():
    result = {}
    for library, code in [*modules().items(), ("", (ROOT / "host.txt").read_text(encoding="utf-8"))]:
        for m in DECL.finditer(LITERALS.sub(" ", code)):
            if not m[0].lstrip().startswith("function ") or m[1].startswith(("Init_", "InitTrig_")):
                continue
            parameters = tuple(p.split()[-1] for p in m[2].split(",") if p.strip() != "nothing")
            result[m[1]] = Entry(library, m[0].strip(), parameters)
    return result


@dataclass(frozen=True)
class LinkPlan:
    calls: tuple[str, ...] = ()
    additions: tuple[str, ...] = ()
    has_runtime: bool = False
    error: str = ""

    def source(self):
        if self.error or not self.additions:
            return ""
        body = "\n\n".join(modules()[name] for name in self.additions)
        return ("// MemHack API v1.7 · Unryze and contributors · WC3ObjectEditor\n"
                "//! nocjass\n" + body + "\n//! endnocjass\n")

    def check_declarations(self):
        # Only for a disposable type-check, never write these into the game.
        return "\n".join(catalogue()[name].signature.replace("function ", "native ", 1)
                         for name in self.calls)

    def preview(self):
        return ", ".join(self.calls[:5]) + (" …" if len(self.calls) > 5 else "")


def plan(code, provided=()):
    """Inspect active, translated source. Locally implemented functions take priority."""
    # Keep positions for literal ExecuteFunc calls and discard other string contents.
    masked = LITERALS.sub(lambda m: " " * len(m[0]), code)
    names = {m[1] or m[2] for m in REFERENCE.finditer(masked)}
    names.update(m[1] for m in EXECUTE.finditer(code) if masked.startswith("ExecuteFunc", m.start()))
    defined = {m[1] for m in DECL.finditer(masked) if "method " not in m[0]}
    present = set(LIBRARY.findall(masked))
    runtime = HOST <= present and "Init_MemoryHack" in defined
    api = catalogue()
    calls = tuple(sorted((names & api.keys()) - defined - set(provided)))
    if not calls:
        return LinkPlan(has_runtime=runtime)
    if not runtime:
        return LinkPlan(calls, error=tr(
            "Для {names} нужна карта с исходниками и инициализацией MemHack v1.7. "
            "В этой карте основа не найдена. Доступна проверка сигнатур.",
            names=LinkPlan(calls).preview()))
    missing = tuple(name for name in modules() if name not in present)
    unresolved = [name for name in calls if api[name].library not in missing]
    if unresolved:
        return LinkPlan(calls, has_runtime=True, error=tr(
            "В установленном MemHack v1.7 отсутствуют функции {names}. Проверьте версию библиотек.",
            names=", ".join(unresolved[:5])))
    conflicts = sorted(name for name in defined & api.keys() if api[name].library in missing)
    if conflicts:
        return LinkPlan(calls, has_runtime=True, error=tr(
            "Конфликт имён с игровым API MemHack v1.7 — {names}. Существующий код сохранён.",
            names=", ".join(conflicts[:5])))
    return LinkPlan(calls, missing, True)


def installation_report(code, saved_script):
    """Inspect active source and the last game script without running a compiler."""
    link = plan(code)
    masked = LITERALS.sub(" ", code)
    installed = set(LIBRARY.findall(masked)) & modules().keys()
    rename = "SetUnitNameMemHack"
    lines = [
        tr("Исходники основы MemHack v1.7 найдены.") if link.has_runtime
        else tr("В активных исходниках нет полной основы MemHack v1.7."),
        tr("Игровых библиотек в исходниках — {count} из {total}.",
           count=len(installed), total=len(modules())),
    ]
    for title, text in ((tr("Активные исходники"), masked),
                        (tr("Сохранённый war3map.j"), LITERALS.sub(" ", saved_script))):
        found = any(m[1] == rename and m[0].strip().startswith("function ")
                    for m in DECL.finditer(text))
        lines.append(tr("{where} — {result}", where=title, result=(
            tr("есть реализация SetUnitNameMemHack.") if found
            else tr("реализация SetUnitNameMemHack не найдена."))))
    if link.error:
        lines.extend(["", link.error])
    elif link.additions:
        lines.extend(["", tr("Для вызовов {names} редактор предложит подключить библиотеки после проверки.",
                             names=link.preview()), ", ".join(link.additions)])
    lines.extend(["", tr("Проверяются объявления в коде. Инициализацию и поведение в игре проверьте через «Тест карты».")])
    return "\n".join(lines)


def add_sources(project, edits, source):
    """Stage a normal, editable custom trigger in the project being saved."""
    folder_name = "MemHack v1.7"
    folder = next((key for key, title in project.folders.items()
                   if title == folder_name and key not in project.deleted_folders), None)
    if folder is None:
        folder = project.add_folder(folder_name)
    used = {t.symbol.casefold() for t in project.triggers}
    name, suffix = "MemHackGameplay", 1
    while name.casefold() in used:
        suffix += 1
        name = f"MemHackGameplay{suffix}"
    index = project.add_source(name, folder, "vjass")
    edits[index] = project.source[index] = source
