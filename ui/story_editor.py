"""The chapter outline, script and local co-writer share one editable document."""
from pathlib import Path
import json
import re
from PySide6.QtCore import Qt,QThread,QSaveFile,QIODevice
from PySide6.QtGui import QShortcut,QKeySequence
from PySide6.QtWidgets import (QApplication,QComboBox,QDialog,QFormLayout,QHBoxLayout,
    QLabel,QLineEdit,QMessageBox,QPlainTextEdit,QPushButton,QSplitter,QVBoxLayout,QWidget)
from workshop import screenplay
from ui.screen_fit import CommandRow
from ui.workshop_setup import ROOT


class Proposal(QThread):
    def __init__(self,parent,text,model):
        super().__init__(parent)
        self.text=text
        self.model=model
        self.result=""
        self.error=""

    def run(self):
        try:self.result=screenplay.propose(ROOT,self.text,self.isInterruptionRequested,self.model)
        except Exception as exc:self.error=str(exc)


class StoryDesk(QDialog):
    def __init__(self,parent,path,book,*,recipe=False):
        super().__init__(parent)
        self.setWindowTitle("Мастерская ИИ · Сценарий кампании")
        self.resize(1020,720)
        self.resize(self.size().boundedTo(self.screen().availableSize()))
        self.book=book
        self.path=Path(path)
        self.recipe=recipe
        self.snapshot=json.dumps(book,ensure_ascii=False)
        self.task=None
        self.page=None
        self.request_page=None
        layout=QVBoxLayout(self)
        head=QHBoxLayout()
        self.chapter=QComboBox()
        self.chapter.setAccessibleName("Глава кампании")
        self.chapter.setMinimumContentsLength(13)
        self.chapter.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.chapter.addItems([f"{i+1:02}   {ch['title']}" for i,ch in enumerate(book)])
        head.addWidget(self.chapter,1)
        self.stage=QComboBox()
        self.stage.setAccessibleName("Сцена главы")
        self.stage.addItems(screenplay.STAGES)
        head.addWidget(self.stage)
        layout.addLayout(head)
        form=QFormLayout()
        self.fields={}
        for name,label in [('before','До главы'),('objective','Задание'),('after','Последствия')]:
            field=QLineEdit()
            field.setAccessibleName(label)
            if recipe and name=='objective':
                field.setReadOnly(True)
                field.setToolTip("Условия задания задаются игровыми триггерами этой главы.")
            form.addRow(label,field)
            self.fields[name]=field
        layout.addLayout(form)
        self.link=QLabel()
        self.link.setTextFormat(Qt.PlainText)
        self.link.setWordWrap(True)
        layout.addWidget(self.link)
        panels=QSplitter(Qt.Horizontal)
        layout.addWidget(panels,1)
        def column():
            w=QWidget()
            box=QVBoxLayout(w)
            box.setContentsMargins(0,0,0,0)
            panels.addWidget(w)
            return box
        original=column()
        self.summary=QLabel()
        original.addWidget(self.summary)
        self.script=QPlainTextEdit()
        self.script.setAccessibleName("Текст сцены")
        self.script.setPlaceholderText("[Имя] Реплика персонажа\n[Собеседник] Ответ")
        original.addWidget(self.script,1)
        copy=QPushButton("Скопировать для студии озвучки")
        copy.clicked.connect(lambda:QApplication.clipboard().setText(self.script.toPlainText()))
        original.addWidget(copy)
        ai=column()
        ai.addWidget(QLabel("Предложение модели · можно отредактировать"))
        self.alternative=QPlainTextEdit()
        self.alternative.setAccessibleName("Вариант диалога")
        self.alternative.setPlaceholderText("Здесь появится вариант сцены с учётом соседних диалогов и последствий задания.")
        ai.addWidget(self.alternative,1)
        self.take=QPushButton("Заменить текст сцены")
        self.take.clicked.connect(self.adopt)
        self.take.setEnabled(False)
        ai.addWidget(self.take)
        panels.setSizes([555,435])
        self.note=QLineEdit()
        self.note.setPlaceholderText("Что изменить в сцене? Например, пусть герой скрывает, что узнал нож брата.")
        self.note.setAccessibleName("Пожелание сценаристу")
        self.ask=QPushButton("Предложить диалог")
        self.ask.clicked.connect(self.suggest)
        row=QHBoxLayout()
        from ui.workshop_setup import has_model
        self.model=QComboBox()
        self.model.setAccessibleName("Модель сценариста")
        for label,name in [("Gemma 4 · 12B","gemma4:12b"),("Qwen 3.5 · 4B","qwen3.5:4b")]:
            if has_model(ROOT,name):self.model.addItem(label,name)
        if not self.model.count():self.model.addItem("Qwen 3.5 · 4B","qwen3.5:4b")
        row.addWidget(self.model)
        row.addWidget(self.note,1)
        row.addWidget(self.ask)
        layout.addLayout(row)
        self.status=QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        commands=CommandRow()
        layout.addLayout(commands)
        for title,slot in [("Проверить",self.check),("Сохранить",self.save),("Закрыть",self.reject)]:
            btn=QPushButton(title)
            btn.clicked.connect(slot)
            commands.addWidget(btn)
        if recipe:
            self.build=QPushButton("Собрать с озвучкой Qwen")
            self.build.clicked.connect(self.finish)
            commands.addWidget(self.build)
        for b in self.findChildren(QPushButton):b.setAutoDefault(False)
        self.shortcut=QShortcut(QKeySequence.StandardKey.Save,self)
        self.shortcut.activated.connect(self.save)
        self.chapter.currentIndexChanged.connect(self.switch)
        self.stage.currentIndexChanged.connect(self.switch)
        self.script.textChanged.connect(self.count)
        self.switch()

    def flush(self):
        if self.page is None:return
        n,k=self.page
        for key,field in self.fields.items():self.book[n][key]=field.text()
        self.book[n]['scenes'][k]=self.script.toPlainText()

    def switch(self):
        self.flush()
        n,k=self.page=self.chapter.currentIndex(),self.stage.currentIndex()
        row=self.book[n]
        self.script.setPlainText(row['scenes'][k])
        for key,field in self.fields.items():
            field.setText(row[key])
            field.setCursorPosition(0)
            field.setToolTip(row[key])
        previous=self.book[n]["scenes"][k-1] if k else (self.book[n-1]["scenes"][-1] if n else "")
        self.link.setText("Перед этой сценой · "+previous.strip().splitlines()[-1] if previous.strip() else "Встреча · представьте героев через то, чего они хотят добиться.")
        self.alternative.clear()
        self.take.setEnabled(False)
        self.status.setText("Рабочий сценарий · "+str(self.path))
        self.count()

    def count(self):
        text=self.script.toPlainText()
        roles=list(dict.fromkeys(re.findall(r"(?m)^\s*\[([^\]]+)\]",text)))
        self.summary.setText(f"Реплик · {len([x for x in text.splitlines() if x.strip()])}    "+", ".join(roles)[:65])

    def check(self):
        self.flush()
        try:
            if self.recipe:
                from workshop.saga_story import chapters,scenes
                scenes(story=chapters(self.book))
            seen=set()
            for n,row in enumerate(self.book,1):
                for k,scene in enumerate(row['scenes'],1):
                    duplicate=next(screenplay.repetitions(scene),None)
                    if duplicate:
                        raise ValueError(f"Глава {n}, сцена {k}. Реплики {duplicate[0]} и {duplicate[1]} почти совпадают.")
                    for text in scene.strip().splitlines():
                        if not text.strip():continue
                        match=re.fullmatch(r"\[([^]]+)\]\s*(.{1,350})",text.strip())
                        if not match:raise ValueError(f"Глава {n}, сцена {k}. Нужны имя в скобках и реплика до 350 знаков.")
                        key=match[2].casefold().strip()
                        if len(key)>35 and key in seen:raise ValueError(f"Глава {n}, сцена {k}. Уже есть такая реплика · {match[2][:56]}")
                        seen.add(key)
            self.status.setText("Проверены роли, длина реплик и повторы. Связность сюжета оцените при чтении сцен.")
            return True
        except (KeyError,ValueError) as exc:
            self.status.setText(str(exc))
            return False

    def save(self):
        self.flush()
        try:
            self.path.parent.mkdir(parents=True,exist_ok=True)
            data=json.dumps(self.book,ensure_ascii=False,indent=2).encode()
            out=QSaveFile(str(self.path))
            if not out.open(QIODevice.WriteOnly) or out.write(data)!=len(data) or not out.commit():
                raise OSError(out.errorString())
            self.snapshot=json.dumps(self.book,ensure_ascii=False)
            self.status.setText("Сохранён сценарий · "+str(self.path))
            return True
        except OSError as exc:
            self.status.setText(str(exc))
            return False

    def suggest(self):
        if self.task:
            self.task.requestInterruption()
            self.status.setText("Останавливаю генерацию…")
            return
        self.flush()
        self.request_page=self.page
        self.task=Proposal(self,screenplay.prompt(self.book,*self.page,self.note.text()),self.model.currentData())
        self.task.finished.connect(self.ready)
        self.ask.setText("Остановить")
        self.chapter.setEnabled(False)
        self.stage.setEnabled(False)
        self.take.setEnabled(False)
        self.model.setEnabled(False)
        self.status.setText(self.model.currentText()+" читает соседние сцены и готовит вариант на этом ПК…")
        self.task.start()

    def ready(self):
        worker,self.task=self.task,None
        self.model.setEnabled(True)
        self.chapter.setEnabled(True)
        self.stage.setEnabled(True)
        self.ask.setText("Предложить диалог")
        if worker.result and self.page==self.request_page:
            self.alternative.setPlainText(worker.result)
            self.take.setEnabled(True)
            self.status.setText("Сравните обе версии. Замену можно отменить клавишами Ctrl+Z в тексте сцены.")
            duplicate=next(screenplay.repetitions(worker.result),None)
            if duplicate:
                self.status.setText(f"Проверьте ответ модели. Реплики {duplicate[0]} и {duplicate[1]} почти совпадают.")
        else:self.status.setText(worker.error or "Генерация остановлена.")
        worker.deleteLater()

    def adopt(self):
        from PySide6.QtGui import QTextCursor
        if not self.alternative.toPlainText().strip():return
        cursor=self.script.textCursor()
        cursor.select(QTextCursor.Document)
        cursor.insertText(self.alternative.toPlainText().strip())
        self.script.setFocus()
        self.check()

    def finish(self):
        if not self.task and self.check() and self.save():self.accept()

    def reject(self):
        if self.task:
            self.suggest()
            return
        self.flush()
        if json.dumps(self.book,ensure_ascii=False)!=self.snapshot:
            answer=QMessageBox.question(self,"Сценарий","Сохранить изменения сценария?",
                QMessageBox.Save|QMessageBox.Discard|QMessageBox.Cancel)
            if answer==QMessageBox.Cancel or (answer==QMessageBox.Save and not self.save()):return
        super().reject()

