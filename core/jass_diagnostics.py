"""Fast source checks that do not invoke the map compiler."""

import re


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
                    issues.append((line, "Незакрытый строковый литерал или rawcode."))
        statement = "".join(code).strip()
        for char in statement:
            if char in pairs:
                brackets.append((line, pairs[char]))
            elif char in pairs.values():
                if brackets and brackets[-1][1] == char:
                    brackets.pop()
                else:
                    issues.append((line, f"Лишняя или неожиданная скобка {char}."))
        if language == "cjass":
            continue
        match = re.match(r"(?:(?:debug|private|public|static|stub|constant)\s+)*([a-zA-Z_]\w*)", statement)
        if not match:
            continue
        word = match[1]
        if word in ("if", "elseif") and not re.search(r"\bthen$", statement):
            issues.append((line, "После условия ожидается then."))
        if word in ("else", "elseif") and (not blocks or blocks[-1][0] != "if"):
            issues.append((line, f"{word} без соответствующего if."))
        elif word in BLOCKS:
            if word == "function" and re.match(r"function\s+interface\b", statement):
                continue
            if word == "method" and blocks and blocks[-1][0] == "interface":
                continue
            blocks.append((word, line))
        elif word in BLOCKS.values():
            while blocks and BLOCKS[blocks[-1][0]] != word:
                opener, start = blocks.pop()
                issues.append((start, f"Ожидается {BLOCKS[opener]}."))
            if blocks:
                blocks.pop()
            else:
                issues.append((line, f"{word} без открывающего блока."))
    issues.extend((line, f"Ожидается {BLOCKS[word]}.") for word, line in blocks)
    issues.extend((line, f"Ожидается закрывающая скобка {closing}.") for line, closing in brackets)
    if comment is not None:
        issues.append((comment, "Незакрытый комментарий /*."))
    return sorted(set(issues))
