# color_picker.py
"""
color_picker.py — WC3 color editor: |cAARRGGBB…|r + preview.

v5:
  • Ctrl+Enter — «применить и закрыть».
  • Проверка орфографии (pyenchant / pyspellchecker).
  • Если орфография недоступна — предупреждение прямо в диалоге.
"""
from __future__ import annotations
from utils.i18n import tr
import re
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QShortcut, QKeySequence
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QPlainTextEdit, QTextEdit,
    QPushButton, QLabel, QColorDialog, QGridLayout, QWidget,
    QDialogButtonBox, QLineEdit, QSpinBox,
    QFormLayout, QComboBox, QMessageBox,
)

from utils.spellcheck import attach_spellchecker, get_default_checker

try:
    from core.object_db import KIND_LABELS
except Exception:
    KIND_LABELS = {
        "unit": tr("Юнит"), "item": tr("Предмет"), "destructable": tr("Разрушаемый"),
        "doodad": tr("Декорация"), "ability": tr("Способность"), "buff": tr("Эффект"),
        "upgrade": tr("Улучшение"),
    }


# ═══════════════════════════════════════════════════════════
#  WC3-переменные: <Obj,Field[,suffix]>
# ═══════════════════════════════════════════════════════════

VAR_RE = re.compile(r"<([A-Za-z0-9_]{4}),([A-Za-z0-9_]+)(?:,([^>]*))?>")


def _html_escape(s: str) -> str:
    return (s.replace("&", "&amp;")
             .replace("<", "&lt;")
             .replace(">", "&gt;"))


def _format_ref_value(v, suffix: str) -> str:
    s = str(v)
    try:
        f = float(s)
        if f == int(f):
            s = str(int(f))
        else:
            s = f"{f:.6g}".rstrip("0").rstrip(".")
    except (ValueError, TypeError):
        pass
    if suffix:
        s = f"{s}{suffix}"
    return s


def format_wc3_to_html(text: str, resolver=None) -> str:
    out = []
    stack: list[str] = []
    i, n = 0, len(text)
    while i < n:
        m = VAR_RE.match(text, i)
        if m:
            token = m.group(0)
            resolved = None
            if resolver is not None:
                try:
                    resolved = resolver(token)
                except Exception:
                    resolved = None
            if resolved is not None and str(resolved) != "":
                esc = _html_escape(str(resolved))
                out.append(
                    f'<span style="color:#cfe8c8;'
                    f' border-bottom:1px dotted #6ac06a;">{esc}</span>')
            else:
                inner = _html_escape(token[1:-1])
                out.append(
                    f'<span style="color:#ffb380; background-color:#2d1f0f;'
                    f' border:1px solid #ffb380; border-radius:3px;'
                    f' padding:1px 4px; font-family:monospace;'
                    f' font-size:12px;">&lt;{inner}&gt;</span>')
            i = m.end()
            continue

        if text[i:i+2] == "|c" and i + 10 <= n:
            try:
                int(text[i+2:i+10], 16)
                stack.append(text[i+2:i+10]); i += 10; continue
            except ValueError:
                pass
        if text[i:i+2] == "|r":
            if stack: stack.pop()
            i += 2; continue
        if text[i:i+2] == "|n":
            out.append("<br>"); i += 2; continue

        ch = text[i]
        esc = {"&": "&amp;", "<": "&lt;", ">": "&gt;",
               "\n": "<br>"}.get(ch, ch)
        if stack and esc == ch:
            out.append(f'<span style="color:#{stack[-1][2:]}">{esc}</span>')
        else:
            out.append(esc)
        i += 1
    return "<html><body>" + "".join(out) + "</body></html>"


PLAYER_COLORS = [
    ("Игрок 1 (Красный)",     "ff0303"),
    ("Игрок 2 (Синий)",       "0000ff"),
    ("Игрок 3 (Бирюзовый)",   "00eaff"),
    ("Игрок 4 (Фиолетовый)",  "8000ff"),
    ("Игрок 5 (Жёлтый)",      "ffff00"),
    ("Игрок 6 (Оранжевый)",   "ff8000"),
    ("Игрок 7 (Зелёный)",     "00ff00"),
    ("Игрок 8 (Розовый)",     "ea8eae"),
    ("Игрок 9 (Серый)",       "808080"),
    ("Игрок 10 (Голубой)",    "87ceeb"),
    ("Игрок 11 (Тём-зелёный)","006400"),
    ("Игрок 12 (Коричневый)", "8b4513"),
    ("Нейтральный (тёмный)",  "4d4d4d"),
    ("Враждебный (красный)",  "8a0303"),
]

