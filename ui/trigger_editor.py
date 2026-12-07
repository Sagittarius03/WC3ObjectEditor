"""JASS, vJASS and cJASS source editor with external compiler integration."""
from __future__ import annotations

from utils.i18n import tr
from core.trigger_project import FUNCTION, TriggerProject, decode, verify_game_script
from core.object_db import KIND_LABELS
from ui.object_list_picker import ObjectListPickerDialog
import json
import shutil
import re
import shlex
import subprocess
import tempfile
from pathlib import Path

from PySide6.QtCore import Qt, QObject, Signal, QRunnable, QThreadPool, QStringListModel, QProcess, QSettings, QRect
from PySide6.QtGui import QColor, QFont, QTextCharFormat, QSyntaxHighlighter, QTextCursor, QPainter, QKeySequence, QShortcut, QTextFormat, QTextDocument
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QComboBox, QPushButton, QLabel, QFileDialog,
    QPlainTextEdit, QTableWidget, QTableWidgetItem, QSplitter, QMessageBox,
    QTreeWidget, QTreeWidgetItem, QStackedWidget, QWidget, QInputDialog, QCompleter, QLineEdit, QCheckBox, QSpinBox, QFormLayout,
    QDialogButtonBox, QTextEdit, QMenu,
)


class _Highlighter(QSyntaxHighlighter):
    def __init__(self, document):
        super().__init__(document)
        self.rules = []
        def rule(pattern, color, bold=False):
            fmt = QTextCharFormat(); fmt.setForeground(QColor(color))
            if bold: fmt.setFontWeight(QFont.Weight.Bold)
            self.rules.append((re.compile(pattern, re.IGNORECASE), fmt))
        rule(r"\b(function|endfunction|takes|returns|nothing|globals|endglobals|local|set|call|if|then|else|elseif|endif|loop|endloop|exitwhen|return|constant|native|type|extends|array|and|or|not|library|endlibrary|scope|endscope|struct|endstruct|method|endmethod|private|public|requires|needs|uses|initializer|implement|interface|module|textmacro|endtextmacro|runtextmacro|runtextmacroonce|define|hook|thistype|static|operator|delegate|stub|default|optional|keyword|inject|debug|//!\s*import)\b", "#76a9ff", True)
        rule(r"\b(boolean|integer|real|string|code|handle|agent|event|player|widget|unit|destructable|item|ability|buff|force|group|trigger|timer|location|region|rect| boolexpr|conditionfunc|filterfunc|sound|effect|quest|dialog|gamecache|hashtable|lightning|image|ubersplat|texttag|trackable|damagetype|weapontype|attacktype|pathingtype)\b", "#69d4c5")
        rule(r"\b(true|false|null)\b", "#d68cff")
        rule(r"\b(PLAYER_NEUTRAL_PASSIVE|PLAYER_NEUTRAL_AGGRESSIVE|bj_[A-Za-z0-9_]+|EVENT_[A-Za-z0-9_]+|UNIT_TYPE_[A-Za-z0-9_]+)\b", "#c792ea")
        rule(r"\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b", "#f0b66b")
        rule(r"'[^'\n]{4}'", "#f0b66b", True)
        rule(r'"(?:[^"\\]|\\.)*"', "#dda0a0")
        rule(r"\b[A-Za-z_][A-Za-z0-9_]*(?=\s*\()", "#82cfff")
        rule(r"//.*$", "#819681")

    def highlightBlock(self, text):
        for pattern, fmt in self.rules:
            for match in pattern.finditer(text):
                self.setFormat(match.start(), match.end() - match.start(), fmt)


JASS_KEYWORDS = """
and array boolean call code constant debug else elseif endfunction endglobals endif
endinterface endlibrary endloop endmethod endmodule endscope endstruct endtype
exitwhen extends false function globals handle if implement initializer integer
interface library local loop method module native needs nothing not null or
private public real requires return returns scope set static string struct takes
then this thistype true type uses
"""
SYMBOL = re.compile(
    r"(?m)^[ \t]*(?:(?:private|public|static|constant|stub)\s+)*"
    r"(function|native|method|library|scope|struct|interface|module|type)"
    r"[ \t]+([A-Za-z_]\w*)[^\r\n]*"
)


def _signatures(text):
    return {match[2]: match[0].strip().split("//", 1)[0].rstrip()
            for match in SYMBOL.finditer(text)}


