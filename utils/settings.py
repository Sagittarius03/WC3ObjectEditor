# settings.py
"""Настройки программы (QSettings) + диалог настроек."""
from utils.i18n import tr
import os
import shutil
import sys
from pathlib import Path

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QFormLayout, QHBoxLayout, QLineEdit, QPushButton,
    QFileDialog, QCheckBox, QComboBox, QLabel, QDialogButtonBox, QSpinBox,
    QMessageBox,
)

from utils.spellcheck import get_default_checker


class AppSettings:
    def __init__(self):
        self.qs = QSettings("wc3tools", "map_editor")

    def get(self, key, default=None, type_=None):
        return self.qs.value(key, default, type=type_)

    def set(self, key, value):
        self.qs.setValue(key, value)

    def sync(self):
        self.qs.sync()

    def wc3_install_path(self) -> str:
        return self.get("wc3_install_path", "", type_=str) or ""

    def confirm_workdir_reuse(self) -> bool:
        return self.get("confirm_workdir_reuse", True, type_=bool)

    def autosave_enabled(self) -> bool:
        return self.get("autosave_enabled", False, type_=bool)

    def terrain_preload_enabled(self) -> bool:
        return self.get("terrain_preload_enabled", True, type_=bool)

    def autosave_interval_minutes(self) -> int:
        return max(1, self.get("autosave_interval_minutes", 5, type_=int))

    @staticmethod
    def _jasshelper_dir() -> Path | None:
        candidate = Path(__file__).resolve().parent.parent / "assets" / "toolchain" / "jasshelper"
        return candidate if (candidate / "clijasshelper.exe").is_file() else None

    def _uses_pjass_as_compiler(self) -> bool:
        configured = self.get("trigger_compiler_jass", "", type_=str) or ""
        return Path(configured).stem.lower().startswith("pjass")

    def trigger_compiler_path(self, language: str) -> str:
        if language == "jass" and (helper := self._jasshelper_dir()):
            return str(helper / "clijasshelper.exe")
        configured = self.get(f"trigger_compiler_{language}", "", type_=str) or ""
        if language != "jass":
            return configured
        if configured and not self._uses_pjass_as_compiler():
            return configured
        if configured:
            sibling = Path(configured).with_name("clijasshelper.exe")
            if sibling.is_file():
                return str(sibling)
        helper = self._jasshelper_dir()
        return str(helper / "clijasshelper.exe") if helper else ""

    def trigger_compiler_args(self, language: str) -> str:
        default = ('--scriptonly "{common}" "{blizzard}" "{input}" "{output}"'
                   if language == "jass" else '"{input}" "{output}"')
        if language == "jass" and (self._jasshelper_dir() or self._uses_pjass_as_compiler()):
            return default
        return self.get(f"trigger_compiler_args_{language}", default, type_=str) or default

    def trigger_script_path(self, name: str) -> str:
        helper = self._jasshelper_dir()
        if helper and (helper / f"{name}.j").is_file():
            return str(helper / f"{name}.j")
        configured = self.get(f"trigger_script_{name}", "", type_=str) or ""
        if configured and Path(configured).is_file():
            return configured
        root = Path(__file__).resolve().parent.parent
        for archive in ("war3patch.mpq", "war3x.mpq", "war3.mpq"):
            candidate = root / "Work" / archive / "Scripts" / f"{name}.j"
            if candidate.is_file():
                return str(candidate)
        helper = self._jasshelper_dir()
        if helper and (helper / f"{name}.j").is_file():
            return str(helper / f"{name}.j")
        return configured

    def trigger_data(self, work_dir: Path) -> bytes:
        from tempfile import TemporaryDirectory
        from core.mpq import MPQ

        root = Path(__file__).resolve().parent.parent
        for archive in ("war3patch.mpq", "war3x.mpq", "war3.mpq"):
            candidate = root / "Work" / archive / "UI" / "TriggerData.txt"
            if candidate.is_file():
                return candidate.read_bytes()
        archives = {Path(path).name.lower(): path for path in self.discovered_game_mpqs()}
        if not archives:
            game = Path(r"D:\Games\Warcraft III")
            archives = {name: game / name for name in ("war3patch.mpq", "war3x.mpq", "war3.mpq")
                        if (game / name).is_file()}
        with TemporaryDirectory(prefix="wc3_triggers_", dir=work_dir) as temp:
            for name in ("war3patch.mpq", "war3x.mpq", "war3.mpq"):
                if name not in archives:
                    continue
                try:
                    with MPQ(archives[name]) as mpq:
                        path = mpq._extract_file_robust(r"UI\TriggerData.txt", Path(temp), verbose=False)
                    if path:
                        return path.read_bytes()
                except OSError:
                    continue
        return b""

    def trigger_catalogue(self, work_dir: Path):
        from core.mpq import open_mpyq_archive
        from core.trigger_blocks import Catalogue, decode

        data = self.trigger_data(work_dir)
        root = Path(__file__).resolve().parent.parent
        game = Path(self.wc3_install_path() or r"D:\Games\Warcraft III")
        configured = self.get("trigger/newgen", "", type_=str)
        paths = [root, root.parent, game, game.parent,
                 root.parent / "Jass New Gen Pack Rebuild",
                 Path(root.anchor) / "Warcraft 3 EditorTools" / "Jass New Gen Pack Rebuild"]
        if configured:
            paths.insert(0, Path(configured))
        labels, words = b"", b""
        for archive in ("war3patch.mpq", "war3xlocal.mpq", "war3x.mpq", "war3.mpq"):
            path = game / archive
            if not path.is_file():
                continue
            try:
                with open_mpyq_archive(path) as mpq:
                    labels = labels or mpq.read_file(r"UI\TriggerStrings.txt") or b""
                    words = words or mpq.read_file(r"UI\WorldEditStrings.txt") or b""
            except (OSError, ValueError, NotImplementedError, RuntimeError):
                continue
            if labels and words:
                break
        for path in paths:
            addon = path / "umswe" / "TriggerDataAddon.txt"
            if addon.is_file():
                data = (decode(data) + "\n" + decode(addon.read_bytes())).encode()
                extra = addon.with_name("TriggerStringsAddon.txt")
                if extra.is_file():
                    labels = (decode(labels) + "\n" + decode(extra.read_bytes())).encode()
                break
        catalogue = Catalogue(data, labels, words)
        # Extended natives use a standard CustomScriptCode node in WTG. This
        # keeps the map readable in editors without the UjAPI block extension.
        import re
        common = Path(self.trigger_script_path("common"))
        if common.is_file():
            stock = set(re.findall(r"\bnative\s+(\w+)", decode(common.read_bytes())))
            for folder in (game / "IrinaBot" / "UjApi", game / "UjApi", game, work_dir.parent):
                archive = folder / "UjAPIFiles" / "UjAPI.mpq"
                if not archive.is_file():
                    continue
                try:
                    with open_mpyq_archive(archive) as mpq:
                        content = mpq.read_file(r"Scripts\common.j")
                    if not content:
                        continue
                    catalogue.ujapi_common = content
                    for name, args in re.findall(r"(?m)^\s*(?:constant\s+)?native\s+(\w+)\s+takes\s+([^\n]*?)\s+returns\b",
                                                 decode(content)):
                        if name not in stock and (2, name) not in catalogue.defs:
                            catalogue.ujapi[name] = [a.split()[-1] for a in args.split(",")
                                                     if a.strip() and a.strip() != "nothing"]
                    break
                except (OSError, ValueError, NotImplementedError, RuntimeError):
                    continue
        return data, catalogue

    def default_import_strategy(self) -> str:
        return self.get("import_strategy_default", "rename", type_=str) or "rename"

    def discovered_game_mpqs(self) -> list[str]:
        base = (self.wc3_install_path() or "").strip()
        if not base:
            return []
        root = Path(base)
        names = {"war3.mpq", "war3x.mpq", "war3patch.mpq",
                 "war3xlocal.mpq", "war3local.mpq"}
        found: list[str] = []
        for name in sorted(names):
            for candidate in (root / name, root / name.lower()):
                if candidate.exists() and str(candidate) not in found:
                    found.append(str(candidate))
        if not found:
            for candidate in sorted(root.rglob("*.mpq")):
                lower = candidate.name.lower()
                if lower in {"war3.mpq", "war3x.mpq", "war3patch.mpq",
                             "war3xlocal.mpq", "war3local.mpq"}:
                    found.append(str(candidate.resolve()))
        return found

    def wc3_executable(self) -> str:
        configured = self.get("wc3_executable", "", type_=str) or ""
        install = self.wc3_install_path()
        if configured and Path(configured).is_file():
            path = Path(configured)
            classic = path.with_name("war3.exe")
            if path.name.lower() in {"warcraft iii.exe", "frozen throne.exe"} and classic.is_file():
                return str(classic)
            return configured
        roots = [Path(install)] if install else []
        if not roots and sys.platform.startswith("linux"):
            prefix = Path(os.environ.get("WINEPREFIX", str(Path.home() / ".wine")))
            roots.extend((
                prefix / "drive_c" / "Program Files (x86)" / "Warcraft III",
                prefix / "drive_c" / "Program Files" / "Warcraft III",
            ))
        if not roots and not sys.platform.startswith("linux"):
            roots.append(Path(r"D:\Games\Warcraft III"))
        for root in roots:
            for rel in ("war3.exe", "x86_64/Warcraft III.exe",
                        "_retail_/x86_64/Warcraft III.exe", "Warcraft III.exe"):
                candidate = root / rel
                if candidate.is_file():
                    return str(candidate)
        return ""

    def wine_executable(self) -> str:
        configured = (self.get("wine_executable", "", type_=str) or "").strip()
        if configured:
            if Path(configured).is_file():
                return configured
            located = shutil.which(configured)
            if located:
                return located
        return shutil.which("wine") or shutil.which("wine64") or ""

    def mpq_status_text(self) -> str:
        found = self.discovered_game_mpqs()
        if not found:
            return tr("MPQ игры: не найдено (war3.mpq / war3x.mpq / war3patch.mpq)")
        names = ", ".join(Path(p).name for p in found)
        return tr("MPQ игры: найдено ({names}) — применяется", names=names)


