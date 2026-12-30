"""Options for exporting an optimized Warcraft III map release."""
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget,
)

from ui.map_info_editor import MapInfoEditor
from utils.i18n import tr


class MapReleaseDialog(MapInfoEditor):
    def __init__(self, db, parent=None, *, session):
        super().__init__(db, parent, session=session)
        self.setWindowTitle(tr("Релиз карты"))
        self.resize(900, 720)
        self.apply_button.setText(tr("Сохранить релизную копию"))

        self.optimize_map = QCheckBox(tr("Компактировать MPQ и убрать пустое место"))
        self.optimize_map.setChecked(False)
        self.optimize_map.setToolTip(tr(
            "Автоматически подбирает таблицу MPQ и уплотняет архив, не меняя содержимое файлов."))
        self.mpq_sector_size = QComboBox()
        self.mpq_sector_size.addItem(tr("Авто (минимальный размер)"), "auto")
        for label, size in (("512 байт", 512), ("1 КБ", 1024), ("2 КБ", 2048),
                            ("4 КБ", 4096), ("8 КБ", 8192), ("16 КБ", 16384),
                            ("32 КБ", 32768), ("64 КБ", 65536)):
            self.mpq_sector_size.addItem(tr(label), size)
        self.mpq_sector_size.setCurrentIndex(self.mpq_sector_size.findData("auto"))
        self.mpq_sector_size.setToolTip(tr(
            "Авто проверяет размеры сектора 1–32 КБ и выбирает вариант с наименьшим объёмом данных."))
        self.mpq_sector_size.setEnabled(self.optimize_map.isChecked())
        self.optimize_map.toggled.connect(self.mpq_sector_size.setEnabled)
        self.add_attributes = QCheckBox(tr("Добавить контрольные суммы MPQ (attributes)"))
        self.add_attributes.setChecked(False)
        self.add_attributes.setToolTip(tr(
            "Записывает CRC32 файлов карты в служебный файл attributes для проверки целостности."))
        self.optimize_scripts = QCheckBox(tr("Сжать пробелы и удалить комментарии JASS"))
        self.optimize_scripts.setChecked(False)
        self.optimize_scripts.setToolTip(tr(
            "Сокращает форматирование JASS, удаляет комментарии и подставляет строки WTS, "
            "используемые в скриптах. Имена функций не меняются."))
        self.optimize_other_scripts = QCheckBox(
            tr("Оптимизировать дополнительные скрипты (.ai, .pld)"))
        self.optimize_other_scripts.setToolTip(tr(
            "Сокращает пробелы и комментарии в AI-скриптах и скриптах предзагрузки. "
            "Состав и порядок JASS-токенов сохраняются."))
        self.compress_names = QCheckBox(tr("Сжимать имена JASS-функций и переменных"))
        self.compress_names.setToolTip(tr(
            "Переименовывает только статически объявленные функции, глобальные переменные, "
            "параметры и локальные переменные карты. При //! или динамических ссылках "
            "соответствующие имена остаются без изменений."))
        self.cleanup = QCheckBox(tr("Очистка мусора — удалить неиспользуемые файлы"))
        self.cleanup.setToolTip(tr(
            "Сохраняет файлы, нужные оставшимся объектам карты. Проверьте пути, которые скрипты собирают по частям."))
        self.cleanup_objects = QCheckBox(tr("Удалить неиспользуемые объекты карты"))
        self.cleanup_objects.setToolTip(tr(
            "Только в релизной копии. Скрипты могут вычислять ID во время игры. "
            "Перед удалением проверьте список объектов в меню «Очистка мусора» и добавьте нужные в исключения."))
        self.clean_blp = QCheckBox(tr("Очистить лишние нули в JPEG BLP"))
        self.clean_blp.setToolTip(tr(
            "Удаляет только завершающие нули общего JPEG-заголовка BLP1. "
            "Каждый mip-уровень сверяется декодированием; неподтверждённые файлы пропускаются."))
        self.remove_editor_suffixes = QCheckBox(
            tr("Удалить суффиксы редактора из объектов"))
        self.remove_editor_suffixes.setToolTip(tr(
            "Удаляет поля EditorSuffix из файлов модификаций объектов. "
            "Остальные поля проверяются на точное сохранение."))
        self.clean_slk = QCheckBox(tr("Удалить пустые ячейки из SLK"))
        self.clean_slk.setToolTip(tr(
            "Удаляет только SYLK-записи ячеек с явным пустым значением. "
            "Числовые нули, дефисы, формулы и неизвестные записи сохраняются."))
        self.inline_constants = QCheckBox(tr("Встраивать простые JASS-константы"))
        self.inline_constants.setToolTip(tr(
            "Встраивает числовые, логические и строковые global constant значения. "
            "Удаляет объявление только при защите данных редактора; иначе сохраняет его для триггеров и проверяет токены."))
        self.rawcodes_to_numbers = QCheckBox(tr("Преобразовывать равкоды в числа"))
        self.rawcodes_to_numbers.setToolTip(tr(
            "Преобразует только четырёхсимвольные ASCII rawcode в допустимом положительном "
            "диапазоне integer. Остальные и директивы //! не меняются."))
        self.protect_editor_data = QCheckBox(
            tr("Защитить карту от открытия в редакторе"))
        self.protect_editor_data.setToolTip(tr(
            "Убирает исходники GUI-триггеров, внутреннюю БД и список файлов. "
            "Для классической карты с CreateAllUnits убирает редакторскую расстановку юнитов и предметов."))
        self._standalone_remove_db = False
        self.remove_map_db = QCheckBox(tr("Удалить БД карты"))
        self.remove_map_db.setToolTip(tr(
            "Удаляет war3map.db из релизной копии. Данные игры и исходная карта сохраняются. "
            "Полная защита от открытия в редакторе уже включает этот шаг."))
        self.protect_editor_data.toggled.connect(self._sync_database_option)
        self.protect_scripts_and_names = QCheckBox(
            tr("Сократить JASS и убрать список файлов карты"))
        self.protect_scripts_and_names.setToolTip(tr(
            "Уплотняет JASS и убирает служебный (listfile) из карты. "
            "Игра продолжит находить модели, иконки и текстуры по прежним путям."))
        self.pack_mix = QCheckBox(tr("Вынести модели, текстуры и звук в MIX"))
        self.pack_mix.setToolTip(tr(
            "Загрузочный экран, скрипты и данные карты остаются в карте. "
            "Для загрузки этих ресурсов нужна поддержка MIX в используемом загрузчике."))

        optimize_tab = QWidget()
        optimize_layout = QVBoxLayout(optimize_tab)
        optimize_layout.addWidget(QLabel(tr(
            "По умолчанию создаётся обычная копия карты. Оптимизация, протект и MIX отключены.\n"
            "Обработка выполняется внутри редактора и не открывает сторонние окна.")))
        optimize_layout.addWidget(self.optimize_map)
        sector_row = QHBoxLayout()
        sector_row.addWidget(QLabel(tr("Размер сектора MPQ:")))
        sector_row.addWidget(self.mpq_sector_size)
        sector_row.addStretch(1)
        optimize_layout.addLayout(sector_row)
        optimize_layout.addWidget(self.add_attributes)
        optimize_layout.addWidget(self.optimize_scripts)
        optimize_layout.addWidget(self.optimize_other_scripts)
        optimize_layout.addWidget(self.compress_names)
        optimize_layout.addWidget(self.clean_blp)
        optimize_layout.addWidget(self.cleanup)
        optimize_layout.addWidget(self.cleanup_objects)
        optimize_layout.addWidget(self.remove_editor_suffixes)
        optimize_layout.addWidget(self.clean_slk)
        optimize_layout.addWidget(self.inline_constants)
        optimize_layout.addWidget(self.rawcodes_to_numbers)
        optimize_layout.addStretch(1)

        package_tab = QWidget()
        package_layout = QVBoxLayout(package_tab)
        package_layout.addWidget(QLabel(tr("Защита релизной копии")))
        package_layout.addWidget(self.protect_editor_data)
        package_layout.addWidget(self.remove_map_db)
        package_layout.addWidget(self.protect_scripts_and_names)
        package_layout.addWidget(QLabel(tr(
            "Защита затрагивает только копию. Исходная карта остаётся без изменений.")))
        package_layout.addSpacing(12)
        package_layout.addWidget(QLabel(tr("Упаковка ресурсов")))
        package_layout.addWidget(self.pack_mix)
        mix_hint = QLabel(tr(
            "MIX хранится рядом с картой и содержит вынесенные пользовательские ресурсы. "
            "Для чтения ресурсов загрузчик должен поддерживать этот MIX."))
        mix_hint.setWordWrap(True)
        package_layout.addWidget(mix_hint)
        package_layout.addStretch(1)

        self.main_tabs.insertTab(0, optimize_tab, tr("Оптимизация"))
        self.main_tabs.insertTab(1, package_tab, tr("Защита и упаковка"))
        from ui.resource_options import ResourcePanel
        self.resources = ResourcePanel(session.extracted_dir)
        self.main_tabs.insertTab(1, self._wrap_scroll(self.resources), tr("Модели и текстуры"))
        self.main_tabs.setCurrentIndex(0)

    def _sync_database_option(self, protected):
        if protected:
            self._standalone_remove_db = self.remove_map_db.isChecked()
        self.remove_map_db.setChecked(protected or self._standalone_remove_db)
        self.remove_map_db.setEnabled(not protected)

    def _apply(self, updates, loading, preview):
        info = {key: value for key, value in updates.items()
                if value != self._initial_values[key]}
        if loading or self._delete_loading_assets or (self.loading_background.currentData() == "none"
                                                      and "loading_screen_path" in info):
            for key in ("loading_screen_background", "loading_screen_path"):
                if key in updates:
                    info[key] = updates[key]
        if self._delete_loading_assets:
            for key in ("loading_screen_title", "loading_screen_subtitle", "loading_screen_text"):
                info[key] = updates.get(key) or None
        self._options = {
            "info": info,
            "resources": self.resources.options(),
            "delete_loading_assets": self._delete_loading_assets,
            **loading,
            "lobby_preview": preview,
            "mpq_sector_size": self.mpq_sector_size.currentData(),
            **{key: getattr(self, key).isChecked() for key in (
                "optimize_map", "add_attributes", "optimize_scripts",
                "optimize_other_scripts", "compress_names", "clean_blp", "cleanup", "cleanup_objects",
                "remove_editor_suffixes", "clean_slk", "inline_constants",
                "rawcodes_to_numbers", "protect_editor_data", "remove_map_db",
                "protect_scripts_and_names", "pack_mix",
            )},
        }

    def options(self):
        return self._options