EXTRA_COLORS = [
    ("Белый",       "ffffff"),
    ("Чёрный",      "000000"),
    ("Мятный",      "99ff99"),
    ("Сиреневый",   "ee82ee"),
    ("Пшеничный",   "f5deb3"),
    ("Персиковый",  "ffda99"),
    ("Лавандовый",  "e6e6fa"),
    ("Изумрудный",  "00c957"),
    ("Арахисовый",  "deb887"),
    ("Бордовый",    "800000"),
    ("Тём-синий",   "000080"),
    ("Бирюза-2",    "40e0d0"),
    ("Угольный",    "333333"),
    ("Снежный",     "ffeeee"),
]


class InsertVariableDialog(QDialog):
    _KINDS = ["ability", "upgrade", "buff", "unit", "item",
              "destructable", "doodad"]

    def __init__(self, db, parent=None, initial_kind: str = "ability"):
        super().__init__(parent)
        self.setWindowTitle("Вставить переменную редактора")
        self.resize(760, 600)
        self._db = db

        self.kind_combo = QComboBox()
        for k in self._KINDS:
            self.kind_combo.addItem(KIND_LABELS.get(k, k), k)
        idx = self.kind_combo.findData(initial_kind)
        if idx >= 0:
            self.kind_combo.setCurrentIndex(idx)

        self.object_combo = QComboBox()
        self.object_combo.setEditable(True)
        self.object_combo.setInsertPolicy(QComboBox.NoInsert)

        self.field_filter = QLineEdit()
        self.field_filter.setPlaceholderText(
            "Фильтр поля (id / имя / значение)...")
        self.field_filter.textChanged.connect(self._apply_field_filter)

        self.field_combo = QComboBox()

        self.suffix_edit = QLineEdit()
        self.suffix_edit.setPlaceholderText("Опционально: %, x, ...")
        self.suffix_edit.setMaximumWidth(180)

        self.preview_label = QLabel()
        self.preview_label.setStyleSheet(
            "QLabel { background-color:#2d1f0f; color:#ffb380;"
            " font-family:monospace; font-size:13px; padding:6px;"
            " border:1px solid #ffb380; border-radius:3px; }")
        self.preview_label.setTextInteractionFlags(
            Qt.TextSelectableByMouse)

        self.hint_label = QLabel()
        self.hint_label.setStyleSheet("color:#9ee29e; font-size:11px;")
        self.hint_label.setWordWrap(True)

        info = QLabel(
            "Ссылка на поле другого объекта. В игре заменится значением.\n"
            "Пример: <Aslo,DataB1,%> → в игре покажет DataB1 способности "
            "Aslo с суффиксом «%».")
        info.setStyleSheet("color:#888; font-size:11px;")
        info.setWordWrap(True)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText(tr("Вставить"))
        buttons.accepted.connect(self._on_ok)
        buttons.rejected.connect(self.reject)

        form = QFormLayout()
        form.addRow(tr("Тип:"), self.kind_combo)
        form.addRow("Объект:", self.object_combo)
        form.addRow("Фильтр:", self.field_filter)
        form.addRow(tr("Поле:"), self.field_combo)
        form.addRow("Суффикс:", self.suffix_edit)

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(info)
        lay.addWidget(QLabel("Что будет вставлено:"))
        lay.addWidget(self.preview_label)
        lay.addWidget(self.hint_label)
        lay.addStretch(1)
        lay.addWidget(buttons)

        self.kind_combo.currentIndexChanged.connect(self._refresh_objects)
        self.object_combo.currentTextChanged.connect(self._on_object_changed)
        self.field_combo.currentIndexChanged.connect(self._update_preview)
        self.suffix_edit.textChanged.connect(self._update_preview)

        self._refresh_objects()

    def _refresh_objects(self):
        kind = self.kind_combo.currentData()
        self.object_combo.blockSignals(True)
        self.object_combo.clear()
        self.object_combo.addItem("", "")
        try:
            objs = self._db.list_standard(kind) + self._db.list_custom(kind)
        except Exception:
            objs = []
        for o in objs:
            label = o.display_name
            if o.object_id and o.object_id != o.display_name:
                label = f"{o.display_name} ({o.object_id})"
            self.object_combo.addItem(label, o.object_id)
        self.object_combo.blockSignals(False)
        self._refresh_fields()

    def _current_object_id(self) -> str:
        data = self.object_combo.currentData()
        if data:
            return data
        txt = self.object_combo.currentText().strip()
        m = re.search(r"\(([A-Za-z0-9_]{4})\)", txt)
        if m:
            return m.group(1)
        if re.fullmatch(r"[A-Za-z0-9_]{4}", txt):
            return txt
        return ""

    def _on_object_changed(self, _txt=None):
        self._refresh_fields()

    def _append_char(self, meta) -> str:
        ai = getattr(meta, "append_index", None)
        if not ai:
            return ""
        try:
            code = int(ai)
            if 32 <= code <= 126:
                return chr(code)
        except (ValueError, TypeError):
            pass
        s = str(ai).strip()
        if len(s) == 1 and s.isalpha():
            return s
        return ""

    def _refresh_fields(self):
        self.field_combo.blockSignals(True)
        self.field_combo.clear()
        kind = self.kind_combo.currentData()
        oid = self._current_object_id()
        if not oid:
            self.field_combo.blockSignals(False)
            self._update_preview()
            return
        try:
            metas = self._db.list_metadata(kind)
        except Exception:
            metas = []

        for m in metas:
            if m.import_type in ("Image", "Model"):
                continue
            base = m.field_name or m.id_code
            if not base:
                continue
            append_char = self._append_char(m)
            base_has_append = bool(append_char and base.endswith(append_char))
            eff_append = "" if base_has_append else append_char
            rep = m.repeat_val or 1

            if rep > 1:
                for lvl in range(1, rep + 1):
                    if eff_append:
                        field_name = f"{base}{eff_append}{lvl}"
                    else:
                        field_name = f"{base}{lvl}"
                    try:
                        v = self._db.effective_value(
                            kind, oid, m.id_code, level=lvl)
                    except Exception:
                        v = None
                    self.field_combo.addItem(
                        self._make_field_label(field_name, m, v),
                        (field_name, v))
            else:
                if eff_append:
                    field_name = f"{base}{eff_append}"
                else:
                    field_name = base
                try:
                    v = self._db.effective_value(kind, oid, m.id_code)
                except Exception:
                    v = None
                self.field_combo.addItem(
                    self._make_field_label(field_name, m, v),
                    (field_name, v))

        self.field_combo.blockSignals(False)
        if self.field_combo.count() > 0:
            self.field_combo.setCurrentIndex(0)
        self._apply_field_filter(self.field_filter.text())
        self._update_preview()

    @staticmethod
    def _make_field_label(field_name: str, meta, value) -> str:
        label = field_name
        if meta.display_name and meta.display_name != field_name:
            label += f"  — {meta.display_name}"
        if value is not None and str(value) != "":
            v_str = str(value)
            if len(v_str) > 30:
                v_str = v_str[:30] + "…"
            label += f"   [{v_str}]"
        return label

    def _apply_field_filter(self, text: str):
        text = text.strip().lower()
        view = self.field_combo.view()
        for i in range(self.field_combo.count()):
            item_data = self.field_combo.itemData(i)
            label = self.field_combo.itemText(i).lower()
            if not text:
                view.setRowHidden(i, False)
                continue
            field_name = (item_data[0].lower()
                          if item_data and item_data[0] else "")
            hide = (text not in label) and (text not in field_name)
            view.setRowHidden(i, hide)

    def _build_token(self) -> str:
        oid = self._current_object_id()
        data = self.field_combo.currentData()
        if not oid or not data:
            return ""
        field_name = data[0]
        suffix = self.suffix_edit.text()
        if suffix:
            return f"<{oid},{field_name},{suffix}>"
        return f"<{oid},{field_name}>"

    def _update_preview(self):
        token = self._build_token()
        if not token:
            self.preview_label.setText("(выберите объект и поле)")
            self.hint_label.setText("")
            return
        self.preview_label.setText(token)
        data = self.field_combo.currentData()
        if data and data[1] is not None and str(data[1]) != "":
            suffix = self.suffix_edit.text()
            shown = _format_ref_value(data[1], suffix)
            self.hint_label.setText(f"В игре покажет: «{shown}»")
        else:
            self.hint_label.setText(
                "Значение не найдено — в игре покажется как есть.")

    def _on_ok(self):
        if not self._build_token():
            QMessageBox.warning(self, "Не выбрано",
                                "Выберите объект и поле.")
            return
        self.accept()

    def value(self) -> str:
        return self._build_token()


