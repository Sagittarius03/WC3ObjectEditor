"""Logical-pixel window limits, compact command rows and keyboard-accessible overflow."""
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QShortcut, QKeySequence
from PySide6.QtWidgets import QAbstractButton,QComboBox,QAbstractSpinBox,QTabWidget,QLabel,QLineEdit,QListWidget,QPlainTextEdit,QTextEdit,QFormLayout,QAbstractItemView,QToolButton
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QFrame, QLayout, QMainWindow,
    QMessageBox, QScrollArea, QVBoxLayout, QWidget,
)


class CommandRow(QLayout):
    """Lay out whole controls in reading order. Keep their native tab order."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.items = []
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(5)

    def addItem(self, item):
        self.items.append(item)
        self.invalidate()

    def insertWidget(self, index, widget):
        self.addWidget(widget)
        self.items.insert(index, self.items.pop())
        self.invalidate()

    def count(self):
        return len(self.items)

    def itemAt(self, i):
        return self.items[i] if 0 <= i < self.count() else None

    def takeAt(self, i):
        return self.items.pop(i) if 0 <= i < self.count() else None

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self.arrange(QRect(0, 0, width, 0), False)

    def minimumSize(self):
        size = QSize(0, 0)
        for item in self.items:
            if not item.isEmpty():
                size = size.expandedTo(item.minimumSize())
        return size

    def sizeHint(self):
        sizes = [item.sizeHint() for item in self.items if not item.isEmpty()]
        return QSize(sum(s.width() for s in sizes) + self.spacing() * max(0, len(sizes)-1),
                     max((s.height() for s in sizes), default=0))

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self.arrange(rect, True)

    def arrange(self, rect, apply):
        gap = self.spacing()
        width = rect.width()
        x = y = height = 0
        for item in self.items:
            if item.isEmpty():
                continue
            size = item.sizeHint().expandedTo(item.minimumSize())
            w = max(item.minimumSize().width(), min(size.width(), width))
            if x and x + w > width:
                y += height + gap
                x = height = 0
            if apply:
                item.setGeometry(QRect(rect.x()+x, rect.y()+y, w, size.height()))
            x += w + gap
            height = max(height, size.height())
        return y + height


def scrollable(widget):
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.NoFrame)
    area.setFocusPolicy(Qt.NoFocus)
    area.setWidget(widget)
    return area


def _overflow(window):
    if getattr(window, '_fit_area', None):
        return
    if isinstance(window, QMainWindow):
        if not window.centralWidget():
            return
        area = scrollable(window.takeCentralWidget())
        window.setCentralWidget(area)
    else:
        content = QWidget()
        content.setLayout(QWidget.layout(window))
        area = scrollable(content)
        layout = QVBoxLayout(window)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(area)
    window._fit_area = area
    window.setMinimumSize(0, 0)
    QWidget.layout(window).activate()
    area.show()


def fit_window(window, available):
    """Fit client and frame into the selected work area, including negative origins."""
    if not QWidget.layout(window) or window.isFullScreen() or window.isMinimized():
        return
    client, frame = window.geometry(), window.frameGeometry()
    dx = max(0, client.left() - frame.left())
    dy = max(0, client.top() - frame.top())
    room = available.adjusted(max(dx, 8), max(dy, 36), -max(frame.right()-client.right(), 8),
                             -max(frame.bottom()-client.bottom(), 8))
    if not room.isValid():
        return
    minimum = window.minimumSize().expandedTo(window.minimumSizeHint())
    if minimum.width() > room.width() or minimum.height() > room.height():
        _overflow(window)
    if window.isMaximized():
        return
    size = QWidget.size(window).boundedTo(room.size())
    if size != QWidget.size(window):
        QWidget.resize(window, size)
    client = window.geometry()
    if not room.contains(client):
        x = max(room.left(), min(client.left(), room.right()+1-client.width()))
        y = max(room.top(), min(client.top(), room.bottom()+1-client.height()))
        QWidget.move(window, window.pos() + QPoint(x, y) - client.topLeft())


def control_index(window):
    """Return focus destinations without executing commands or reading edit values."""
    fields=(QAbstractButton,QComboBox,QAbstractSpinBox,QLineEdit,QPlainTextEdit,QTextEdit,QAbstractItemView)
    labels={label.buddy():label.text() for label in window.findChildren(QLabel) if label.buddy()}
    result=[]
    for tab in window.findChildren(QTabWidget):
        if tab.window()==window:
            for i in range(tab.count()):
                if tab.isTabEnabled(i) and tab.isTabVisible(i):
                    result.append(("Вкладка  /  "+tab.tabText(i).replace("&",""),tab.widget(i)))
    for widget in window.findChildren(QWidget):
        if not isinstance(widget,fields) or widget.window()!=window or not widget.isEnabled():continue
        if isinstance(widget,QLineEdit) and isinstance(widget.parentWidget(),(QComboBox,QAbstractSpinBox)):continue
        pages=[]
        obj=widget
        while obj and obj!=window:
            parent=obj.parentWidget()
            tabs=parent.parentWidget() if parent else None
            if isinstance(tabs,QTabWidget) and (i:=tabs.indexOf(obj))>=0:
                if not tabs.isTabEnabled(i) or not tabs.isTabVisible(i):break
                pages.insert(0,tabs.tabText(i))
            elif obj.isHidden():break
            obj=parent
        if obj!=window:continue
        text=widget.accessibleName() or labels.get(widget,"")
        if isinstance(widget,QAbstractButton):text=text or widget.text()
        if not text:
            layout=widget.parentWidget().layout()
            if isinstance(layout,QFormLayout):
                label=layout.labelForField(widget)
                if isinstance(label,QLabel):text=label.text()
        if not text and hasattr(widget,'placeholderText'):text=widget.placeholderText()
        if not text:text=widget.toolTip()
        if not text or text.startswith("<"):continue
        title="  /  ".join(pages+[text.splitlines()[0][:110]]).replace("&","")
        result.append((title,widget))
    return result


def reveal_control(target):
    from shiboken6 import isValid
    if not isValid(target):return
    parents=[]
    obj=target
    while obj:
        parents.append(obj)
        if obj.isWindow():break
        obj=obj.parentWidget()
    for obj in reversed(parents):
        if isinstance(obj,QTabWidget):
            for page in parents:
                idx=obj.indexOf(page)
                if idx>=0:
                    obj.setCurrentIndex(idx)
                    break
    if not isValid(target):return
    target.setFocus(Qt.ShortcutFocusReason)
    for area in parents[1:]:
        if isinstance(area,QScrollArea) and area.widget() and area.widget().isAncestorOf(target):
            area.ensureWidgetVisible(target,18,18)


class Finder(QDialog):
    def __init__(self,owner):
        super().__init__(owner)
        self.setWindowTitle("Найти в окне · Ctrl+Shift+K")
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowModality(Qt.WindowModal)
        self.resize(550,405)
        box=QVBoxLayout(self)
        self.search=QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("Название поля, кнопки или вкладки…")
        self.rows=QListWidget()
        box.addWidget(self.search)
        box.addWidget(self.rows)
        box.addWidget(QLabel("↑ ↓  Выбор      Enter  Перейти к элементу      Esc  Закрыть"))
        self.catalog=control_index(owner)
        self.search.textChanged.connect(self.refresh)
        self.search.returnPressed.connect(self.choose)
        self.rows.itemActivated.connect(self.choose)
        self.search.installEventFilter(self)
        self.refresh("")
        self.search.setFocus()

    def eventFilter(self,obj,event):
        if event.type()==QEvent.KeyPress and event.key() in (Qt.Key_Up,Qt.Key_Down):
            delta=1 if event.key()==Qt.Key_Down else -1
            self.rows.setCurrentRow(max(0,min(self.rows.count()-1,self.rows.currentRow()+delta)))
            return True
        return super().eventFilter(obj,event)

    def refresh(self,key):
        terms=key.casefold().replace("ё","е").split()
        self.rows.clear()
        self.filtered=[]
        for name,target in self.catalog:
            if all(q in name.casefold().replace("ё","е") for q in terms):
                self.rows.addItem(name)
                self.filtered.append(target)
        if self.filtered:self.rows.setCurrentRow(0)
        else:
            self.rows.addItem("Ничего не найдено. Попробуйте часть названия.")
            self.rows.item(0).setFlags(Qt.NoItemFlags)

    def choose(self,*args):
        i=self.rows.currentRow()
        if 0<=i<len(self.filtered):
            target=self.filtered[i]
            self.accept()
            QTimer.singleShot(0,lambda:reveal_control(target))


def search_window(window):
    finder=Finder(window)
    finder.open()


def prepare_controls(window):
    if isinstance(window,Finder) or hasattr(window,"_search_inside"):return
    hotkey=QShortcut(QKeySequence("Ctrl+Shift+K"),window)
    hotkey.activated.connect(lambda:search_window(window))
    window._search_inside=hotkey
    for btn in window.findChildren(QAbstractButton):
        if btn.window()!=window:continue
        label=btn.text().replace("&","").strip()
        if not btn.accessibleName() and (label or btn.toolTip()):
            btn.setAccessibleName(label if len(label)>2 else btn.toolTip() or label)
        if label and not btn.toolTip() and btn.maximumWidth()<btn.sizeHint().width():
            btn.setToolTip(label)
    for tab in window.findChildren(QTabWidget):
        tab.setUsesScrollButtons(True)
        tab.setElideMode(Qt.ElideRight)
        for i in range(tab.count()):
            if not tab.tabToolTip(i):tab.setTabToolTip(i,tab.tabText(i))


class WindowFit(QObject):
    def __init__(self, app):
        super().__init__(app)
        for screen in app.screens():
            self.watch(screen)
        app.screenAdded.connect(self.watch)
        app.focusChanged.connect(self.reveal)
        app.installEventFilter(self)

    def watch(self, screen):
        screen.availableGeometryChanged.connect(self.refit)
        screen.logicalDotsPerInchChanged.connect(self.refit)

    def refit(self):
        for window in QApplication.topLevelWidgets():
            if self.eligible(window) and window.isVisible():
                self.fit(window)

    @staticmethod
    def eligible(window):
        return (isinstance(window, (QDialog, QMainWindow)) and window.isWindow()
                and not isinstance(window, (QFileDialog, QMessageBox))
                and window.windowType() not in (Qt.Popup, Qt.ToolTip, Qt.SplashScreen))

    @staticmethod
    def reveal(old, new):
        if new:
            area = getattr(new.window(), '_fit_area', None)
            if area and area.widget().isAncestorOf(new):
                area.ensureWidgetVisible(new, 12, 12)

    def fit(self, window):
        if getattr(window, '_fitting', False):
            return
        window._fitting = True
        try:
            screen = window.screen() or QApplication.primaryScreen()
            if screen:
                fit_window(window, screen.availableGeometry())
        finally:
            window._fitting = False

    def eventFilter(self, window, event):
        if event.type()==QEvent.Wheel and isinstance(window,(QComboBox,QAbstractSpinBox)) and not window.hasFocus():
            if not isinstance(window,QComboBox) or not window.view().isVisible():
                event.ignore()
                return True
        if not isinstance(window, (QDialog, QMainWindow)):
            return False
        if event.type() in (QEvent.Show, QEvent.ScreenChangeInternal, QEvent.LayoutRequest):
            if self.eligible(window) and window.isVisible():
                if event.type()==QEvent.Show:prepare_controls(window)
                if event.type() != QEvent.LayoutRequest:
                    self.fit(window)
                elif not getattr(window, '_fit_area', None):
                    # Content can grow after a tab change, translated label or error.
                    screen = window.screen()
                    if screen:
                        bounds = screen.availableGeometry().size() - QSize(16, 44)
                        minimum = window.minimumSizeHint().expandedTo(window.minimumSize())
                        if minimum.boundedTo(bounds) != minimum:
                            self.fit(window)
        return False


def install(app):
    if not hasattr(app, '_editor_fit'):
        app._editor_fit = WindowFit(app)

