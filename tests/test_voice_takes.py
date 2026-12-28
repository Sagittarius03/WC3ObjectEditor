import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

from core.voice_takes import RATE, edit_pcm, move_takes, read_pcm, save_edit
from voice.worker import write_audio


class TakeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.library = self.root / "takes"
        self.trash = self.root / "take-trash" / "group"
        self.path = self.library / "batch" / "0.wav"
        self.path.parent.mkdir(parents=True)
        self.samples = np.full(RATE, 600, dtype="<i2")
        write_audio(self.path, self.samples)
        self.data = {"role": "Разведчик", "seconds": 1, "text": "Мы здесь"}
        self.path.with_suffix(".json").write_text(json.dumps(self.data))

    def test_versions_link_first_take_and_keep_original(self):
        meta, info = save_edit(self.path, self.data, "trim", (0, RATE // 2))
        second, data = save_edit(meta.with_suffix(".wav"), info, "out", (10, 700))
        self.assertEqual(info["seconds"], 0.5)
        self.assertEqual(data["source"], "batch/0.wav")
        self.assertTrue(data["changed_words"])
        self.assertEqual(json.loads(second.read_text(encoding="utf8")), data)
        self.assertEqual(read_pcm(second.with_suffix(".wav"))[699], 0)
        self.assertEqual(read_pcm(meta.with_suffix(".wav"))[699], 600)
        np.testing.assert_array_equal(read_pcm(self.path), self.samples)

    def test_envelope_and_normalization_only_inside_span(self):
        fade = edit_pcm(self.samples, "in", (200, 1000))
        self.assertEqual(list(fade[[199, 200, 999, 1000]]), [600, 0, 600, 600])
        self.samples[333] = -32768
        norm = edit_pcm(self.samples, "norm", (200, 1000))
        self.assertEqual(norm[333], -29204)
        self.assertEqual(norm[1000], 600)
        with self.assertRaises(ValueError):
            edit_pcm(np.zeros(100, dtype="<i2"), "norm")

    def test_cut_and_replace(self):
        cut = edit_pcm(self.samples, "cut", (100, 500))
        self.assertEqual(len(cut), RATE - 400)
        clip = np.full(800, -800, dtype="<i2")
        replaced = edit_pcm(self.samples, "replace", (100, 500), clip)
        self.assertEqual(len(replaced), RATE + 400)
        self.assertEqual(replaced[300], -800)
        self.assertEqual(replaced[-1], 600)
        for op, span in (
            ("trim", None),
            ("cut", (0, RATE)),
            ("in", (9, 3)),
            ("replace", (2, 4)),
        ):
            with self.assertRaises(ValueError):
                edit_pcm(self.samples, op, span)

    def test_delete_restore_batch_and_preserve_unrelated_files(self):
        meta, _ = save_edit(self.path, self.data, "trim", (0, 8000))
        paths = [self.path, meta.with_suffix(".wav")]
        other = self.path.parent / "extra.txt"
        other.write_bytes(b"keep")
        move_takes(paths, self.library, self.trash)
        self.assertFalse(meta.exists())
        self.assertFalse(self.path.exists())
        self.assertEqual(other.read_bytes(), b"keep")
        archived = list(self.trash.glob("*/*.wav"))
        move_takes(archived, self.trash, self.library)
        for path in paths:
            self.assertTrue(path.is_file())
            self.assertTrue(path.with_suffix(".json").is_file())

    def test_move_failure_rolls_back(self):
        rename = Path.rename

        def fail_metadata(path, target):
            if path.suffix == ".json":
                raise PermissionError
            return rename(path, target)

        with (
            patch.object(Path, "rename", fail_metadata),
            self.assertRaises(PermissionError),
        ):
            move_takes([self.path], self.library, self.trash)
        self.assertTrue(self.path.is_file())
        self.assertTrue(self.path.with_suffix(".json").is_file())

    def test_restore_conflict_does_not_overwrite(self):
        move_takes([self.path], self.library, self.trash)
        self.path.parent.mkdir(exist_ok=True)
        self.path.write_bytes(b"new")
        archived = self.trash / "batch" / "0.wav"
        with self.assertRaises(ValueError):
            move_takes([archived], self.trash, self.library)
        self.assertEqual(self.path.read_bytes(), b"new")
        np.testing.assert_array_equal(read_pcm(archived), self.samples)

    def test_edits_select_only_latest_take_before_delete(self):
        import os

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QSettings
        from PySide6.QtMultimedia import QMediaPlayer
        from PySide6.QtWidgets import QApplication

        from core.voice_studio import Voice
        from ui.voice_studio import VoiceStudio

        app = QApplication.instance() or QApplication([])
        data = dict(Voice("Страж", "ru_dmitriy").task("Мы здесь"), seconds=1)
        self.path.with_suffix(".json").write_text(json.dumps(data))
        settings = QSettings(str(self.root / "test.ini"), QSettings.IniFormat)
        with (
            patch("ui.voice_studio.QSettings", return_value=settings),
            patch.object(QMediaPlayer, "setSource"),
        ):
            studio = VoiceStudio(root=self.root)
            studio.edit_take("norm")
            studio.edit_take("norm")
            self.assertEqual(studio.takes.count(), 3)
            self.assertEqual(len(studio.takes.selectedItems()), 1)
            studio.delete_takes()
            self.assertEqual(studio.takes.count(), 2)
            self.assertTrue(self.path.is_file())
            studio.restore_takes()
            self.assertEqual(studio.takes.count(), 3)
            self.assertEqual(len(studio.takes.selectedItems()), 1)
            studio.deleteLater()
            app.processEvents()
