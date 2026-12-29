"""Read-only 3D preview backed by a private copy of the map placements."""

import copy
import json
import struct

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.scene_preview import Playback
from core.scene_timeline import Key
from core.terrain import TILE_SIZE
from ui.trigger_icons import icon


class ScenePreview(QWidget):
    def __init__(self, scene):
        super().__init__(scene)
        self.scene = scene
        self.host = None
        self.plan = None
        self.origins = {}
        self.speeds = {}
        self.entries = {}
        self.focus = None
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.temporary = set()
        self.tool = ""
        self.tools = QButtonGroup(self)
        bar = QHBoxLayout()
        self.box.addLayout(bar)
        self.actor = QComboBox()
        for role in scene.dialogue.roles:
            self.actor.addItem(icon("unit"), role)
        self.actor.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.actor.setMinimumWidth(135)
        self.actor.currentTextChanged.connect(scene.timeline.role.setCurrentText)
        scene.timeline.role.currentTextChanged.connect(self.actor.setCurrentText)
        self.actor.setCurrentText(scene.timeline.role.currentText())
        bar.addWidget(self.actor, 1)
        new = QPushButton(icon("add"), "Актёр")
        new.setToolTip("Создать временного актёра из библиотеки юнитов")
        new.setAutoDefault(False)
        new.clicked.connect(self.choose_actor)
        bar.addWidget(new)
        for key, label, symbol in [
            ("", "Обзор", "map"),
            ("pick", "Назначить", "unit"),
            ("place", "Поставить", "pin"),
            ("move", "Идти", "move"),
            ("shot", "Снять ракурс", "camera"),
        ]:
            b = QPushButton(icon(symbol), label)
            b.setCheckable(True)
            b.setAutoDefault(False)
            self.tools.addButton(b)
            b.setChecked(not key)
            b.clicked.connect(lambda _, k=key: self.set_tool(k))
            bar.addWidget(b)
        self.shots = QComboBox()
        self.shots.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.shots.addItem("Камеры карты…")
        self.shots.addItems(list(scene.timeline.cameras))
        self.shots.setEnabled(bool(scene.timeline.cameras))
        self.shots.setToolTip(
            scene.timeline.warning or "Добавить ключ камеры, сохранённой в карте"
        )
        self.shots.activated.connect(self.shot)
        bar.addWidget(self.shots, 1)
        trigger = QPushButton(icon("event"), "Триггер")
        trigger.setAutoDefault(False)
        trigger.clicked.connect(lambda: self.inspector("trigger"))
        bar.addWidget(trigger)
        self.routes=QComboBox()
        self.routes.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.routes.setMinimumWidth(126)
        self.routes.setToolTip("Мятный · актёры, голубой · камера. Щёлкните по метке в режиме обзора.")
        for text,key in (("Маршруты","all"),("Только роль","actor"),("Камера","camera"),("Скрыть","hide")):
            self.routes.addItem(icon("move" if key!="camera" else "camera"),text,key)
        self.routes.currentIndexChanged.connect(self.draw_paths)
        self.actor.currentTextChanged.connect(self.draw_paths)
        bar.addWidget(self.routes)
        self.label = QLabel("Подготовка ландшафта…")
        self.label.setTextFormat(Qt.PlainText)
        self.label.setAlignment(Qt.AlignCenter)
        self.box.addWidget(self.label)
        self.setMinimumHeight(170)

    def load(self):
        from ui.terrain_editor import TerrainEditorDialog
        from utils.settings import AppSettings

        studio = self.scene.studio
        session = copy.copy(studio.session)
        # The regular editor caches mutable terrain objects. Never borrow those.
        session._terrain_preloaded = None
        db = studio.object_db
        archives = (
            getattr(studio, "terrain_archives", None)
            or AppSettings().discovered_game_mpqs()
        )
        self.host = h = TerrainEditorDialog(
            session, db, archives, icon_cache=studio.game_icons
        )
        h.set_tool("pan")
        h.marks_visible = False
        self.view = v = h.viewport3d
        h.views.removeTab(h.views.indexOf(v))
        self.box.insertWidget(1, v, 1)
        v.show()
        for entry in h.units.entries:
            name = f"gg_unit_{entry.rawcode}_{entry.id:04d}"
            self.entries[name] = entry
            self.origins[name] = (*entry.xy, entry.angle)
        v.bridge.scenePicked.connect(self.picked)
        v.bridge.routeSelected.connect(self.jump)
        v.bridge.sceneFrame.connect(self.capture)
        v.initialReady.connect(self.ready)
        v.failed.connect(self.failed)
        self.refresh()
        v.activate(True)

    def ready(self):
        if self.host:
            self.focus = None
            self.set_tool(self.tool)
            self.refresh()

    def inspector(self, kind):
        ed = self.scene.timeline
        self.scene.tabs.setCurrentWidget(ed)
        ed.stop()
        ed.selected = None
        ed.kind.setCurrentIndex(ed.kind.findData(kind))
        ed.buttons()
        return ed

    def capture(self, x, y, distance, pitch, rotation):
        if not self.host:
            return
        ed = self.inspector("frame")
        t = self.host.terrain
        key = Key(
            ed.time.value(),
            "frame",
            x=round(t.x + x * TILE_SIZE),
            y=round(t.y + y * TILE_SIZE),
            duration=ed.duration.value(),
            distance=min(8000, max(1, round(distance))),
            pitch=max(10, min(85, round(pitch))),
            rotation=round(rotation) % 360,
            smooth=ed.smooth.isChecked(),
        )
        self.scene.follow.setChecked(True)
        ed.edit(None, key)
        ed.select(len(ed.keys) - 1)
        ed.seek(min(ed.limit, key.time + key.duration))

    def shot(self, index):
        if not index:
            return
        ed = self.inspector("preset")
        ed.value.setCurrentIndex(index - 1)
        self.scene.follow.setChecked(True)
        ed.add_key()
        key = ed.keys[-1]
        ed.seek(min(ed.limit, key.time + key.duration))
        self.shots.setCurrentIndex(0)

    def set_tool(self, key):
        if key == "shot":
            if self.host and self.view.ready:
                self.view.bridge.captureScene.emit()
            self.tools.buttons()[0].setChecked(True)
            key = ""
        self.tool = key
        if self.host and self.view.ready:
            self.view.bridge.sceneTool.emit(key)
        self.label.setText(
            {
                "": "Перетащите карту для обзора · Shift и мышь для поворота",
                "pick": "Щёлкните по юниту для выбранной роли",
                "new": "Щёлкните по карте для создания временного актёра выбранной роли",
                "place": "Щёлкните по месту появления актёра",
                "move": "Щёлкните по цели движения",
            }[key]
        )

    def choose_actor(self):
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLineEdit, QListView

        from ui.terrain_library import Objects

        if not self.host:
            return
        self.scene.timeline.stop()
        lib = self.host.library
        dialog = QDialog(self)
        dialog.setWindowTitle("Временный актёр · " + self.actor.currentText())
        box = QVBoxLayout(dialog)
        box.addWidget(QLabel("Юнит появится в начале сцены и исчезнет в конце."))
        search = QLineEdit()
        search.setPlaceholderText("Название или ID юнита")
        box.addWidget(search)
        view = QListView()
        view.setUniformItemSizes(True)
        model = Objects(lib)
        view.setModel(model)
        box.addWidget(view)
        owner = QComboBox()
        owner.addItems(
            [f"Игрок {i}" for i in range(1, 13)]
            + [
                "Нейтральный враг",
                "Дополнительный",
                "Пострадавший",
                "Нейтральный пассивный",
            ]
        )
        owner.setCurrentIndex(15)
        box.addWidget(owner)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        box.addWidget(buttons)

        def update(text):
            model.reset(
                k
                for k, obj in lib.objects.items()
                if obj.kind == "unit"
                and (
                    text.casefold() in obj.search_text
                    or text.casefold() in obj.object_id.casefold()
                )
            )
            view.setCurrentIndex(model.index(0, 0))

        search.textChanged.connect(update)
        view.doubleClicked.connect(dialog.accept)
        update("")
        dialog.resize(490, 520)
        if dialog.exec() and view.currentIndex().isValid():
            self.creation = (
                lib.objects[view.currentIndex().data(Qt.UserRole)].object_id,
                owner.currentIndex(),
            )
            self.tools.buttons()[2].setChecked(True)
            self.set_tool("new")
        dialog.deleteLater()

    def picked(self, key, x, y):
        if not self.host or not self.tool:
            return
        role = self.actor.currentText()
        source = self.scene.rows[role][0]
        if self.tool == "new":
            raw, owner = self.creation
            t = self.host.terrain
            unit = f"gg_unit_{raw}_{90000000 + len(self.scene.spawned)}"
            self.scene.register_actor(
                unit,
                [raw, round(t.x + x * TILE_SIZE), round(t.y + y * TILE_SIZE), owner],
            )
            source.setCurrentIndex(source.findData(unit))
            self.tools.buttons()[0].setChecked(True)
            self.set_tool("")
            return
        if self.tool == "pick":
            entry = self.view.entries.get(key)
            if entry is not None and key.startswith("u"):
                name = f"gg_unit_{entry.rawcode}_{entry.id:04d}"
                index = source.findData(name)
                if index > 0:
                    source.setCurrentIndex(index)
                    self.label.setText(f"{role} · {source.currentText()}")
                    return
            self.label.setText("Выберите юнита с переменной gg_unit_* в скрипте карты.")
            return
        if not source.currentData():
            self.label.setText("Сначала назначьте юнита для этой роли.")
            return
        ed = self.inspector(self.tool)
        t = self.host.terrain
        key = Key(
            ed.time.value(),
            self.tool,
            role,
            x=round(t.x + x * TILE_SIZE),
            y=round(t.y + y * TILE_SIZE),
        )
        index = next(
            (
                i
                for i, k in enumerate(ed.keys)
                if k.role == role and k.time == key.time and k.kind in ("move", "place")
            ),
            None,
        )
        ed.edit(index, key)
        ed.select(ed.keys.index(key))

    def failed(self, message):
        self.label.setText(message)

    def refresh(self):
        if self.host is None:
            return
        s = self.scene
        if not s.add.isEnabled():
            self.plan = None
            self.label.setText(s.note.text())
            return
        from core.terrain import Placements

        for i, (role, (name, _)) in enumerate(s.actors.items()):
            raw = name.split("_")[2] if name and name.count("_") >= 3 else ""
            obj = self.host.library.objects.get("unit:" + raw)
            pic = (
                self.host.library.cache.get(obj.icon_path)
                if obj and obj.icon_path and self.host.library.cache
                else None
            )
            self.actor.setItemIcon(i, pic if pic and not pic.isNull() else icon("unit"))
            self.actor.setItemData(i, s.rows[role][0].currentText(), Qt.ToolTipRole)
        active = set(s.options["spawned"])
        if self.temporary != active:
            for unit in self.temporary - active:
                entry = self.entries.pop(unit)
                self.host.units.entries.remove(entry)
            for unit in active - self.temporary:
                raw, x, y, owner = s.spawned[unit]
                entry = Placements.create(
                    raw, x, y, 0, 270, 1, owner, True, int(unit.rsplit("_", 1)[1])
                )
                self.entries[unit] = entry
                self.origins[unit] = (x, y, 270)
                self.host.units.entries.append(entry)
            self.temporary = active
            self.view.buckets = None
            self.view.need_objects = True
        names = list(dict.fromkeys(u for u, _ in s.actors.values() if u))
        origins = {u: self.origins[u] for u in names if u in self.origins}
        self.missing = [u for u in names if u not in origins]
        for u in origins:
            if u not in self.speeds:
                try:
                    self.speeds[u] = float(
                        self.host.db.effective_value(
                            "unit", self.entries[u].rawcode, "umvs"
                        )
                        or 270
                    )
                except (TypeError, ValueError):
                    self.speeds[u] = 270
        self.plan = Playback(
            origins,
            self.speeds,
            s.dialogue.lines,
            s.timeline.times,
            s.actors,
            s.options,
        )
        v = self.view
        for entry in v.moving:
            name = f"gg_unit_{entry.rawcode}_{entry.id:04d}"
            if name not in origins:
                x, y, angle = self.origins[name]
                struct.pack_into("<ff", entry.raw, 8, x, y)
                entry.angle = angle
        new = tuple(self.entries[u] for u in origins)
        if [id(e) for e in v.moving] != [id(e) for e in new]:
            v.need_objects = True
            self.focus = None
        v.moving = new
        v.scene_poses.clear()
        self.draw_paths()
        self.seek(s.timeline.time.value())

    def jump(self,ms,role):
        ed=self.scene.timeline
        self.scene.tabs.setCurrentWidget(ed)
        kinds=("place","move") if role else ("preset","camera","frame")
        for i in range(len(ed.keys)-1,-1,-1):
            k=ed.keys[i]
            if k.time==ms and k.kind in kinds and (not role or k.role==role):
                ed.select(i)
                return
        ed.seek(ms)

    def draw_paths(self):
        if not self.host or not self.view.ready:return
        mode=self.routes.currentData()
        s=self.scene
        data=[]
        if self.plan and mode!="hide":
            terrain=self.host.terrain
            def point(pos):
                return [(pos[0]-terrain.x)/TILE_SIZE,(pos[1]-terrain.y)/TILE_SIZE]
            roles={u:role for role,(u,_) in s.actors.items() if u}
            for u,ms,kind,origin,end,target in self.plan.routes(s.timeline.limit+1):
                role=roles.get(u,"")
                if mode=="camera" and u or mode=="actor" and role!=self.actor.currentText():continue
                data.append([ms,role,kind,point(origin),point(end),point(target)])
        self.view.bridge.sceneRoutes.emit(json.dumps(data))

    def seek(self, t):
        if self.plan is None or not self.isVisible():
            return
        v = self.view
        states, camera, caption = self.plan.frame(t)
        for u, (x, y, angle, animation, elapsed) in states.items():
            entry = self.entries[u]
            struct.pack_into("<ff", entry.raw, 8, x, y)
            entry.angle = angle
            v.scene_poses[id(entry)] = (animation, round(elapsed))
        label = caption if self.scene.captions.isChecked() else ""
        if self.missing:
            label += "   ·   Нет в расстановке: " + ", ".join(self.missing[:3])
        self.label.setText(
            label
            or ("Выберите юнитов во вкладке «Роли и жесты»" if not states else " ")
        )
        if (
            camera
            and self.focus != camera
            and (self.focus is None or self.scene.follow.isChecked())
        ):
            self.focus = camera
            terrain = self.host.terrain
            x = (camera[0] - terrain.x) / TILE_SIZE
            y = (camera[1] - terrain.y) / TILE_SIZE
            v.navigate(x, y, reset_zoom=False)
            if v.ready:
                v.region(x, y, 48)
        if v.ready and camera and self.scene.follow.isChecked():
            v.bridge.sceneLens.emit(*camera[2:])
        if v.ready and v.area:
            if v.need_objects:
                v.flush()
            else:
                v.send_placement_transforms()

    def shutdown(self):
        if self.host:
            self.view.close_work()
            self.host.deleteLater()
            self.host = None
            self.plan = None
