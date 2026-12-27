# undo_redo.py
"""
undo_redo.py — стек отмен/повторов в памяти (не в БД).

Запись: UndoEntry с двумя коллбэками — undo_fn/redo_fn. Коллбэки
замыкаются на ObjectDB, поэтому при отмене редактирования поле
возвращается к тому же состоянию, что было до правки.

Использование:

    stack = UndoStack()
    stack.push(UndoEntry(
        label="unit/h002/uhpm",
        undo_fn=lambda: db.set_field("unit", "h002", "uhpm", old_val),
        redo_fn=lambda: db.set_field("unit", "h002", "uhpm", 5000),
    ))
    stack.undo()
"""
from __future__ import annotations

from dataclasses import dataclass
from contextlib import contextmanager
from typing import Callable


@dataclass
class UndoEntry:
    label: str
    undo_fn: Callable[[], None]
    redo_fn: Callable[[], None]


class UndoStack:
    def __init__(self, limit: int = 200):
        self._undo: list[UndoEntry] = []
        self._redo: list[UndoEntry] = []
        self._limit = limit
        self._group = None
        self._listeners: list[Callable[[], None]] = []

    def add_listener(self, fn: Callable[[], None]) -> None:
        """Уведомление об изменении состояния (для кнопок toolbar)."""
        self._listeners.append(fn)

    def _notify(self) -> None:
        for fn in self._listeners:
            try:
                fn()
            except Exception:
                pass

    def push(self, entry: UndoEntry) -> None:
        if self._group is not None:
            self._group.append(entry)
            return
        self._undo.append(entry)
        self._redo.clear()
        if len(self._undo) > self._limit:
            self._undo.pop(0)
        self._notify()

    @contextmanager
    def group(self, label):
        """Expose a multi-field edit (for example an RGB color) as one action."""
        if self._group is not None:
            yield
            return
        self._group = entries = []
        try:
            yield
        finally:
            self._group = None
            if entries:
                def undo():
                    for entry in reversed(entries):
                        entry.undo_fn()

                def redo():
                    for entry in entries:
                        entry.redo_fn()

                self.push(UndoEntry(label, undo, redo))

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo_label(self) -> str:
        return self._undo[-1].label if self._undo else ""

    def redo_label(self) -> str:
        return self._redo[-1].label if self._redo else ""

    def undo(self) -> bool:
        if not self._undo:
            return False
        entry = self._undo.pop()
        try:
            entry.undo_fn()
        except Exception as e:
            print(f"[undo fail] {entry.label}: {e}")
            self._undo.append(entry)
            return False
        self._redo.append(entry)
        self._notify()
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        entry = self._redo.pop()
        try:
            entry.redo_fn()
        except Exception as e:
            print(f"[redo fail] {entry.label}: {e}")
            self._redo.append(entry)
            return False
        self._undo.append(entry)
        self._notify()
        return True

    def clear(self) -> None:
        self._undo.clear()
        self._redo.clear()
        self._notify()
