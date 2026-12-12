"""Install a prepared Windows release after the editor has closed."""

from __future__ import annotations

from contextlib import suppress
import ctypes
from ctypes import wintypes
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys

from utils.github_updates import BUNDLE_ITEMS, EXE_NAME, HELPER_NAME, STAGE_PREFIX


def wait_for_editor(pid: int) -> None:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    process = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if not process:
        error = ctypes.get_last_error()
        if error == 87:  # ERROR_INVALID_PARAMETER: the process already exited
            return
        raise ctypes.WinError(error)
    try:
        result = kernel.WaitForSingleObject(process, 120_000)
        if result == 258:
            raise TimeoutError("Редактор ещё открыт. Закройте его и повторите обновление.")
        if result != 0:
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.CloseHandle(process)


def start_editor(directory: Path) -> None:
    process = subprocess.Popen(
        [str(directory / EXE_NAME)],
        cwd=directory,
        env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"},
        close_fds=True,
    )
    try:
        status = process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        return
    if status != 0:
        raise RuntimeError(f"Не удалось запустить редактор (код {status}).")


class RollbackError(RuntimeError):
    pass


def install_update(stage: Path, restart=start_editor) -> None:
    directory = stage.parent
    payload = stage / "payload"
    backup = stage / "backup"
    backup.mkdir()
    saved = []
    installed = []
    try:
        # Move the executable first. If another editor is open, its locked
        # executable prevents the install before any shared DLLs are touched.
        for name in BUNDLE_ITEMS:
            old = directory / name
            if old.exists():
                old.rename(backup / name)
                saved.append(name)
        for name in BUNDLE_ITEMS:
            (payload / name).rename(directory / name)
            installed.append(name)
        restart(directory)
    except Exception:
        try:
            for name in reversed(installed):
                (directory / name).rename(payload / name)
            for name in reversed(saved):
                (backup / name).rename(directory / name)
        except OSError as restore_error:
            raise RollbackError(f"Не удалось восстановить файлы редактора. Резервная копия: {backup}") from restore_error
        raise
    else:
        shutil.rmtree(backup, ignore_errors=True)


def main() -> int:
    if len(sys.argv) != 4:
        return 2
    stage_arg, pid, log_arg = sys.argv[1:]
    stage = Path(stage_arg).resolve()
    if not stage.name.startswith(STAGE_PREFIX) or (
            getattr(sys, "frozen", False) and Path(sys.executable).resolve() != stage / HELPER_NAME):
        return 2
    with suppress(OSError):
        log = Path(log_arg)
        log.parent.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(filename=log, encoding="utf-8", level=logging.INFO)
    try:
        wait_for_editor(int(pid))
    except Exception as error:
        logging.exception("Waiting for editor failed")
        ctypes.windll.user32.MessageBoxW(None, str(error), "Обновление WC3 Object Editor", 0x10)
    else:
        try:
            install_update(stage)
            logging.info("Update installed in %s", stage.parent)
        except Exception as error:
            logging.exception("Installation failed")
            ctypes.windll.user32.MessageBoxW(None, str(error), "Обновление WC3 Object Editor", 0x10)
            if isinstance(error, RollbackError):
                return 1
            with suppress(OSError, RuntimeError):
                start_editor(stage.parent)
        finally:
            # Retain recovery files if any old components could not be restored.
            backup = stage / "backup"
            if not backup.is_dir() or not any(backup.iterdir()):
                with suppress(OSError):
                    (stage / ".completed").touch()
    return 0


if __name__ == "__main__":
    sys.exit(main())
