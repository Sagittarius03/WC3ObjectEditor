"""One shared normal and skipped ending, with a detached copy of the AI plan."""

from copy import deepcopy
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from core.director import ai_plan, load_project
from ui.ai_script import OrderLog
from ui.editor_tools import action, confirm_delete, message
from ui.trigger_icons import icon


class Ending(QWidget):
    def __init__(self, scene):
        super().__init__(scene)
        self.scene = scene
        box = QVBoxLayout(self)
        row = QHBoxLayout()
        box.addLayout(row)
        self.skip = QCheckBox("Разрешить пропуск по Esc · игрок 1")
        self.skip.toggled.connect(scene.refresh)
        row.addWidget(self.skip)
        row.addStretch()
        row.addWidget(QLabel("После сцены"))
        self.finish = QComboBox()
        self.finish.setMinimumWidth(230)
        self.finish.setAccessibleName("Финальный триггер")
        self.finish.addItem("Без триггера", "")
        for name in scene.timeline.triggers:
            self.finish.addItem(icon("event"), name[7:], name)
        self.finish.currentIndexChanged.connect(scene.refresh)
        row.addWidget(self.finish)
        note = QLabel(
            "При пропуске звук останавливается, актёры переходят к последним целям, камера возвращается в игру. При любом завершении временные актёры удаляются, затем запускаются финальный триггер и сценарий ИИ."
        )
        note.setWordWrap(True)
        box.addWidget(note)
        row = QHBoxLayout()
        box.addLayout(row)
        self.title = QLabel()
        self.title.setTextFormat(Qt.PlainText)
        self.title.setWordWrap(True)
        row.addWidget(self.title, 1)
        row.addWidget(action(self, "Из редактора ИИ", "action", self.current))
        row.addWidget(action(self, "Из проекта…", "open", self.load))
        self.remove = action(self, "Убрать приказы", "delete", self.clear)
        row.addWidget(self.remove)
        self.log = OrderLog()
        self.grid = self.log.grid
        box.addWidget(self.log, 1)
        self.note = QLabel()
        self.note.setWordWrap(True)
        box.addWidget(self.note)
        self.assign([], "", refresh=False)

    def clear(self):
        if confirm_delete(self, "Убрать все волны и команды из финала? Проект ИИ сохранится."):
            self.assign([], "")

    def current(self):
        tools = getattr(self.scene.studio.parent(), "_tool_windows", {})
        director = tools.get("director")
        if director is None:
            message(
                self.note,
                "Откройте «ИИ · волны и отряды» или загрузите проект из файла.",
                error=True,
            )
            return
        self.choose(director.chapters)

    def load(self):
        name, _ = QFileDialog.getOpenFileName(self, "Проект кампании и ИИ", "", "Проект (*.json)")
        if not name:
            return
        try:
            self.choose(load_project(Path(name)))
        except (ValueError, OSError) as exc:
            message(self.note, str(exc), error=True)

    def choose(self, chapters):
        path = Path(self.scene.studio.session.map_path).resolve()
        matches = [
            c for c in chapters if (c.waves or c.steps) and (not c.path or c.path.resolve() == path)
        ]
        if not matches:
            message(
                self.note, "В проекте нет приказов для открытой или отдельной карты.", error=True
            )
            return
        names = [
            f"{i + 1} · {c.title} · волн {len(c.waves)}, команд {len(c.steps)}"
            for i, c in enumerate(matches)
        ]
        name, ok = QInputDialog.getItem(
            self, "ИИ после сцены", "Выберите источник приказов", names, len(names) - 1, False
        )
        if not ok:
            return
        chapter = matches[names.index(name)]
        try:
            self.assign(chapter.waves, chapter.title, steps=chapter.steps)
        except ValueError as exc:
            message(self.note, str(exc), error=True)

    def assign(self, waves, source, *, steps=None, refresh=True):
        if (
            not isinstance(waves, list)
            or not isinstance(source, str)
            or any(
                not isinstance(w, list) or len(w) != 9 or not all(isinstance(x, str) for x in w)
                for w in waves
            )
        ):
            raise ValueError("Недопустимые данные волн.")
        plan = ai_plan(waves, steps)
        self.waves = deepcopy(waves)
        self.steps = deepcopy(steps or [])
        self.source = source
        self.title.setText(f"ИИ · {source}" if source else "Приказы после сцены")
        self.remove.setEnabled(bool(waves or steps))
        self.log.show_plan(plan)
        message(
            self.note,
            "Отсчёт от финала сцены. Приказы копируются в черновик. После изменения проекта загрузите их снова.",
        )
        if refresh:
            self.scene.refresh()

    def restore(self, draft):
        self.assign(
            draft.get("waves", []),
            draft.get("wave_source", ""),
            steps=draft.get("steps", []),
            refresh=False,
        )
        self.skip.setChecked(draft.get("skip", False))
        finish = draft.get("finish", "")
        if not isinstance(finish, str):
            raise ValueError
        if self.finish.findData(finish) < 0:
            self.finish.addItem(icon("warning"), "Не найден · " + finish, finish)
        self.finish.setCurrentIndex(self.finish.findData(finish))

    def options(self):
        return {
            "skip": self.skip.isChecked(),
            "finish": self.finish.currentData(),
            "waves": self.waves,
            "steps": self.steps,
        }
