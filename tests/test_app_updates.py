import hashlib
import io
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch
import zipfile

from core.api_packages import install_bundled_packages, packages
from utils.github_updates import (
    ASSET_NAME, BUNDLE_DATA_FILES, BUNDLE_ITEMS, EXE_NAME, HELPER_NAME,
    RELEASES_URL, Download, DownloadCancelled, download_info, prepare_update,
)
from utils.update_installer import install_update


def package_bytes(extra=None):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for filename in BUNDLE_ITEMS[:-1]:
            archive.writestr(f"WC3ObjectEditor/{filename}", b"new")
        archive.writestr("WC3ObjectEditor/_internal/base_library.zip", b"new library")
        for filename in BUNDLE_DATA_FILES:
            archive.writestr(f"WC3ObjectEditor/_internal/{filename}", b"new")
        if extra:
            archive.writestr(extra, b"invalid")
    return output.getvalue()


class PortableUpdateTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.install = Path(temporary.name)
        for name in BUNDLE_ITEMS[:-1]:
            (self.install / name).write_bytes(b"old")
        (self.install / "_internal").mkdir()
        (self.install / "_internal" / "old.dll").write_bytes(b"old library")
        (self.install / "MyMap.w3x").write_bytes(b"map")

    def prepare(self, payload, digest=None, cancelled=None):
        info = Download(
            f"{RELEASES_URL}/download/v99.0.0/{ASSET_NAME}", len(payload),
            digest or hashlib.sha256(payload).hexdigest(),
        )
        fake = io.BytesIO(payload)
        with patch("utils.github_updates.urllib.request.build_opener") as opener:
            opener.return_value.open.return_value = fake
            return prepare_update(self.install, info, cancelled or Event(), lambda _: None)

    def test_checks_asset_origin_and_digest(self):
        asset = {
            "name": ASSET_NAME, "state": "uploaded", "size": 123,
            "digest": "sha256:" + "a" * 64,
            "browser_download_url": f"{RELEASES_URL}/download/v99.0.0/{ASSET_NAME}",
        }
        release = {"tag_name": "v99.0.0", "assets": [asset]}
        self.assertIsNotNone(download_info(release))
        asset["browser_download_url"] = f"https://example.com/{ASSET_NAME}"
        self.assertIsNone(download_info(release))

    def test_download_checks_checksum_and_rejects_traversal(self):
        with self.assertRaises(ValueError):
            self.prepare(package_bytes(), digest="0" * 64)
        with self.assertRaises(ValueError):
            self.prepare(package_bytes("WC3ObjectEditor/_internal/../../MyMap.w3x"))
        self.assertEqual(list(self.install.glob(".wc3-update-*")), [])
        self.assertEqual((self.install / "MyMap.w3x").read_bytes(), b"map")

    def test_interrupted_download_cleans_up(self):
        cancelled = Event()
        cancelled.set()
        with self.assertRaises(DownloadCancelled):
            self.prepare(package_bytes(), cancelled=cancelled)
        self.assertEqual(list(self.install.glob(".wc3-update-*")), [])

    def test_replaces_only_application_components(self):
        stage = self.prepare(package_bytes())
        self.assertEqual((stage / HELPER_NAME).read_bytes(), b"old")
        calls = []
        install_update(stage, restart=calls.append)
        self.assertEqual(calls, [self.install])
        self.assertEqual((self.install / EXE_NAME).read_bytes(), b"new")
        self.assertFalse((self.install / "_internal" / "old.dll").exists())
        self.assertEqual((self.install / "MyMap.w3x").read_bytes(), b"map")

    def test_update_installs_new_chat_package_beside_custom_sources(self):
        target = self.install / "APIs"
        old = target / "TriggerAPI" / "Multiplayer.j"
        old.parent.mkdir(parents=True)
        old.write_bytes(b"personal edits")
        install_update(self.prepare(package_bytes()), restart=lambda _: None)
        source = self.install / "_internal" / "APIs"
        install_bundled_packages(source, target)
        chat = target / "TriggerAPI" / "Chat.j"
        self.assertIn(chat, packages(target))
        self.assertEqual(chat.read_bytes(), b"new")
        self.assertEqual(old.read_bytes(), b"personal edits")
        chat.write_bytes(b"edited chat")
        install_bundled_packages(source, target)
        self.assertEqual(chat.read_bytes(), b"edited chat")

    def test_restores_previous_version_when_restart_fails(self):
        stage = self.prepare(package_bytes())
        with self.assertRaisesRegex(RuntimeError, "restart failed"):
            install_update(stage, restart=Mock(side_effect=RuntimeError("restart failed")))
        self.assertEqual((self.install / EXE_NAME).read_bytes(), b"old")
        self.assertEqual((self.install / "_internal" / "old.dll").read_bytes(), b"old library")
        self.assertEqual((self.install / "MyMap.w3x").read_bytes(), b"map")


if __name__ == "__main__":
    unittest.main()
