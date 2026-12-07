# spellcheck.py
"""
spellcheck.py — проверка орфографии на Hunspell (spylls) с fallback.

v3 (Hunspell):
  • Основной движок — spylls (чистый Python порт Hunspell).
    В комплекте идут словари en_US, ru, sv_SE.
  • Если spylls не загрузился (нет данных в exe и т.п.) — используется
    pyspellchecker (встроенные частотные словари ru/en).
  • pyenchant подключается как дополнительный источник, если установлен.
  • WC3-теги (|cAARRGGBB, |r, |n, <Obj,Field>, %d, {tag}) маскируются
    перед проверкой, чтобы не давать ложных срабатываний.
  • 4-символьные WC3-коды (h000, AHbz, uaco) не проверяются.
  • Диагностика показывает, какой движок активен для каждого языка
    и откуда загружены словари.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from PySide6.QtGui import (
    QSyntaxHighlighter, QTextCharFormat, QColor, QTextCursor,
)

# ── spylls (Hunspell) ──
try:
    from spylls.hunspell import Dictionary as _HunspellDict
    HAS_SPYLLS = True
except ImportError:
    HAS_SPYLLS = False

# ── pyenchant (опционально) ──
try:
    import enchant
    HAS_ENCHANT = True
except ImportError:
    HAS_ENCHANT = False

# ── pyspellchecker (fallback) ──
try:
    from spellchecker import SpellChecker as _PySpellChecker
    HAS_PYS = True
except ImportError:
    HAS_PYS = False


# ═══════════════════════ пути и bundled-детекция ═══════════════════════

def _is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _bundle_root() -> Path | None:
    if _is_frozen():
        mp = getattr(sys, "_MEIPASS", None)
        if mp:
            return Path(mp)
    return None


# ═══════════════════════ маскирование WC3-тегов ═══════════════════════

_WC3_STRIP_PATTERNS = (
    re.compile(r"\|c[0-9A-Fa-f]{8}"),
    re.compile(r"\|r"),
    re.compile(r"\|n"),
    re.compile(r"\|[a-zA-Z]"),
    re.compile(r"\bTRIGSTR_\d+\b", re.I),
    re.compile(r"<[A-Za-z0-9_]{4},[A-Za-z0-9_]+(?:,[^>]*)?>"),
    re.compile(r"%[a-zA-Z]"),
    re.compile(r"\{[^{}]*\}"),
)

_WORD_RE = re.compile(r"\b[А-Яа-яЁёA-Za-z][А-Яа-яЁёA-Za-z\-]{1,}\b")
_LATIN_RE = re.compile(r"[A-Za-z]")
_CYRILLIC_RE = re.compile(r"[А-Яа-яЁё]")

_WC3_CODE_RE = re.compile(r"^[A-Za-z][0-9A-Za-z]{3}$")
_VOWELS = set("aeiouyаеёиоуыэюя")


def _mask_wc3(text: str) -> str:
    out = list(text)
    for pat in _WC3_STRIP_PATTERNS:
        for m in pat.finditer(text):
            for i in range(m.start(), m.end()):
                out[i] = " "
    return "".join(out)


def _looks_like_wc3_code(word: str) -> bool:
    if len(word) != 4 or not _WC3_CODE_RE.match(word):
        return False
    if any(c.isdigit() for c in word):
        return True
    if not any(c.lower() in _VOWELS for c in word):
        return True
    return False


# ═══════════════════════ пользовательский словарь ═══════════════════════

_CUSTOM_WORDS_FILE = Path.home() / ".wc3tools" / "custom_words.txt"


def _load_custom_words() -> set[str]:
    """Загружает слова, которые всегда считаются правильными."""
    if not _CUSTOM_WORDS_FILE.is_file():
        return set()
    try:
        words = set()
        for line in _CUSTOM_WORDS_FILE.read_text(encoding="utf-8").splitlines():
            w = line.strip()
            if w and not w.startswith("#"):
                words.add(w.lower())
        return words
    except Exception:
        return set()


# ═══════════════════════ SpellChecker ═══════════════════════

class SpellChecker:
    def __init__(self):
        self._hunspell: dict[str, _HunspellDict] = {}
        self._enchant_dicts: list = []
        self._enchant_loaded: list[str] = []
        self._pys: dict[str, _PySpellChecker] = {}
        self._pys_loaded: list[str] = []
        self._custom_words: set[str] = _load_custom_words()
        self._errors: list[str] = []
        self._init()

    # ── инициализация ──

    def _init(self) -> None:
        # 1. spylls (Hunspell) — основной движок
        if HAS_SPYLLS:
            for name in ("ru", "en_US"):
                try:
                    d = _HunspellDict.from_files(name)
                    # Проверяем, что словарь реально работает
                    probe = "привет" if name == "ru" else "hello"
                    if d.lookup(probe):
                        self._hunspell[name] = d
                    else:
                        self._errors.append(
                            f"spylls {name}: словарь загружен, но не "
                            f"распознаёт пробное слово «{probe}» — пропущен"
                        )
                except Exception as e:
                    self._errors.append(f"spylls {name}: {e}")

        # 2. pyenchant (если spylls не покрыл язык)
        if HAS_ENCHANT:
            self._try_enchant()

        # 3. pyspellchecker (fallback для языков, не покрытых spylls)
        if HAS_PYS:
            for lang in ("ru", "en"):
                if self._has_hunspell_for(lang):
                    continue
                try:
                    self._pys[lang] = _PySpellChecker(language=lang)
                    self._pys_loaded.append(lang)
                except Exception as e:
                    self._errors.append(f"pyspellchecker {lang}: {e}")

    def _has_hunspell_for(self, lang: str) -> bool:
        if lang == "ru":
            return "ru" in self._hunspell
        if lang == "en":
            return "en_US" in self._hunspell
        return False

    def _try_enchant(self) -> None:
        ru_codes = ("ru_RU", "ru", "Russian", "russian", "ru-RU")
        en_codes = ("en_US", "en_GB", "en", "English", "english", "en-US")
        for codes in (ru_codes, en_codes):
            for code in codes:
                try:
                    d = enchant.Dict(code)
                    # Проверка «живости»
                    probe = "привет" if code.lower().startswith(("ru", "russian")) else "hello"
                    if not d.check(probe):
                        continue
                    self._enchant_dicts.append(d)
                    self._enchant_loaded.append(code)
                    break
                except Exception:
                    continue

    # ── API ──

    def is_available(self) -> bool:
        return (bool(self._hunspell) or bool(self._enchant_dicts)
                or bool(self._pys))

    def _can_check_latin(self) -> bool:
        if "en_US" in self._hunspell or "en" in self._pys:
            return True
        return any(c.lower().startswith(("en", "english"))
                   for c in self._enchant_loaded)

    def _can_check_cyrillic(self) -> bool:
        if "ru" in self._hunspell or "ru" in self._pys:
            return True
        return any(c.lower().startswith(("ru", "russian"))
                   for c in self._enchant_loaded)

    def check(self, word: str) -> bool:
        if not word or len(word) < 2:
            return True
        if _looks_like_wc3_code(word):
            return True
        if word.lower() in self._custom_words:
            return True

        has_latin = bool(_LATIN_RE.search(word))
        has_cyr = bool(_CYRILLIC_RE.search(word))
        relevant = ((has_latin and self._can_check_latin())
                    or (has_cyr and self._can_check_cyrillic()))
        if not relevant:
            return True

        # 1) Hunspell (spylls)
        if has_cyr and "ru" in self._hunspell:
            if self._hunspell["ru"].lookup(word):
                return True
        if has_latin and "en_US" in self._hunspell:
            if self._hunspell["en_US"].lookup(word):
                return True

        # 2) enchant
        for d in self._enchant_dicts:
            try:
                if d.check(word):
                    return True
            except Exception:
                pass

        # 3) pyspellchecker (fallback)
        if has_latin and "en" in self._pys:
            try:
                if not self._pys["en"].unknown([word]):
                    return True
            except Exception:
                pass
        if has_cyr and "ru" in self._pys:
            try:
                if not self._pys["ru"].unknown([word]):
                    return True
            except Exception:
                pass

        return False

    def suggest(self, word: str) -> list[str]:
        if _looks_like_wc3_code(word):
            return []

        has_latin = bool(_LATIN_RE.search(word))
        has_cyr = bool(_CYRILLIC_RE.search(word))

        # 1) Hunspell
        if has_cyr and "ru" in self._hunspell:
            try:
                sugs = list(self._hunspell["ru"].suggest(word))
                if sugs:
                    return sugs[:8]
            except Exception:
                pass
        if has_latin and "en_US" in self._hunspell:
            try:
                sugs = list(self._hunspell["en_US"].suggest(word))
                if sugs:
                    return sugs[:8]
            except Exception:
                pass

        # 2) enchant
        for d in self._enchant_dicts:
            try:
                sugs = d.suggest(word)
                if sugs:
                    return sugs[:8]
            except Exception:
                pass

        # 3) pyspellchecker
        for lang, active in (("en", has_latin), ("ru", has_cyr)):
            if not active or lang not in self._pys:
                continue
            try:
                cands = self._pys[lang].candidates(word)
            except Exception:
                cands = None
            if cands:
                return sorted(
                    cands,
                    key=lambda w: (abs(len(w) - len(word)), w.lower()),
                )[:8]
        return []

    def diagnostics(self) -> str:
        lines: list[str] = []
        lines.append(f"Запуск из exe:  {'да' if _is_frozen() else 'нет'}")
        bundle = _bundle_root()
        if bundle:
            lines.append(f"_MEIPASS:       {bundle}")

        lines.append("")
        lines.append("── Движки ──")
        lines.append(f"spylls (Hunspell): {'установлен' if HAS_SPYLLS else 'НЕ установлен'}")
        lines.append(f"pyenchant:         {'установлен' if HAS_ENCHANT else 'НЕ установлен'}")
        lines.append(f"pyspellchecker:    {'установлен' if HAS_PYS else 'НЕ установлен'}")

        lines.append("")
        lines.append("── Активные словари ──")
        if self._hunspell:
            lines.append("Hunspell (spylls):")
            for name in self._hunspell:
                lines.append(f"  • {name}")
        if self._enchant_loaded:
            lines.append(f"enchant:          {', '.join(self._enchant_loaded)}")
        if self._pys_loaded:
            lines.append(f"pyspellchecker:   {', '.join(self._pys_loaded)}")

        if self._custom_words:
            lines.append(f"Пользовательские слова: {len(self._custom_words)}")

        lines.append("")
        if self.is_available():
            lines.append("СТАТУС: активна")
            if not self._can_check_cyrillic():
                lines.append("  ⚠ Кириллица НЕ проверяется — нет русского словаря.")
            if not self._can_check_latin():
                lines.append("  ⚠ Латиница НЕ проверяется — нет английского словаря.")
        else:
            lines.append("СТАТУС: НЕАКТИВНА")
            lines.append("")
            lines.append("Установите spylls (рекомендуется):")
            lines.append("    pip install spylls")
            lines.append("или pyspellchecker:")
            lines.append("    pip install pyspellchecker")
            lines.append("")
            lines.append("Для exe не забудьте добавить в spec:")
            lines.append("    from PyInstaller.utils.hooks import collect_data_files")
            lines.append("    datas = collect_data_files('spylls')")

        if self._errors:
            lines.append("")
            lines.append("Ошибки загрузки:")
            for e in self._errors[:10]:
                lines.append(f"  {e}")
        return "\n".join(lines)


# ═══════════════════════ Singleton ═══════════════════════

_default_checker: SpellChecker | None = None


def get_default_checker() -> SpellChecker:
    global _default_checker
    if _default_checker is None:
        _default_checker = SpellChecker()
    return _default_checker


def reload_default_checker() -> SpellChecker:
    global _default_checker
    _default_checker = SpellChecker()
    return _default_checker


# ═══════════════════════ Highlighter ═══════════════════════

class SpellHighlighter(QSyntaxHighlighter):
    def __init__(self, document, checker: SpellChecker):
        super().__init__(document)
        self._checker = checker
        fmt = QTextCharFormat()
        fmt.setUnderlineStyle(QTextCharFormat.WaveUnderline)
        fmt.setUnderlineColor(QColor(255, 40, 40))
        fmt.setBackground(QColor(255, 210, 210, 90))
        self._fmt = fmt

    def highlightBlock(self, text: str) -> None:
        if not self._checker.is_available() or not text:
            return
        masked = _mask_wc3(text)
        for m in _WORD_RE.finditer(masked):
            w = m.group(0)
            if not self._checker.check(w):
                self.setFormat(m.start(), len(w), self._fmt)


def attach_spellchecker(widget, checker: SpellChecker | None = None) -> SpellChecker:
    """Прикрепляет подсветку + контекстное меню замены."""
    if checker is None:
        checker = get_default_checker()

    highlighter = SpellHighlighter(widget.document(), checker)
    widget._spellchecker = checker
    widget._spell_highlighter = highlighter

    def _context_menu(event):
        cur = widget.cursorForPosition(event.pos())
        cur.select(QTextCursor.WordUnderCursor)
        word = cur.selectedText().strip()
        menu = widget.createStandardContextMenu()
        if word and not _looks_like_wc3_code(word) and not checker.check(word):
            sugs = checker.suggest(word)
            if sugs:
                menu.addSeparator()
                head = menu.addAction("Заменить:")
                head.setEnabled(False)
                for sug in sugs:
                    act = menu.addAction(sug)
                    act.triggered.connect(
                        lambda _c=False, s=sug, c=QTextCursor(cur):
                            c.insertText(s)
                    )
            else:
                menu.addSeparator()
                no = menu.addAction("Нет вариантов замены")
                no.setEnabled(False)
        menu.exec(event.globalPos())

    widget.contextMenuEvent = _context_menu
    return checker