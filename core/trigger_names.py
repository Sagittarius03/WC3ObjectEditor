"""Stable JASS identifiers and token-aware reference updates."""
import hashlib
import re

_RU = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
               "a b v g d e yo zh z i y k l m n o p r s t u f h ts ch sh shch - y - e yu ya".split()))
_RU.update({k.upper(): v.capitalize() for k, v in _RU.items()})
_TABLE = str.maketrans({k: v.replace("-", "") for k, v in _RU.items()})


def identifier(name, used=()):
    base = re.sub("[^a-zA-Z0-9]+", "_", name.translate(_TABLE)).strip("_")
    if not base:
        base = "Id_" + hashlib.sha256(name.encode()).hexdigest()[:8]
    if base[0].isdigit():
        base = "N_" + base
    taken = {s.casefold() for s in used}
    result = base
    n = 2
    while result.casefold() in taken:
        result = f"{base}_{n}"
        n += 1
    return result


_TOKEN = re.compile(r"""//[^\n]*|/\*[\s\S]*?\*/|(?:\bExecuteFunc\s*\(\s*)?"(?:\\.|[^"\\])*"|'[^'\n]*'|\w+""")


def rewrite(code, triggers, variables):
    if not triggers and not variables:
        return code
    exact = {"udg_" + k: "udg_" + v for k, v in variables.items()}
    for prefix in ("gg_trg_", "InitTrig_"):
        exact.update({prefix + k: prefix + v for k, v in triggers.items()})
    keys = sorted(triggers, key=len, reverse=True)

    def token(word):
        if word.startswith("Trig_"):
            for key in keys:
                if word.startswith("Trig_" + key + "_"):
                    return "Trig_" + triggers[key] + word[5+len(key):]
        return exact.get(word, word)

    def change(match):
        word = match[0]
        if word.startswith("ExecuteFunc") and '"' in word:
            prefix, _, name = word.partition('"')
            return prefix + '"' + token(name[:-1]) + '"'
        return token(word)
    return _TOKEN.sub(change, code)
