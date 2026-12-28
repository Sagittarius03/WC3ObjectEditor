import json
import sys
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

import numpy as np

from core.voice_reference import RATE, game_clips, prepare_sample, store_sample
from core.voice_studio import Voice, read_profiles
from voice.worker import cached_audio, read_reference, synthesize_qwen


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        x = np.random.default_rng(4).normal(0, 2000, 2 * RATE).astype("<i2")
        self.payload, _, _ = prepare_sample([x.tobytes()])
        self.key = store_sample(self.root, self.payload)
        self.role = Voice(
            "Капитан",
            "VoiceClone",
            engine="clone",
            reference=self.key,
            transcript="Стой!",
        )

    def test_local_storage_and_profile(self):
        self.assertEqual(read_profiles(json.dumps([asdict(self.role)])), [self.role])
        self.assertEqual(store_sample(self.root, self.payload), self.key)
        self.assertEqual(len(list((self.root / "references").iterdir())), 1)
        audio, rate = read_reference(self.root, self.key)
        self.assertEqual(rate, RATE)
        self.assertEqual(audio.size, 2 * RATE)
        (self.root / "references" / (self.key + ".wav")).write_bytes(b"bad")
        with self.assertRaises(ValueError):
            read_reference(self.root, self.key)
        with self.assertRaises(ValueError):
            read_reference(self.root, "../bad")
        with self.assertRaises(ValueError):
            replace(self.role, reference="").task("text")

    def test_recording_limits(self):
        for invalid in ([], [bytes(2 * RATE)], [bytes(8)], [b"aa" * RATE * 26]):
            with self.assertRaises(ValueError):
                prepare_sample(invalid)
        x = np.full(RATE, 3100, dtype="<i2").tobytes()
        _, seconds, hint = prepare_sample([x, x])
        self.assertAlmostEqual(seconds, 2.2)
        self.assertTrue(hint)

    def test_clip_catalogue(self):
        with patch("core.voice_reference.MPQ") as mpq:
            mpq.return_value.listfile.return_value = [
                "Units/Human/Test/TestWhat1.wav",
                "Units/Human/Test/TestYesAttack3.wav",
                "Units/Human/Test/SoundEffect.wav",
                "Units/../TestWhat1.wav",
                "Sound/Music/Theme.mp3",
            ]
            rows = game_clips(["war3.mpq", "war3xlocal.mpq"])
            self.assertEqual(len(rows), 2)
            self.assertTrue(all(p.name == "war3xlocal.mpq" for _, _, p in rows))

    def test_cache_separates_transcripts_and_samples(self):
        def render(_):
            return np.ones(100, dtype=np.float32)

        for voice in (
            self.role,
            replace(self.role, transcript=""),
            replace(self.role, reference="b" * 64),
        ):
            task = dict(voice.task("Вперёд!"), reuse=True)
            self.assertFalse(cached_audio(self.root, task, render)[1])
            self.assertTrue(cached_audio(self.root, task, self.fail)[1])

    def test_clone_prompt_reused_between_lines(self):
        model = MagicMock()
        model.generate_voice_clone.return_value = ([np.ones(16)], RATE)
        prompts = {}
        with patch.dict(sys.modules, {"torch": MagicMock()}):
            for line in ("Один", "Два", "Три"):
                synthesize_qwen(model, self.role.task(line), self.root, prompts)
            model.create_voice_clone_prompt.assert_called_once()
            self.assertFalse(
                model.create_voice_clone_prompt.call_args.kwargs["x_vector_only_mode"]
            )
            self.assertEqual(model.generate_voice_clone.call_count, 3)
            synthesize_qwen(
                model,
                replace(self.role, transcript="").task("Нет текста"),
                self.root,
                prompts,
            )
            self.assertTrue(
                model.create_voice_clone_prompt.call_args.kwargs["x_vector_only_mode"]
            )
