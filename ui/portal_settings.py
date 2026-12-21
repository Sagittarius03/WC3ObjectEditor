"""Per-instance waygate options in the quick edit dialog."""
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout,
                               QLineEdit, QPushButton, QWidget)
from core import portals


class PortalSettings(QWidget):
    def __init__(self, editor, entry, dialog):
        super().__init__()
        self.editor, self.entry = editor, entry
        self.pick = False
        self.units = {e.id: e for e in editor.units.entries
                      if e.rawcode != "sloc" and editor._placement_kind(e) == "unit"}
        rule = editor.portals["rules"].get(str(entry.id), {})
        form = QFormLayout(self)
        self.auto = QCheckBox("Автогенерация PortalSystem для всей карты")
        self.auto.setChecked(editor.portals["auto"])
        self.auto.setToolTip("Снимите флажок перед ручной правкой в редакторе триггеров.")
        form.addRow(self.auto)
        self.target = QComboBox()
        self.target.setMinimumContentsLength(22)
        self.target.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.target.addItem("Не задано", ("off", None))
        self.target.addItem("Точка на карте", ("point", None))
        for r in editor.regions:
            self.target.addItem("Область · " + r.name, ("region", r.region_id))
        for mark in editor.marks.values():
            self.target.addItem("Метка · " + mark["name"], ("mark", mark["uid"]))
        for key, unit in self.units.items():
            if key != entry.id:
                self.target.addItem(f"{unit.rawcode} #{key} · {unit.xy[0]:.0f}, {unit.xy[1]:.0f}", ("unit", key))
        if rule:
            pair = rule["kind"], rule["target"]
            index = next((i for i in range(self.target.count()) if self.target.itemData(i) == pair), None)
            if index is None:
                self.target.addItem("Сохранённая цель (нет на карте)", pair)
                index = self.target.count()-1
            self.target.setCurrentIndex(index)
        form.addRow("Назначение", self.target)
        self.fields = {}
        for key, label, default, lo, hi in (
                ("x", "X", entry.xy[0], -100000, 100000), ("y", "Y", entry.xy[1], -100000, 100000),
                ("radius", "Радиус", 128, 1, 4096), ("delay", "Задержка, с", 0, 0, 600),
                ("cooldown", "Восстановление, с", 1, .1, 600)):
            spin = QDoubleSpinBox()
            spin.setRange(lo, hi)
            spin.setDecimals(1)
            spin.setValue(rule.get(key, default))
            form.addRow(label, spin)
            self.fields[key] = spin
        self.options = {}
        for key, label in (("ordered", "Только по приказу взаимодействия"), ("both", "Двусторонний переход"),
                           ("ally", "Только союзники"), ("hero", "Только герои"), ("facing", "Сохранить направление")):
            box = QCheckBox(label)
            box.setChecked(rule.get(key, key == "facing"))
            form.addRow(box)
            self.options[key] = box
        self.effects = {}
        for key, label in (("incoming", "Эффект входа"), ("outgoing", "Эффект выхода")):
            control = QLineEdit(rule.get(key, ""))
            control.setPlaceholderText("Путь к модели .mdl")
            form.addRow(label, control)
            self.effects[key] = control
        pick = QPushButton("Выбрать точку на карте…")
        jump = QPushButton("Перейти к цели")
        form.addRow(pick, jump)

        def update():
            kind, key = self.target.currentData()
            for axis in ("x", "y"):
                self.fields[axis].setEnabled(kind == "point")
            self.options["both"].setEnabled(kind == "unit" and key in self.units and
                                            "Awrp" in portals.abilities(editor.db, self.units[key].rawcode))
            jump.setEnabled(kind != "off" and not self.target.currentText().startswith("Сохранённая"))

        def choose():
            self.target.setCurrentIndex(1)
            self.pick = True
            dialog.accept()

        def navigate():
            x, y = editor.scene_point(*portals.destination(self.rule(), self.units, editor.regions, editor.marks))
            editor.canvas.centerOn(x, y)
            editor.viewport3d.navigate(x, editor.terrain.height-1-y)

        self.target.currentIndexChanged.connect(update)
        pick.clicked.connect(choose)
        jump.clicked.connect(navigate)
        update()

    def rule(self):
        kind, target = self.target.currentData()
        if kind == "off":
            return None
        result = dict(kind=kind, target=target)
        result.update({k: v.value() for k, v in self.fields.items()})
        result.update({k: v.isEnabled() and v.isChecked() for k, v in self.options.items()})
        result.update({k: v.text().strip() for k, v in self.effects.items()})
        if kind == "mark":
            result["x"], result["y"] = portals.destination(result, self.units, self.editor.regions, self.editor.marks)
        return result
