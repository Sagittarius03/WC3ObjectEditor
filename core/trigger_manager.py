#!/usr/bin/env python3
"""
w3x_triggers.py — экспорт/импорт триггеров карты WC3 (1.26) в файлы.

Использование:
    python w3x_triggers.py export <map.w3x> <out_dir>
    python w3x_triggers.py import <map.w3x> <in_dir>

Структура выходной папки:
    <out_dir>/
      raw/
        war3map.wct          # оригинал WCT (для восстановления)
        war3map.wtg          # GUI-триггеры, бинарь (не парсим)
        war3map.j            # скомпилированный J (справочно)
        war3map.wts          # строки
      header.j               # Map Custom Script (если есть)
      triggers/              # отдельные custom-text триггеры
        NN_<comment>.j
      libraries/             # разбитые по // NN_filename.j файлы из WCT
        01_Config.j
        02_PlayerData.j
        ...
      compiled/
        war3map.j            # полный J, справочно
      strings.json           # WTS в JSON
      manifest.json          # что куда легло

Импорт пересобирает WCT из header.j + triggers/ + libraries/
и вписывает обратно в карту. WTG не трогается, J НЕ перекомпилируется —
для этого откройте карту в WE/JNGP.

Зависимости: mpq.py (ваш), опционально wts2json.py (ваш).
"""
from __future__ import annotations
import argparse, json, re, struct, sys
from pathlib import Path

try:
    from mpq import MPQ
except ImportError:
    MPQ = None

# ───────────────────────── WCT (binary) ─────────────────────────

def _read_str(data: bytes, pos: int) -> tuple[str, int]:
    end = data.find(b"\x00", pos)
    if end < 0:
        end = len(data)
    return data[pos:end].decode("utf-8", "replace"), end + 1


def parse_wct(data: bytes):
    """Пробуем распознать формат WCT. Возвращает dict или None."""
    # A: [u32 version][u32 count][entries]
    if len(data) >= 8:
        ver, cnt = struct.unpack("<II", data[:8])
        if ver in (0, 1, 0x80000004) and 0 <= cnt < 4096:
            try:
                pos = 8
                entries = []
                for _ in range(cnt):
                    c, pos = _read_str(data, pos)
                    b, pos = _read_str(data, pos)
                    entries.append({"comment": c, "body": b})
                if pos == len(data):
                    return {"format": "A", "version": ver,
                            "entries": entries, "trailing": b""}
            except Exception:
                pass

    # B: [u32 count][entries]
    if len(data) >= 4:
        cnt = struct.unpack("<I", data[:4])[0]
        if 0 < cnt < 4096:
            try:
                pos = 4
                entries = []
                for _ in range(cnt):
                    c, pos = _read_str(data, pos)
                    b, pos = _read_str(data, pos)
                    entries.append({"comment": c, "body": b})
                if pos == len(data):
                    return {"format": "B", "version": None,
                            "entries": entries, "trailing": b""}
            except Exception:
                pass

    # D: [header_comment][header_body][u32 count][entries]
    # — стандарт из wc3lib/HiveWE для TFT
    try:
        pos = 0
        c0, pos = _read_str(data, pos)
        b0, pos = _read_str(data, pos)
        cnt = struct.unpack("<I", data[pos:pos + 4])[0]
        pos += 4
        if 0 <= cnt < 4096:
            entries = [{"comment": c0, "body": b0}]
            for _ in range(cnt):
                c, pos = _read_str(data, pos)
                b, pos = _read_str(data, pos)
                entries.append({"comment": c, "body": b})
            if pos <= len(data):
                return {"format": "D", "version": None,
                        "entries": entries, "trailing": data[pos:]}
    except Exception:
        pass

    # C: just [(comment, body)]* до EOF
    try:
        pos = 0
        entries = []
        while pos < len(data):
            c, pos = _read_str(data, pos)
            if pos >= len(data):
                break
            b, pos = _read_str(data, pos)
            entries.append({"comment": c, "body": b})
        if entries and pos == len(data):
            return {"format": "C", "version": None,
                    "entries": entries, "trailing": b""}
    except Exception:
        pass

    return None


