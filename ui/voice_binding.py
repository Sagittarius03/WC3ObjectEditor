"""Map-specific voice assignments and dialogue staging."""

import hashlib
import json
import wave
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from PySide6.QtCore import Qt, QThreadPool, QTimer, QUrl
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
)

from core.release_optimizer import read_import_table
from core.scene_timeline import Key
from core.trigger_project import decode
from core.unit_voices import map_units
from core.voice_dialogue import timeline, timestamp
from core.voice_map import assign_response, import_scene, placed_units, scene_action
from core.voice_reference import extract_clips
from ui.voice_reference import ArchiveJob, UnitTreeMixin, _game_index

ACTIONS = {
    "what": "Выбор",
    "yes": "Приказ",
    "yesattack": "Атака",
    "ready": "Готовность",
    "pissed": "Повторный выбор",
    "warcry": "Боевой клич",
    "death": "Гибель",
    "attack": "Атака",
    "move": "Движение",
}


class ResponseDialog(UnitTreeMixin, QDialog):
    def __init__(self, studio):
        super().__init__(studio)
        self.studio = studio
        self.setWindowTitle("Ответ юнита в карте")
        self.resize(890, 570)
        main = QHBoxLayout(self)
        left = QVBoxLayout()
        main.addLayout(left, 4)
        self.build_tree(studio, left)
        self.index_status = QLabel("Читаю архивы игры…")
        self.index_status.setWordWrap(True)
        left.addWidget(self.index_status)
        right = QVBoxLayout()
        main.addLayout(right, 5)
        self.header = QLabel("Выберите юнита и ответ для замены")
        right.addWidget(self.header)
        self.responses = QListWidget()
        self.responses.setSpacing(3)
        self.responses.currentRowChanged.connect(self.target_changed)
        right.addWidget(self.responses)
        self.details = QLabel()
        self.details.setTextFormat(Qt.PlainText)
        self.details.setWordWrap(True)
        self.details.setTextInteractionFlags(Qt.TextSelectableByMouse)
        right.addWidget(self.details)
        self.temp = TemporaryDirectory(ignore_cleanup_errors=True)
        self.player = QMediaPlayer(self)
        self.output = QAudioOutput(self)
        self.player.setAudioOutput(self.output)
        listen = QHBoxLayout()
        self.original = QPushButton("Слушать оригинал")
        self.original.setEnabled(False)
        self.original.clicked.connect(self.listen_original)
        dub = QPushButton("Слушать дубль")
        dub.clicked.connect(lambda: self.play(self.studio.path))
        stop = QPushButton("Стоп")
        stop.clicked.connect(self.player.stop)
        for btn in (self.original, dub, stop):
            listen.addWidget(btn)
        right.addLayout(listen)
        self.assign = QPushButton("Заменить ответ в карте")
        self.assign.setEnabled(False)
        self.assign.clicked.connect(self.save)
        right.addWidget(self.assign)
        manifest = studio.session.extracted_dir / "war3map.imp"
        self.existing = (
            {
                n.replace("/", "\\").casefold()
                for flag, n in read_import_table(manifest)[1]
                if flag not in (5, 8)
            }
            if manifest.exists()
            else set()
        )
        self.job = ArchiveJob(_game_index)
        self.job.result.done.connect(self.loaded, Qt.QueuedConnection)
        QThreadPool.globalInstance().start(self.job)

    def play(self, path):
        self.player.stop()
        self.player.setSource(QUrl.fromLocalFile(str(path)))
        self.player.play()

    def listen_original(self):
        clip = self.unit.clips[self.responses.currentRow()]
        temp = self.temp

        def extract():
            return clip[1], extract_clips([clip], Path(temp.name) / uuid4().hex)[0]

        self.original.setText("Загрузка…")
        self.original.setEnabled(False)
        self.sample_job = ArchiveJob(extract)
        self.sample_job.result.done.connect(self.sample_loaded, Qt.QueuedConnection)
        QThreadPool.globalInstance().start(self.sample_job)

    def sample_loaded(self, result, error):
        self.original.setText("Слушать оригинал")
        self.original.setEnabled(self.responses.currentRow() >= 0)
        if error:
            self.index_status.setText(error)
        elif self.original.isEnabled() and result[0] == self.target:
            self.play(result[1])

    def loaded(self, result, error):
        if error:
            self.index_status.setText(error)
            return
        self.populate(map_units(result[1], getattr(self.studio, "object_db", None)))

    def select_unit(self, item, *_):
        self.unit = self.units.get(item.data(0, Qt.UserRole)) if item else None
        self.responses.clear()
        self.header.setText("Выберите юнита и ответ для замены")
        if self.unit:
            self.header.setText(
                f"{self.unit.label} · {self.unit.rawcode} · {self.unit.sound}"
            )
            for action, name, _ in self.unit.clips:
                label = ACTIONS.get(action.casefold(), action)
                suffix = "  ·  из карты" if name.casefold() in self.existing else ""
                self.responses.addItem(
                    f"{label}   ·   {name.split(chr(92))[-1]}{suffix}"
                )

    def target_changed(self, index):
        self.player.stop()
        self.original.setEnabled(index >= 0 and self.original.text() != "Загрузка…")
        self.assign.setEnabled(index >= 0)
        self.details.clear()
        if index < 0:
            return
        self.target = self.unit.clips[index][1]
        others = [
            f"{u.label} ({u.rawcode})"
            for u in self.units.values()
            if u != self.unit
            and any(n.casefold() == self.target.casefold() for _, n, _ in u.clips)
        ]
        info = "Замена действует на все объекты с этим файлом."
        if others:
            info += "\nТакже используют: " + ", ".join(others[:4])
            if len(others) > 4:
                info += f" и ещё {len(others) - 4}"
        self.details.setToolTip("\n".join(others))
        self.details.setText(self.target + "\n\n" + info)

    def save(self):
        try:
            args = (assign_response, self.studio.path, self.unit, self.target)
            try:
                self.studio.apply_assets(*args)
            except FileExistsError:
                if (
                    QMessageBox.question(
                        self,
                        "Заменить файл?",
                        f"В карте уже есть {self.target}. Заменить его выбранным дублем?",
                        QMessageBox.Yes | QMessageBox.No,
                        QMessageBox.No,
                    )
                    != QMessageBox.Yes
                ):
                    return
                self.studio.apply_assets(*args, replace=True)
        except (OSError, ValueError, wave.Error, EOFError, RuntimeError) as exc:
            QMessageBox.warning(self, "Ответ юнита", str(exc))
            return
        self.studio.status.setText(f"Ответ заменён в карте · {self.target}")
        self.accept()


