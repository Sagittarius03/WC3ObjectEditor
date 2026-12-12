"""Background update checks and download/restart prompts."""

from functools import partial
import logging
import shutil
from threading import Event

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtWidgets import QApplication, QCheckBox, QMessageBox, QProgressDialog

from utils.github_updates import (
    DownloadCancelled, check_update, cleanup_completed_updates, download_info,
    install_directory, launch_update, open_release, prepare_update,
)
from utils.i18n import tr


_AUTO_CHECK = "updates/automatic"
logger = logging.getLogger(__name__)


class _TaskSignals(QObject):
    progress = Signal(int)
    finished = Signal(object, object)


class _UpdateTask(QRunnable):
    def __init__(self, work):
        super().__init__()
        self.work = work
        self.signals = _TaskSignals()
        self.cancelled = Event()

    def run(self):
        try:
            result = self.work(self.cancelled, self.signals.progress.emit)
        except Exception as error:
            self.signals.finished.emit(None, error)
        else:
            self.signals.finished.emit(result, None)


class AppUpdates(QObject):
    automatic_changed = Signal(bool)

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.directory = install_directory()
        self._task = None
        self._progress = None
        self._prepared = None
        self._release = None
        self._manual = False
        self._offered = set()
        self._launched = False
        self._stopping = False
        self._timer = QTimer(self)
        self._timer.setInterval(60 * 60 * 1000)
        self._timer.timeout.connect(self.check)
        self._prompt_timer = QTimer(self)
        self._prompt_timer.setSingleShot(True)
        self._prompt_timer.setInterval(700)
        self._prompt_timer.timeout.connect(self._present_update)
        if self.directory is not None:
            QTimer.singleShot(6000, self, self._cleanup_previous)
        QApplication.instance().aboutToQuit.connect(self._stop)

    @property
    def automatic(self):
        return self.window.settings.value(_AUTO_CHECK, True, type=bool)

    def set_automatic(self, enabled):
        if self.automatic != enabled:
            self.window.settings.setValue(_AUTO_CHECK, enabled)
            self.automatic_changed.emit(enabled)
        if enabled:
            self._timer.start()
            QTimer.singleShot(1000, self, self.check)
        else:
            self._timer.stop()

    def start(self):
        if self.automatic:
            self.set_automatic(True)

    def _cleanup_previous(self):
        task = _UpdateTask(lambda *_: cleanup_completed_updates(self.directory))
        QThreadPool.globalInstance().start(task)

    def _start_task(self, work, finished):
        task = _UpdateTask(work)
        task.signals.finished.connect(finished)
        self._task = task
        return task

    def check(self, manual=False):
        if self._stopping or (not manual and not self.automatic):
            return
        if self._progress is not None:
            if manual:
                self._progress.show()
            return
        self._manual |= manual
        if self._prepared is not None:
            if manual:
                self._offer_restart()
            return
        if self._task is not None:
            return
        if manual:
            self.window.status.showMessage(tr("Проверка обновлений GitHub…"))
        task = self._start_task(lambda *_: check_update(), self._checked)
        QThreadPool.globalInstance().start(task)

    def _checked(self, release, error):
        self._task = None
        if self._stopping:
            return
        if error:
            logger.info("GitHub update check failed: %s", error)
            if self._manual:
                self.window.status.clearMessage()
                self._warning(tr("Не удалось проверить обновления GitHub.") + f"\n{error}")
        elif release is not None:
            self._release = release
            self._show_offer()
            return
        elif self._manual:
            self.window.status.clearMessage()
            QMessageBox.information(self.window, tr("Обновления"), tr("Установлена актуальная версия."))
        self._manual = False

    def _show_offer(self):
        if self._stopping or self._release is None or self._task is not None:
            return
        release = self._release
        tag = release["tag_name"]
        if not self._manual and (not self.automatic or tag in self._offered):
            return
        if QApplication.activeModalWidget() is not None:
            self._prompt_timer.start()
            return
        self._manual = False
        self._offered.add(tag)
        self.window.status.clearMessage()
        info = download_info(release) if self.directory is not None else None
        text = tr("Доступна новая версия") + f" {tag}. "
        text += tr("Скачать обновление в фоне?") if info else tr("Открыть страницу релиза?")
        message = QMessageBox(QMessageBox.Information, tr("Доступно обновление"), text, parent=self.window)
        message.setTextFormat(Qt.PlainText)
        disable = QCheckBox(tr("Больше не спрашивать"), message)
        message.setCheckBox(disable)
        proceed = message.addButton(tr("Скачать" if info else "Открыть GitHub"), QMessageBox.AcceptRole)
        later = message.addButton(tr("Позже"), QMessageBox.RejectRole)
        message.setEscapeButton(later)
        message.exec()
        if disable.isChecked():
            self.set_automatic(False)
        if message.clickedButton() == proceed:
            if info:
                self._download(info)
            else:
                open_release(release)

    def _present_update(self):
        if self._prepared is not None:
            self._offer_restart()
        else:
            self._show_offer()

    def _download(self, info):
        self._progress = QProgressDialog(tr("Скачивание обновления…"), tr("Отменить"), 0, 100, self.window)
        self._progress.setWindowTitle(tr("Обновления"))
        self._progress.setAutoClose(False)
        self._progress.setAutoReset(False)
        self._progress.setValue(0)
        task = self._start_task(partial(prepare_update, self.directory, info), self._downloaded)
        self._progress.canceled.connect(task.cancelled.set)
        task.signals.progress.connect(self._download_progress)
        QThreadPool.globalInstance().start(task)

    def _download_progress(self, percent):
        if self._progress is None or self._progress.wasCanceled():
            return
        if percent < 0:
            self._progress.setLabelText(tr("Подготовка файлов обновления…"))
            self._progress.setRange(0, 0)
        else:
            self._progress.setValue(percent)

    def _downloaded(self, stage, error):
        cancelled = self._task.cancelled.is_set()
        self._task = None
        self._progress.close()
        self._progress.deleteLater()
        self._progress = None
        if cancelled or self._stopping or isinstance(error, DownloadCancelled):
            if stage is not None:
                shutil.rmtree(stage, ignore_errors=True)
            return
        if error:
            logger.warning("Update download failed: %s", error)
            self._warning(tr("Не удалось подготовить обновление.") + f"\n{error}")
            return
        self._prepared = stage
        self._offer_restart()

    def _offer_restart(self):
        if self._launched or self._stopping:
            return
        if QApplication.activeModalWidget() is not None:
            self._prompt_timer.start()
            return
        message = QMessageBox(
            QMessageBox.Information, tr("Обновление готово"),
            tr("Перезапустить редактор для установки скачанной версии?"),
            parent=self.window,
        )
        restart = message.addButton(tr("Перезапустить"), QMessageBox.AcceptRole)
        later = message.addButton(tr("Позже"), QMessageBox.RejectRole)
        message.setEscapeButton(later)
        message.exec()
        self._manual = False
        if message.clickedButton() == restart:
            self.window.restart_for_update(self._launch)

    def _launch(self):
        try:
            launch_update(self._prepared)
        except OSError as error:
            self._warning(tr("Не удалось запустить установщик обновления.") + f"\n{error}")
            return False
        self._launched = True
        return True

    def _warning(self, text):
        message = QMessageBox(QMessageBox.Warning, tr("Обновления"), text, QMessageBox.Ok, self.window)
        message.setTextFormat(Qt.PlainText)
        if self._release:
            link = message.addButton(tr("Открыть GitHub"), QMessageBox.ActionRole)
        else:
            link = None
        message.exec()
        if link is not None and message.clickedButton() == link:
            open_release(self._release)

    def _stop(self):
        self._stopping = True
        if self._task:
            self._task.cancelled.set()
        if self._prepared and not self._launched:
            shutil.rmtree(self._prepared, ignore_errors=True)
