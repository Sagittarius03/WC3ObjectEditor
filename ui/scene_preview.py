"""Read-only 3D preview backed by a private copy of the map placements."""

import copy
import struct

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from core.scene_preview import Playback
from core.terrain import TILE_SIZE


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
        self.box.insertWidget(0, v, 1)
        v.show()
        for entry in h.units.entries:
            name = f"gg_unit_{entry.rawcode}_{entry.id:04d}"
            self.entries[name] = entry
            self.origins[name] = (*entry.xy, entry.angle)
        v.initialReady.connect(self.refresh)
        v.failed.connect(self.failed)
        self.refresh()
        v.activate(True)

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
        self.seek(s.timeline.time.value())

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
