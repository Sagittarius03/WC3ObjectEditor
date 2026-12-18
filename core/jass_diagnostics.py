"""Fast source checks that do not invoke the map compiler."""

import re
from utils.i18n import tr


TOKEN = re.compile(r'//.*|/\*|"(?:[^"\\]|\\.)*(?:"|$)|\'(?:[^\'\\]|\\.)*(?:\'|$)')
BLOCKS = {
    "if": "endif", "loop": "endloop", "globals": "endglobals",
    "function": "endfunction", "library": "endlibrary", "scope": "endscope",
    "struct": "endstruct", "interface": "endinterface", "module": "endmodule",
    "method": "endmethod",
}


def check_source(source, language):
    issues = []
    blocks = []
    brackets = []
    pairs = {"(": ")", "[": "]"}
    if language == "cjass":
        pairs["{"] = "}"
    comment = None
    for line, raw in enumerate(source.splitlines(), 1):
        code = []
        remaining = raw
        while remaining:
            if comment is not None:
                _, end, remaining = remaining.partition("*/")
                if end:
                    comment = None
                continue
            match = TOKEN.search(remaining)
            if match is None:
                code.append(remaining)
                break
            code.append(remaining[:match.start()])
            token = match[0]
            remaining = remaining[match.end():]
            if token.startswith("//"):
                break
            if token == "/*":
                comment = line
            else:
                code.append(" ")
                if len(token) < 2 or not re.search(r'(?<!\\)(?:\\\\)*' + re.escape(token[0]) + r'$', token[1:]):
                    issues.append((line, tr("Незакрытый строковый литерал или rawcode.")))
        statement = "".join(code).strip()
        for char in statement:
            if char in pairs:
                brackets.append((line, pairs[char]))
            elif char in pairs.values():
                if brackets and brackets[-1][1] == char:
                    brackets.pop()
                else:
                    issues.append((line, tr("Лишняя или неожиданная скобка {char}.", char=char)))
        if language == "cjass":
            continue
        match = re.match(r"(?:(?:debug|private|public|static|stub|constant)\s+)*([a-zA-Z_]\w*)", statement)
        if not match:
            continue
        word = match[1]
        if word in ("if", "elseif") and not re.search(r"\bthen$", statement):
            issues.append((line, tr("После условия ожидается then.")))
        if word in ("else", "elseif") and (not blocks or blocks[-1][0] != "if"):
            issues.append((line, tr("{word} без соответствующего if.", word=word)))
        elif word in BLOCKS:
            if word == "function" and re.match(r"function\s+interface\b", statement):
                continue
            if word == "method" and blocks and blocks[-1][0] == "interface":
                continue
            blocks.append((word, line))
        elif word in BLOCKS.values():
            while blocks and BLOCKS[blocks[-1][0]] != word:
                opener, start = blocks.pop()
                issues.append((start, tr("Ожидается {closer}.", closer=BLOCKS[opener])))
            if blocks:
                blocks.pop()
            else:
                issues.append((line, tr("{word} без открывающего блока.", word=word)))
    issues.extend((line, tr("Ожидается {closer}.", closer=BLOCKS[word])) for word, line in blocks)
    issues.extend((line, tr("Ожидается закрывающая скобка {closing}.", closing=closing)) for line, closing in brackets)
    if comment is not None:
        issues.append((comment, tr("Незакрытый комментарий /*.")))
    return sorted(set(issues))


# Fast conservative checks for ordinary calls and assignments. The compiler
# remains authoritative for overloads, imported code, macros and vJASS scopes.
DECL = re.compile(r"(?m)^[ \t]*(?:(?:public|private|static|constant)\s+)*(?:native|function|method)\s+(\w+)\s+takes\s+([^\n]*?)\s+returns\s+(\w+)")
VAR = re.compile(r"^\s*(?:(?:private|public|constant|static)\s+)*(\w+)\s+(?:array\s+)?(\w+)\b")
IDENT = re.compile(r"[a-zA-Z_]\w*")


def symbols(source):
    functions, variables = {}, {}
    for match in DECL.finditer(source):
        args = [p.split() for p in match[2].split(",") if p.strip() != "nothing"]
        functions[match[1]] = ([p[0] for p in args if p], match[3])
    for group in re.finditer(r"(?ms)^[ \t]*globals\b(.*?)^[ \t]*endglobals\b", source):
        for line in group[1].splitlines():
            if m := VAR.match(line):
                variables[m[2]] = m[1]
    return functions, variables


