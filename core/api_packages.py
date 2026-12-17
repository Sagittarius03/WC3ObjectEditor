"""Per-map package selection and import of structured triggers and formula libraries."""
from __future__ import annotations

import ast
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
import re
import sys
from zipfile import ZipFile, is_zipfile

from core.api_inventory import declarations
from core.mpq import open_mpyq_archive
from core.trigger_codegen import Generator
from core.trigger_names import identifier
from core.trigger_project import argument_counts, decode, read_wct, read_wtg
from utils.i18n import tr


def package_directory():
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
    return base / "APIs"


def selection_key(work_dir):
    key = sha256(str(Path(work_dir).resolve()).encode()).hexdigest()
    return f"trigger/packages/{key}"


def packages(directory):
    if not directory.is_dir():
        return []
    return sorted((p for p in directory.rglob("*") if p.suffix.lower() in {".w3x", ".j"}
                   and not p.is_symlink() and p.is_file()), key=lambda p: (p.name.casefold(), p.name))


def package_key(path, directory):
    """Stable display/selection path for packages nested under APIs."""
    return Path(path).relative_to(directory).as_posix()


def _records(path, trigger_data):
    if is_zipfile(path):
        with ZipFile(path) as archive:
            files = {n.casefold(): n for n in archive.namelist()}
            wtg = archive.read(files["war3map.wtg"]) if "war3map.wtg" in files else None
            wct = archive.read(files["war3map.wct"]) if "war3map.wct" in files else None
            script = archive.read(files["war3map.j"]) if "war3map.j" in files else b""
    else:
        with open_mpyq_archive(path) as archive:
            wtg = archive.read_file("war3map.wtg")
            wct = archive.read_file("war3map.wct")
            script = archive.read_file("war3map.j") or b""
    if not wtg:
        raise ValueError(tr("Нет war3map.wtg с метаданными триггеров."))
    _, triggers, _, _, _, blocks, _ = read_wtg(wtg, argument_counts(trigger_data))
    header, bodies = b"", [b""] * len(triggers)
    if wct:
        _, _, header, bodies = read_wct(wct)
        if len(bodies) != len(triggers):
            raise ValueError(tr("Количество записей WTG и WCT не совпадает."))
    return triggers, blocks, header, bodies, script


_GLOBAL_BLOCK = re.compile(r"(?ms)^globals\s*\n(.*?)^endglobals\b")


def _compiled_trigger_source(script, symbol):
    """Fallback to a donor map's compiled functions when its GUI blocks are unsupported."""
    text = decode(script)
    functions = [match[0].strip() for match in re.finditer(
        rf"(?ms)^\s*function\s+(?:InitTrig_{re.escape(symbol)}|Trig_{re.escape(symbol)}_\w+)\s+takes\b.*?^\s*endfunction\b[^\n]*",
        text)]
    if not functions:
        return ""
    declarations = []
    for match in _GLOBAL_BLOCK.finditer(text):
        declarations.extend(line.rstrip() for line in match[1].splitlines()
                            if re.search(rf"\bgg_trg_{re.escape(symbol)}\b", line))
    prefix = "globals\n" + "\n".join(declarations) + "\nendglobals\n\n" if declarations else ""
    return prefix + "\n\n".join(functions) + "\n"


_FUNCTION = re.compile(r"(?m)^[ \t]*(?:(?:public|private|constant)\s+)*(?:function|native)\s+(\w+)\s+takes\b")
_TYPE = r"(?:integer|real|boolean)"
_SIGNATURE = re.compile(rf"function\s+([A-Za-z]\w*)\s+takes\s+(.+?)\s+returns\s+({_TYPE})", re.ASCII)
_EXPRESSION = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.Name,
               ast.Load, ast.Constant, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.USub, ast.UAdd,
               ast.And, ast.Or, ast.Not, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE)


def _formulas(raw):
    """Accept only scalar functions with one expression and no executable directives."""
    error = tr("Поддерживаются функции с одним return без вызовов и внешних переменных.")
    lines = [line.partition("//")[0].strip() for line in decode(raw.rstrip(b"\0")).splitlines()]
    lines = list(filter(None, lines))
    library = []
    if lines and (match := re.fullmatch(r"library(?:_once)?\s+([A-Za-z]\w*)", lines[0], re.ASCII)):
        if lines[-1] != "endlibrary":
            raise ValueError(error)
        library = [match[1]]
        lines = lines[1:-1]
    if not lines or len(lines) % 3:
        raise ValueError(error)
    functions = []
    out = []
    for pos in range(0, len(lines), 3):
        signature, body, end = lines[pos:pos + 3]
        match = _SIGNATURE.fullmatch(signature)
        if not match or end != "endfunction" or not body.startswith("return "):
            raise ValueError(error)
        name, params, result = match.groups()
        if name.casefold() in {"main", "config", "initglobals", "initcustomtriggers",
                               "runinitializationtriggers"} or name.startswith(("InitTrig_", "Trig_")):
            raise ValueError(error)
        arguments = {}
        if params != "nothing":
            for part in params.split(","):
                param = re.fullmatch(rf"({_TYPE})\s+([A-Za-z]\w*)", part.strip(), re.ASCII)
                if not param or param[2] in arguments:
                    raise ValueError(error)
                arguments[param[2]] = param[1]
        expr = body[7:].strip()
        if not re.fullmatch(r"[A-Za-z0-9_ .()+*/<>=!\-]+", expr) or "**" in expr:
            raise ValueError(error)
        try:
            tree = ast.parse(expr, mode="eval")
        except SyntaxError:
            raise ValueError(error) from None
        for node in ast.walk(tree):
            if type(node) not in _EXPRESSION:
                raise ValueError(error)
            if isinstance(node, ast.Name) and node.id not in arguments and node.id not in {"true", "false"}:
                raise ValueError(error)
            if isinstance(node, ast.Constant) and type(node.value) not in (float, int):
                raise ValueError(error)
        functions.append(name)
        out.extend([signature, "    return " + expr, "endfunction"])
    if library:
        out = ["library " + library[0], *out, "endlibrary"]
    return "\n".join(out) + "\n", functions, library


