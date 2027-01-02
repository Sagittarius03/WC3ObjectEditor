"""Работа с локальной мастерской из окна карты."""
import os
import json
import re
import subprocess
from pathlib import Path
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QCheckBox,
    QGridLayout, QComboBox, QLineEdit, QPlainTextEdit, QMessageBox, QFileDialog, QProgressBar, QTabWidget, QWidget,
)
from ui import workshop_setup as setup


class SetupTask(QThread):
    message = Signal(str)
    failed = Signal(str)
    def __init__(self, keys, parent, kit):
        super().__init__(parent)
        self.keys = keys
        self.kit = kit

    def run(self):
        try:
            setup.install(self.keys, self.message.emit, kit=self.kit)
        except Exception as exc:
            self.failed.emit(str(exc))


class MapTask(QThread):
    message = Signal(str)
    failed = Signal(str)

    def __init__(self, action, path, parent, data=None):
        super().__init__(parent)
        self.action = action
        self.path = path
        self.result = None
        self.data = data
        self.process = None

    def cancel(self):
        self.requestInterruption()
        if self.process and self.process.stdin:
            try:
                self.process.stdin.close()
            except (OSError,ValueError):
                pass

    def run(self):
        try:
            if self.action=="campaign":
                from workshop.saga_build import maps
                from datetime import datetime
                root=self.path.parent.parent
                out=root/("Edition_"+datetime.now().strftime("%Y%m%d_%H%M%S"))
                maps(self.path,root,out,progress=self.message.emit)
                self.result=out/"SixOars.json"
                return
            exe = setup.runtime(setup.ROOT).with_name("python.exe")
            args = [exe, "-I", "-B", "-X", "utf8", setup.KIT/"operations.py", self.action, self.path]
            with setup.spawn(args, cwd=setup.ROOT/"Assistant", stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, encoding="utf8", errors="replace") as proc:
                if self.data:
                    proc.stdin.write(json.dumps(self.data,ensure_ascii=False)+'\n')
                    proc.stdin.flush()
                    self.process = proc
                    if self.isInterruptionRequested():
                        self.cancel()
                tail = []
                for line in proc.stdout:
                    line = line.strip()
                    if line.startswith("RESULT "):
                        self.result = Path(line[7:])
                    elif line:
                        tail = (tail + [line])[-8:]
                        self.message.emit(line[:250])
                if proc.wait() or not self.result or not self.result.is_file():
                    raise RuntimeError("\n".join(tail) or "Сборка не завершена.")
        except Exception as exc:
            self.failed.emit(str(exc))


