"""Review and apply the same dependency plan used by map releases."""

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QPushButton,
    QLabel,
    QHeaderView,
    QMessageBox,
    QFileDialog,
    QApplication,
    QInputDialog,
)

from core.map_cleanup import MODELS, analyze, apply
from core.map_file_import import asset_name


class CleanupDialog(QDialog):
    changesApplied = Signal()

    def __init__(self, db, session, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Очистка мусора")
        self.resize(980, 680)
        self.db, self.session = db._db, session
        self.root = Path(session.extracted_dir)
        layout = QVBoxLayout(self)
        hint = QLabel(
            "Проверьте ссылки, которые скрипт собирает по частям. Такие пути и ID "
            "могут остаться незамеченными. Зависимости оставленных объектов и файлов "
            "сохранятся автоматически. Изменения попадут в карту при сохранении."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.info = QLabel()
        layout.addWidget(self.info)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        for title, action in (
            ("Обновить", self.refresh),
            ("Диагностика…", self.report),
            ("Все вкладки", lambda: self.check(True)),
            ("Снять все", lambda: self.check(False)),
            ("В исключения", self.protect),
            ("Снять защиту…", self.unprotect),
            ("Удалить выбранное", self.remove),
            ("Закрыть", self.reject),
        ):
            button = QPushButton(title)
            button.clicked.connect(action)
            buttons.addWidget(button)
        self.refresh()

    def refresh(self):
        while self.tabs.count():
            old = self.tabs.widget(0)
            self.tabs.removeTab(0)
            old.deleteLater()
        self.plan = None
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.plan = analyze(self.db, self.root)
        except Exception as exc:
            self.info.setText(f"Не удалось проверить карту: {exc}")
            return
        finally:
            QApplication.restoreOverrideCursor()
        groups = {"Объекты": list(self.plan.objects), "Модели": [], "BLP": [], "Прочие файлы": []}
        size = 0
        for p in self.plan.files:
            ext = p.suffix.lower()
            groups["Модели" if ext in MODELS else "BLP" if ext == ".blp" else "Прочие файлы"].append(p)
            size += p.stat().st_size
        self.info.setText(
            f"Кандидаты на удаление · {len(self.plan.objects)} объектов · "
            f"{len(self.plan.files)} файлов · {size / 1048576:.2f} МБ"
        )
        for title, values in groups.items():
            table = QTableWidget(len(values), 2)
            table.setHorizontalHeaderLabels(["Объект или путь", "Размер"])
            table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
            for i, value in enumerate(values):
                file = isinstance(value, Path)
                item = QTableWidgetItem(asset_name(value, self.root) if file else " · ".join(value))
                item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Unchecked)
                item.setData(Qt.UserRole, value)
                table.setItem(i, 0, item)
                if file:
                    table.setItem(i, 1, QTableWidgetItem(f"{value.stat().st_size / 1024:.1f} КБ"))
            self.tabs.addTab(table, f"{title} ({len(values)})")

    def items(self):
        for i in range(self.tabs.count()):
            table = self.tabs.widget(i)
            for row in range(table.rowCount()):
                yield table.item(row, 0)

    def check(self, state):
        for item in self.items():
            item.setCheckState(Qt.Checked if state else Qt.Unchecked)

    def protect(self):
        names = []
        for item in self.items():
            if item.checkState() == Qt.Checked:
                value = item.data(Qt.UserRole)
                name = (
                    asset_name(value, self.root)
                    if isinstance(value, Path)
                    else "object:" + ":".join(value)
                )
                names.append((name,))
        if not names:
            QMessageBox.information(
                self, "Исключения", "Отметьте объекты или файлы для защиты от удаления."
            )
            return
        with self.db:
            self.db.executemany("INSERT OR IGNORE INTO cleanup_whitelist(path) VALUES (?)", names)
        self.changesApplied.emit()
        self.refresh()

    def unprotect(self):
        names = [row[0] for row in self.db.execute("SELECT path FROM cleanup_whitelist ORDER BY path")]
        if not names:
            QMessageBox.information(self, "Исключения", "В списке исключений пока нет записей.")
            return
        name, ok = QInputDialog.getItem(self, "Снять защиту", "Убрать из исключений", names, 0, False)
        if ok:
            with self.db:
                self.db.execute("DELETE FROM cleanup_whitelist WHERE path=?", (name,))
            self.changesApplied.emit()
            self.refresh()

    def report(self):
        if not self.plan:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Диагностика", "cleanup.txt", "Текст (*.txt)")
        if path:
            lines = [f"+ {k} ← {v}" for k, v in sorted(self.plan.reasons.items())]
            lines.extend("- " + item.text() for item in self.items())
            Path(path).write_text("\n".join(lines), encoding="utf8")

    def remove(self):
        if not self.plan:
            return
        selected = {item.data(Qt.UserRole) for item in self.items() if item.checkState() == Qt.Checked}
        if not selected:
            return
        try:
            # Other editor windows may have changed the map since the preview.
            current = analyze(self.db, self.root)
            files_left = set(current.files) - selected
            objects_left = set(current.objects) - selected
            plan = (
                analyze(self.db, self.root, files_left, objects_left)
                if files_left or objects_left
                else current
            )
            if not (plan.objects or plan.files):
                QMessageBox.information(
                    self, "Очистка", "Выбранные элементы нужны оставшимся объектам или файлам."
                )
                return
            # Session cleanup removes the entire .work directory on close.
            source = Path(self.session.map_path)
            trash = source.with_name(source.name + ".trash") / datetime.now().strftime(
                "%Y%m%d_%H%M%S_%f"
            )
            if (
                QMessageBox.question(
                    self,
                    "Очистка",
                    f"Удалить объектов: {len(plan.objects)}, "
                    f"файлов: {len(plan.files)}?\nРезервная копия: {trash}",
                )
                != QMessageBox.Yes
            ):
                return
            changes = apply(self.db, self.root, plan, trash)
            self.session.register_imports([], changes.removed)
            from ui.model_preview import invalidate_shared_assets

            invalidate_shared_assets(self.root)
            self.changesApplied.emit()
            with (trash / "cleanup.log").open("w", encoding="utf8") as log:
                for name in [*changes.removed, *plan.objects]:
                    print(name, file=log)
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка очистки", str(exc))
        self.refresh()