def split_args(text):
    depth, start, args = 0, 0, []
    for pos, ch in enumerate(text):
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        elif not depth and ch == ",":
            args.append(text[start:pos].strip())
            start = pos + 1
    if text.strip():
        args.append(text[start:].strip())
    return args


def check_types(source, functions, globals_, *, strict=True):
    issues, local, declared = [], {}, set()
    function_lookup = {name.casefold(): signature for name, signature in functions.items()}
    comment = False
    primitive = {"integer", "real", "string", "boolean", "nothing"}
    def mismatch(expected, actual):
        return (expected != actual and expected in primitive and actual in primitive
                and (expected, actual) != ("real", "integer"))

    def infer(expr, line):
        if expr in local or expr in globals_:
            return local.get(expr, globals_.get(expr))
        if expr.startswith('"') and expr.endswith('"'):
            return "string"
        if expr in ("true", "false"):
            return "boolean"
        if expr == "null":
            return None
        if re.fullmatch(r"-?\d+|'....'|0x[0-9A-Fa-f]+", expr):
            return "integer"
        if re.fullmatch(r"-?(?:\d+\.\d*|\.\d+)", expr):
            return "real"
        if call := re.fullmatch(r"(\w+)\s*\((.*)\)", expr):
            depth = 0
            for char in call[2]:
                depth += (char == "(") - (char == ")")
                if depth < 0:
                    return None
            if depth:
                return None
            name = call[1]
            signature = function_lookup.get(name.casefold())
            if signature is None:
                return None
            types, result = signature
            args = split_args(call[2])
            if len(types) != len(args):
                issues.append((line, tr("{name} · ожидается аргументов {expected}, получено {actual}.", name=name, expected=len(types), actual=len(args))))
            for n, (arg, expected) in enumerate(zip(args, types), 1):
                actual = infer(arg, line)
                if mismatch(expected, actual):
                    issues.append((line, tr("{name} · аргумент {number}, ожидается {expected}, получено {actual}.", name=name, number=n, expected=expected, actual=actual)))
            return result
        if strict and IDENT.fullmatch(expr) and expr not in ("this", "thistype"):
            issues.append((line, tr("Неизвестная переменная ") + expr + "."))
        return None

    for line, raw in enumerate(source.splitlines(), 1):
        if comment:
            if "*/" not in raw:
                continue
            raw = raw.partition("*/")[2]
            comment = False
        text = TOKEN.sub(lambda m: "" if m[0].startswith("//") else
                         ('""' if m[0].startswith('"') else
                          ("'____'" if m[0].startswith("'") else m[0])), raw).strip()
        if "/*" in text:
            comment = "*/" not in text
            text = text.partition("/*")[0].strip()
        # Catch calls in expressions and standalone expressions as well as the
        # simpler `call`, `set`, and `local` forms handled by infer() below.
        for call in re.finditer(r"\b([A-Za-z_]\w*)\s*\(", text):
            name = call[1]
            if name.casefold() in {"if", "elseif", "while", "for", "function", "method", "native"}:
                continue
            if name.casefold() not in function_lookup:
                issues.append((line, tr("Неизвестная функция ") + name + "."))
        if fn := DECL.match(text):
            local = {a[1]: a[0] for p in fn[2].split(",") if len(a := p.split()) == 2}
            if fn[1] in declared and not text.startswith("private") and "method " not in text:
                issues.append((line, tr("Повторное объявление функции {name}.", name=fn[1])))
            declared.add(fn[1])
            continue
        if re.match(r"(?:(?:private|public|static)\s+)*(?:integer|real|string|boolean|unit|player|timer)\s+\w+\[\d+\]\s*$", text):
            issues.append((line, tr("Перед именем массива ожидается array.")))
        if text.startswith("call "):
            infer(text[5:].strip(), line)
        elif match := re.match(r"local\s+(\w+)\s+(?:array\s+)?(\w+)\b(?:\s*=\s*(.*))?", text):
            if match[2] in local:
                issues.append((line, tr("Повторное объявление {name}.", name=match[2])))
            local[match[2]] = match[1]
            if match[3] and mismatch(match[1], infer(match[3], line)):
                issues.append((line, tr("Для {name} ожидается {type}.", name=match[2], type=match[1])))
        elif match := re.match(r"set\s+(\w+)(?:\[.*\])?\s*=\s*(.*)", text):
            typ = infer(match[1], line)
            if mismatch(typ, infer(match[2], line)):
                issues.append((line, tr("Для {name} ожидается {type}.", name=match[1], type=typ)))
    return issues