def _validate_blocks(project, trigger, nodes):
    for root in nodes:
        for node in root.walk():
            spec = project.catalogue.defs.get((node.kind, node.name))
            if (not spec or node.name in {"CustomScriptCode", "ExecuteFunc"} or
                    "scriptcode" in spec.types):
                raise ValueError(tr("Не поддерживается блок {name}.", name=node.name))
            for arg in node.arguments:
                while arg:
                    if arg.kind == 1 and not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", arg.value):
                        raise ValueError(tr("Недопустимое имя переменной."))
                    if arg.kind == 3 and any(c in arg.value for c in ("\r", "\n", "//!")):
                        raise ValueError(tr("Многострочный параметр блока."))
                    arg = arg.index
    Generator(project.catalogue, project.variables, trigger).generate(nodes)


@dataclass
class ImportReport:
    added: list[int] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def summary(self):
        return tr("Пакеты API · добавлено {added}, пропущено {skipped}",
                  added=len(self.added), skipped=len(self.notes))


def import_packages(project, directory, enabled, trigger_data, edits):
    """Stage supported records only. Existing records and user deletions take precedence."""
    report = ImportReport()
    if not enabled:
        return report
    if not project.structured or project.error:
        raise ValueError(tr("Для импорта нужны исходники WTG и WCT."))
    paths = {package_key(p, directory): p for p in packages(directory)}
    # Keep selections stored by older releases working for top-level packages.
    paths.update({p.name: p for p in packages(directory) if p.parent == Path(directory)})
    used = {t.symbol.casefold() for t in project.triggers if not t.comment}
    functions, libraries = set(), set()
    for text in (project.script, *edits.values()):
        functions.update(n.casefold() for n in _FUNCTION.findall(text))
        libraries.update(n.casefold() for n in declarations(text))
    for filename in sorted(set(enabled), key=lambda n: (n.casefold(), n)):
        path = paths.get(filename)
        if not path:
            report.notes.append(tr("Не найден пакет {name}", name=filename))
            continue
        try:
            if path.suffix.lower() == ".j":
                code = decode(path.read_bytes())
                if not code.strip():
                    raise ValueError(tr("Файл JASS пуст."))
                triggers, blocks, header, bodies, script = [], {}, b"", [], b""
            else:
                triggers, blocks, header, bodies, script = _records(path, trigger_data)
        except Exception as exc:
            report.notes.append(f"{filename} — {exc}")
            continue
        title = "API · " + path.stem
        folder = next((k for k, v in project.folders.items() if v.casefold() == title.casefold()), None)
        if folder in project.deleted_folders:
            report.notes.append(tr("Папка удалена из проекта — {name}", name=title))
            continue
        records = [(t.name, t, blocks.get(i), bodies[i]) for i, t in enumerate(triggers)
                   if t.enabled and not t.comment]
        if path.suffix.lower() == ".j":
            records = [(path.stem, None, None, code.encode("utf-8"))]
        if header.rstrip(b"\0").strip():
            records.insert(0, (path.stem + "_Header", None, None, header))
        if not records:
            report.notes.append(tr("Нет включённых триггеров — {name}", name=filename))
        for name, meta, nodes, raw in records:
            name = name.strip().removesuffix(".j")
            symbol = identifier(name).casefold()
            try:
                if symbol in used:
                    raise ValueError(tr("Имя триггера уже занято."))
                if nodes is None:
                    # Preserve full JASS bodies from donor maps. The old scalar formula
                    # parser discarded ordinary functions, which made most map packages unusable.
                    code = decode(raw.rstrip(b"\0"))
                    defs = _FUNCTION.findall(code)
                    libs = list(declarations(code))
                    if not code.strip():
                        raise ValueError(tr("Исходник триггера пуст."))
                else:
                    try:
                        _validate_blocks(project, meta, nodes)
                        defs, libs = ["InitTrig_" + symbol, "Trig_" + symbol + "_Actions"], []
                    except (ValueError, KeyError, RecursionError):
                        code = _compiled_trigger_source(script, meta.symbol)
                        if not code:
                            raise
                        nodes = None
                        raw = code.encode("utf-8")
                        defs = _FUNCTION.findall(code)
                        libs = list(declarations(code))
                keys = {n.casefold() for n in defs}
                lib_keys = {n.casefold() for n in libs}
                collisions = (keys & functions) | (lib_keys & libraries)
                if collisions or len(keys) != len(defs):
                    raise ValueError(tr("Повтор функции или библиотеки — {names}",
                                        names=", ".join(sorted(collisions or keys))))
                project._unique_name(name)
                if folder is None:
                    folder = project.add_folder(title)
                if nodes is None:
                    index = project.add_source(name, folder, "jass")
                    project.source[index] = code
                else:
                    index = project.add_gui(name, folder, nodes)
                    project.touch(index, initially_off=meta.initially_off, description=meta.description)
                used.add(symbol)
                functions.update(keys)
                libraries.update(lib_keys)
                report.added.append(index)
            except (ValueError, KeyError, RecursionError) as exc:
                report.notes.append(f"{filename} · {name} — {exc}")
    return report
