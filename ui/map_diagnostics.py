"""Map diagnostics window. Run expensive checks away from the editor connection."""
from threading import Event

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QColor, QTextCursor
from PySide6.QtWidgets import (
    QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from core.map_diagnostics import Issue, scan
from ui.model_preview import shared_assets
from ui.trigger_icons import icon


class _Signals(QObject):
    progress = Signal(str)
    ready = Signal(object)


class _Check(QRunnable):
    def __init__(self, editor):
        super().__init__()
        self.signals = _Signals()
        self.stop = Event()
        self.root = editor.session.extracted_dir
        self.db = editor.db.db_path
        self.assets = shared_assets(self.root, editor._terrain_archives())
        self.libs = [editor.app_settings.trigger_script_path(k) for k in ("common", "blizzard")]

    def run(self):
        results = []
        try:
            results.extend(scan(self.db, self.root, self.assets, self.libs, self.stop, self.signals.progress.emit))
        except Exception as exc:
            results.append(Issue("Сбой проверки", "Карта", "", str(exc)))
        self.signals.ready.emit(results)


class DiagnosticsDialog(QDialog):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.job = None
        self.setWindowTitle("Центр диагностики карты")
        self.resize(1060, 625)
        layout = QVBoxLayout(self)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Найти по названию, ID или тексту сообщения")
        self.search.setClearButtonEnabled(True)
        bar.addWidget(self.search, 1)
        self.severity = QComboBox()
        self.severity.addItems(["Все уровни", "Ошибка", "Проверить", "Сведения", "Сбой проверки"])
        self.category = QComboBox()
        self.category.addItem("Все категории")
        for control in (self.severity, self.category):
            bar.addWidget(control)
            control.currentIndexChanged.connect(self.filter)
        self.search.textChanged.connect(self.filter)
        self.button = QPushButton(icon("check"), "Проверить")
        self.button.clicked.connect(self.run_check)
        bar.addWidget(self.button)
        self.table = QTreeWidget()
        self.table.setHeaderLabels(["Уровень", "Категория", "Источник", "Сообщение"])
        for column, width in enumerate([140, 150, 230]):
            self.table.setColumnWidth(column, width)
        self.table.setRootIsDecorated(False)
        self.table.setUniformRowHeights(True)
        self.table.itemActivated.connect(self.navigate)
        layout.addWidget(self.table)
        self.status = QLabel()
        layout.addWidget(self.status)
        layout.addWidget(QLabel("Проверяются данные рабочей папки карты. Двойной щелчок открывает источник."))
        self.finished.connect(self.cancel)
        self.run_check()

    def cancel(self):
        if self.job:
            self.job.stop.set()

    def run_check(self):
        if self.job:
            self.cancel()
            self.button.setEnabled(False)
            self.status.setText("Остановка проверки…")
            return
        self.table.clear()
        self.status.setText("Подготовка копии базы…")
        self.job = _Check(self.editor)
        self.job.signals.progress.connect(self.progress)
        self.job.signals.ready.connect(self.ready)
        self.button.setText("Остановить")
        self.button.setIcon(icon("pause"))
        QThreadPool.globalInstance().start(self.job)

    @Slot(str)
    def progress(self, title):
        if not self.job.stop.is_set():
            self.status.setText(f"Проверка · {title}")

    @Slot(object)
    def ready(self, results):
        cancelled = self.job.stop.is_set()
        self.job = None
        self.button.setEnabled(True)
        self.button.setText("Проверить снова")
        self.button.setIcon(icon("check"))
        selected = self.category.currentText()
        self.category.blockSignals(True)
        self.category.clear()
        self.category.addItems(["Все категории", *sorted({r.category for r in results})])
        self.category.setCurrentText(selected)
        self.category.blockSignals(False)
        self.table.setSortingEnabled(False)
        self.table.setUpdatesEnabled(False)
        for issue in results:
            values = [issue.severity,issue.category,issue.location,issue.message]
            item = QTreeWidgetItem(self.table,values)
            item.setData(0,Qt.UserRole,issue.target)
            color = {"Проверить":"#efc27c","Сведения":"#9fc6e8"}.get(issue.severity,"#ff8985")
            item.setForeground(0,QColor(color))
            for i, text in enumerate(values):
                item.setToolTip(i,text)
        self.table.setSortingEnabled(True)
        self.table.sortItems(0,Qt.AscendingOrder)
        self.table.setUpdatesEnabled(True)
        self.filter()
        if cancelled:
            self.status.setText("Проверка остановлена · результаты неполные")

    def filter(self):
        if self.job:
            return
        query = self.search.text().casefold().strip()
        total = self.table.topLevelItemCount()
        visible = 0
        for i in range(total):
            row = self.table.topLevelItem(i)
            match = ((not self.severity.currentIndex() or self.severity.currentText() == row.text(0))
                     and (not self.category.currentIndex() or self.category.currentText() == row.text(1))
                     and (not query or any(query in row.text(c).casefold() for c in range(4))))
            row.setHidden(not match)
            visible += int(match)
        self.status.setText(f"Показано {visible} из {total}")

    def navigate(self, item, column):
        target = item.data(0,Qt.UserRole)
        if not target:
            return
        editor = self.editor
        action, *values = target
        if action == "object":
            editor._navigate_to_object(*values)
            editor.raise_()
            editor.activateWindow()
        elif action == "file":
            editor._open_files()
            window = editor._tool_windows.get("files")
            if window:
                window._show_in_folder(values[0])
        elif action == "script":
            editor._open_jass_viewer()
            viewer = editor._tool_windows.get("jass-viewer")
            if viewer:
                block = viewer.editor.document().findBlockByNumber(values[0]-1)
                if block.isValid():
                    viewer.editor.setTextCursor(QTextCursor(block))
                    viewer.editor.centerCursor()
        elif action == "terrain":
            editor._open_terrain()
            self.focus_region(values)

    def focus_region(self, coords):
        terrain = self.editor._tool_windows.get("terrain")
        if terrain and terrain._loading_overlay.isHidden():
            x,y = terrain.scene_point(*coords)
            terrain.canvas.centerOn(x,y)
            terrain.viewport3d.navigate(x,terrain.terrain.height-1-y)
        elif terrain or self.editor._terrain_open_task:
            QTimer.singleShot(150,self,lambda: self.focus_region(coords))
