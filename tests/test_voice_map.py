import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

from core.map_db import MapSession
from core.voice_dialogue import signature
from core.voice_map import map_voices, sound_action
from core.voice_studio import QWEN, Voice, import_take, interpreter, plan_batch
from voice.worker import cached_audio, write_audio


class VoiceMapTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def test_import_dialogue_keeps_previous_and_lists_duration(self):
        path = self.root / "map.w3x"
        path.touch()
        session = MapSession(path)
        session.extracted_dir.mkdir(parents=True)
        audio = self.root / "preview.wav"
        write_audio(audio, np.full(22050, 300, dtype="<i2"))
        for _ in range(2):
            import_take(session, audio, dialogue_name="Scene1")
        self.assertEqual(
            map_voices(session.extracted_dir),
            [
                (r"Voice\Dialogue_Scene1.wav", 1000),
                (r"Voice\Dialogue_Scene1_1.wav", 1000),
            ],
        )
        with self.assertRaises(ValueError):
            import_take(session, audio, dialogue_name="../outside")

    def test_action_modes_and_validation(self):
        clip = r"Voice\Dialogue_Gate.wav"
        normal = sound_action(clip, 2100)
        self.assertIn(r'"Voice\\Dialogue_Gate.wav"', normal)
        self.assertIn("SetSoundDuration(bj_lastPlayedSound, 2100)", normal)
        self.assertNotIn("AttachSound", normal)
        self.assertIn(
            "SetSoundPosition(bj_lastPlayedSound, -35.0, 0.0, 78.0)",
            sound_action(clip, 1000, point=(-35, 0, 78)),
        )
        self.assertIn(
            "AttachSoundToUnit(bj_lastPlayedSound, GetTriggerUnit())",
            sound_action(clip, 1000, unit="GetTriggerUnit()"),
        )
        cj = sound_action(clip, 1000, unit="gg_unit_Hfoo_0022", cjass=True)
        self.assertIn("AttachSoundToUnit(bj_lastPlayedSound, gg_unit_Hfoo_0022);", cj)
        self.assertNotIn("call ", cj)
        for name in ["..\\no.wav", 'Voice\\bad".wav', "Voice\\nested\\bad.wav"]:
            with self.assertRaises(ValueError):
                sound_action(name, 1)
        with self.assertRaises(ValueError):
            sound_action(clip, 1, unit="gg_unit_\nfoo()")

    def test_variants_cache_and_legacy(self):
        key = "a" * 64
        voice = Voice("Герой", "VoiceClone", engine="clone", reference=key)
        for path in (
            interpreter(self.root, True),
            self.root / "references" / (key + ".wav"),
            *[
                self.root / QWEN["clone"]["folder"] / name
                for name in (
                    ".ready",
                    "model.safetensors",
                    "speech_tokenizer/model.safetensors",
                )
            ],
        ):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        task = voice.task("Стой!") | {"reuse": True}
        _, variants = plan_batch(self.root, [task], 3)
        self.assertEqual([v["seed"] for v in variants], [1, 2, 3])
        self.assertEqual(signature(task), signature(task | {"seed": 0}))
        cached_audio(self.root, task | {"seed": 0}, lambda _: np.ones(100))
        self.assertTrue(cached_audio(self.root, variants[0], self.fail)[1])
        self.assertFalse(
            cached_audio(self.root, variants[1], lambda _: np.ones(100))[1]
        )

    def test_first_open_and_new_character(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication

        from ui.voice_studio import VoiceStudio

        app = QApplication.instance() or QApplication([])
        settings = QSettings(str(self.root / "test.ini"), QSettings.IniFormat)
        with patch("ui.voice_studio.QSettings", return_value=settings):
            w = VoiceStudio(root=self.root)
            self.assertEqual(w.backend.currentData(), "clone")
            self.assertEqual(w.script_tasks("[Командир] Стой!")[0]["engine"], "silero")
            w.show_profile(w.profiles[0])
            self.assertEqual(w.backend.currentData(), "silero")
            w.new_profile()
            self.assertEqual(w.speaker.currentData(), "VoiceClone")
            self.assertEqual(w.variants.value(), 1)
            self.assertEqual(settings.value("studio/voices", "[]"), "[]")
            w.deleteLater()
            app.processEvents()