class _LineNumbers(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor

    def paintEvent(self, event):
        editor = self.editor
        painter = QPainter(self)
        painter.fillRect(event.rect(), editor.palette().alternateBase())
        block = editor.firstVisibleBlock()
        offset = editor.contentOffset()
        while block.isValid():
            top = int(editor.blockBoundingGeometry(block).translated(offset).top())
            if top > event.rect().bottom():
                break
            if block.isVisible():
                painter.setPen(editor.palette().text().color() if block == editor.textCursor().block()
                               else editor.palette().placeholderText().color())
                painter.drawText(0, top, self.width() - 5, editor.fontMetrics().height(),
                                 Qt.AlignmentFlag.AlignRight, str(block.blockNumber() + 1))
            block = block.next()


class _SourceEdit(QPlainTextEdit):
    signatureChanged = Signal(str)
    NON_CODE = re.compile(r'"(?:[^"\\]|\\.)*"|//.*$|"(?:[^"\\]|\\.)*$')

    def __init__(self, symbols):
        super().__init__()
        self.symbols = symbols
        self.tab_width = 4
        self.use_spaces = True
        self.auto_complete = True
        self.gutter = _LineNumbers(self)
        self.blockCountChanged.connect(self._update_gutter)
        self.updateRequest.connect(lambda _rect, _dy: self.gutter.update())
        self.cursorPositionChanged.connect(self._cursor_changed)
        self.model = QStringListModel(self)
        self.completer = QCompleter(self.model, self)
        self.completer.setWidget(self)
        self.completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.completer.setMaxVisibleItems(8)
        self.completer.activated[str].connect(self._complete)
        self.completer.highlighted[str].connect(self._hint)
        self.signatures = {}

    def configure(self, width, spaces, automatic):
        self.tab_width, self.use_spaces, self.auto_complete = width, spaces, automatic
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * width)
        self._update_gutter()

    def _update_gutter(self):
        width = self.fontMetrics().horizontalAdvance("9") * len(str(self.blockCount())) + 12
        self.setViewportMargins(width, 0, 0, 0)
        rect = self.contentsRect()
        self.gutter.setGeometry(QRect(rect.left(), rect.top(), width, rect.height()))
        self.gutter.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_gutter()

    def _cursor_changed(self):
        line = QTextEdit.ExtraSelection()
        line.cursor = self.textCursor()
        line.cursor.clearSelection()
        line.format.setBackground(self.palette().alternateBase())
        line.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
        self.setExtraSelections([line])
        self.gutter.update()
        if not self.completer.popup().isVisible():
            self._call_hint()

    def _call_hint(self):
        code = self.NON_CODE.sub(lambda match: " " * len(match[0]), self._before_cursor())
        stack = []
        for token in re.finditer(r"([A-Za-z_]\w*)?[ \t]*\(|\)", code):
            if token[0] == ")":
                if stack:
                    stack.pop()
            else:
                stack.append(token[1])
        name = next((name for name in reversed(stack) if name), None)
        if name:
            self._hint(name)
        else:
            self.signatureChanged.emit("")

    def _before_cursor(self):
        cursor = self.textCursor()
        # QTextCursor offsets count UTF-16 code units.
        return cursor.block().text().encode("utf-16-le")[:2 * cursor.positionInBlock()].decode(
            "utf-16-le", errors="ignore")

    def _prefix(self):
        match = re.search(r"[A-Za-z_]\w*$", self._before_cursor())
        return match[0] if match else ""

    def _complete(self, word):
        cursor = self.textCursor()
        start = cursor.position() - len(self._prefix().encode("utf-16-le")) // 2
        end = cursor.position()
        while re.fullmatch(r"\w", self.document().characterAt(end)):
            end += 1
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        cursor.insertText(word)
        self.setTextCursor(cursor)
        self._hint(word)

    def _hint(self, word):
        signature = self.signatures.get(word, "")
        self.signatureChanged.emit(" ".join(signature.split()))

    def _selected_blocks(self):
        cursor = self.textCursor()
        start, end = cursor.selectionStart(), cursor.selectionEnd()
        block = self.document().findBlock(start)
        yield block
        while block.next().isValid() and block.next().position() < end:
            block = block.next()
            yield block

    def change_lines(self, *, outdent=False, comment=False):
        if self.isReadOnly():
            return
        selection = self.textCursor()
        blocks = list(self._selected_blocks())
        uncomment = comment and all(block.text().lstrip().startswith("//") for block in blocks
                                    if block.text().strip())
        cursor = QTextCursor(self.document())
        cursor.beginEditBlock()
        for block in reversed(blocks):
            text = block.text()
            prefix = re.match(r"[ \t]*", text)[0]
            cursor.setPosition(block.position())
            if comment:
                if not text.strip():
                    continue
                cursor.setPosition(block.position() + len(prefix))
                if uncomment:
                    size = 3 if text[len(prefix):].startswith("// ") else 2
                    cursor.setPosition(cursor.position() + size, QTextCursor.MoveMode.KeepAnchor)
                    cursor.removeSelectedText()
                else:
                    cursor.insertText("// ")
            elif outdent:
                count = 1 if text.startswith("\t") else min(
                    self.tab_width, len(text) - len(text.lstrip(" ")))
                cursor.setPosition(block.position() + count, QTextCursor.MoveMode.KeepAnchor)
                cursor.removeSelectedText()
            else:
                cursor.insertText(" " * self.tab_width if self.use_spaces else "\t")
        cursor.endEditBlock()
        self.setTextCursor(selection)

    def keyPressEvent(self, event):
        popup = self.completer.popup()
        key = event.key()
        if popup.isVisible():
            if key in (Qt.Key.Key_Enter, Qt.Key.Key_Return, Qt.Key.Key_Tab):
                index = popup.currentIndex()
                if index.isValid():
                    self._complete(index.data())
                    popup.hide()
                    event.accept()
                    return
            if key == Qt.Key.Key_Escape:
                popup.hide()
                self.signatureChanged.emit("")
                event.accept()
                return
        modifiers = event.modifiers()
        if not self.isReadOnly() and key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab) and modifiers in (
                Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier):
            if key == Qt.Key.Key_Backtab or modifiers == Qt.KeyboardModifier.ShiftModifier:
                self.change_lines(outdent=True)
            elif self.textCursor().hasSelection():
                self.change_lines()
            else:
                column = len(self._before_cursor().expandtabs(self.tab_width))
                self.insertPlainText(" " * (self.tab_width - column % self.tab_width)
                                     if self.use_spaces else "\t")
            return
        if not self.isReadOnly() and key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not modifiers:
            before = self._before_cursor()
            indent = re.match(r"[ \t]*", before)[0]
            code = self.NON_CODE.sub("", before).strip()
            if re.match(r"(?:if|elseif|else|loop|globals|library|scope|struct|module)\b", code) or re.match(
                    r"(?:(?:private|public|static)\s+)*(?:function|method)\b", code):
                indent += " " * self.tab_width if self.use_spaces else "\t"
            self.insertPlainText("\n" + indent)
            return
        explicit = key == Qt.Key.Key_Space and modifiers == Qt.KeyboardModifier.ControlModifier
        if not explicit:
            super().keyPressEvent(event)
        if self.isReadOnly():
            return
        line = self._before_cursor()
        code = self.NON_CODE.sub(lambda match: " " * len(match[0]), line)
        if event.text() == "(":
            call = re.search(r"([A-Za-z_]\w*)\($", code)
            if call:
                self.signatures = self.symbols()
                self._call_hint()
        prefix = self._prefix()
        editing = event.text().isidentifier() or event.text().isdigit() or key == Qt.Key.Key_Backspace
        if not explicit and (not self.auto_complete or not editing or len(prefix) < 3
                             or code != line and not code.endswith(prefix)):
            popup.hide()
            return
        self.signatures = self.symbols()
        self.model.setStringList(sorted(self.signatures, key=str.casefold))
        self.completer.setCompletionPrefix(prefix)
        if not self.completer.completionCount():
            popup.hide()
            return
        popup.setCurrentIndex(self.completer.completionModel().index(0, 0))
        rect = self.cursorRect()
        rect.setWidth(max(280, popup.sizeHintForColumn(0) + popup.verticalScrollBar().sizeHint().width()))
        self.completer.complete(rect)
        selected = popup.currentIndex()
        if selected.isValid():
            self._hint(selected.data())


