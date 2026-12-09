"""Persistent rotating diagnostics for application and map-release work."""
from __future__ import annotations

import logging
import logging.handlers
import os
import sys
import tempfile
import traceback
from pathlib import Path


def log_directory() -> Path:
    if os.name == "nt":
        root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
        return root / "WC3ObjectEditor" / "logs"
    if sys.platform == "darwin":
        return Path.home() / "Library/Logs/WC3ObjectEditor"
    root = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    return root / "wc3objecteditor" / "logs"


def configure_logging() -> Path:
    directory = log_directory()
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError:
        directory = Path(tempfile.gettempdir()) / "WC3ObjectEditor" / "logs"
        directory.mkdir(parents=True, exist_ok=True)
    log_path = directory / "application.log"
    handler = logging.handlers.RotatingFileHandler(
        log_path, maxBytes=4 * 1024 * 1024, backupCount=5, encoding="utf-8")
    handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)s [%(name)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if not any(isinstance(item, logging.handlers.RotatingFileHandler)
               and Path(item.baseFilename) == log_path.resolve()
               for item in root.handlers):
        root.addHandler(handler)
    # Keep verbose diagnostics focused on the release and archive writers.
    logging.getLogger("core.map_release").setLevel(logging.DEBUG)
    logging.getLogger("core.mpq").setLevel(logging.INFO)
    return log_path


def install_exception_logger() -> None:
    previous = sys.excepthook

    def _hook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            previous(exc_type, exc, tb)
            return
        logging.getLogger("app").critical(
            "Unhandled exception", exc_info=(exc_type, exc, tb))
        traceback.print_exception(exc_type, exc, tb)

    sys.excepthook = _hook