class TextColorDialog(QDialog):
    def __init__(self, initial_text: str = "", parent=None,
                 db=None, work_dir=None, kind: str | None = None):
        super().__init__(parent)
        self.setWindowTitle("Редактор текста с цветами")
        self.resize(1100, 780)
        self._recent: list[str] = []
        self._db = db
        self._work_dir = work_dir
        self._kind = kind
        self._resolve_cache: dict[str, str | None] = {}

        self.raw_edit = QPlainTextEdit(initial_text)
        self.raw_edit.textChanged.connect(self._update_preview)
        self._spellchecker = attach_spellchecker(self.raw_edit)

        self._ok_shortcut = QShortcut(QKeySequence("Ctrl+Return"), self.raw_edit)
        self._ok_shortcut.setContext(Qt.WidgetWithChildrenShortcut)
        self._ok_shortcut.activated.connect(self._on_ok_shortcut)

        self.preview = QTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setStyleSheet(
            "background-color:#1e1e1e; color:#ddd; font-size:13px;")

        self.var_status = QLabel("")
        self.var_status.setStyleSheet(
            "color:#9ee29e; font-size:11px; padding:2px 4px;")
        self.var_status.setTextFormat(Qt.RichText)

        pal_w = QWidget()
        pal_lay = QVBoxLayout(pal_w)
        pal_lay.setContentsMargins(0, 0, 0, 0)
        pal_lay.setSpacing(4)

        pal_lay.addWidget(self._section_label("Игроки (teamColor)"))
        pal_lay.addWidget(self._palette_grid(PLAYER_COLORS, 7))

        pal_lay.addWidget(self._section_label("Дополнительные"))
        pal_lay.addWidget(self._palette_grid(EXTRA_COLORS, 7))

        self.recent_label = self._section_label("Недавние")
        self.recent_widget = QWidget()
        self.recent_lay = QHBoxLayout(self.recent_widget)
        self.recent_lay.setContentsMargins(0, 0, 0, 0)
        self.recent_lay.addStretch(1)
        pal_lay.addWidget(self.recent_label)
        pal_lay.addWidget(self.recent_widget)

        hex_row = QHBoxLayout()
        self.hex_edit = QLineEdit()
        self.hex_edit.setPlaceholderText("#RRGGBB или AARRGGBB")
        self.hex_edit.setMaxLength(9)
        self.hex_edit.setFixedWidth(140)
        self.hex_edit.setStyleSheet(
            "QLineEdit { background-color:#2b2b2b; color:#9ee29e;"
            " padding:4px; font-family:monospace; }")
        self.alpha_spin = QSpinBox()
        self.alpha_spin.setRange(0, 255)
        self.alpha_spin.setValue(255)
        self.alpha_spin.setPrefix("A=")
        self.alpha_spin.setFixedWidth(80)

        hex_row.addWidget(QLabel("Hex:"))
        hex_row.addWidget(self.hex_edit)
        hex_row.addWidget(self.alpha_spin)
        hex_row.addStretch(1)

        apply_sel_btn = QPushButton("Цвет → выделение")
        wrap_btn = QPushButton("Обернуть всё")
        custom_btn = QPushButton("Выбрать цвет...")
        reset_btn = QPushButton("|r (сброс)")
        var_btn = QPushButton("Вставить переменную...")
        var_btn.setStyleSheet(
            "QPushButton { background-color:#3a2a1a; color:#ffb380;"
            " border:1px solid #ffb380; padding:4px 10px;"
            " border-radius:3px; }"
            "QPushButton:hover { background-color:#4a3a2a; }")
        var_btn.setEnabled(self._db is not None)
        if self._db is None:
            var_btn.setToolTip("Нет доступа к БД")

        apply_sel_btn.clicked.connect(self._apply_to_selection)
        wrap_btn.clicked.connect(self._wrap_all)
        custom_btn.clicked.connect(self._pick_custom)
        reset_btn.clicked.connect(
            lambda: self.raw_edit.textCursor().insertText("|r"))
        var_btn.clicked.connect(self._insert_variable)

        btn_row = QHBoxLayout()
        btn_row.addWidget(apply_sel_btn)
        btn_row.addWidget(wrap_btn)
        btn_row.addWidget(custom_btn)
        btn_row.addWidget(reset_btn)
        btn_row.addWidget(var_btn)
        btn_row.addStretch(1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        # ── info + warn (порядок важен: warn определяется ДО использования) ──
        info = QLabel(
            "Слева — исходный текст. Справа — как будет в игре "
            "(переменные <Obj,Field> подставлены реальными значениями). "
            "Теги: |cAARRGGBB…|r (цвет), |n (перенос), "
            "<Obj,Field[,suffix]> (переменная). "
            "Ctrl+Enter — применить и закрыть.")
        info.setStyleSheet("color:#888; font-size:11px;")
        info.setWordWrap(True)

        warn: QLabel | None = None
        if not self._spellchecker.is_available():
            warn = QLabel(
                "⚠ Проверка орфографии недоступна. "
                "Меню «Настройки → Проверить орфографию...» — инструкции.")
            warn.setStyleSheet("color:#ffb380; font-size:11px;")
            warn.setWordWrap(True)

        raw_w = QWidget()
        raw_l = QVBoxLayout(raw_w)
        raw_l.setContentsMargins(0, 0, 0, 0)
        raw_l.addWidget(QLabel("Редактор:"))
        raw_l.addWidget(self.raw_edit, 1)

        preview_w = QWidget()
        prev_l = QVBoxLayout(preview_w)
        prev_l.setContentsMargins(0, 0, 0, 0)
        prev_l.addWidget(QLabel("Результат (как в игре):"))
        prev_l.addWidget(self.preview, 1)
        prev_l.addWidget(self.var_status)

        body = QHBoxLayout()
        body.addWidget(raw_w, 1)
        body.addWidget(preview_w, 1)

        layout = QVBoxLayout(self)
        layout.addWidget(info)
        if warn is not None:
            layout.addWidget(warn)
        layout.addLayout(body, 1)
        layout.addWidget(pal_w)
        layout.addLayout(hex_row)
        layout.addLayout(btn_row)
        layout.addWidget(buttons)
        self._update_preview()

    def _on_ok_shortcut(self) -> None:
        """Ctrl+Enter — применить и закрыть (эквивалент OK)."""
        self.accept()

    @staticmethod
    def _section_label(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setStyleSheet(
            "color:#bbb; font-size:11px; font-weight:bold;"
            " padding-top:6px;")
        return lbl

    def _palette_grid(self, colors: list[tuple[str, str]], cols: int) -> QWidget:
        w = QWidget()
        grid = QGridLayout(w)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(3)
        for i, (name, hex6) in enumerate(colors):
            b = self._color_button(name, hex6, self._apply_color)
            grid.addWidget(b, i // cols, i % cols)
        grid.setColumnStretch(cols, 1)
        return w

    @staticmethod
    def _color_button(label: str, hex6: str, callback) -> QPushButton:
        b = QPushButton()
        b.setFixedSize(34, 26)
        b.setToolTip(f"{label} #{hex6}")
        b.setStyleSheet(
            f"QPushButton {{ background-color:#{hex6}; border:1px solid #111;"
            f" border-radius:3px; }}"
            f"QPushButton:hover {{ border:2px solid #4aa3ff; }}")
        b.clicked.connect(lambda _=False, h=hex6: callback(h))
        return b

    def _append_char(self, meta) -> str:
        ai = getattr(meta, "append_index", None)
        if not ai:
            return ""
        try:
            code = int(ai)
            if 32 <= code <= 126:
                return chr(code)
        except (ValueError, TypeError):
            pass
        s = str(ai).strip()
        if len(s) == 1 and s.isalpha():
            return s
        return ""

    def _do_resolve(self, token: str) -> str | None:
        if self._db is None:
            return None
        m = VAR_RE.match(token)
        if not m:
            return None
        obj, field_name, suffix = m.group(1), m.group(2), (m.group(3) or "")
        for kind in InsertVariableDialog._KINDS:
            try:
                if not self._db._origin_exists(kind, obj):
                    continue
            except Exception:
                continue
            try:
                metas = self._db.list_metadata(kind)
            except Exception:
                continue
            for meta in metas:
                base = meta.field_name or meta.id_code
                id_code = meta.id_code or ""
                if not base:
                    continue
                append_char = self._append_char(meta)
                base_has_append = bool(
                    append_char and base.endswith(append_char))
                eff_append = "" if base_has_append else append_char
                rep = meta.repeat_val or 1

                if id_code == field_name:
                    try:
                        v = self._db.effective_value(kind, obj, id_code)
                    except Exception:
                        v = None
                    if v is not None and str(v) != "":
                        return _format_ref_value(v, suffix)

                if rep > 1:
                    for lvl in range(1, rep + 1):
                        cands = {f"{base}{lvl}", f"{id_code}{lvl}"}
                        if eff_append:
                            cands.add(f"{base}{eff_append}{lvl}")
                        if field_name in cands:
                            try:
                                v = self._db.effective_value(
                                    kind, obj, id_code, level=lvl)
                            except Exception:
                                v = None
                            if v is not None and str(v) != "":
                                return _format_ref_value(v, suffix)
                    if field_name == base or field_name == id_code:
                        try:
                            v = self._db.effective_value(
                                kind, obj, id_code, level=1)
                        except Exception:
                            v = None
                        if v is not None and str(v) != "":
                            return _format_ref_value(v, suffix)

                if rep <= 1 and (field_name == base
                                 or field_name == id_code):
                    try:
                        v = self._db.effective_value(kind, obj, id_code)
                    except Exception:
                        v = None
                    if v is not None and str(v) != "":
                        return _format_ref_value(v, suffix)
        return None

    def _resolve_var(self, token: str) -> str | None:
        if token in self._resolve_cache:
            return self._resolve_cache[token]
        result = self._do_resolve(token)
        self._resolve_cache[token] = result
        return result

    def _update_preview(self) -> None:
        self._resolve_cache = {}
        text = self.raw_edit.toPlainText()
        resolver = self._resolve_var if self._db is not None else None
        self.preview.setHtml(format_wc3_to_html(text, resolver=resolver))

        if resolver is None:
            self.var_status.setText("")
            return
        tokens = list(VAR_RE.finditer(text))
        if not tokens:
            self.var_status.setText("")
            return
        total = len(tokens)
        resolved = sum(
            1 for m in tokens
            if resolver(m.group(0)) is not None)
        unresolved = total - resolved
        parts = [f"Переменных: {total}"]
        if resolved:
            parts.append(f"разрешено: {resolved}")
        if unresolved:
            parts.append(
                f'<span style="color:#ffb380;">не найдено: {unresolved}</span>')
        self.var_status.setText(" | ".join(parts))

    def _apply_color(self, hex6: str) -> None:
        alpha = self.alpha_spin.value()
        aa = f"{alpha:02x}"
        self.hex_edit.setText(hex6)
        cur = self.raw_edit.textCursor()
        sel = cur.selectedText()
        if sel:
            cur.insertText(f"|c{aa}{hex6}{sel}|r")
        else:
            cur.insertText(f"|c{aa}{hex6}")
        self._add_recent(hex6)

    def _apply_to_selection(self) -> None:
        s = self.hex_edit.text().strip().lstrip("#")
        if len(s) == 8:
            s = s[2:]
        if len(s) != 6:
            return
        self._apply_color(s)

    def _wrap_all(self) -> None:
        s = self.hex_edit.text().strip().lstrip("#")
        if len(s) == 8:
            s = s[2:]
        if len(s) != 6:
            return
        text = self.raw_edit.toPlainText()
        aa = f"{self.alpha_spin.value():02x}"
        new_text = f"|c{aa}{s}{text}|r"
        self.raw_edit.setPlainText(new_text)

    def _pick_custom(self) -> None:
        h = self.hex_edit.text().lstrip("#")
        initial = QColor(f"#{h[-6:]}") if len(h) >= 6 else QColor(255, 255, 255)
        c = QColorDialog.getColor(initial, self, "Цвет текста")
        if c.isValid():
            self.hex_edit.setText(
                f"{c.red():02x}{c.green():02x}{c.blue():02x}")
            self.alpha_spin.setValue(c.alpha())

    def _add_recent(self, hex6: str) -> None:
        if hex6 in self._recent:
            self._recent.remove(hex6)
        self._recent.insert(0, hex6)
        self._recent = self._recent[:8]
        while self.recent_lay.count():
            it = self.recent_lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()
        for h in self._recent:
            self.recent_lay.addWidget(
                self._color_button(h, h, self._apply_color))
        self.recent_lay.addStretch(1)

    def _insert_variable(self) -> None:
        if self._db is None:
            return
        dlg = InsertVariableDialog(
            self._db, self, initial_kind=self._kind or "ability")
        if dlg.exec() == QDialog.Accepted:
            token = dlg.value()
            if token:
                cur = self.raw_edit.textCursor()
                cur.insertText(token)

    def text_value(self) -> str:
        return self.raw_edit.toPlainText()


def edit_text_with_colors(parent, initial: str,
                          db=None, work_dir=None,
                          kind: str | None = None) -> str | None:
    dlg = TextColorDialog(initial, parent, db=db,
                          work_dir=work_dir, kind=kind)
    if dlg.exec() == QDialog.Accepted:
        return dlg.text_value()
    return None