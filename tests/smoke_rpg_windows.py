"""Windows WebEngine smoke test. Run separately from the offscreen suite."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import QEvent, QEventLoop, QObject, Qt, QTimer
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

from ui.property_views import CharacterPreview


class WindowEvents(QObject):
    def __init__(self, parent):
        super().__init__(parent)
        self.events = []
        parent.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Hide, QEvent.WinIdChange, QEvent.PlatformSurface):
            self.events.append(event.type().name)
        return False


def wait_for_model(card):
    loop = QEventLoop()
    poll = QTimer(loop, interval=40)
    timeout = QTimer(loop, singleShot=True, interval=15000)

    def check():
        if card.preview and card.preview.reset.isEnabled():
            loop.quit()

    poll.timeout.connect(check)
    timeout.timeout.connect(loop.quit)
    poll.start()
    timeout.start()
    loop.exec()
    if not timeout.isActive():
        raise AssertionError(card.preview.status.text() if card.preview else "Preview missing")


@unittest.skipUnless(sys.platform == "win32", "Windows HWND and Direct3D")
class NativePreviewTest(unittest.TestCase):
    def test_first_webengine_frame_and_switch(self):
        window = QWidget()
        window.setAttribute(Qt.WA_DontShowOnScreen)
        root = Path(__file__).resolve().parents[1] / "assets" / "loading_screen"
        window.session = SimpleNamespace(extracted_dir=root)
        window.app_settings = SimpleNamespace(discovered_game_mpqs=lambda: [])
        window.db = SimpleNamespace(
            get_object=lambda kind, oid: SimpleNamespace(display_name=oid),
            preview_model_paths=lambda _: {
                ("unit", "u001"): "LS_512.mdx",
                ("unit", "u002"): "LS_1024.mdx",
            },
            effective_value=lambda *_: "",
        )
        card = CharacterPreview(window)
        QVBoxLayout(window).addWidget(card)
        window.show()
        QApplication.processEvents()
        handle = int(window.winId())
        observer = WindowEvents(window)
        card.bind("unit", "u001", [])
        card.load_timer.stop()
        card.load_model()
        wait_for_model(card)
        view = card.preview._view
        loads = QSignalSpy(view.loadStarted)
        card.bind("unit", "u002", [])
        card.load_timer.stop()
        card.load_model()
        wait_for_model(card)
        self.assertEqual(int(window.winId()), handle)
        self.assertEqual(observer.events, [])
        self.assertIs(card.preview._view, view)
        self.assertEqual(loads.count(), 0)
        window.deleteLater()
        QApplication.sendPostedEvents(None, QEvent.DeferredDelete)


if __name__ == "__main__":
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv)
    unittest.main()
