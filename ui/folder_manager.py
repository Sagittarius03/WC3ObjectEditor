# folder_manager.py
"""Управление виртуальными папками (map_folder + map_object.folder_path)."""
from utils.i18n import tr
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QMenu, QDialog, QVBoxLayout, QHBoxLayout, QTreeWidget, QTreeWidgetItem,
    QPushButton, QLabel, QInputDialog, QMessageBox, QDialogButtonBox,
    QAbstractItemView, QListWidget, QListWidgetItem,
)
from core.object_db import ObjectDB, KIND_LABELS


class FolderManagerDialog(QDialog):
    def __init__(self, db: ObjectDB, kind: str, parent=None):
        super().__init__(parent)
        self.db = db; self.kind = kind
        self.setWindowTitle(f"Папки ({tr(KIND_LABELS.get(kind, kind))})")
        self.resize(880, 640)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("Папка")])
        self.tree.setAlternatingRowColors(True)
        self.tree.itemClicked.connect(self._on_select)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)

        self.objects_list = QListWidget()
        self.objects_list.setSelectionMode(QAbstractItemView.ExtendedSelection)

        self.new_btn = QPushButton("Создать...")
        self.rename_btn = QPushButton(tr("Переименовать..."))
        self.delete_btn = QPushButton(tr("Удалить"))
        self.move_btn = QPushButton("Переместить выбранные объекты...")

        self.info = QLabel("")

        row = QHBoxLayout()
        row.addWidget(self.new_btn); row.addWidget(self.rename_btn); row.addWidget(self.delete_btn)

        left = QVBoxLayout()
        left.addWidget(QLabel("Папки:")); left.addWidget(self.tree, 1); left.addLayout(row)

        right = QVBoxLayout()
        right.addWidget(QLabel("Объекты в выбранной папке:"))
        right.addWidget(self.objects_list, 1)
        right.addWidget(self.move_btn)

        body = QHBoxLayout(); body.addLayout(left, 1); body.addLayout(right, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(body, 1); layout.addWidget(self.info); layout.addWidget(buttons)

        self.new_btn.clicked.connect(self._create)
        self.rename_btn.clicked.connect(self._rename)
        self.delete_btn.clicked.connect(self._delete)
        self.move_btn.clicked.connect(self._move)

        self._selected = ""
        self._reload()

    def _reload(self):
        self.tree.clear()
        tree_data = self.db.list_folder_tree(self.kind)
        root = QTreeWidgetItem(["(корень — без папки)"])
        root.setData(0, Qt.UserRole, "")
        self.tree.addTopLevelItem(root)
        self._build(root, "", tree_data)
        root.setExpanded(True)
        self._on_select(root, 0)

    def _build(self, parent_item, prefix, tree_data):
        for child in tree_data.get(prefix, []):
            item = QTreeWidgetItem([child.split("/")[-1]])
            item.setData(0, Qt.UserRole, child)
            parent_item.addChild(item)
            self._build(item, child, tree_data)
            item.setExpanded(True)

    def _menu(self, pos):
        item = self.tree.itemAt(pos)
        if item is None:
            return
        self.tree.setCurrentItem(item)
        self._on_select(item, 0)
        menu = QMenu(self.tree)
        menu.addAction(tr("Новая папка…"), self._create)
        if self._selected:
            menu.addAction(tr("Переименовать или переместить…"), self._rename)
            menu.addAction(tr("Удалить…"), self._delete)
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _on_select(self, item, _col):
        self._selected = item.data(0, Qt.UserRole) or ""
        self._reload_objects()

    def _reload_objects(self):
        self.objects_list.clear()
        if self._selected:
            rows = self.db._db.execute(
                "SELECT object_id, is_custom FROM map_object "
                "WHERE kind=? AND folder_path=?", (self.kind, self._selected)).fetchall()
        else:
            rows = self.db._db.execute(
                "SELECT object_id, is_custom FROM map_object "
                "WHERE kind=? AND (folder_path IS NULL OR folder_path='')",
                (self.kind,)).fetchall()
        for oid, is_custom in rows:
            label = oid + (" (изм.)" if not is_custom else "")
            it = QListWidgetItem(label); it.setData(Qt.UserRole, oid)
            self.objects_list.addItem(it)
        self.info.setText(f"Папка: {self._selected or '(корень)'} — {len(rows)} объектов")

    def _create(self):
        text, ok = QInputDialog.getText(
            self, "Новая папка", "Путь (например: Авалон/Пехота):",
            text=(self._selected + "/" if self._selected else ""))
        if not ok or not text.strip(): return
        if self.db.create_folder(self.kind, text.strip()):
            self._reload()
        else:
            QMessageBox.warning(self, tr("Ошибка"), "Не удалось создать папку")

    def _rename(self):
        if not self._selected: return
        new_path, ok = QInputDialog.getText(
            self, tr("Переименовать"), "Новый путь:", text=self._selected)
        if not ok or not new_path.strip() or new_path == self._selected: return
        try:
            n = self.db.rename_folder(self.kind, self._selected, new_path.strip())
        except Exception as e:
            QMessageBox.critical(self, tr("Ошибка"), str(e)); return
        self.info.setText(f"Обновлено объектов: {n}")
        self._reload()

    def _delete(self):
        if not self._selected: return
        if QMessageBox.question(
            self, tr("Удалить"),
            f"Удалить '{self._selected}'?\nОбъекты вернутся в корень."
        ) != QMessageBox.Yes:
            return
        try:
            self.db.delete_folder(self.kind, self._selected)
        except Exception as e:
            QMessageBox.critical(self, tr("Ошибка"), str(e)); return
        self._reload()

    def _move(self):
        selected = [it.data(Qt.UserRole) for it in self.objects_list.selectedItems()]
        if not selected:
            QMessageBox.information(self, "Перемещение", "Не выбрано ни одного объекта.")
            return
        target, ok = QInputDialog.getText(
            self, "Переместить в", "Целевая папка (пусто = корень):",
            text=self._selected)
        if not ok: return
        target = target.strip() or None
        try:
            for oid in selected:
                self.db.set_folder(self.kind, oid, target)
        except Exception as e:
            QMessageBox.critical(self, tr("Ошибка"), str(e)); return
        self._reload()