def serialize_wct(wct: dict) -> bytes:
    fmt = wct["format"]
    entries = wct["entries"]
    trailing = wct.get("trailing", b"")
    parts = []
    for e in entries:
        parts.append(e["comment"].encode("utf-8") + b"\x00")
        parts.append(e["body"].encode("utf-8") + b"\x00")
    body = b"".join(parts)
    if fmt == "A":
        return struct.pack("<II", wct["version"], len(entries)) + body + trailing
    if fmt == "B":
        return struct.pack("<I", len(entries)) + body + trailing
    if fmt == "C":
        return body + trailing
    if fmt == "D":
        if not entries:
            return b""
        first = entries[0]
        rest = entries[1:]
        buf = (first["comment"].encode("utf-8") + b"\x00"
               + first["body"].encode("utf-8") + b"\x00")
        buf += struct.pack("<I", len(rest))
        for e in rest:
            buf += e["comment"].encode("utf-8") + b"\x00"
            buf += e["body"].encode("utf-8") + b"\x00"
        return buf + trailing
    raise ValueError(f"Unknown WCT format: {fmt}")


# ───────────────────────── Разбивка по маркерам ─────────────────────────

LIB_MARKER_RE = re.compile(
    r"^//\s+(\d+_[A-Za-z0-9_.]+\.j)\s+[—\-–]",
    re.MULTILINE,
)


def split_libraries(text: str):
    """
    Режет text на секции по маркерам // NN_filename.j.
    Включает строку // === перед маркером в ту же секцию, что и маркер.
    Возвращает [(filename, content)] или None, если маркеров нет.
    """
    markers = list(LIB_MARKER_RE.finditer(text))
    if not markers:
        return None

    starts = []
    for m in markers:
        s = m.start()
        prev_nl = text.rfind("\n", 0, s - 1) if s > 0 else -1
        if prev_nl >= 0:
            line = text[prev_nl + 1:s]
            if line.strip().startswith("// ==="):
                s = prev_nl + 1
        starts.append(s)

    result = []
    for i, m in enumerate(markers):
        start = starts[i]
        end = starts[i + 1] if i + 1 < len(markers) else len(text)
        content = text[start:end].rstrip() + "\n"
        result.append((m.group(1), content))
    return result


def _is_header_comment(comment: str) -> bool:
    c = comment.lower()
    return ("введите ниже" in c or "custom code" in c
            or "custom script" in c)


# ───────────────────────── EXPORT ─────────────────────────

def cmd_export(args) -> int:
    if MPQ is None:
        print("[!] mpq.py не найден рядом со скриптом", file=sys.stderr)
        return 1

    map_path = Path(args.map).resolve()
    out = Path(args.output).resolve()
    out.mkdir(parents=True, exist_ok=True)
    raw_dir = out / "raw"
    raw_dir.mkdir(exist_ok=True)

    print(f"[i] Карта : {map_path}")
    print(f"[i] Выход : {out}")

    raw: dict[str, bytes] = {}
    with MPQ(map_path) as mpq:
        for name in ("war3map.wct", "war3map.wtg",
                     "war3map.j", "war3map.wts"):
            p = mpq._extract_file_robust(name, raw_dir, verbose=False)
            if p:
                raw[name] = p.read_bytes()
                print(f"    + {name} ({len(raw[name])} байт)")
            else:
                print(f"    - {name} (нет)")

    manifest = {"map": str(map_path), "sections": []}

    # ── WCT ──
    if "war3map.wct" in raw:
        wct = parse_wct(raw["war3map.wct"])
        if wct:
            print(f"[+] WCT: формат {wct['format']}, "
                  f"записей {len(wct['entries'])}")
            (out / "triggers").mkdir(exist_ok=True)
            (out / "libraries").mkdir(exist_ok=True)

            for idx, entry in enumerate(wct["entries"]):
                comment, body = entry["comment"], entry["body"]
                libs = split_libraries(body)

                if libs:
                    print(f"    [{idx}] бандл библиотек: "
                          f"{len(libs)} файлов")
                    for fname, content in libs:
                        (out / "libraries" / fname).write_text(
                            content, encoding="utf-8")
                    manifest["sections"].append({
                        "type": "libraries_bundle",
                        "wct_index": idx,
                        "comment": comment,
                        "files": [f for f, _ in libs],
                    })
                elif _is_header_comment(comment):
                    (out / "header.j").write_text(body, encoding="utf-8")
                    print(f"    [{idx}] header -> header.j")
                    manifest["sections"].append({
                        "type": "header",
                        "wct_index": idx,
                        "comment": comment,
                        "filename": "header.j",
                    })
                else:
                    safe = re.sub(r"[^\w\-]+", "_",
                                  comment or f"entry_{idx}")[:40]
                    fname = f"{idx:02d}_{safe}.j"
                    (out / "triggers" / fname).write_text(
                        body, encoding="utf-8")
                    print(f"    [{idx}] text trigger -> triggers/{fname}")
                    manifest["sections"].append({
                        "type": "text_trigger",
                        "wct_index": idx,
                        "comment": comment,
                        "filename": fname,
                    })
        else:
            print(f"[!] WCT не распознан — оставляем только raw")
            manifest["wct_unparsed"] = True

    # ── J (справочно) ──
    if "war3map.j" in raw:
        (out / "compiled").mkdir(exist_ok=True)
        (out / "compiled" / "war3map.j").write_bytes(raw["war3map.j"])

    # ── WTS -> JSON ──
    if "war3map.wts" in raw:
        try:
            from wts2json import decode_utf8_soft, parse_wts
            text, _ = decode_utf8_soft(raw["war3map.wts"])
            entries = parse_wts(text)
            strings = {str(e["id"]): {"value": e["value"],
                                       "comment": e["comment"]}
                       for e in entries}
            (out / "strings.json").write_text(
                json.dumps(strings, ensure_ascii=False, indent=2),
                encoding="utf-8")
            print(f"[+] WTS: {len(entries)} строк -> strings.json")
        except ImportError:
            print("[!] wts2json.py не найден — WTS не сконвертирован")
        except Exception as e:
            print(f"[!] WTS: {e}")

    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8")
    print(f"[+] manifest.json записан")
    return 0