class SceneDialog(QDialog):
    def __init__(self, dialogue):
        super().__init__(dialogue)
        self.dialogue = dialogue
        self.studio = dialogue.studio
        from ui.trigger_icons import icon

        self.setWindowIcon(icon("scene"))
        self.setWindowTitle("Монтаж катсцены · " + self.studio.session.map_path.name)
        self.preview3d = None
        self.resize(800, 610)
        self.prefix = "Scene_" + uuid4().hex[:10]
        session = self.studio.session
        script = session.extracted_dir / "war3map.j"
        units = placed_units(decode(script.read_bytes())) if script.is_file() else []
        self.key = (
            "studio/actors/"
            + hashlib.sha256(str(session.map_path.resolve()).encode()).hexdigest()
        )
        try:
            self.saved = json.loads(
                self.studio.settings.value(self.key, "{}", type=str)
            )
            if not isinstance(self.saved, dict):
                self.saved = {}
        except ValueError:
            self.saved = {}
        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(
                "Выберите роль, затем «Назначить» для юнита на карте или «Актёр» для временного персонажа."
                if units
                else "В карте нет доступных переменных юнитов. Добавьте временного актёра из библиотеки или используйте закадровый звук."
            )
        )
        layout.itemAt(0).widget().setWordWrap(True)
        self.table = QTableWidget(len(dialogue.roles), 3)
        self.table.setHorizontalHeaderLabels(["Роль", "Источник звука", "Жест"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        tabs = QTabWidget()
        tabs.addTab(self.table, "Роли и жесты")
        self.split = QSplitter(Qt.Vertical)
        self.split.addWidget(tabs)
        layout.addWidget(self.split, 1)
        # Keep one list even for large maps with many speaking roles.
        self.spawned = {}
        self.sources = QStandardItemModel(self)
        self.sources.appendRow(QStandardItem("За кадром · 2D"))
        db = getattr(self.studio, "object_db", None)
        labels = {}
        for unit in units:
            rawcode = unit[len("gg_unit_") :].rsplit("_", 1)[0]
            if db and rawcode not in labels:
                obj = db.get_object("unit", rawcode)
                labels[rawcode] = obj.display_name if obj else ""
            name = labels.get(rawcode)
            item = QStandardItem(f"{name} · {unit}" if name else unit)
            item.setData(unit, Qt.UserRole)
            self.sources.appendRow(item)
        self.rows = {}
        for i, role in enumerate(dialogue.roles):
            self.table.setItem(i, 0, QTableWidgetItem(role))
            source = QComboBox()
            source.setModel(self.sources)
            source.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            gesture = QComboBox()
            for label, value in (
                ("Без жеста", ""),
                ("Говорит", "talk"),
                ("Стоит", "stand"),
                ("Атакует", "attack"),
                ("Заклинание", "spell"),
            ):
                gesture.addItem(label, value)
            saved = self.saved.get(role, {})
            if isinstance(saved, dict):
                actor = saved.get("unit")
                if actor and actor not in units:
                    source.setPlaceholderText("Выберите заново")
                    source.setCurrentIndex(-1)
                elif actor:
                    source.setCurrentIndex(source.findData(actor))
                gesture.setCurrentIndex(
                    max(0, gesture.findData(saved.get("gesture", "")))
                )
            self.rows[role] = (source, gesture)
            for col, widget in enumerate((source, gesture), 1):
                self.table.setCellWidget(i, col, widget)
                widget.currentIndexChanged.connect(self.refresh)
        self.cues = QTableWidget(len(dialogue.lines), 4)
        tabs.addTab(self.cues, "Взгляд по репликам")
        self.cues.setHorizontalHeaderLabels(
            ["Начало", "Реплика", "Смотреть на", "Поворот"]
        )
        self.cues.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.cues.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeToContents
        )
        self.cues.setEditTriggers(QTableWidget.NoEditTriggers)
        self.looks = []
        for i, (start, _) in enumerate(timeline(dialogue.lines)):
            line = dialogue.lines[i]
            self.cues.setItem(i, 0, QTableWidgetItem(timestamp(start)))
            label = QTableWidgetItem(f"{line.task['role']} · {line.subtitle}")
            label.setToolTip(label.text())
            self.cues.setItem(i, 1, label)
            target = QComboBox()
            target.addItem("Без поворота")
            for role in dialogue.roles:
                if role != line.task["role"]:
                    target.addItem(role, role)
            mode = QComboBox()
            mode.addItem("Голова", "head")
            mode.addItem("Весь юнит", "body")
            mode.setToolTip(
                "Взгляд сбрасывается после реплики. Поворот всего юнита сохраняется."
            )
            self.looks.append((target, mode))
            for col, widget in enumerate((target, mode), 2):
                self.cues.setCellWidget(i, col, widget)
                widget.currentIndexChanged.connect(self.refresh)
        from ui.screen_fit import CommandRow
        row = CommandRow()
        self.show3d = QCheckBox("3D-предпросмотр")
        self.show3d.setEnabled(getattr(self.studio, "object_db", None) is not None)
        self.show3d.toggled.connect(self.toggle3d)
        self.follow = QCheckBox("Камера сцены")
        self.follow.setChecked(True)
        self.follow.setEnabled(False)
        self.follow.toggled.connect(self.follow_camera)
        row.addWidget(self.show3d)
        row.addWidget(self.follow)
        self.captions = QCheckBox("Субтитры на выбранном языке")
        self.captions.setChecked(True)
        self.camera = QCheckBox("Камера на говорящего")
        for w in (self.captions, self.camera):
            row.addWidget(w)
            w.toggled.connect(self.refresh)
        layout.addLayout(row)
        from ui.voice_blocking import Movement

        self.movement = None
        try:
            self.movement = Movement(session.extracted_dir, dialogue)
        except (ValueError, OSError):
            pass
        if self.movement:
            tabs.addTab(self.movement, "Расстановка и движение")
            self.movement.changed.connect(self.refresh)
            self.resize(940, 745)
        from ui.scene_timeline import SceneTimeline

        self.resize(1050, 735)
        self.timeline = SceneTimeline(self)
        tabs.addTab(self.timeline, "Шкала времени")
        from ui.scene_ending import Ending
        self.ending=Ending(self)
        tabs.addTab(self.ending,icon("event"),"Финал и ИИ")
        self.preview = QPlainTextEdit(readOnly=True)
        tabs.addTab(self.preview, "Код JASS")
        self.tabs = tabs
        for widget, key in (
            (self.table, "unit"),
            (self.movement, "map"),
            (self.timeline, "scene"),
            (self.preview, "jass"),
        ):
            if widget is not None:
                tabs.setTabIcon(tabs.indexOf(widget), icon(key))
        tabs.setTabIcon(1, icon("condition"))
        tabs.tabBar().moveTab(tabs.indexOf(self.timeline), 0)
        tabs.setCurrentWidget(self.timeline)
        self.caption = "Пробел · пуск и пауза на шкале времени. Игровые триггеры исполняются только в игре."
        from PySide6.QtGui import QKeySequence, QShortcut

        self.play_shortcut = QShortcut(QKeySequence("Space"), self.timeline)
        self.play_shortcut.setContext(Qt.WidgetWithChildrenShortcut)
        self.play_shortcut.activated.connect(self.timeline.listen)
        self.draft_key = (
            self.key
            + "/timeline/"
            + hashlib.sha256(
                json.dumps(
                    [(l.task["role"], l.task["text"]) for l in dialogue.lines]
                    + [
                        ("extra", role)
                        for role in dialogue.roles
                        if not any(l.task["role"] == role for l in dialogue.lines)
                    ]
                ).encode()
            ).hexdigest()
        )
        previous_key = self.draft_key
        if getattr(dialogue, "scene_id", ""):
            self.draft_key += "/" + dialogue.scene_id
        self.note = QLabel(self.caption)
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.add = QPushButton("Импортировать реплики и скопировать JASS")
        if all(l.task.get("silent") for l in dialogue.lines):
            self.add.setText("Подготовить сцену для триггера")
        self.add.setIcon(icon("import"))
        self.add.clicked.connect(self.save)
        export = QHBoxLayout()
        layout.addLayout(export)
        export.addWidget(self.add, 1)
        self.go_trigger = QPushButton(icon("action"), "К триггерам")
        self.go_trigger.setToolTip("Подготовить сцену и открыть редактор триггеров")
        self.go_trigger.clicked.connect(self.open_trigger)
        self.go_trigger.setVisible(
            hasattr(self.studio.parent(), "_open_trigger_editor")
        )
        export.addWidget(self.go_trigger)
        self.refresh()
        initial = getattr(dialogue, "initial_montage", None)
        if initial and not self.studio.settings.contains(self.draft_key):
            self.restore_draft(initial=initial)
        else:
            self.restore_draft(self.draft_key if self.studio.settings.contains(self.draft_key) else previous_key)

    def open_trigger(self):
        if self.timeline.isEnabled():
            if not self.add.isEnabled():
                return
            self.save()
            if self.timeline.isEnabled():
                return
        self.studio.goto_trigger = True
        self.accept()

    def follow_camera(self, enabled):
        if enabled and self.preview3d:
            self.preview3d.focus = None
            self.preview3d.seek(self.timeline.time.value())

    def toggle3d(self, on):
        from ui.scene_preview import ScenePreview

        self.follow.setEnabled(on)
        if not on:
            if self.preview3d:
                self.preview3d.shutdown()
                self.preview3d.hide()
                self.preview3d.deleteLater()
                self.preview3d = None
            return
        self.preview3d = ScenePreview(self)
        self.split.insertWidget(0, self.preview3d)
        self.split.setSizes([400, 445])
        self.preview3d.show()
        QTimer.singleShot(0, self, self.load3d)

    def load3d(self):
        if not self.preview3d:
            return
        try:
            self.preview3d.load()
        except Exception as exc:  # noqa: BLE001 - unsupported terrain or native renderer
            self.show3d.setChecked(False)
            self.note.setText(f"3D-предпросмотр недоступен. {exc}")

    def restore_draft(self, key=None, *, initial=None):
        try:
            draft = initial or json.loads(
                self.studio.settings.value(key or self.draft_key, "{}", type=str)
            )
            if not isinstance(draft, dict) or not draft:
                return
            keys = [Key(**item) for item in draft["keys"]]
            if not isinstance(draft.get("spawned", {}), dict):
                raise TypeError
            for unit, spec in draft.get("spawned", {}).items():
                self.register_actor(unit, spec)
            for role, (source, gesture) in self.rows.items():
                unit, action = draft["actors"][role]
                source.setCurrentIndex(source.findData(unit) if unit else 0)
                gesture.setCurrentIndex(max(0, gesture.findData(action)))
            for (target, mode), (role, kind) in zip(
                self.looks, draft["looks"], strict=True
            ):
                target.setCurrentIndex(max(0, target.findData(role)))
                mode.setCurrentIndex(max(0, mode.findData(kind)))
            if self.movement:
                for i, r, action, x, y in draft["moves"]:
                    if (
                        r in self.rows
                        and type(i) is int
                        and 0 <= i < len(self.looks)
                        and action in ("move", "place")
                        and all(
                            type(n) in (int, float) and abs(n) <= 100000 for n in (x, y)
                        )
                    ):
                        self.movement.moves[i, r] = (action, x, y)
            self.ending.restore(draft)
            self.camera.setChecked(draft["camera"])
            self.captions.setChecked(draft["captions"])
            from core.scene_timeline import montage

            order = draft.get("order", self.timeline.order)
            starts = draft.get("starts", self.timeline.starts)
            if (
                not isinstance(order, list)
                or not isinstance(starts, list)
                or len(starts) != len(order)
            ):
                raise ValueError
            montage(self.dialogue.lines, order, starts)
            sources = draft.get("sources", self.timeline.sources)
            if (
                not isinstance(sources, list)
                or len(sources) != len(order)
                or any(
                    mode not in ("role", "global", "point")
                    or not all(type(n) is int and abs(n) <= 100000 for n in (x, y))
                    for mode, x, y in sources
                )
            ):
                raise ValueError
            pauses = draft.get("pauses", [])
            if (
                not self.dialogue.has_timing
                and isinstance(pauses, list)
                and len(pauses) == len(order)
                and all(type(n) is int and 0 <= n <= 60000 for n in pauses)
            ):
                for i, n in enumerate(pauses):
                    self.dialogue.table.cellWidget(i, 3).setValue(n)
            self.timeline.sources = sources
            self.timeline.order = order
            self.timeline.starts = starts
            self.timeline.keys = keys
            self.timeline.sync()
        except (ValueError, KeyError, TypeError):
            self.note.setText("Не удалось загрузить черновик.")

    def done(self, result):
        self.timeline.stop()
        self.show3d.setChecked(False)
        self.timeline.player.setSource(QUrl())
        draft = {
            **self.ending.options(),"wave_source":self.ending.source,
            "pauses": [line.pause for line in self.dialogue.lines],
            "spawned": self.spawned,
            "keys": [asdict(k) for k in self.timeline.keys],
            "starts": self.timeline.starts,
            "sources": self.timeline.sources,
            "order": self.timeline.order,
            "actors": {
                role: [source.currentData(), gesture.currentData()]
                for role, (source, gesture) in self.rows.items()
            },
            "looks": [
                [target.currentData(), mode.currentData()]
                for target, mode in self.looks
            ],
            "moves": [[i, r, *point] for (i, r), point in self.movement.moves.items()]
            if self.movement
            else [],
            "camera": self.camera.isChecked(),
            "captions": self.captions.isChecked(),
        }
        self.studio.settings.setValue(self.draft_key, json.dumps(draft))
        super().done(result)

    def register_actor(self, unit, spec):
        import re

        raw, x, y, owner = spec
        if (
            not isinstance(raw, str)
            or not re.fullmatch("[A-Za-z0-9]{4}", raw)
            or not re.fullmatch(f"gg_unit_{raw}_9[0-9]{{7}}", unit)
            or not all(type(v) is int for v in (x, y, owner))
            or max(abs(x), abs(y)) > 100000
            or not 0 <= owner <= 15
        ):
            raise ValueError("Проверьте актёра.")
        if unit not in self.spawned:
            item = QStandardItem(f"На время сцены · {raw} · {x}, {y}")
            item.setData(unit, Qt.UserRole)
            self.spawned[unit] = spec
            self.sources.appendRow(item)

    def error(self, message):
        if self.preview3d:
            self.preview3d.plan = None
            self.preview3d.draw_paths()
        self.preview.setPlainText(message)
        self.note.setText(message)

    def refresh(self):
        self.timeline.tracks.viewport().update()
        self.note.setText(self.caption)
        self.actors = {}
        self.add.setEnabled(False)
        self.go_trigger.setEnabled(False)
        for role, (source, gesture) in self.rows.items():
            gesture.setEnabled(bool(source.currentData()))
            if source.currentIndex() < 0:
                self.error(
                    f"Юнит для роли «{role}» больше не найден. Выберите источник."
                )
                return
            self.actors[role] = (source.currentData(), gesture.currentData())
        looks = []
        for i, (target, mode) in enumerate(self.looks):
            role = target.currentData()
            mode.setEnabled(bool(role))
            if role and not self.actors[role][0]:
                self.error(
                    f"Реплика {i + 1}. Назначьте юнита для роли «{role}» или уберите поворот."
                )
                return
            looks.append((self.actors[role][0] if role else None, mode.currentData()))
        self.options = {
            **self.ending.options(),
            "looks": looks,
            "keys": self.timeline.keys,
            "starts": self.timeline.starts,
            "sources": self.timeline.sources,
            "order": self.timeline.order,
            "spawned": {
                unit: self.spawned[unit]
                for unit, _ in self.actors.values()
                if unit in self.spawned
            },
            "sounds": self.timeline.sounds,
            "cameras": self.timeline.cameras,
            "triggers": self.timeline.triggers,
            "translated": bool(self.dialogue.language.currentIndex()),
            "camera": self.camera.isChecked(),
            "captions": self.captions.isChecked(),
        }
        try:
            if self.movement:
                self.options["moves"] = self.movement.commands(self.actors)
            code, _ = scene_action(
                self.dialogue.lines, self.actors, self.prefix, **self.options
            )
        except ValueError as exc:
            self.error(str(exc))
            return
        self.preview.setPlainText(code)
        self.add.setEnabled(True)
        self.go_trigger.setEnabled(True)
        if self.preview3d:
            self.preview3d.refresh()

    def save(self):
        try:
            code = self.studio.apply_assets(
                import_scene,
                self.dialogue.lines,
                self.actors,
                self.prefix,
                **self.options,
            )
        except (OSError, ValueError, wave.Error, EOFError, RuntimeError) as exc:
            self.note.setText(f"Не удалось импортировать сцену · {exc}")
            return
        for role, (unit, gesture) in self.actors.items():
            if unit not in self.spawned:
                self.saved[role] = {"unit": unit, "gesture": gesture}
        self.studio.settings.setValue(self.key, json.dumps(self.saved))
        if self.movement:
            self.movement.setEnabled(False)
        self.timeline.stop()
        self.ending.setEnabled(False)
        self.timeline.setEnabled(False)
        self.show3d.setChecked(False)
        self.show3d.setEnabled(False)
        self.tabs.setCurrentWidget(self.preview)
        self.studio.session.scene_jass = code
        QApplication.clipboard().setText(code)
        for w in (self.table, self.cues, self.camera, self.captions, self.add):
            w.setEnabled(False)
        self.note.setText(
            "Код готов. В редакторе триггеров выберите «Действия → Вставить катсцену» в начале функции после local."
        )
