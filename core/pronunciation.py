"""Literal pronunciation overrides. Never rewrite role names or the script."""

import re
from functools import lru_cache


def validate_rules(rules):
    if not isinstance(rules, dict) or len(rules) > 500:
        raise ValueError("В одном словаре допускается до 500 записей.")
    seen = set()
    for word, sound in rules.items():
        if not all(
            isinstance(x, str)
            and x.strip() == x
            and x
            and len(x) <= 120
            and x.isprintable()
            for x in (word, sound)
        ):
            raise ValueError(
                "Заполните обе колонки. Допускается до 120 знаков в ячейке."
            )
        if word.casefold() in seen:
            raise ValueError(f"Повторяется запись «{word}».")
        seen.add(word.casefold())
    return rules


def combined_rules(common, personal):
    entries = {
        key.casefold(): (key, value)
        for rules in (common, personal)
        for key, value in rules.items()
    }
    return dict(entries.values())


@lru_cache(maxsize=32)
def _pattern(keys):
    # Longest match first. Do not replace a fragment of an already stressed word.
    choices = "|".join(re.escape(key) for key in sorted(keys, key=len, reverse=True))
    return re.compile(r"(?<![\w+])(?:" + choices + r")(?![\w+])", re.IGNORECASE)


def pronounce(text, common, personal, engine):
    rules = {
        k.casefold(): v for source in (common, personal) for k, v in source.items()
    }
    if rules:
        text = _pattern(tuple(rules)).sub(
            lambda m: rules.get(m[0].casefold(), m[0]), text
        )
    if engine != "silero":
        # The '+' accent marker belongs to Silero. Preserve arithmetic and C++.
        text = re.sub(r"(?<![+\d])\+(?=[аеёиоуыэюя])", "", text, flags=re.IGNORECASE)
    return text