class SettingsDialog(QDialog):
    def __init__(self, settings: AppSettings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle(tr("Настройки"))
        self.resize(820, 780)

        self.language_combo = QComboBox()
        self.language_combo.addItem("Русский", "ru")
        self.language_combo.addItem("English", "en")
        saved_language = settings.get("ui_language", "ru", type_=str)
        self.language_combo.setCurrentIndex(max(0, self.language_combo.findData(saved_language)))

        self.wc3_path_edit = QLineEdit(settings.wc3_install_path())
        self.wc3_path_edit.setPlaceholderText(
            tr("Папка с Warcraft III.exe (для иконок/моделей игры)"))
        self.wc3_btn = QPushButton(tr("Выбрать..."))
        self.wc3_btn.clicked.connect(self._pick_wc3)
        self.wc3_exe_edit = QLineEdit(settings.wc3_executable())
        self.wc3_exe_edit.setPlaceholderText(tr("Автоопределение в папке WC3 или путь к exe"))
        self.wc3_exe_btn = QPushButton(tr("Выбрать..."))
        self.wc3_exe_btn.clicked.connect(lambda: self._pick_file(self.wc3_exe_edit, "Warcraft III.exe"))
        self.wine_edit = QLineEdit(settings.wine_executable())
        self.wine_edit.setPlaceholderText(tr("Автоопределение wine или путь к wine"))
        self.wine_btn = QPushButton(tr("Выбрать..."))
        self.wine_btn.clicked.connect(lambda: self._pick_file(self.wine_edit, "Wine"))

        self.confirm_check = QCheckBox(
            tr("Спрашивать при открытии карты, если уже есть рабочая копия"))
        self.confirm_check.setChecked(settings.confirm_workdir_reuse())

        self.autosave_check = QCheckBox(tr("Автоматически сохранять изменённую карту"))
        self.autosave_check.setChecked(settings.autosave_enabled())

        self.terrain_preload_check = QCheckBox(
            tr("Предзагружать ландшафт карты в фоне при открытии карты"))
        self.terrain_preload_check.setChecked(settings.terrain_preload_enabled())
        self.autosave_interval = QSpinBox()
        self.autosave_interval.setRange(1, 240)
        self.autosave_interval.setSuffix(tr(" мин"))
        self.autosave_interval.setValue(settings.autosave_interval_minutes())
        self.compiler_edits = {}
        self.script_edits = {}

        self.strategy_combo = QComboBox()
        self.strategy_combo.addItem(tr("Rename (сохранить оба)"), "rename")
        self.strategy_combo.addItem(tr("Merge-new (только новые поля)"),
                                    "overwrite_fields")
        self.strategy_combo.addItem("Full replace", "full_replace")
        self.strategy_combo.addItem(tr("Skip (пропустить)"), "skip")
        default = settings.default_import_strategy()
        idx = self.strategy_combo.findData(default)
        if idx >= 0:
            self.strategy_combo.setCurrentIndex(idx)

        form = QFormLayout()
        row = QHBoxLayout()
        row.addWidget(self.wc3_path_edit, 1)
        row.addWidget(self.wc3_btn)
        form.addRow(tr("Язык интерфейса:"), self.language_combo)
        form.addRow(QLabel(tr("Применится после перезапуска редактора.")))
        form.addRow(tr("Папка WC3:"), row)
        exe_row = QHBoxLayout(); exe_row.addWidget(self.wc3_exe_edit, 1); exe_row.addWidget(self.wc3_exe_btn)
        form.addRow(tr("Исполняемый файл WC3:"), exe_row)
        wine_row = QHBoxLayout(); wine_row.addWidget(self.wine_edit, 1); wine_row.addWidget(self.wine_btn)
        form.addRow(tr("Wine (Linux):"), wine_row)
        form.addRow("", self.confirm_check)
        form.addRow("", self.autosave_check)
        form.addRow("", self.terrain_preload_check)
        form.addRow(tr("Интервал автосохранения:"), self.autosave_interval)
        for language, title in (("jass", "JassHelper"), ("cjass", tr("Компилятор cJass"))):
            edit = QLineEdit(settings.trigger_compiler_path(language))
            button = QPushButton(tr("Выбрать..."))
            if language == "jass" and settings._jasshelper_dir():
                edit.setReadOnly(True)
                edit.setToolTip(tr("Встроенный JassHelper и pJass"))
                button.setEnabled(False)
            button.clicked.connect(lambda _=False, e=edit, t=title: self._pick_file(e, t))
            row = QHBoxLayout(); row.addWidget(edit, 1); row.addWidget(button)
            form.addRow(f"{title}:", row)
            self.compiler_edits[language] = edit
            args = QLineEdit(settings.trigger_compiler_args(language))
            if language == "jass" and settings._jasshelper_dir():
                args.setReadOnly(True)
            form.addRow(tr("Аргументы {title}:", title=title), args)
            self.script_edits[f"args_{language}"] = args
        for name, title in (("common", "common.j"), ("blizzard", "blizzard.j")):
            edit = QLineEdit(settings.trigger_script_path(name))
            button = QPushButton(tr("Выбрать..."))
            if settings._jasshelper_dir():
                edit.setReadOnly(True)
                edit.setToolTip(tr("Встроенные объявления Warcraft III Classic"))
                button.setEnabled(False)
            button.clicked.connect(lambda _=False, e=edit, t=title: self._pick_file(e, t))
            row = QHBoxLayout(); row.addWidget(edit, 1); row.addWidget(button)
            form.addRow(f"{title}:", row)
            self.script_edits[name] = edit
        form.addRow(tr("Стратегия импорта по умолчанию:"), self.strategy_combo)

        info = QLabel(
            tr("<i>Путь к WC3 используется для загрузки стандартных иконок "
            "и моделей из игровых MPQ.</i>"))
        info.setWordWrap(True)
        info.setStyleSheet("color:#777; font-size:11px;")

        self.mpq_status = QLabel(settings.mpq_status_text())
        self.mpq_status.setWordWrap(True)
        self.mpq_status.setStyleSheet(
            "color:#9ee29e;" if settings.discovered_game_mpqs() else "color:#ffb380;"
        )

        # ── кэш иконок ──
        self.cache_info_label = QLabel("")
        self.cache_info_label.setStyleSheet("color:#aaa; font-size:11px;")
        self.cache_clear_btn = QPushButton(tr("Очистить кэш иконок"))
        self.cache_clear_btn.clicked.connect(self._clear_icon_cache)
        self._update_cache_info()

        cache_row = QHBoxLayout()
        cache_row.addWidget(self.cache_info_label, 1)
        cache_row.addWidget(self.cache_clear_btn)

        # ── орфография ──
        self.spell_info_label = QLabel("")
        self.spell_info_label.setStyleSheet("color:#aaa; font-size:11px;")
        self.spell_info_label.setWordWrap(True)
        self.spell_info_label.setMaximumHeight(60)
        self.spell_check_btn = QPushButton(tr("Проверить орфографию..."))
        self.spell_check_btn.clicked.connect(self._show_spellcheck_diag)
        self._update_spell_info()

        spell_row = QHBoxLayout()
        spell_row.addWidget(self.spell_info_label, 1)
        spell_row.addWidget(self.spell_check_btn)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._on_ok)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(info)
        layout.addWidget(self.mpq_status)
        layout.addLayout(cache_row)
        layout.addLayout(spell_row)
        layout.addStretch(1)
        layout.addWidget(buttons)

    # ── кэш иконок ──

    @staticmethod
    def _icon_cache_dir() -> Path:
        return Path.home() / ".cache" / "wc3_game_icons"

    def _update_cache_info(self) -> None:
        d = self._icon_cache_dir()
        if not d.is_dir():
            self.cache_info_label.setText(tr("Кэш иконок: пуст"))
            return
        try:
            files = [f for f in d.rglob("*") if f.is_file()]
            total = sum(f.stat().st_size for f in files)
        except OSError:
            self.cache_info_label.setText(tr("Кэш иконок: ошибка чтения"))
            return
        self.cache_info_label.setText(
            tr("Кэш иконок: {files} файлов, {size:.1f} МБ",
               files=len(files), size=total / (1024 * 1024))
        )

    def _clear_icon_cache(self) -> None:
        d = self._icon_cache_dir()
        if d.is_dir():
            shutil.rmtree(d, ignore_errors=True)
        self._update_cache_info()

    # ── орфография ──

    def _update_spell_info(self) -> None:
        checker = get_default_checker()
        if checker.is_available():
            self.spell_info_label.setText(
                tr("Проверка орфографии: активна — ") + checker.diagnostics().splitlines()[-1]
            )
            self.spell_info_label.setStyleSheet(
                "color:#9ee29e; font-size:11px;")
        else:
            self.spell_info_label.setText(
                tr("Проверка орфографии: НЕАКТИВНА. Нажмите «Проверить орфографию...» "
                "для инструкций.")
            )
            self.spell_info_label.setStyleSheet(
                "color:#ffb380; font-size:11px;")

    def _show_spellcheck_diag(self) -> None:
        checker = get_default_checker()
        QMessageBox.information(
            self, tr("Проверка орфографии"),
            checker.diagnostics())

    # ── WC3 / кнопки ──

    def _pick_wc3(self):
        p = QFileDialog.getExistingDirectory(
            self, tr("Папка WC3"), self.wc3_path_edit.text() or "")
        if p:
            self.wc3_path_edit.setText(p)
            self.mpq_status.setText(self.settings.mpq_status_text())
            self.mpq_status.setStyleSheet(
                "color:#9ee29e;" if self.settings.discovered_game_mpqs()
                else "color:#ffb380;"
            )

    def _pick_file(self, edit: QLineEdit, title: str):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Выберите {title}", title=title), edit.text() or "")
        if path:
            edit.setText(path)

    def _on_ok(self):
        self.settings.set("ui_language", self.language_combo.currentData())
        self.settings.set("wc3_install_path", self.wc3_path_edit.text().strip())
        self.settings.set("wc3_executable", self.wc3_exe_edit.text().strip())
        self.settings.set("wine_executable", self.wine_edit.text().strip())
        self.settings.set("confirm_workdir_reuse", self.confirm_check.isChecked())
        self.settings.set("autosave_enabled", self.autosave_check.isChecked())
        self.settings.set("terrain_preload_enabled", self.terrain_preload_check.isChecked())
        self.settings.set("autosave_interval_minutes", self.autosave_interval.value())
        for language, edit in self.compiler_edits.items():
            self.settings.set(f"trigger_compiler_{language}", edit.text().strip())
        for key, edit in self.script_edits.items():
            if key.startswith("args_"):
                self.settings.set(f"trigger_compiler_args_{key[5:]}", edit.text().strip())
            else:
                self.settings.set(f"trigger_script_{key}", edit.text().strip())
        self.settings.set("import_strategy_default",
                          self.strategy_combo.currentData())
        self.settings.sync()
        parent = self.parent()
        if parent is not None and hasattr(parent, "_refresh_mpq_status"):
            parent._refresh_mpq_status()
        if parent is not None and hasattr(parent, "_configure_autosave"):
            parent._configure_autosave()
        self.accept()