class _CompileSignals(QObject):
    finished = Signal(object, object, object)


class CompilerError(RuntimeError):
    def __init__(self, message, source="", translated=False):
        super().__init__(message)
        self.source = source
        self.translated = translated


class _CompileTask(QRunnable):
    def __init__(self, text, language, compilers, args, scripts, map_root, *, runtime=False):
        super().__init__()
        self.text = text
        self.language = language
        self.compilers, self.args = compilers, args
        self.scripts = scripts
        self.map_root = map_root
        self.runtime = runtime
        self.signals = _CompileSignals()

    def run(self):
        try:
            output = self._run()
            self.signals.finished.emit(output, None, self)
        except Exception as exc:
            self.signals.finished.emit(None, exc, self)

    def _run(self):
        if self.runtime:
            if not (self.map_root / "war3map.j").is_file():
                raise CompilerError("В карте отсутствует war3map.j.")
            if not self.compilers["jass"] or not Path(self.compilers["jass"]).with_name("pjass.exe").is_file():
                raise CompilerError("Не найден pJass рядом с JassHelper.")
            if not all(Path(path).is_file() for path in self.scripts.values()):
                raise CompilerError("Укажите common.j и blizzard.j в настройках.")
            verify_game_script(self.map_root, self.compilers["jass"], self.scripts)
            return None
        for name in ("common", "blizzard"):
            if not Path(self.scripts[name]).is_file():
                raise FileNotFoundError(f"Укажите путь к {name}.j в настройках.")
        with tempfile.TemporaryDirectory(prefix="wc3_compile_") as temp:
            root = Path(temp)
            source = root / ("input.cj" if self.language == "cjass" else "input.j")
            source.write_bytes(self.text.encode("utf-8"))
            if self.language == "cjass":
                translated = root / "translated.j"
                self._run_command("cjass", source, translated, root)
                source = translated
            output = root / "compiled.j"
            self._run_command("jass", source, output, root)
            result = output.read_bytes()
            required = {"main", "config"}
            if not required.issubset(match[1] for match in FUNCTION.finditer(decode(result))):
                raise CompilerError("В результате компиляции отсутствует main или config.")
            return result

    def _run_command(self, kind, source, output, root):
        compiler = Path(self.compilers[kind])
        if kind == "jass" and compiler.stem.lower().startswith("pjass"):
            raise CompilerError("Для сборки выберите clijasshelper.exe. pJass проверяет готовый JASS.")
        if not compiler.is_file():
            raise FileNotFoundError(f"Укажите компилятор {kind} в настройках.")
        work = root / kind
        work.mkdir()
        local = work / compiler.name
        shutil.copy2(compiler, local)
        for item in compiler.parent.iterdir():
            if item.is_file() and (item.suffix.lower() in {".dll", ".conf", ".j"}
                                   or item.name.lower() == "pjass.exe"):
                shutil.copy2(item, work / item.name)
            elif item.is_dir() and item.name.lower() in {"bin", "lib"}:
                shutil.copytree(item, work / item.name)
        # JassHelper resolves imports from its working directory.
        if kind == "jass":
            for path in self.map_root.iterdir():
                if path.name.lower() in {"war3map.j", "war3map.wtg", "war3map.wct"}:
                    continue
                if not (work / path.name).exists() and path.is_file() and path.suffix.lower() in {".j", ".cj"}:
                    shutil.copy2(path, work / path.name)
            for path in self.map_root.rglob("*"):
                if path.parent == self.map_root or not path.is_file() or path.suffix.lower() not in {".j", ".cj"}:
                    continue
                target = work / path.relative_to(self.map_root)
                target.parent.mkdir(parents=True, exist_ok=True)
                if not target.exists():
                    shutil.copy2(path, target)

        values = dict(input=str(source), output=str(output), **self.scripts)
        args = [arg.strip('"').format(**values)
                for arg in shlex.split(self.args[kind], posix=False)]
        try:
            proc = subprocess.run([str(local), *args], capture_output=True, cwd=work, timeout=180,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired as exc:
            raise CompilerError(f"{compiler.name}: превышено время компиляции (180 с).") from exc
        status = proc.returncode & 0xffffffff
        if status >= 0xc0000000:
            details = " · ошибка доступа к памяти" if status == 0xc0000005 else ""
            raise CompilerError(f"{compiler.name}: сбой процесса 0x{status:08X}{details}.")
        log = work / "logs" / "compileerrors.txt"
        error_log = decode(log.read_bytes()).strip() if log.is_file() else ""
        if error_log == "0":
            error_log = ""
        if proc.returncode or error_log or not output.is_file() or not output.stat().st_size:
            stdout = decode(proc.stdout + b"\n" + proc.stderr).strip()
            message = error_log or stdout or f"Код завершения компилятора: {proc.returncode}"
            context = work / "logs" / "currentmapscript.j"
            if error_log:
                message = "\n".join(error_log.splitlines()[1:-1]) or error_log
            diagnostic_source = context if context.is_file() else source
            raise CompilerError(message, decode(diagnostic_source.read_bytes()),
                                diagnostic_source != source or source.suffix != ".j"
                                or self.language == "cjass")


class TriggerEditorDialog(QDialog):
    def __init__(self, path, compiler_paths, compiler_args, script_paths, map_root,
                 parent=None, trigger_data=b"", object_db=None, work_dir=None):
        super().__init__(parent)
        self.project = TriggerProject(Path(map_root), Path(path), trigger_data)
        self.map_root = Path(map_root).resolve()
        self.compiler_paths, self.compiler_args = compiler_paths, compiler_args
        self.script_paths = script_paths
        self.object_db = object_db
        self.object_target = None
        self.work_dir = Path(work_dir) if work_dir else self.map_root.parent
        self.draft_path = self.work_dir / "trigger-draft.json"
        self.draft_error = ""
        self.loaded_draft = None
        self.draft_sources = {}
        if self.draft_path.is_file() and not self.project.error:
            try:
                data = json.loads(self.draft_path.read_text(encoding="utf-8"))
                candidate = TriggerProject(Path(map_root), Path(path), trigger_data)
                self.draft_sources = candidate.restore_draft(data)
                self.project = candidate
                self.loaded_draft = candidate.draft(self.draft_sources)
            except (ValueError, OSError, KeyError, TypeError) as exc:
                self.draft_error = str(exc)
        self.folder_items = {}
        self.vscode_root = None
        self.external = {}
        self.api = {}
        for path in script_paths.values():
            if Path(path).is_file():
                self.api.update(_signatures(decode(Path(path).read_bytes())))
        self.api.update(_signatures(self.project.script))
        self.modified = False
        self._task = None
        self.pool = QThreadPool(self)
        self.editors, self.items = {}, {}
        self.original = {}
        self.preferences = QSettings("wc3tools", "map_editor")
        self.tab_width = max(1, min(16, self.preferences.value("trigger/tab_width", 4, type=int)))
        self.use_spaces = self.preferences.value("trigger/use_spaces", True, type=bool)
        self.auto_complete = self.preferences.value("trigger/auto_complete", True, type=bool)
        self.setWindowTitle("Редактор триггеров")
        self.resize(1120, 760)

        root = QVBoxLayout(self)
        toolbar = QHBoxLayout()
        self.language = QComboBox()
        for name in ("vJASS", "JASS", "cJASS"):
            self.language.addItem(name, name.lower())
        if not self.project.structured:
            self.language.setCurrentIndex(1)
        self.check_button = QPushButton("Проверить исходники")
        self.runtime_button = QPushButton("Проверить игровой JASS")
        self.save_button = QPushButton("Скомпилировать и сохранить")
        self.close_button = QPushButton(tr("Закрыть"))
        toolbar.addWidget(self.language)
        toolbar.addWidget(self.check_button)
        toolbar.addWidget(self.runtime_button)
        toolbar.addWidget(self.save_button)
        toolbar.addStretch()
        settings = QPushButton("Настройки редактора…")
        settings.clicked.connect(self._editor_settings)
        toolbar.addWidget(settings)
        toolbar.addWidget(self.close_button)
        root.addLayout(toolbar)

        actions = QHBoxLayout()
        self.folder_button = QPushButton("Новая папка")
        self.file_button = QPushButton("Новый триггер")
        self.vscode_button = QPushButton("Открыть в VS Code")
        self.read_button = QPushButton("Загрузить из VS Code")
        self.object_button = QPushButton("Вставить ID объекта…")
        self.draft_button = QPushButton("Сохранить черновик")
        self.goto_object_button = QPushButton("Перейти к объекту")
        for button in (self.folder_button, self.file_button, self.vscode_button,
                       self.read_button, self.object_button, self.goto_object_button, self.draft_button):
            actions.addWidget(button)
        actions.addStretch()
        root.addLayout(actions)

        vertical = QSplitter(Qt.Orientation.Vertical)
        horizontal = QSplitter(Qt.Orientation.Horizontal)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabel("Триггеры и исходники")
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        remove = QShortcut(QKeySequence("Delete"), self.tree)
        remove.setContext(Qt.ShortcutContext.WidgetShortcut)
        remove.activated.connect(self._delete_selected)
        self.stack = QStackedWidget()
        horizontal.addWidget(self.tree)
        code_panel = QWidget()
        code_layout = QVBoxLayout(code_panel)
        code_layout.setContentsMargins(0, 0, 0, 0)
        self.search_panel = QWidget()
        search = QHBoxLayout(self.search_panel)
        search.setContentsMargins(0, 0, 0, 0)
        self.find_text = QLineEdit()
        self.find_text.setPlaceholderText("Найти")
        self.replace_text = QLineEdit()
        self.replace_text.setPlaceholderText("Заменить на")
        self.match_case = QCheckBox("Регистр")
        previous = QPushButton("Назад")
        following = QPushButton("Далее")
        self.replace_button = QPushButton("Заменить")
        self.replace_all_button = QPushButton("Заменить все")
        close_search = QPushButton("Закрыть поиск")
        for widget in (self.find_text, previous, following, self.match_case, self.replace_text,
                       self.replace_button, self.replace_all_button, close_search):
            search.addWidget(widget)
        previous.clicked.connect(lambda: self._find(backward=True))
        following.clicked.connect(self._find)
        self.find_text.returnPressed.connect(self._find)
        self.replace_button.clicked.connect(self._replace_one)
        self.replace_all_button.clicked.connect(self._replace_all)
        close_search.clicked.connect(self.search_panel.hide)
        self.search_panel.hide()
        code_layout.addWidget(self.search_panel)
        code_layout.addWidget(self.stack, 1)
        self.signature = QLabel()
        self.signature.setTextFormat(Qt.TextFormat.PlainText)
        self.signature.setFont(QFont("Consolas", 9))
        self.signature.setWordWrap(True)
        self.signature.setMinimumHeight(self.signature.fontMetrics().height() + 4)
        code_layout.addWidget(self.signature)
        horizontal.addWidget(code_panel)
        for keys, action in (("Ctrl+F", self._show_search), ("Ctrl+H", lambda: self._show_search(True)),
                             ("F3", self._find), ("Shift+F3", lambda: self._find(backward=True)),
                             ("Ctrl+G", self._go_to_line), ("Ctrl+/", self._toggle_comment)):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.activated.connect(action)
        horizontal.setSizes([270, 850])
        vertical.addWidget(horizontal)
        self.diagnostics = QTableWidget(0, 3)
        self.diagnostics.setHorizontalHeaderLabels(["Файл", "Строка", "Сообщение"])
        self.diagnostics.horizontalHeader().setStretchLastSection(True)
        self.diagnostics.setMaximumHeight(180)
        self.diagnostics.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        vertical.addWidget(self.diagnostics)
        root.addWidget(vertical, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        root.addWidget(self.status)

        if self.project.structured and not self.project.error:
            if self.project.HEADER in self.project.source:
                self._add_file("Код карты · MapHeader.j", self.project.HEADER,
                               self.project.source[self.project.HEADER],
                               decode(self.project.comment))
            self.folder_items = {key: QTreeWidgetItem(self.tree, [name])
                       for key, name in self.project.folders.items()
                       if key not in self.project.deleted_folders}
            for index, trigger in enumerate(self.project.triggers):
                if index in self.project.deleted_triggers:
                    continue
                suffix = "" if trigger.enabled else " (отключён)"
                if index in self.project.source:
                    self._add_file(trigger.name + ".j" + suffix, index,
                                   self.project.source[index], trigger.description,
                                   folder=self.folder_items[trigger.category])
                else:
                    kind = "Комментарий" if trigger.comment else "GUI-триггер"
                    generated = self._gui_source(trigger.symbol)
                    self._add_file(f"{trigger.name} ({kind}){suffix}", index, generated,
                                   trigger.description or kind,
                                   folder=self.folder_items[trigger.category], read_only=True)
        self._add_file("war3map.j", self.project.GENERATED,
                       self.draft_sources.get(self.project.GENERATED, self.project.script),
                       "Текущий игровой скрипт" if self.project.structured else "",
                       read_only=self.project.structured)
        self.tree.expandAll()
        self.tree.currentItemChanged.connect(self._select)
        first = next(iter(self.items.values()))
        self.tree.setCurrentItem(first)
        self.folder_button.clicked.connect(self._new_folder)
        self.file_button.clicked.connect(self._new_file)
        self.vscode_button.clicked.connect(self._open_vscode)
        self.read_button.clicked.connect(self._read_vscode)
        self.object_button.clicked.connect(self._insert_object)
        self.draft_button.clicked.connect(self._save_draft)
        self.goto_object_button.clicked.connect(self._goto_object)
        self.check_button.clicked.connect(lambda: self._compile(False))
        self.runtime_button.clicked.connect(lambda: self._compile(False, runtime=True))
        self.save_button.clicked.connect(lambda: self._compile(True))
        self.close_button.clicked.connect(self.reject)
        self.diagnostics.cellDoubleClicked.connect(self._go_to_diagnostic)
        self._set_busy(False)
        if self.project.error:
            self.status.setText(f"Исходники триггеров недоступны · {self.project.error}")
        elif self.draft_error:
            self.status.setText(f"Черновик недоступен · {self.draft_error} · {self.draft_path}")
        elif self.loaded_draft:
            self.status.setText("Открыт черновик триггеров")

    def _active_editor(self):
        return next((editor for page, editor in self.editors.values()
                     if page == self.stack.currentWidget()), None)

    def _editor_settings(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Настройки редактора")
        form = QFormLayout(dialog)
        width = QSpinBox()
        width.setRange(1, 16)
        width.setValue(self.tab_width)
        spaces = QCheckBox("Вставлять пробелы при Tab")
        spaces.setChecked(self.use_spaces)
        automatic = QCheckBox("Показывать список при вводе")
        automatic.setChecked(self.auto_complete)
        form.addRow("Ширина табуляции", width)
        form.addRow(spaces)
        form.addRow(automatic)
        hint = QLabel("Ctrl+Space — подсказки · Ctrl+/ — комментарий · Ctrl+G — строка")
        form.addRow(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.Accepted:
            return
        self.tab_width, self.use_spaces, self.auto_complete = width.value(), spaces.isChecked(), automatic.isChecked()
        for key, value in (("tab_width", self.tab_width), ("use_spaces", self.use_spaces),
                           ("auto_complete", self.auto_complete)):
            self.preferences.setValue(f"trigger/{key}", value)
        for _, editor in self.editors.values():
            editor.configure(self.tab_width, self.use_spaces, self.auto_complete)

    def _update_search_actions(self):
        editor = self._active_editor()
        editable = editor is not None and not editor.isReadOnly()
        for widget in (self.replace_text, self.replace_button, self.replace_all_button):
            widget.setEnabled(editable)

    def _show_search(self, replace=False):
        if self._task:
            return
        editor = self._active_editor()
        if editor and editor.textCursor().hasSelection():
            text = editor.textCursor().selectedText()
            if "\u2029" not in text:
                self.find_text.setText(text)
        self.search_panel.show()
        self._update_search_actions()
        field = self.replace_text if replace and self.replace_text.isEnabled() and self.find_text.text() else self.find_text
        field.setFocus()
        field.selectAll()

    def _find_flags(self, backward=False):
        flags = QTextDocument.FindFlag(0)
        if self.match_case.isChecked():
            flags |= QTextDocument.FindFlag.FindCaseSensitively
        if backward:
            flags |= QTextDocument.FindFlag.FindBackward
        return flags

    def _find(self, *, backward=False):
        editor = self._active_editor()
        text = self.find_text.text()
        if self._task or not editor or not text:
            return False
        flags = self._find_flags(backward)
        if not editor.find(text, flags):
            origin = editor.textCursor()
            editor.moveCursor(QTextCursor.MoveOperation.End if backward else QTextCursor.MoveOperation.Start)
            if not editor.find(text, flags):
                editor.setTextCursor(origin)
                self.status.setText("Совпадений нет")
                return False
        return True

    def _replace_one(self):
        editor = self._active_editor()
        query = self.find_text.text()
        if not editor or editor.isReadOnly() or not query:
            return
        current = editor.textCursor().selectedText()
        same = current == query if self.match_case.isChecked() else current.casefold() == query.casefold()
        if same or self._find():
            cursor = editor.textCursor()
            cursor.insertText(self.replace_text.text())
            editor.setTextCursor(cursor)
            self._find()

    def _replace_all(self):
        editor = self._active_editor()
        query = self.find_text.text()
        if not editor or editor.isReadOnly() or not query:
            return
        document = editor.document()
        cursor = QTextCursor(document)
        count = 0
        cursor.beginEditBlock()
        while not (match := document.find(query, cursor, self._find_flags())).isNull():
            match.insertText(self.replace_text.text())
            cursor.setPosition(match.position())
            count += 1
        cursor.endEditBlock()
        self.status.setText(f"Заменено совпадений: {count}")

    def _go_to_line(self):
        editor = self._active_editor()
        if not editor or self._task:
            return
        line, ok = QInputDialog.getInt(self, "Перейти к строке", "Строка",
                                       editor.textCursor().blockNumber() + 1, 1, editor.blockCount())
        if ok:
            editor.setTextCursor(QTextCursor(editor.document().findBlockByNumber(line - 1)))
            editor.centerCursor()
            editor.setFocus()

    def _toggle_comment(self):
        editor = self._active_editor()
        if editor and not self._task:
            editor.change_lines(comment=True)

    def _tree_menu(self, point):
        item = self.tree.itemAt(point)
        if not item:
            return
        self.tree.setCurrentItem(item)
        menu = QMenu(self.tree)
        if self._can_delete(item):
            menu.addAction("Удалить", self._delete_selected, QKeySequence("Delete"))
        if not menu.isEmpty():
            menu.exec(self.tree.viewport().mapToGlobal(point))

    def _can_delete(self, item):
        if item is None or self._task or not self.project.structured or self.project.error:
            return False
        index = item.data(0, Qt.ItemDataRole.UserRole)
        return item in self.folder_items.values() or isinstance(index, int) and index >= 0

    def _delete_selected(self):
        item = self.tree.currentItem()
        if not self._can_delete(item):
            return
        key = next((key for key, folder in self.folder_items.items() if folder == item), None)
        if key is None:
            indices = [item.data(0, Qt.ItemDataRole.UserRole)]
            detail = f"Удалить триггер «{self.project.triggers[indices[0]].name}»?"
        else:
            indices = [index for index, trigger in enumerate(self.project.triggers)
                       if trigger.category == key and index not in self.project.deleted_triggers]
            detail = f"Удалить папку «{self.project.folders[key]}» и её триггеры ({len(indices)})?"
        if QMessageBox.question(self, "Удаление триггеров", detail,
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                                QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            return
        if key is None:
            self.project.remove_source(indices[0])
        else:
            self.project.remove_folder(key)
            del self.folder_items[key]
        self.tree.setCurrentItem(self.items[self.project.GENERATED])
        for index in indices:
            self.original.pop(index, None)
            self.external.pop(index, None)
            self.items.pop(index)
            page, _ = self.editors.pop(index)
            self.stack.removeWidget(page)
            page.deleteLater()
        parent = item.parent() or self.tree.invisibleRootItem()
        parent.removeChild(item)
        self.diagnostics.setRowCount(0)
        self._set_busy(False)
        self.status.setText("Удаление будет применено при сохранении карты")

    def _save_draft(self):
        if self.draft_error or not self._read_vscode(silent=True):
            return False
        draft = self.project.draft(self._snapshot())
        try:
            with tempfile.TemporaryDirectory(dir=self.work_dir) as temp:
                local = Path(temp) / self.draft_path.name
                local.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
                local.replace(self.draft_path)
        except OSError as exc:
            QMessageBox.warning(self, "Черновик", str(exc))
            return False
        self.loaded_draft = draft
        self.status.setText("Черновик сохранён в рабочей папке карты")
        return True

    def _completion_symbols(self):
        symbols = dict.fromkeys(JASS_KEYWORDS.split(), "")
        symbols.update(self.api)
        for code in self._snapshot().values():
            symbols.update(_signatures(code))
        return symbols

    def _new_folder(self):
        name, ok = QInputDialog.getText(self, "Новая папка", "Имя папки")
        if not ok:
            return
        try:
            key = self.project.add_folder(name)
        except ValueError as exc:
            QMessageBox.warning(self, "Новая папка", str(exc))
            return
        item = QTreeWidgetItem(self.tree, [self.project.folders[key]])
        self.folder_items[key] = item
        self.tree.setCurrentItem(item)
        self.status.setText("Папка будет добавлена при сохранении карты")

    def _new_file(self):
        current = self.tree.currentItem()
        category = next((key for key, item in self.folder_items.items()
                         if current is not None and item in (current, current.parent())), None)
        if category is None:
            names = [self.project.folders[key] for key in self.folder_items]
            if not names:
                self._new_folder()
                return
            folder, ok = QInputDialog.getItem(self, "Новый триггер", "Папка", names, editable=False)
            if not ok:
                return
            category = next(key for key, name in self.project.folders.items() if name == folder)
        name, ok = QInputDialog.getText(self, "Новый триггер", "Имя файла")
        if not ok:
            return
        try:
            index = self.project.add_source(name, category, self.language.currentData())
        except ValueError as exc:
            QMessageBox.warning(self, "Новый триггер", str(exc))
            return
        parent = self.folder_items[category]
        self._add_file(self.project.triggers[index].name + ".j", index,
                       self.project.source[index], folder=parent)
        parent.setExpanded(True)
        self.tree.setCurrentItem(self.items[index])
        self.editors[index][1].setFocus()
        self.status.setText("Триггер будет добавлен при сохранении карты")

    def _insert_object(self):
        page = self.stack.currentWidget()
        editor = next((editor for widget, editor in self.editors.values() if widget == page), None)
        if editor is None or editor.isReadOnly():
            return
        picker = ObjectListPickerDialog(self.object_db, work_dir=self.map_root,
                                        parent=self, kinds=list(KIND_LABELS), multi=False)
        if picker.exec() != QDialog.Accepted:
            return
        raw = picker.selected()
        if len(raw) == 4 and raw.isascii() and raw.isalnum():
            editor.insertPlainText(f"'{raw}'")
            editor.setFocus()

    def _goto_object(self):
        editor = next(editor for page, editor in self.editors.values() if page == self.stack.currentWidget())
        cursor = editor.textCursor()
        line = cursor.block().text()
        literal = next((match[1] for match in re.finditer(r"'([A-Za-z0-9]{4})'", line)
                        if match.start() <= cursor.positionInBlock() <= match.end()), "")
        if not literal:
            literal, ok = QInputDialog.getText(self, "Перейти к объекту", "ID объекта")
            if not ok:
                return
            literal = literal.strip().strip("'")
        candidates = {kind: row for kind in KIND_LABELS if (row := self.object_db.get_object(kind, literal))}
        if not candidates:
            QMessageBox.information(self, "Объект", f"Объект «{literal}» не найден.")
            return
        kind = next(iter(candidates))
        if len(candidates) > 1:
            labels = {f"{KIND_LABELS[key]} · {row.label}": key for key, row in candidates.items()}
            label, ok = QInputDialog.getItem(self, "Перейти к объекту", "Объект",
                                             list(labels), editable=False)
            if not ok:
                return
            kind = labels[label]
        if not self._read_vscode(silent=True):
            return
        if self.project.structure_changed or self._snapshot() != self.original:
            if not self._save_draft():
                QMessageBox.warning(self, "Черновик", "Сначала сохраните текущие изменения.")
                return
        self.object_target = (kind, literal)
        self.accept()

    @staticmethod
    def _vscode_name(name):
        value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).rstrip(". ") or "_"
        if re.fullmatch(r"(?i:con|prn|aux|nul|com[0-9]|lpt[0-9])", value.split(".")[0]):
            value = "_" + value
        return value

    def _open_vscode(self):
        cli = shutil.which("code.exe") or shutil.which("code")
        candidates = [Path(r"D:\Programs\Microsoft VS Code\Code.exe")]
        if cli:
            path = Path(cli)
            candidates.insert(0, path if path.suffix.lower() == ".exe"
                              else path.parent.parent / "Code.exe")
        code = next((path for path in candidates if path.is_file()), None)
        if code is None:
            QMessageBox.warning(self, "VS Code", "Не найден Code.exe.")
            return
        if not self._read_vscode(silent=True):
            return
        try:
            if self.vscode_root is None:
                self.vscode_root = Path(tempfile.mkdtemp(prefix="triggers-", dir=self.work_dir))
            self._export_vscode(self._snapshot())
        except OSError as exc:
            QMessageBox.warning(self, "VS Code", str(exc))
            return
        selection = self.tree.currentItem()
        index = selection.data(0, Qt.ItemDataRole.UserRole) if selection else None
        args = [str(self.vscode_root)]
        if index in self.external:
            args.append(str(self.external[index][0]))
        ok, _pid = QProcess.startDetached(str(code), args, str(self.vscode_root))
        self.read_button.setEnabled(bool(self.external))
        self.status.setText(f"Файлы VS Code · {self.vscode_root}" if ok else "Не удалось открыть VS Code")

    def _export_vscode(self, sources):
        used = {path.relative_to(self.vscode_root).as_posix().casefold()
                for path, _ in self.external.values()}
        folders = {}
        used_folders = set()
        for key, name in self.project.folders.items():
            if key in self.project.deleted_folders:
                continue
            folder = self._vscode_name(name)
            while folder.casefold() in used_folders:
                folder += "_"
            used_folders.add(folder.casefold())
            folders[key] = self.vscode_root / folder
            folders[key].mkdir(exist_ok=True)
        for index, text in sources.items():
            if index in self.external:
                path, base = self.external[index]
                if base == text:
                    continue
            else:
                if index >= 0:
                    trigger = self.project.triggers[index]
                    folder = folders[trigger.category]
                    path = folder / (self._vscode_name(trigger.name) + ".j")
                else:
                    path = self.vscode_root / self.project.filename(index)
                while path.relative_to(self.vscode_root).as_posix().casefold() in used or path.exists():
                    path = path.with_stem(path.stem + "_")
                used.add(path.relative_to(self.vscode_root).as_posix().casefold())
            path.write_bytes(text.encode("utf-8"))
            self.external[index] = (path, text)

    def _read_vscode(self, silent=False):
        updates = []
        errors = []
        for index, (path, base) in self.external.items():
            try:
                disk = path.read_text(encoding="utf-8-sig")
            except (OSError, UnicodeError) as exc:
                errors.append(f"{path.name} · {exc}")
                continue
            if disk == base:
                continue
            editor = self.editors[index][1]
            current = editor.toPlainText()
            if current not in (base, disk):
                errors.append(f"{path.name} изменён в обоих редакторах. Согласуйте текст в двух окнах.")
            else:
                updates.append((index, path, disk, editor, current))
        if errors:
            QMessageBox.warning(self, "Изменения в VS Code", "\n".join(errors))
            return False
        for index, path, disk, editor, current in updates:
            if current != disk:
                cursor = editor.textCursor()
                cursor.select(QTextCursor.SelectionType.Document)
                cursor.insertText(disk)
            self.external[index] = (path, disk)
        if not silent:
            self.status.setText(f"Загружено из VS Code · {len(updates)}")
        return True

    def _gui_source(self, symbol):
        return "\n\n".join(match[0].strip() for match in FUNCTION.finditer(self.project.script)
                           if match[1] == f"InitTrig_{symbol}" or match[1].startswith(f"Trig_{symbol}_"))

    def _add_file(self, name, index, text, description="", folder=None, read_only=False):
        item = QTreeWidgetItem(self.tree if folder is None else folder, [name])
        item.setData(0, Qt.ItemDataRole.UserRole, index)
        page = QWidget()
        layout = QVBoxLayout(page)
        if description:
            label = QLabel(description)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            layout.addWidget(label)
        editor = _SourceEdit(self._completion_symbols)
        editor.setFont(QFont("Consolas", 10))
        editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        editor.setReadOnly(read_only)
        editor.configure(self.tab_width, self.use_spaces, self.auto_complete)
        editor.signatureChanged.connect(self.signature.setText)
        editor.setPlainText(text)
        editor.highlighter = _Highlighter(editor.document())
        layout.addWidget(editor)
        self.stack.addWidget(page)
        self.editors[index] = (page, editor)
        self.items[index] = item
        if not read_only:
            self.original[index] = editor.toPlainText()
            editor.textChanged.connect(lambda: self._changed(index, name))

    def _select(self, current, _previous):
        self.signature.clear()
        index = current.data(0, Qt.ItemDataRole.UserRole) if current else None
        if index in self.editors:
            self.stack.setCurrentWidget(self.editors[index][0])
        self._update_search_actions()
        self.object_button.setEnabled(self.object_db is not None and index in self.original
                                      and self._task is None)
        self.goto_object_button.setEnabled(self.object_db is not None and index in self.editors
                                           and self._task is None)

    def _snapshot(self):
        return {index: self.editors[index][1].toPlainText() for index in self.original}

    def _changed(self, index, name):
        dirty = self.editors[index][1].toPlainText() != self.original[index]
        self.items[index].setText(0, name + (" *" if dirty else ""))
        self.diagnostics.setRowCount(0)
        self.status.setText("Есть несохранённые изменения" if self._snapshot() != self.original else "")

    def _set_busy(self, busy):
        self.check_button.setEnabled(not busy and not self.project.error)
        self.runtime_button.setEnabled(not busy)
        self.save_button.setEnabled(not busy and not self.project.error)
        self.language.setEnabled(not busy)
        self.close_button.setEnabled(not busy)
        self.stack.setEnabled(not busy)
        self.tree.setEnabled(not busy)
        self.search_panel.setEnabled(not busy)
        structured = self.project.structured and not self.project.error
        self.folder_button.setEnabled(not busy and structured)
        self.file_button.setEnabled(not busy and structured)
        self.vscode_button.setEnabled(not busy and bool(self.original))
        self.read_button.setEnabled(not busy and bool(self.external))
        self.draft_button.setEnabled(not busy and (bool(self.original) or self.project.structure_changed)
                                     and not self.draft_error)
        index = next((key for key, (page, _) in self.editors.items()
                      if page == self.stack.currentWidget()), None)
        self.object_button.setEnabled(not busy and self.object_db is not None and index in self.original)
        self.goto_object_button.setEnabled(not busy and self.object_db is not None and index in self.editors)

    def _compile(self, save, *, runtime=False):
        if not runtime and not self._read_vscode(silent=True):
            return
        self.diagnostics.setRowCount(0)
        self._edits = self._snapshot()
        self._save_on_success = save
        self._spans = []
        try:
            if runtime:
                self._source = self.project.script
            else:
                self._source, self._spans = self.project.assemble(self._edits)
        except (ValueError, OSError) as exc:
            self._diagnostic(str(exc))
            self.status.setText("Не удалось подготовить скрипт карты")
            return
        self._task = _CompileTask(self._source, self.language.currentData(),
                                  self.compiler_paths, self.compiler_args,
                                  self.script_paths, self.map_root, runtime=runtime)
        self._task.signals.finished.connect(self._compile_finished)
        self._set_busy(True)
        self.status.setText("Проверка игрового JASS…" if runtime else "Компиляция исходников…")
        self.pool.start(self._task)

    def _diagnostic(self, message, index=None, line=None):
        row = self.diagnostics.rowCount()
        self.diagnostics.insertRow(row)
        name = self.project.filename(index) if index is not None else ""
        file_item = QTableWidgetItem(name)
        file_item.setData(Qt.ItemDataRole.UserRole, index)
        self.diagnostics.setItem(row, 0, file_item)
        self.diagnostics.setItem(row, 1, QTableWidgetItem(str(line) if line else ""))
        self.diagnostics.setItem(row, 2, QTableWidgetItem(message))

    def _location(self, error, line):
        if not getattr(error, "translated", False):
            for start, end, index in self._spans:
                if start <= line < end:
                    return index, line - start + 1
            if not self.project.structured or self.project.error:
                return self.project.GENERATED, line
        stage = getattr(error, "source", "").splitlines()
        if 0 < line <= len(stage):
            snippet = stage[line - 1].strip()
            candidates = [(index, n) for index, code in self._edits.items()
                          for n, text in enumerate(code.splitlines(), 1)
                          if snippet and text.strip() == snippet]
            if len(candidates) == 1:
                return candidates[0]
        return None, line

    def _compile_finished(self, output, error, _task):
        self._task = None
        self._set_busy(False)
        if error is not None:
            for message in str(error).splitlines():
                match = re.search(r"(?:\bline\s+|[.:])(\d+)(?=[:)\s]|$)", message, re.I)
                if match and _task.runtime and "war3map.j" in message:
                    index, line = self.project.GENERATED, int(match[1])
                else:
                    index, line = self._location(error, int(match[1])) if match and not _task.runtime else (None, None)
                self._diagnostic(message, index, line)
            self.diagnostics.resizeColumnToContents(0)
            self.status.setText("Скрипт карты не прошёл проверку")
            return
        if self._save_on_success:
            try:
                self.modified = self.project.write(self._edits, output)
            except (OSError, ValueError) as exc:
                self._diagnostic(str(exc))
                self.status.setText("Не удалось сохранить триггеры")
                return
            if self.loaded_draft is not None:
                try:
                    self.draft_path.unlink(missing_ok=True)
                except OSError as exc:
                    QMessageBox.warning(self, "Черновик", str(exc))
            self.accept()
        else:
            self.status.setText("Игровой JASS прошёл проверку" if _task.runtime
                                else "Исходники карты прошли компиляцию")

    def _go_to_diagnostic(self, row, _column):
        index = self.diagnostics.item(row, 0).data(Qt.ItemDataRole.UserRole)
        line = self.diagnostics.item(row, 1).text()
        if index not in self.editors or not line.isdecimal():
            return
        self.tree.setCurrentItem(self.items[index])
        editor = self.editors[index][1]
        block = editor.document().findBlockByNumber(int(line) - 1)
        if block.isValid():
            cursor = editor.textCursor()
            cursor.setPosition(block.position())
            editor.setTextCursor(cursor)
            editor.centerCursor()
        editor.setFocus()

    def reject(self):
        if self._task is not None:
            return
        synchronized = self._read_vscode(silent=True)
        edits = self._snapshot()
        if self.loaded_draft is not None:
            changed = self.project.draft(edits) != self.loaded_draft
        else:
            changed = self.project.structure_changed or edits != self.original
        if not synchronized or changed:
            choice = QMessageBox.question(
                self, "Несохранённый код", "Закрыть редактор и отменить изменения?",
                QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel)
            if choice != QMessageBox.StandardButton.Discard:
                return
        super().reject()

    def closeEvent(self, event):
        event.ignore()
        self.reject()