# ───────────────────────── IMPORT ─────────────────────────

def cmd_import(args) -> int:
    if MPQ is None:
        print("[!] mpq.py не найден", file=sys.stderr)
        return 1

    map_path = Path(args.map).resolve()
    src = Path(args.input).resolve()
    mf = src / "manifest.json"
    if not mf.exists():
        print(f"[!] Нет manifest.json в {src}")
        return 1
    manifest = json.loads(mf.read_text(encoding="utf-8"))

    raw_wct = src / "raw" / "war3map.wct"
    if not raw_wct.exists():
        print(f"[!] Нет оригинала WCT: {raw_wct}")
        return 1

    wct = parse_wct(raw_wct.read_bytes())
    if not wct:
        print("[!] Оригинальный WCT не распознан — импорт невозможен")
        return 1

    print(f"[i] WCT: формат {wct['format']}, "
          f"записей {len(wct['entries'])}")

    for sec in manifest.get("sections", []):
        idx = sec["wct_index"]
        if idx >= len(wct["entries"]):
            print(f"    [!] секция {idx} за пределами")
            continue

        if sec["type"] == "header":
            f = src / sec["filename"]
            if f.exists():
                wct["entries"][idx]["body"] = f.read_text(encoding="utf-8")
                print(f"    [{idx}] header <- {f.name}")

        elif sec["type"] == "text_trigger":
            f = src / "triggers" / sec["filename"]
            if f.exists():
                wct["entries"][idx]["body"] = f.read_text(encoding="utf-8")
                print(f"    [{idx}] <- triggers/{f.name}")

        elif sec["type"] == "libraries_bundle":
            parts = []
            for fname in sec["files"]:
                f = src / "libraries" / fname
                if f.exists():
                    parts.append(f.read_text(encoding="utf-8").rstrip())
                else:
                    print(f"    [!] нет libraries/{fname}")
            if parts:
                wct["entries"][idx]["body"] = "\n\n".join(parts) + "\n"
                print(f"    [{idx}] библиотек собрано: {len(parts)}")

    new_wct = serialize_wct(wct)

    # sanity: round-trip без изменений должен давать байт-в-байт
    if parse_wct(new_wct) is None:
        print("[!] Внутренняя ошибка: собранный WCT не парсится")
        return 1

    with MPQ(map_path) as mpq:
        tmp = src / "_wct_tmp.wct"
        tmp.write_bytes(new_wct)
        ok = mpq._add_internal(tmp, "war3map.wct", verbose=False)
        tmp.unlink()
        if not ok:
            print("[!] Не удалось записать WCT в карту")
            return 1

    print(f"[+] WCT обновлён: {len(new_wct)} байт")
    print("[!] WTG не изменён. J НЕ перекомпилирован.")
    print("[!] Откройте карту в WE/JNGP, чтобы J пересобрался.")
    return 0


# ───────────────────────── CLI ─────────────────────────

def main() -> int:
    ap = argparse.ArgumentParser(
        description="Экспорт/импорт триггеров карты WC3 (WCT).")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("export", help="распаковать триггеры в папку")
    p.add_argument("map"); p.add_argument("output")

    p = sub.add_parser("import", help="собрать WCT и вписать в карту")
    p.add_argument("map"); p.add_argument("input")

    a = ap.parse_args()
    return cmd_export(a) if a.cmd == "export" else cmd_import(a)


if __name__ == "__main__":
    sys.exit(main())