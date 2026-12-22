"""Find and prepare official Windows updates outside the running application."""

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
import hashlib
import hmac
import json
import logging
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import sys
from tempfile import mkdtemp
import urllib.request
from urllib.parse import urlsplit
import webbrowser
import zipfile

from utils.app_logging import log_directory
from utils.version import VERSION

REPOSITORY = "Sagittarius03/WC3ObjectEditor"
RELEASES_URL = f"https://github.com/{REPOSITORY}/releases"
ASSET_NAME = "WC3ObjectEditor-windows-x64.zip"
BUNDLE_NAME = "WC3ObjectEditor"
EXE_NAME = BUNDLE_NAME + ".exe"
HELPER_NAME = BUNDLE_NAME + "Updater.exe"
BUNDLE_ITEMS = (EXE_NAME, HELPER_NAME, "MPQEditor.exe", "_internal")
# Also checked by the release workflow before the Windows ZIP is published.
BUNDLE_DATA_FILES = (
    "APIs/README.md", "APIs/TriggerAPI.w3x",
    "APIs/TriggerAPI/Chat.j", "APIs/TriggerAPI/Chat.md", "APIs/TriggerAPI/Multiplayer.j",
)
STAGE_PREFIX = ".wc3-update-"
CHUNK_SIZE = 1024 * 1024
MAX_ARCHIVE_SIZE = 1024 ** 3
MAX_UNPACKED_SIZE = 3 * 1024 ** 3
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Download:
    url: str
    size: int
    sha256: str


class DownloadCancelled(Exception):
    pass


def _version(value: str) -> tuple[int, int, int]:
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", value)
    if not match:
        raise ValueError(f"Неизвестный формат версии: {value}")
    return tuple(int(part) for part in match.groups())


def check_update() -> dict | None:
    request = urllib.request.Request(
        f"https://api.github.com/repos/{REPOSITORY}/releases/latest",
        headers={"Accept": "application/vnd.github+json", "User-Agent": BUNDLE_NAME},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        release = json.load(response)
    if release.get("draft") or release.get("prerelease"):
        return None
    return release if _version(release.get("tag_name", "")) > _version(VERSION) else None


def release_url(release: dict) -> str:
    tag = release["tag_name"]
    _version(tag)
    return f"{RELEASES_URL}/tag/{tag}"


def open_release(release: dict) -> None:
    webbrowser.open(release_url(release))


def download_info(release: dict) -> Download | None:
    tag = release["tag_name"]
    _version(tag)
    url = f"{RELEASES_URL}/download/{tag}/{ASSET_NAME}"
    for asset in release.get("assets", []):
        if asset.get("name") != ASSET_NAME or asset.get("state") != "uploaded":
            continue
        digest = re.fullmatch(r"sha256:([0-9a-f]{64})", asset.get("digest") or "")
        size = asset.get("size")
        if digest and type(size) is int and 0 < size <= MAX_ARCHIVE_SIZE and asset.get("browser_download_url") == url:
            return Download(url, size, digest[1])
    return None


def install_directory() -> Path | None:
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return None
    executable = Path(sys.executable).resolve()
    if executable.name.casefold() != EXE_NAME.casefold():
        return None
    return executable.parent if (executable.parent / HELPER_NAME).is_file() else None


class _GitHubAssetRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urlsplit(newurl)
        if url.scheme != "https" or url.hostname not in {
                "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}:
            raise ValueError("Неожиданный адрес перенаправления GitHub.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _check_cancelled(cancelled):
    if cancelled.is_set():
        raise DownloadCancelled()


def _download(info, archive, cancelled, progress):
    opener = urllib.request.build_opener(_GitHubAssetRedirect())
    request = urllib.request.Request(info.url, headers={"User-Agent": BUNDLE_NAME})
    digest = hashlib.sha256()
    received = 0
    with opener.open(request, timeout=10) as response, archive.open("xb") as output:
        while True:
            _check_cancelled(cancelled)
            chunk = response.read(CHUNK_SIZE)
            if not chunk:
                break
            received += len(chunk)
            if received > info.size:
                raise ValueError("Размер скачанного архива не совпадает с данными GitHub.")
            output.write(chunk)
            digest.update(chunk)
            progress(received * 100 // info.size)
    if received != info.size or not hmac.compare_digest(digest.hexdigest(), info.sha256):
        raise ValueError("Контрольная сумма или размер архива не совпадают с данными GitHub.")


def _unpack(archive, payload, cancelled):
    with zipfile.ZipFile(archive) as package:
        entries = package.infolist()
        if sum(entry.file_size for entry in entries) > MAX_UNPACKED_SIZE:
            raise ValueError("Слишком большой архив обновления.")
        paths = set()
        for entry in entries:
            _check_cancelled(cancelled)
            name = entry.filename.replace("\\", "/")
            parts = name.removesuffix("/").split("/")
            if (parts[0] != BUNDLE_NAME or any(
                part in {"", ".", ".."} or part.endswith((" ", "."))
                or PureWindowsPath(part).is_reserved()
                or any(char in part for char in ':*?"<>|')
                for part in parts
            )):
                raise ValueError(f"Недопустимый путь в архиве обновления: {entry.filename}")
            if len(parts) == 1 and name.endswith("/"):
                continue
            if len(parts) < 2 or parts[1] not in BUNDLE_ITEMS:
                raise ValueError(f"Неизвестный компонент обновления: {entry.filename}")
            key = tuple(part.casefold() for part in parts)
            if key in paths:
                raise ValueError(f"Дублирующийся путь в архиве: {entry.filename}")
            paths.add(key)
            target = payload.joinpath(*parts[1:])
            if name.endswith("/"):
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with package.open(entry) as source, target.open("xb") as output:
                for chunk in iter(lambda: source.read(CHUNK_SIZE), b""):
                    _check_cancelled(cancelled)
                    output.write(chunk)
    internal = payload / "_internal"
    if (not all((payload / name).is_file() for name in BUNDLE_ITEMS[:-1])
            or not (internal / "base_library.zip").is_file()
            or not all((internal / Path(*name.split("/"))).is_file()
                       for name in BUNDLE_DATA_FILES)):
        raise ValueError("В архиве отсутствуют компоненты Windows-сборки.")


def prepare_update(directory, info, cancelled, progress) -> Path:
    stage = Path(mkdtemp(prefix=STAGE_PREFIX, dir=directory))
    try:
        if shutil.disk_usage(directory).free < info.size:
            raise OSError("Недостаточно места для скачивания обновления.")
        archive = stage / ASSET_NAME
        _download(info, archive, cancelled, progress)
        progress(-1)
        _unpack(archive, stage / "payload", cancelled)
        archive.unlink()
        # The installer must keep running while its installed copy is replaced.
        shutil.copyfile(directory / HELPER_NAME, stage / HELPER_NAME)
        _check_cancelled(cancelled)
        return stage
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise


def launch_update(stage: Path) -> None:
    log = log_directory() / "update.log"
    subprocess.Popen(
        [str(stage / HELPER_NAME), str(stage), str(os.getpid()), str(log)],
        cwd=stage.parent,
        env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"},
        creationflags=subprocess.DETACHED_PROCESS,
        close_fds=True,
    )


def cleanup_completed_updates(directory: Path) -> None:
    for stage in directory.glob(STAGE_PREFIX + "*"):
        if stage.is_symlink() or stage.is_junction() or not (stage / ".completed").is_file():
            continue
        # Leave the marker until the helper's executable is unlocked.
        with suppress(OSError):
            (stage / HELPER_NAME).unlink(missing_ok=True)
            shutil.rmtree(stage)
