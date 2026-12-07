"""Check GitHub Releases and open the latest published build."""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
import webbrowser
from utils.version import VERSION

REPOSITORY = "Sagittarius03/WC3ObjectEditor"


def _version(value: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", value))


def latest_release() -> dict:
    request = urllib.request.Request(
        f"https://api.github.com/repos/{REPOSITORY}/releases/latest",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "WC3ObjectEditor"},
    )
    with urllib.request.urlopen(request, timeout=8) as response:
        data = json.loads(response.read().decode("utf-8"))
    if data.get("draft") or data.get("prerelease"):
        raise ValueError("GitHub вернул не стабильный релиз")
    return data


def check_update() -> tuple[dict | None, str | None]:
    try:
        release = latest_release()
        tag = release.get("tag_name", "")
        if not tag:
            return None, "В релизе GitHub отсутствует номер версии."
        if _version(tag) <= _version(VERSION):
            return None, None
        return release, None
    except (OSError, urllib.error.URLError, ValueError, json.JSONDecodeError) as exc:
        return None, str(exc)


def open_release(release: dict | None = None) -> None:
    url = (release or {}).get("html_url") or f"https://github.com/{REPOSITORY}/releases/latest"
    webbrowser.open(url)
