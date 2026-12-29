"""Presentation of the scene's shared normal and skipped ending."""
from pathlib import Path
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QCheckBox,QComboBox,QTableWidget,QTableWidgetItem,QHeaderView,QFileDialog,QMessageBox,QInputDialog)
from core.director import load_project,orders
from ui.trigger_icons import icon


class Ending(QWidget):
    def __init__(self,scene):
        super().__init__(scene)
        self.scene=scene
        self.waves=[]
        self.source=""
        box=QVBoxLayout(self)
        row=QHBoxLayout()
        box.addLayout(row)
        self.skip=QCheckBox("Разрешить пропуск по Esc · игрок 1")
        self.skip.toggled.connect(scene.refresh)
        row.addWidget(self.skip)
        row.addStretch()
        row.addWidget(QLabel("После сцены"))
        self.finish=QComboBox()
        self.finish.setMinimumWidth(230)
        self.finish.addItem("Без триггера","")
        for name in scene.timeline.triggers:self.finish.addItem(icon("event"),name[7:],name)
        self.finish.currentIndexChanged.connect(scene.refresh)
        row.addWidget(self.finish)
        note=QLabel("При пропуске останавливается звук, постоянные актёры переходят к последним целям, камера возвращается в игру. Временные актёры удаляются при любом завершении. Затем запускаются выбранный триггер и волны.")
        note.setWordWrap(True)
        box.addWidget(note)
        row=QHBoxLayout()
        box.addLayout(row)
        self.title=QLabel()
        row.addWidget(self.title,1)
        for symbol,label,slot in [("action","Из редактора ИИ",self.current),("open","Из проекта…",self.load),("delete","Убрать волны",lambda:self.assign([], ""))]:
            b=QPushButton(icon(symbol),label)
            b.setAutoDefault(False)
            b.clicked.connect(slot)
            row.addWidget(b)
        self.grid=QTableWidget(0,6)
        self.grid.setHorizontalHeaderLabels(["Через, с","Игрок","Отряд","Появление","Приказ","Цель"])
        self.grid.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.grid.setEditTriggers(QTableWidget.NoEditTriggers)
        box.addWidget(self.grid)
        box.addWidget(QLabel("Волны копируются в черновик сцены. После изменения проекта загрузите их снова."))
        self.assign([],"",refresh=False)

    def current(self):
        tools=getattr(self.scene.studio.parent(),"_tool_windows",{})
        director=tools.get("director")
        if director is None:
            QMessageBox.information(self,"Волны","Откройте «ИИ · волны» перед монтажом либо загрузите сохранённый проект.")
            return
        self.choose(director.chapters)

    def load(self):
        name,_=QFileDialog.getOpenFileName(self,"Проект кампании и ИИ","","Проект (*.json)")
        if not name:return
        try:self.choose(load_project(Path(name)))
        except (ValueError,OSError) as exc:QMessageBox.warning(self,"Проект",str(exc))

    def choose(self,chapters):
        path=Path(self.scene.studio.session.map_path).resolve()
        matches=[c for c in chapters if c.waves and (not c.path or c.path.resolve()==path)]
        if not matches:
            QMessageBox.information(self,"Волны","В проекте нет волн для открытой или отдельной карты.")
            return
        names=[f"{i+1} · {c.title} ({len(c.waves)})" for i,c in enumerate(matches)]
        name,ok=QInputDialog.getItem(self,"Волны после сцены","Выберите набор волн",names,len(names)-1,False)
        if not ok:return
        chapter=matches[names.index(name)]
        try:self.assign(chapter.waves,chapter.title)
        except ValueError as exc:QMessageBox.warning(self,"Волны",str(exc))

    def assign(self,waves,source,*,refresh=True):
        if not isinstance(waves,list) or not isinstance(source,str) or any(not isinstance(w,list) or len(w)!=9 or not all(isinstance(x,str) for x in w) for w in waves):raise ValueError("Недопустимые данные волн.")
        orders(waves)
        self.waves=sorted((w.copy() for w in waves),key=lambda w:int(w[0]))
        self.source=source
        self.title.setText(f"Волны · {source} · {len(waves)}" if waves else "Волны ИИ после сцены")
        self.grid.setRowCount(len(waves))
        for r,(at,player,unit,count,x,y,command,tx,ty) in enumerate(self.waves):
            label={"attack":"Атака","move":"Идти","patrol":"Патруль"}[command]
            for c,v in enumerate((f"{int(at)/1000:g}",player,f"{count} × {unit}",f"{x}, {y}",label,f"{tx}, {ty}")):
                self.grid.setItem(r,c,QTableWidgetItem(v))
        if refresh:self.scene.refresh()

    def restore(self,draft):
        self.assign(draft.get("waves",[]),draft.get("wave_source",""),refresh=False)
        self.skip.setChecked(draft.get("skip",False))
        finish=draft.get("finish","")
        if not isinstance(finish,str):raise ValueError
        if self.finish.findData(finish)<0:self.finish.addItem(icon("warning"),"Не найден · "+finish,finish)
        self.finish.setCurrentIndex(self.finish.findData(finish))

    def options(self):
        return {"skip":self.skip.isChecked(),"finish":self.finish.currentData(),"waves":self.waves}
