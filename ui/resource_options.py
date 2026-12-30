"""One resource settings panel for importing models and building a map."""
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
    QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QSpinBox,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from core.resource_optimizer import ResourceOptimizer, ResourceOptions
from utils.i18n import tr


class _Signals(QObject):
    finished = Signal(object, object)


class _Analysis(QRunnable):
    def __init__(self, root, options):
        super().__init__()
        self.root = root
        self.options = options
        self.signals = _Signals()

    def run(self):
        try:
            from core.map_split import _screen_assets
            files = {p.relative_to(self.root).as_posix().replace("/", "\\").casefold(): (p, p.name)
                     for p in self.root.rglob("*") if p.is_file()}
            protected = _screen_assets(files) if "war3map.w3i" in files else ()
            result = ResourceOptimizer(self.options, protected_paths=protected)
            result.run(self.root, analyze=True)
        except Exception as exc:
            self.signals.finished.emit(None, exc)
        else:
            self.signals.finished.emit(result, None)


class ResourcePanel(QWidget):
    def __init__(self, root=None):
        super().__init__()
        self.root = root
        self._job = None
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("Профиль")))
        self.profile = QComboBox()
        self.profile.addItems([tr("Без оптимизации"), tr("Без потери качества"),
                               tr("Сбалансированный"), tr("Производительность"),
                               tr("Максимальное сжатие"), tr("Пользовательский")])
        row.addWidget(self.profile, 1)
        self.analyze = QPushButton(tr("Анализировать…"))
        row.addWidget(self.analyze)
        if root is not None:
            self.analyze.clicked.connect(self.start_analysis)
        layout.addLayout(row)
        columns = QHBoxLayout()
        self.models = QGroupBox(tr("Оптимизировать модели MDX"))
        self.models.setCheckable(True)
        form = QFormLayout(self.models)
        form.addRow(QLabel(tr("Удалять неиспользуемые вершины")))
        self.weld = QCheckBox(tr("Объединять точные дубли вершин"))
        self.degenerate = QCheckBox(tr("Удалять вырожденные треугольники"))
        form.addRow(self.weld)
        form.addRow(self.degenerate)
        self.reduction = QSpinBox()
        self.reduction.setRange(0, 75)
        self.reduction.setSuffix(" %")
        self.reduction.setSpecialValueText(tr("Выкл."))
        self.reduction.setToolTip(tr("Упрощает почти плоские участки. Процент задаёт верхнюю границу."))
        form.addRow(tr("Упрощение сетки до"), self.reduction)
        self.threshold = QSpinBox()
        self.threshold.setRange(0, 1000000)
        self.threshold.setSingleStep(500)
        form.addRow(tr("Порог, треугольников"), self.threshold)
        self.reduction.valueChanged.connect(lambda n: self.threshold.setEnabled(n > 0))
        columns.addWidget(self.models)

        self.textures = QGroupBox(tr("Оптимизировать текстуры BLP1"))
        self.textures.setCheckable(True)
        form = QFormLayout(self.textures)
        self.limit = QComboBox()
        self.limit.addItem(tr("Без ограничения"), 0)
        for size in (2048, 1024, 512, 256, 128, 64):
            self.limit.addItem(str(size), size)
        form.addRow(tr("Длинная сторона, пикс."), self.limit)
        self.quality = QSpinBox()
        self.quality.setRange(0, 100)
        self.quality.setSpecialValueText(tr("Без пересжатия"))
        form.addRow(tr("Качество JPEG"), self.quality)
        note = QLabel(tr("Сохраняются готовые mip-уровни. JPEG пересжимается только для непрозрачных текстур."))
        note.setWordWrap(True)
        form.addRow(note)
        columns.addWidget(self.textures)
        layout.addLayout(columns)
        self.duplicates = QCheckBox(tr("Найти дубликаты MDX и BLP") if root is not None
                                    else tr("Объединять идентичные BLP в одной папке"))
        self.report = QCheckBox(tr("Сохранить отчёт JSON рядом с результатом"))
        layout.addWidget(self.duplicates)
        layout.addWidget(self.report)
        self.exclusions = QLineEdit()
        self.exclusions.setPlaceholderText(r"Hero*.mdx; *Portrait.mdx; Textures\Fire*.blp")
        filters = QFormLayout()
        filters.addRow(tr("Исключения через «;»"), self.exclusions)
        layout.addLayout(filters)
        hint = QLabel(tr("Иконки, интерфейс, ландшафт и файлы экрана загрузки защищены. "
                         "Повреждённые и неподдерживаемые ресурсы сохраняются без изменений."))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addStretch()
        self._setting = False
        self.profile.currentIndexChanged.connect(self._preset)
        for box in (self.models, self.textures, self.weld, self.degenerate, self.duplicates, self.report):
            box.toggled.connect(self._custom)
        for control in (self.reduction, self.threshold, self.quality):
            control.valueChanged.connect(self._custom)
        self.limit.currentIndexChanged.connect(self._custom)
        self._preset(0)

    def _custom(self, *_):
        if not self._setting:
            self.profile.setCurrentIndex(5)

    def _preset(self, i):
        if i == 5:
            return
        self._setting = True
        self.models.setChecked(i > 0)
        self.weld.setChecked(True)
        self.degenerate.setChecked(True)
        self.reduction.setValue((0, 0, 0, 25, 50)[i])
        self.threshold.setValue(2000)
        self.threshold.setEnabled(i >= 3)
        self.textures.setChecked(i >= 2)
        self.limit.setCurrentIndex(self.limit.findData(256 if i == 4 else 512))
        self.quality.setValue((0, 0, 85, 85, 75)[i])
        self.report.setChecked(i > 0)
        self.duplicates.setChecked(self.root is not None and i > 0)
        self._setting = False

    def options(self):
        return ResourceOptions(models=self.models.isChecked(), weld=self.weld.isChecked(),
                               degenerate=self.degenerate.isChecked(), reduction=self.reduction.value(),
                               threshold=self.threshold.value(), textures=self.textures.isChecked(),
                               limit=self.limit.currentData(), quality=self.quality.value(),
                               duplicates=self.duplicates.isChecked(), report=self.report.isChecked(),
                               exclusions=self.exclusions.text())

    def start_analysis(self):
        from dataclasses import replace
        self._job = _Analysis(Path(self.root), replace(self.options(), report=True))
        self._job.signals.finished.connect(self.show_analysis)
        self.analyze.setText(tr("Анализ…"))
        self.analyze.setEnabled(False)
        QThreadPool.globalInstance().start(self._job)

    def show_analysis(self, optimizer, error=None):
        self._job = None
        self.analyze.setEnabled(True)
        self.analyze.setText(tr("Анализировать…"))
        if error:
            QMessageBox.warning(self, tr("Ошибка"), str(error))
            return
        dialog = QDialog(self)
        dialog.resize(1000, 610)
        dialog.setWindowTitle(tr("Анализ ресурсов"))
        layout = QVBoxLayout(dialog)
        summary = QLabel(optimizer.summary())
        summary.setWordWrap(True)
        layout.addWidget(summary)
        rows = [(n, r) for n, r in enumerate(optimizer.records) if not r.get("excluded")]
        headers = [tr("Файл"), tr("Было, байт"), tr("Стало, байт"), tr("Экономия"),
                   tr("Треугольники"), "Geoset"]
        placements = any("placements" in r for _, r in rows)
        if placements:
            headers.extend([tr("На карте"), tr("Пик 16×16"), tr("Треуг. в пике")])
            hint = QLabel(tr("Учитываются прямые ссылки в расстановке. Пик показывает максимум "
                             "на участке 16 × 16 клеток. Объекты из скриптов не учитываются."))
            hint.setWordWrap(True)
            layout.addWidget(hint)
        table = QTableWidget(len(rows), len(headers) + 1)
        table.setHorizontalHeaderLabels(headers + [tr("Примечание")])
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.verticalHeader().hide()
        for i, (serial, r) in enumerate(rows):
            note = r.get("skipped") or r.get("duplicate_of", "")
            if r.get("limit_skipped"):
                note = tr("Нет подходящего mip-уровня. Оставлен оригинал.")
            if "duplicate_of" in r:
                note = tr("Дубль") + " · " + note
            values = [r["path"], r["before"], r["after"], r["before"] - r["after"],
                      r.get("triangles", ""), r.get("geosets", "")]
            if placements:
                values.extend(r.get(k, "") for k in ("placements", "peak_16x16", "peak_triangles"))
            for j, value in enumerate([*values, note]):
                item = QTableWidgetItem()
                item.setData(Qt.DisplayRole, value)
                if not j:
                    item.setData(Qt.UserRole, serial)
                item.setToolTip(str(value))
                table.setItem(i, j, item)
        table.setColumnWidth(0, 310)
        table.horizontalHeader().setStretchLastSection(True)
        table.setSortingEnabled(True)
        table.sortItems(3, Qt.DescendingOrder)
        layout.addWidget(table)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        compare = buttons.addButton(tr("До и после…"), QDialogButtonBox.ActionRole)
        exclude = buttons.addButton(tr("В исключения"), QDialogButtonBox.ActionRole)
        buttons.rejected.connect(dialog.reject)

        def update_actions():
            selected = table.selectionModel().selectedRows()
            exclude.setEnabled(bool(selected))
            compare.setEnabled(len(selected) == 1 and table.item(selected[0].row(), 3).data(Qt.DisplayRole) > 0)

        def preview():
            if compare.isEnabled():
                selected = table.selectionModel().selectedRows()[0]
                try:
                    self._compare(dialog, optimizer, selected.data(Qt.UserRole))
                except Exception as exc:
                    QMessageBox.warning(dialog, tr("Предпросмотр"), str(exc))

        table.itemSelectionChanged.connect(update_actions)
        table.itemDoubleClicked.connect(lambda _: preview())
        compare.clicked.connect(preview)
        update_actions()

        def add_exclusions():
            paths = [index.data() for index in table.selectionModel().selectedRows()]
            if paths:
                masks = [s.strip() for s in self.exclusions.text().split(";") if s.strip()]
                self.exclusions.setText("; ".join(dict.fromkeys(masks + paths)))
                dialog.accept()

        exclude.clicked.connect(add_exclusions)
        layout.addWidget(buttons)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()
            if optimizer.preview:
                optimizer.preview.cleanup()

    def _compare(self, parent, optimizer, serial):
        from PySide6.QtGui import QImage, QPixmap
        from utils.blp import _decode_blp1
        from utils.settings import AppSettings
        from ui.model_preview import ModelPreview

        record = optimizer.records[serial]
        name = record["path"]
        if optimizer.preview:
            root = Path(optimizer.preview.name) / "preview"
            before = (root.parent / str(serial)).read_bytes()
        else:
            root = Path(self.root).resolve()
            path = (root / name).resolve()
            if not path.is_relative_to(root):
                raise ValueError(name)
            before = path.read_bytes()
        after = ResourceOptimizer(optimizer.options).process(name, before)
        dialog = QDialog(parent)
        dialog.setWindowTitle(name)
        dialog.resize(1120, 640)
        layout = QHBoxLayout(dialog)
        for title, data in ((tr("До"), before), (tr("После"), after)):
            column = QVBoxLayout()
            layout.addLayout(column, 1)
            label = QLabel(f"{title} · {len(data):,} Б")
            column.addWidget(label)
            if name.lower().endswith(".mdx"):
                view = ModelPreview(root, AppSettings().discovered_game_mpqs(), dialog)
                column.addWidget(view, 1)
                dialog.finished.connect(view.clear)
                view.load(name, model_data=data, source=((root / name).parent, root, None))
            else:
                img = _decode_blp1(data, 0, model_texture=True)
                label.setText(f"{label.text()} · {img.width} × {img.height}")
                qimage = QImage(img.rgba, img.width, img.height, img.width * 4, QImage.Format_RGBA8888)
                canvas = QLabel()
                canvas.setAlignment(Qt.AlignCenter)
                canvas.setPixmap(QPixmap.fromImage(qimage).scaled(500, 500, Qt.KeepAspectRatio,
                                                                  Qt.SmoothTransformation))
                column.addWidget(canvas, 1)
        dialog.exec()
        dialog.deleteLater()
