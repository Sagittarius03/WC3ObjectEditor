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
        from ui.screen_fit import CommandRow
        bar = CommandRow()
        self.box.addLayout(bar)
        self.actor = QComboBox()
        for role in scene.dialogue.roles:
            self.actor.addItem(icon("unit"), role)
        self.actor.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.actor.setMinimumWidth(135)
        self.actor.currentTextChanged.connect(scene.timeline.role.setCurrentText)
        scene.timeline.role.currentTextChanged.connect(self.actor.setCurrentText)
        self.actor.setCurrentText(scene.timeline.role.currentText())
        bar.addWidget(self.actor)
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
        self.shots.setMinimumWidth(158)
        self.shots.addItem("По монтажу")
        self.shots.addItem("Свободный обзор")
        self.shots.addItems(list(scene.timeline.cameras))
        self.shots.setCurrentIndex(0 if scene.follow.isChecked() else 1)
        self.shots.setToolTip("Просмотр камеры без изменения ключей. Для поворота используйте Shift и мышь.")
        self.shots.activated.connect(self.switch_view)
        scene.follow.toggled.connect(self.sync_mode)
        bar.addWidget(self.shots)
        for label, action in [("+ Камера", self.new_camera), ("Ключ камеры", self.shot)]:
            button = QPushButton(icon("camera"), label)
            button.setAutoDefault(False)
            button.clicked.connect(action)
            bar.addWidget(button)
        self.rigs=QPushButton("Камеры в сцене")
        self.rigs.setCheckable(True)
        self.rigs.setToolTip("Тяните корпус для переноса, прицел для наведения. Ctrl меняет высоту, Alt оставляет цель на месте.")
        self.rigs.toggled.connect(self.toggle_rigs)
        bar.addWidget(self.rigs)
        self.rig_name=""
        self.rig_history=[]
        self.rig_box=QComboBox()
        self.rig_box.setAccessibleName("Объект камеры")
        self.rig_box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.rig_box.setMinimumWidth(186)
        self.rig_box.addItems(list(scene.timeline.cameras))
        self.rig_box.activated.connect(lambda i:self.select_rig(self.rig_box.itemText(i)))
        bar.addWidget(self.rig_box)
        self.group_rigs=QPushButton("Показать все")
        self.group_rigs.setCheckable(True)
        self.group_rigs.toggled.connect(self.draw_rigs)
        bar.addWidget(self.group_rigs)
        self.frame_rig=QPushButton("Найти камеру")
        self.frame_rig.clicked.connect(lambda:self.select_rig(self.rig_name))
        bar.addWidget(self.frame_rig)
        self.aim_actor=QPushButton("Навести на актёра")
        self.aim_actor.setToolTip("Повернуть объектив к выбранному актёру в текущем кадре, сохранив положение корпуса")
        self.aim_actor.clicked.connect(self.aim_at_actor)
        bar.addWidget(self.aim_actor)
        self.object_tools=[self.rig_box,self.frame_rig,self.group_rigs,self.aim_actor]
        for control in self.object_tools:
            if isinstance(control,QPushButton):control.setAutoDefault(False)
            control.hide()
        for label,slot in [("Вид из камеры",self.look_through),("Отменить сдвиг",self.undo_rig)]:
            button=QPushButton(label)
            button.setAutoDefault(False)
            button.clicked.connect(slot)
            bar.addWidget(button)
        self.areas = QPushButton("Области")
        self.areas.setCheckable(True)
        self.areas.setAutoDefault(False)
        self.areas.toggled.connect(self.toggle_regions)
        bar.addWidget(self.areas)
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
        v.bridge.lensReady.connect(self.save_camera)
        v.bridge.rigEdited.connect(self.rig_edit)
        self.areas.setChecked(h.visibility["regions"].isChecked())
        v.initialReady.connect(self.ready)
        v.failed.connect(self.failed)
        self.refresh()
        v.activate(True)

    def ready(self):
        if self.host:
            self.focus = None
            self.set_tool(self.tool)
            self.refresh()
            if self.shots.currentIndex() >= 2:
                self.switch_view(self.shots.currentIndex())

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
        self.write_shot(ed, key)
        ed.seek(min(ed.limit, key.time + key.duration))

    def toggle_regions(self, checked):
        if self.host:
            self.host.visibility["regions"].setChecked(checked)

    @staticmethod
    def write_shot(ed, key):
        old = next((i for i,k in enumerate(ed.keys) if ed.channel(k) == ed.channel(key)), None)
        ed.edit(old, key)
        ed.select(len(ed.keys)-1 if old is None else old)

    def sync_mode(self, follow):
        self.shots.setCurrentIndex(0 if follow else 1)

    def switch_view(self, index):
        self.scene.timeline.stop()
        self.scene.follow.setChecked(index == 0)
        self.shots.setCurrentIndex(index)
        if index==0 and self.rigs.isChecked():self.rigs.setChecked(False)
        if index < 2 or not self.host or not self.view.ready:
            return
        self.rig_name=self.shots.itemText(index)
        if self.rigs.isChecked():self.rigs.setChecked(False)
        cam = self.scene.timeline.cameras[self.rig_name]
        t = self.host.terrain
        x, y = (cam.x-t.x)/TILE_SIZE, (cam.y-t.y)/TILE_SIZE
        self.view.navigate(x, y, reset_zoom=False)
        self.view.region(x, y, 48)
        self.view.bridge.sceneLens.emit(*cam.framing())

    def aim_at_actor(self):
        import math
        from dataclasses import replace
        if not self.host or not self.plan:return
        role=self.actor.currentText()
        unit=self.scene.actors.get(role,("",))[0]
        pose=self.plan.frame(self.scene.timeline.time.value())[0].get(unit)
        cam=self.scene.timeline.cameras.get(self.rig_name)
        if not pose or not cam:
            self.label.setText("Сначала назначьте актёра и выберите камеру.")
            return
        t=self.host.terrain
        yaw=math.radians(cam.rotation-180)
        pitch=math.radians(360-cam.attack)
        reach=cam.distance*math.cos(pitch)
        x,y=pose[:2]
        dx=cam.x+reach*math.cos(yaw)-x
        dy=cam.y+reach*math.sin(yaw)-y
        dz=t.height_at(cam.x,cam.y)+cam.z+cam.distance*math.sin(pitch)-t.height_at(x,y)-96
        distance=math.hypot(dx,dy,dz)
        if dz<=0 or not 128<=distance<=8000:
            self.label.setText("Поднимите корпус выше актёра или передвиньте камеру ближе.")
            return
        self.update_rig(self.rig_name,replace(cam,x=x,y=y,z=96,distance=distance,
             rotation=(math.degrees(math.atan2(dy,dx))+180)%360,attack=360-math.degrees(math.asin(dz/distance))))

    def select_rig(self,name):
        import math
        cam=self.scene.timeline.cameras.get(name)
        if not cam or not self.host or not self.view.ready:return
        self.rig_name=name
        self.rig_box.setCurrentText(name)
        t=self.host.terrain
        # Observe from the side with the physical lens and its target in frame.
        yaw=math.radians(cam.rotation-180)
        pitch=math.radians(360-cam.attack)
        offset=cam.distance*math.cos(pitch)*.54
        x=cam.x+offset*math.cos(yaw)
        y=cam.y+offset*math.sin(yaw)
        z=cam.z+t.height_at(cam.x,cam.y)+cam.distance*math.sin(pitch)*.54-t.height_at(x,y)
        self.view.navigate((x-t.x)/TILE_SIZE,(y-t.y)/TILE_SIZE,reset_zoom=False)
        self.view.bridge.sceneLens.emit(max(1260,cam.distance*1.95),32,(cam.rotation+73)%360,z,0,64,24000)
        self.draw_rigs()

    def toggle_rigs(self,on):
        for control in self.object_tools:control.setVisible(on)
        if on:
            ed=self.scene.timeline
            if not ed.cameras:
                self.rigs.setChecked(False)
                self.label.setText("Выберите ракурс в свободном обзоре и нажмите «+ Камера».")
                return
            if self.shots.currentIndex()>=2:self.rig_name=self.shots.currentText()
            if self.rig_name not in ed.cameras:self.rig_name=next(iter(ed.cameras))
            self.switch_view(1)
            self.tools.buttons()[0].setChecked(True)
            self.set_tool("")
            self.select_rig(self.rig_name)
            self.label.setText("Тяните корпус или оси X Y Z · прицел поворачивает объектив · Alt фиксирует цель")
        self.draw_rigs()

    def draw_rigs(self):
        if not self.host or not self.view.ready:return
        t=self.host.terrain
        rows=[]
        if self.rigs.isChecked():
            for name,c in self.scene.timeline.cameras.items():
                if name!=self.rig_name and not self.group_rigs.isChecked():continue
                rows.append([name,(c.x-t.x)/TILE_SIZE,(c.y-t.y)/TILE_SIZE,
                             c.z,c.rotation,c.attack,c.distance,c.roll,c.fov,c.far])
            rows.sort(key=lambda r:r[0]==self.rig_name)
        self.view.bridge.showRigs.emit(json.dumps(rows),self.rig_name)

    def look_through(self):
        i=self.shots.findText(self.rig_name)
        if i>=2:self.switch_view(i)
        else:self.label.setText("Выберите камеру в сцене или списке.")

    def update_rig(self,name,cam,remember=True):
        from core.scene_map import move_camera
        ed=self.scene.timeline
        old=ed.cameras[name]
        try:
            updated=self.scene.studio.apply_assets(move_camera,name,cam)
        except (ValueError,OSError,RuntimeError) as exc:
            self.label.setText(str(exc))
            self.draw_rigs()
            return False
        if remember:self.rig_history=(self.rig_history+[(name,old)])[-50:]
        ed.cameras.clear()
        ed.cameras.update(updated)
        self.rig_name=name
        self.focus=None
        self.refresh()
        self.label.setText(f"{name} · ракурс изменён в карте. Для обновления игрового триггера экспортируйте сцену.")
        return True

    def undo_rig(self):
        if self.rig_history and self.update_rig(*self.rig_history[-1],remember=False):
            self.rig_history.pop()

    def rig_edit(self,data,changed):
        from core.scene_map import Camera
        if not self.host or not self.rigs.isChecked():return
        row=json.loads(data)
        if len(row)!=10 or row[0] not in self.scene.timeline.cameras:return
        name,x,y,*lens=row
        self.rig_name=name
        self.rig_box.setCurrentText(name)
        if not changed:
            self.label.setText(name+" · тяните прицел или корпус камеры")
            self.draw_rigs()
            return
        t=self.host.terrain
        self.update_rig(name,Camera(t.x+x*TILE_SIZE,t.y+y*TILE_SIZE,*lens))

    def new_camera(self):
        if self.host and self.view.ready:
            self.scene.timeline.stop()
            self.view.bridge.captureLens.emit()

    def save_camera(self, x, y, *lens):
        from PySide6.QtWidgets import QInputDialog
        from core.scene_map import Camera, store_camera
        if not self.host:
            return
        ed = self.scene.timeline
        name, ok = QInputDialog.getText(self, "Новая камера карты", "Имя для текущего ракурса",
                                        text=f"Камера {len(ed.cameras)+1}")
        if not ok:
            return
        name = name.strip()
        t = self.host.terrain
        cam = Camera(t.x+x*TILE_SIZE, t.y+y*TILE_SIZE, *lens)
        try:
            ed.cameras = self.scene.studio.apply_assets(store_camera, name, cam)
        except (ValueError, RuntimeError, OSError) as exc:
            self.label.setText(str(exc))
            return
        if ed.kind.currentData() == "preset":
            ed.value.addItem(icon("camera"), name, name)
        while self.shots.count() > 2:
            self.shots.removeItem(2)
        self.rig_box.clear()
        self.rig_box.addItems(list(ed.cameras))
        self.shots.addItems(list(ed.cameras))
        self.switch_view(2 + list(ed.cameras).index(name))
        self.label.setText("Камера добавлена в рабочую карту. Сохраните карту для записи изменений.")

    def shot(self):
        if self.shots.currentIndex() < 2:
            self.set_tool("shot")
            return
        name = self.shots.currentText()
        ed = self.inspector("preset")
        ed.value.setCurrentIndex(ed.value.findData(name))
        self.scene.follow.setChecked(True)
        key = ed.make_key()
        self.write_shot(ed, key)
        ed.seek(min(ed.limit, key.time + key.duration))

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
        self.draw_rigs()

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
            and (self.scene.follow.isChecked() or (self.focus is None and self.shots.currentIndex() == 1))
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