class WorkshopDialog(QDialog):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.worker = None
        self.setWindowTitle('WC3ObjectEditor  •  Мастерская ИИ')
        icon = Path(__file__).resolve().parents[1]/'assets/icons/workspace/workshop.svg'
        self.setWindowIcon(QIcon(str(icon)))
        self.resize(820, 695)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)
        head = QHBoxLayout()
        mark = QLabel()
        mark.setPixmap(self.windowIcon().pixmap(32,32))
        head.addWidget(mark)
        title = QLabel('Мастерская ИИ')
        title.setStyleSheet('font: 600 20px "Segoe UI";')
        head.addWidget(title)
        head.addStretch()
        location = QLabel(str(setup.ROOT))
        location.setStyleSheet('color:#9ca6b5')
        location.setToolTip(location.text())
        head.addWidget(location)
        layout.addLayout(head)
        self.pages = QTabWidget()
        layout.addWidget(self.pages, 1)
        self.project_page()
        tools = QWidget()
        self.pages.addTab(tools, 'Инструменты')
        body = QVBoxLayout(tools)
        body.setContentsMargins(16,16,16,16)
        body.setSpacing(12)
        self.map_name = QLabel()
        self.map_name.setTextFormat(Qt.PlainText)
        self.map_name.setStyleSheet('font-weight:600;color:#edbd6e')
        body.addWidget(self.map_name)
        self.subtitle = QLabel()
        self.subtitle.setWordWrap(True)
        body.addWidget(self.subtitle)
        grid = QGridLayout()
        body.addLayout(grid)
        self.controls = {}
        for idx,(key,text,caption) in enumerate([
            ('prepare','Карта и триггеры…','Рабочая копия для ИИ, файлы карты, WTG/WCT и проверка JASS'),
            ('icons','Нарисовать иконки…','Портреты юнитов и зданий в BTN и DISBTN'),
            ('balance','Сравнить баланс…','Оценка бойцов и предложения по цене'),
            ('duplicates','Проверить ресурсы…','Совпадения моделей и текстур, сжатие MPQ'),
        ]):
            btn = QPushButton(text)
            btn.setMinimumHeight(35)
            btn.clicked.connect(lambda checked=False,k=key:self.launch(k))
            self.controls[key] = btn
            grid.addWidget(btn,idx,0)
            detail = QLabel(caption)
            detail.setStyleSheet('color:#adb7c7')
            detail.setWordWrap(True)
            grid.addWidget(detail,idx,1)
        campaigns=QPushButton("Кампании W3N…")
        campaigns.clicked.connect(self.open_campaign)
        grid.addWidget(campaigns,4,0)
        recipe=QPushButton("Сценарий и озвучка кампании…")
        recipe.clicked.connect(self.render_campaign)
        grid.addWidget(recipe,4,1)
        portrait=QPushButton("Иконки из MDX…")
        portrait.clicked.connect(self.model_icons)
        grid.addWidget(portrait,5,0)
        label=QLabel("Портреты из камер моделей открытой карты · BTN и DISBTN в новой копии")
        label.setWordWrap(True)
        grid.addWidget(label,5,1)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(9)
        grid.setColumnStretch(1,1)
        row = QHBoxLayout()
        self.shortcuts = []
        for key, label in [('trigger_editor','Триггеры'), ('balance','Тест баланса'),
                           ('terrain','Ландшафт'), ('files','Файлы'), ('diagnostics','Диагностика')]:
            action = getattr(editor, 'act_'+key)
            button = QPushButton(label)
            button.clicked.connect(action.trigger)
            row.addWidget(button)
            self.shortcuts.append((button, action))
        body.addLayout(row)
        body.addStretch()
        actions = QHBoxLayout()
        body.addLayout(actions)
        reopen = QPushButton('Открыть сборку в редакторе…')
        reopen.clicked.connect(self.reopen)
        actions.addWidget(reopen)
        actions.addStretch()
        self.open_btn = QPushButton('Чат с ИИ')
        self.open_btn.setObjectName('compileSave')
        self.open_btn.clicked.connect(lambda:self.launch('chat'))
        actions.addWidget(self.open_btn)
        self.components_page = QWidget()
        self.pages.addTab(self.components_page,'Компоненты')
        form = QVBoxLayout(self.components_page)
        form.setContentsMargins(16,12,16,12)
        form.setSpacing(8)
        self.lines = {}
        for key, caption in setup.LABELS.items():
            row = QHBoxLayout()
            form.addLayout(row)
            label = QLabel(caption)
            row.addWidget(label)
            row.addStretch()
            status = QLabel()
            row.addWidget(status)
            self.lines[key] = status
        form.addStretch()
        self.basic = QCheckBox('Только работа с картами и ландшафтом без нейросетей')
        self.basic.toggled.connect(self.update_size)
        form.addWidget(self.basic)
        self.gemma = QCheckBox('Установить также Gemma 4 12B')
        self.gemma.toggled.connect(self.update_size)
        form.addWidget(self.gemma)
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        self.detail.setStyleSheet('color:#9ca6b5')
        form.addWidget(self.detail)
        buttons = QHBoxLayout()
        form.addLayout(buttons)
        self.rescan = QPushButton('Проверить снова')
        self.rescan.clicked.connect(self.refresh)
        buttons.addWidget(self.rescan)
        buttons.addStretch()
        self.setup_btn = QPushButton('Скачать и установить…')
        self.setup_btn.setObjectName('compileSave')
        self.setup_btn.clicked.connect(self.start_setup)
        buttons.addWidget(self.setup_btn)
        self.progress = QProgressBar()
        self.progress.setRange(0,0)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.stop_btn = QPushButton('Остановить сборку')
        self.stop_btn.clicked.connect(self.cancel_job)
        self.stop_btn.hide()
        layout.addWidget(self.stop_btn)
        self.note = QLabel()
        self.note.setTextFormat(Qt.PlainText)
        self.note.setWordWrap(True)
        self.note.setStyleSheet('color:#adb7c7')
        layout.addWidget(self.note)
        self.refresh()
        if not setup.supports('prepare', self.states):
            self.pages.setCurrentIndex(2)

    def project_page(self):
        page = QWidget()
        self.pages.addTab(page, 'Задание')
        box = QVBoxLayout(page)
        box.setContentsMargins(16, 12, 16, 12)
        paths = QGridLayout()
        box.addLayout(paths)
        self.paths = {}
        for i, (key, title, hint) in enumerate([
            ('root', 'Папка проекта', 'Материалы проекта • подпапка Imports для MDX и текстур'),
            ('source', 'Основная карта', 'W3X или W3M • изменится только новая копия'),
            ('reference', 'Эталон баланса', 'Необязательно • только характеристики войск'),
            ('donor', 'Карта ресурсов', 'Необязательно • импорт моделей и текстур'),
        ]):
            edit = QLineEdit()
            edit.setPlaceholderText(hint)
            edit.setClearButtonEnabled(True)
            self.paths[key] = edit
            paths.addWidget(QLabel(title), i, 0)
            paths.addWidget(edit, i, 1)
            choose = QPushButton('Выбрать…')
            choose.clicked.connect(lambda checked=False,k=key:self.pick(k))
            paths.addWidget(choose, i, 2)
        paths.setColumnStretch(1, 1)
        path = self.active()
        if path:
            self.paths['source'].setText(str(path))
            self.paths['root'].setText(str(path.parent))
        row = QHBoxLayout()
        row.addWidget(QLabel('Запрос и лор'))
        row.addStretch()
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText('Название фракции')
        self.title_edit.setMaximumWidth(210)
        row.addWidget(self.title_edit)
        self.examples = QComboBox()
        self.examples.addItems(['Примеры…','Фракция и посёлок • Тааль','Зимний перевал'])
        self.examples.activated.connect(self.example)
        row.addWidget(self.examples)
        load = QPushButton('Загрузить TXT / MD…')
        load.clicked.connect(lambda:self.load_prompt())
        row.addWidget(load)
        box.addLayout(row)
        self.prompt = QPlainTextEdit()
        self.prompt.setMinimumHeight(84)
        self.prompt.setPlaceholderText('Опишите идею, героев и стиль. Например, «Создай фракцию „Север“. '
            'Оформи зимний перевал на востоке, поставь 3 дома, 4 фонаря и костёр».')
        box.addWidget(self.prompt, 1)
        self.auto = QCheckBox('Подбирать этапы по тексту запроса')
        self.auto.setChecked(True)
        box.addWidget(self.auto)
        steps = QGridLayout()
        box.addLayout(steps)
        self.steps = {}
        for idx,(key,caption) in enumerate([('faction','Создать фракцию'),('all','Все модели'),
                                        ('icons','Иконки SDXL'),('balance','Баланс по эталону'),
                                        ('winter','Зимний ландшафт'),('imports','Добавить Imports')]):
            cb = QCheckBox(caption)
            cb.clicked.connect(lambda:self.auto.setChecked(False))
            self.steps[key] = cb
            steps.addWidget(cb,idx//3,idx%3)
        self.prompt.textChanged.connect(self.infer)
        self.auto.toggled.connect(self.infer)
        for field in self.paths.values():
            field.textChanged.connect(self.infer)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setStyleSheet('color:#adb7c7')
        box.addWidget(self.summary)
        actions = QHBoxLayout()
        box.addLayout(actions)
        self.results = QPushButton('Папка результата')
        self.results.setEnabled(False)
        self.results.clicked.connect(lambda:os.startfile(str(self.result_dir)))
        actions.addWidget(self.results)
        actions.addStretch()
        self.draft = QPushButton('Передать в чат…')
        self.draft.clicked.connect(lambda:self.submit(True))
        actions.addWidget(self.draft)
        self.build = QPushButton('Собрать копию…')
        self.build.setObjectName('compileSave')
        self.build.setMinimumHeight(36)
        self.build.clicked.connect(lambda:self.submit(False))
        actions.addWidget(self.build)
        self.infer()

    def pick(self, key):
        directory = self.paths['root'].text() or str(Path.home())
        if key == 'root':
            name = QFileDialog.getExistingDirectory(self,'Папка проекта',directory)
        else:
            name,_ = QFileDialog.getOpenFileName(self,'Выбрать карту',directory,'Warcraft III (*.w3x *.w3m)')
        if name:
            self.paths[key].setText(name)
            if key == 'source' and not self.paths['root'].text():
                self.paths['root'].setText(str(Path(name).parent))

    def example(self, index):
        self.examples.setCurrentIndex(0)
        if not index:
            return
        if self.prompt.toPlainText().strip() and QMessageBox.question(
                self,'Заменить текст?', 'Заменить текущий запрос выбранным примером?') != QMessageBox.Yes:
            return
        self.auto.setChecked(True)
        self.title_edit.setText('Тааль' if index==1 else '')
        self.prompt.setPlainText((setup.KIT/'Taal.txt').read_text(encoding='utf8') if index==1 else
            'Оформи зимний перевал на востоке. Подними 2 горные вершины, поставь 3 дома, 4 фонаря и 1 костёр. Добавь 5 заснеженных камней.')

    def load_prompt(self):
        file,_ = QFileDialog.getOpenFileName(self, 'Запрос и лор', self.paths['root'].text() or str(setup.KIT),
                                             'Текст (*.txt *.md)')
        if not file:
            return
        try:
            p = Path(file)
            if p.stat().st_size > 200000:
                raise ValueError('Выберите текст до 200 КБ.')
            raw = p.read_bytes()
            try:
                text = raw.decode('utf-8-sig')
            except UnicodeError:
                text = raw.decode('cp1251')
            self.prompt.setPlainText(text)
        except (OSError,ValueError) as exc:
            self.note.setText(str(exc))

    def infer(self):
        text = self.prompt.toPlainText().lower().replace('ё','е')
        if self.auto.isChecked():
            def asks(pattern):
                return any(not re.search(r'(?:\bбез|\bне)\s+(?:\w+\s+){0,2}$',text[max(0,m.start()-28):m.start()])
                           for m in re.finditer(pattern,text))
            ref = self.paths['reference'].text().strip()
            root = self.paths['root'].text().strip()
            faction = asks(r'\bфракци|\bдерево найма')
            for k, enabled in dict(faction=faction, all=faction and asks(r'\b(?:все|кажд\w*)\s+(?:\w+\s+)?модел'),
                    winter=asks(r'\bзимн|\bвершин|\bфонар|\bкост[ер]|\bснежн|\bзаснеж|\bгор(?:ы|у|ами|ных|ные)\b'),
                    icons=asks(r'\bиконк|\bbtn\b'),balance=bool(ref) and asks(r'\bбаланс|\bцен'),
                    imports=bool(root) and (Path(root)/'Imports').is_dir()).items():
                self.steps[k].setChecked(enabled)
        self.summary.setText('Проверьте этапы перед сборкой. При ручном выборе автоподбор отключится. '
                             'Запросы и рисунки обрабатываются локально.')

    def submit(self, draft=False):
        if self.worker or self.editor._save_task or self.editor._open_task:
            self.note.setText('Дождитесь завершения текущей операции.')
            return
        self.refresh()
        try:
            paths = {k:Path(e.text().strip().strip('"')).resolve() if e.text().strip() else None
                     for k,e in self.paths.items()}
        except (ValueError, OSError, RuntimeError):
            self.note.setText('Проверьте пути проекта.')
            return
        steps = [k for k,cb in self.steps.items() if cb.isChecked()]
        if draft:
            steps = ['chat']
        text = self.prompt.toPlainText().strip()
        try:
            if not text or len(text)>30000:
                raise ValueError('Введите запрос до 30 000 символов.')
            if not paths['source']:
                raise ValueError('Выберите основную карту.')
            root = paths['root'] or paths['source'].parent
            if not root.is_dir():
                raise ValueError('Папка проекта не найдена.')
            maps = [v for k,v in paths.items() if v and k!='root']
            if any(not p.is_file() or p.suffix.lower() not in ('.w3x','.w3m') for p in maps):
                raise ValueError('Проверьте пути к картам W3X или W3M.')
            if paths['source'] in (paths['reference'],paths['donor']):
                raise ValueError('Выберите другую основную карту или уберите её из дополнительных полей.')
            if 'balance' in steps and not paths['reference']:
                raise ValueError('Для сравнения укажите эталон баланса.')
            if 'all' in steps and 'faction' not in steps:
                raise ValueError('Чтобы использовать все модели, выберите создание фракции.')
            if not steps and not paths['donor']:
                raise ValueError('Выберите этапы вручную. Для других задач нажмите «Передать в чат…».')
            if not all(setup.supports(k,self.states) for k in steps+['prepare']):
                self.pages.setCurrentIndex(2)
                raise ValueError('Установите компоненты для выбранных этапов.')
        except ValueError as exc:
            self.note.setText(str(exc))
            return
        paths['root'] = root
        msg = '\n'.join(str(p) for p in maps)+'\n\n'+' · '.join(self.steps[k].text() for k in steps if k in self.steps)
        if draft:
            msg = 'Создать рабочую копию карт и открыть запрос в чате для проверки? Отправка вручную.\n'+'\n'.join(map(str,maps))
        elif paths['donor']:
            msg += '\nДобавятся модели и текстуры из карты ресурсов.'
        if 'faction' in steps:
            msg += '\nВ копии изменится старт первого игрока. Нужна пустая карта или стандартный старт сражения.'
        if 'icons' in steps:
            msg += '\nСоздание иконок может надолго занять видеокарту.'
        if self.editor._dirty and self.active() in maps:
            msg += '\nЕсть несохранённые изменения. Используются версии с диска.'
        if QMessageBox.question(self,'Собрать отдельную копию?',msg+f'\n\nРезультат в {setup.ROOT/"Workspace"}',
                                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:
            return
        data = {k:str(v) if v else '' for k,v in paths.items()}
        data.update(steps=steps,prompt=text,title=self.title_edit.text().strip())
        self.run_map('draft' if draft else 'project',paths['source'],data)

    def model_icons(self):
        from PySide6.QtWidgets import QProgressDialog
        from tempfile import mkdtemp
        from core.map_to_db import parse_object_file,WtsResolver
        from workshop.saga_portraits import render
        from utils.settings import AppSettings
        if not self.active() or self.editor._dirty:
            self.note.setText("Откройте карту и сохраните изменения перед съёмкой портретов.")
            return
        if not setup.supports("prepare",self.states):
            self.pages.setCurrentIndex(2)
            return
        root=self.editor.session.extracted_dir
        src=self.active()
        try:
            objects=[]
            for row in parse_object_file((root/"war3map.w3u").read_bytes(),"w3u",WtsResolver({}))["custom"]:
                raw=row["object_id"]
                model=next((f["value_text"] for f in row["fields"] if f["field_id"]=="umdl"),"")
                if not model or not re.fullmatch("[A-Za-z0-9]{4}",raw):continue
                path=(root/model).with_suffix(".mdx")
                if path.resolve().is_relative_to(root.resolve()) and path.is_file():
                    objects.append(dict(id=raw,table="w3u",fields={"umdl":str(path.relative_to(root))}))
            if not objects:raise ValueError("Не найдено импортированных моделей в объектах карты.")
            area=setup.ROOT/"Workspace"
            area.mkdir(parents=True,exist_ok=True)
            folder=Path(mkdtemp(prefix="MDX_",dir=area))
            bar=QProgressDialog("Снимаю портреты…","Отмена",0,len(objects),self)
            bar.setWindowModality(Qt.ApplicationModal)
            bar.setMinimumDuration(0)
            def step(i,raw):
                bar.setValue(i)
                bar.setLabelText(f"Камера модели · {raw} · {i+1} / {len(objects)}")
                return not bar.wasCanceled()
            try:
                render(root,{"objects":objects},folder,[o["id"] for o in objects],
                       AppSettings().discovered_game_mpqs(),step)
                if bar.wasCanceled():return
            finally:
                bar.close()
            self.run_map("portrait",src,{"images":str(folder)})
        except Exception as exc:
            self.note.setText(str(exc))

    def open_campaign(self):
        self.editor._open_director(0)
        self.editor._tool_windows["director"].load()

    def render_campaign(self):
        name,_=QFileDialog.getOpenFileName(self,"Проект фракции для сценария «Шесть вёсел»",
            str(setup.ROOT/"Campaigns"),"Проект фракции (project.json)")
        if name:
            from ui.story_editor import StoryDesk
            from workshop.saga_story import read_book
            root=Path(name).parent.parent
            try:
                desk=StoryDesk(self,root/"Production/Сценарий.json",read_book(root),recipe=True)
                if desk.exec():self.run_map("campaign",Path(name))
                desk.deleteLater()
            except (OSError,ValueError,KeyError,IndexError,TypeError) as exc:
                self.note.setText(f"Проверьте сценарий · {exc}")

    def run_map(self, action, path, data=None):
        self.worker = MapTask(action, path, self, data)
        self.worker.message.connect(self.note.setText)
        self.worker.failed.connect(self.failed)
        self.worker.finished.connect(self.task_finished)
        self.problem = ''
        self.pages.setEnabled(False)
        self.progress.show()
        self.stop_btn.setVisible(action=='project')
        self.note.setText('Проверяю файлы проекта…')
        self.worker.start()

    def cancel_job(self):
        if isinstance(self.worker, MapTask):
            self.worker.cancel()
            self.note.setText('Остановка после текущей операции…')


    def active(self):
        session = self.editor.session
        if session and session.map_path.suffix.lower() in ('.w3m','.w3x'):
            return session.map_path

    def refresh(self):
        if self.worker:
            return
        self.states = setup.components()
        for button, action in self.shortcuts:
            button.setEnabled(bool(self.editor.session) and action.isEnabled())
        self.ready = all(v for k,v in self.states.items() if k != 'gemma4:12b')
        for k,ok in self.states.items():
            self.lines[k].setText('Установлено' if ok else 'Отсутствует')
            self.lines[k].setStyleSheet('color:#9acba6' if ok else 'color:#edbd6e')
        self.basic.setVisible(not setup.supports('prepare', self.states))
        self.gemma.setVisible(not self.states['gemma4:12b'])
        self.pages.setTabText(2,'Компоненты  ·  '+str(sum(self.states.values()))+' / '+str(len(self.states)))
        self.note.setText('Обработка на этом ПК. Изменения записываются в новую карту.' if self.ready else
                          'Для полной работы скачайте и установите недостающие компоненты.')
        p = self.active()
        self.map_name.setText(p.name if p else 'Карта не выбрана')
        self.map_name.setToolTip(str(p or ''))
        self.subtitle.setText(('Есть несохранённые правки. Мастерская прочитает последнюю сохранённую версию.'
            if self.editor._dirty else 'Для работы используется сохранённая версия открытой карты.') if p else
            'Выбрать карту W3X или W3M можно при запуске инструмента.')
        self.update_size()

    def keys(self):
        if self.basic.isChecked():
            return [k for k in ('Assistant','Runtime') if not self.states[k]]
        return [k for k,v in self.states.items() if not v and (k!='gemma4:12b' or self.gemma.isChecked())]

    def update_size(self):
        self.gemma.setEnabled(not self.basic.isChecked())
        gb = sum(setup.DOWNLOAD.get(k,0) for k in self.keys())
        self.detail.setText((f'Нужно скачать около {gb:.2f} ГБ. Остальные файлы входят в комплект редактора.'
            if gb else 'Все необходимые файлы доступны локально.')+'  Warcraft III и видеодрайвер устанавливаются отдельно.')
        missing = [k+'.zip' for k in self.keys() if k in setup.OFFLINE and not (setup.KIT/(k+'.zip')).is_file()]
        if missing:
            self.detail.setText('В комплекте редактора отсутствуют ' + ', '.join(missing) +
                                '. Укажите папку с пакетами при установке.')
        self.setup_btn.setEnabled(bool(self.keys()) and not self.worker)

    def start_setup(self):
        keys = self.keys()
        if not keys or self.worker:
            return
        msg = 'Место установки  •  '+str(setup.ROOT)+'\n\n'+'\n'.join(setup.LABELS[k] for k in keys)
        msg += '\n\n'+self.detail.text()
        if any(k in setup.DOWNLOAD for k in keys):
            msg += '\nИсточники загрузки — GitHub Ollama, каталог Ollama и ByteDance на Hugging Face. Файлы карты не передаются.'
        if QMessageBox.question(self,'Установить компоненты?',msg,QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:
            return
        kit = setup.KIT
        if any(k in setup.OFFLINE and not (kit/(k+'.zip')).is_file() for k in keys):
            selected = QFileDialog.getExistingDirectory(self, 'Папка с пакетами Мастерской')
            if not selected:
                return
            kit = Path(selected)
        self.worker = SetupTask(keys,self,kit)
        self.worker.message.connect(self.note.setText)
        self.worker.failed.connect(self.failed)
        self.worker.finished.connect(self.task_finished)
        self.problem = ''
        self.pages.setEnabled(False)
        self.progress.show()
        self.worker.start()

    def failed(self, message):
        self.problem = message

    def task_finished(self):
        task = self.worker
        self.stop_btn.hide()
        self.worker.deleteLater()
        self.worker = None
        self.progress.hide()
        self.pages.setEnabled(True)
        self.refresh()
        if self.problem:
            self.note.setText(self.problem.splitlines()[-1][:350] or 'Сборка не завершена.')
        elif isinstance(task, MapTask):
            self.completed(task)
        elif self.basic.isChecked() or self.ready:
            self.basic.setChecked(False)
            self.pages.setCurrentIndex(0)

    def reject(self):
        if not self.worker:
            super().reject()

    def closeEvent(self, event):
        if self.worker:
            event.ignore()
        else:
            super().closeEvent(event)

    def completed(self, task):
        result = task.result
        self.result_dir = result.parent
        self.results.setEnabled(True)
        self.note.setText('Готово  •  '+str(result))
        if task.action == 'campaign':
            from core.director import load_project
            self.editor._open_director(0)
            editor=self.editor._tool_windows['director']
            if editor.confirm():
                editor.start_project(*load_project(result,with_campaign=True),result)
        elif task.action == 'draft':
            self.start_assistant('brief', result)
        elif task.action == 'prepare':
            msg = ('Копия и отчёт Map.txt находятся в '+str(result.parent)+
                   '.\nИсходники триггеров и ресурсы лежат в папке files. '
                   'Для сборки копии из Мастерской выберите эту папку.\n\nОткрыть копию в Мастерской ИИ?')
            if QMessageBox.question(self, 'Проект карты', msg) == QMessageBox.Yes:
                self.start_assistant('chat', result)
        else:
            msg = str(result)+'\n\nРядом лежат запрос и отчёт о выполнении. Открыть карту в редакторе?'
            if QMessageBox.question(self, 'Сборка готова', msg) == QMessageBox.Yes:
                self.open_result(str(result))

    def launch(self, action):
        if self.worker:
            return
        self.refresh()
        if not setup.supports(action, self.states):
            self.pages.setCurrentIndex(2)
            self.note.setText('Сначала установите компоненты для этой операции.')
            return
        if self.editor._save_task or self.editor._open_task:
            self.note.setText('Дождитесь завершения работы с картой.')
            return
        path = self.active()
        if action == 'prepare' and not path:
            selected, _ = QFileDialog.getOpenFileName(self, 'Исходная карта', '', 'Warcraft III (*.w3x *.w3m)')
            if not selected:
                return
            path = Path(selected)
        if path and path == self.active() and self.editor._dirty and QMessageBox.question(
                self, 'Несохранённые изменения',
                'Передать последнюю сохранённую версию карты? Текущие правки останутся в редакторе.',
                QMessageBox.Yes|QMessageBox.No,QMessageBox.No) != QMessageBox.Yes:
            return
        if action != 'prepare':
            self.start_assistant(action, path)
            return
        if QMessageBox.question(self, 'Создать рабочую копию?', f'{path}\nИзвлечь ресурсы и проверить триггеры?') == QMessageBox.Yes:
            self.run_map(action, path)

    def start_assistant(self, action, path):
        try:
            args = [setup.runtime(setup.ROOT),setup.ROOT/'Assistant/local_ai.py','--editor',action]
            if path:
                args.extend(['--map', path])
                if action=='icons' and self.editor.db:
                    ids = [o.object_id for o in self.editor._selected_gallery_objects() if o.kind=='unit' and o.is_custom]
                    if ids:
                        args.extend(['--units', ','.join(ids[:2000])])
            (setup.ROOT/'Temp').mkdir(exist_ok=True)
            with (setup.ROOT/'Temp/editor-launch.log').open('ab') as log:
                self.child = setup.spawn(args, cwd=setup.ROOT/'Assistant', stdout=log, stderr=log)
            self.note.setText('Команда передана. Мастерская открывается в отдельном окне.')
        except Exception as e:
            QMessageBox.warning(self, 'Мастерская ИИ',str(e))

    def reopen(self):
        e = self.editor
        if e._open_task or e._save_task:
            return
        file,_ = QFileDialog.getOpenFileName(self, 'Открыть сборку',str(setup.ROOT/'Workspace'),'Warcraft III (*.w3x *.w3m)')
        if file:
            self.open_result(file)

    def open_result(self, file):
        e = self.editor
        if not (e._open_task or e._save_task) and e._close_tool_windows() and e._maybe_save(lambda:e._open_path(file)):
            e._open_path(file)
