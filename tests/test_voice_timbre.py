import json
import unittest
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from core.voice_studio import Voice, read_profiles
from voice.worker import (
    RATE,
    cached_audio,
    match_voice,
    process,
    split_reference,
    voice_features,
)


class TimbreTests(unittest.TestCase):
    def setUp(self):
        t = np.arange(RATE) / RATE
        self.audio = 0.4 * np.sin(2 * np.pi * 160 * t)
        self.ref = voice_features(0.4 * np.sin(2 * np.pi * 140 * t), True)

    def test_voiced_pitch_and_bounded_shift(self):
        self.assertAlmostEqual(self.ref[0], 140, delta=2)
        matched, shift, tone = match_voice(self.audio, self.ref, 100, 0)
        self.assertAlmostEqual(shift, 12 * np.log2(140 / 160), delta=0.2)
        self.assertEqual(matched.shape, self.audio.shape)
        self.assertTrue(np.isfinite(matched).all())
        pcm = process(matched, 100, shift, 100, "clean", tone=tone)
        self.assertEqual(pcm.dtype, np.dtype("<i2"))
        self.assertTrue(pcm.any())
        _, shift, _ = match_voice(self.audio[::2], self.ref, 100, 0)
        self.assertLessEqual(abs(shift), 3)

    def test_silence_noise_and_bypass(self):
        for source in (
            np.zeros(RATE),
            np.zeros(5),
            np.random.default_rng(31).normal(size=RATE),
        ):
            self.assertIsNone(voice_features(source))
            result, shift, _ = match_voice(source, self.ref, 80, 60)
            self.assertIs(result, source)
            self.assertEqual(shift, 0)
        self.assertIs(match_voice(self.audio, self.ref, 0, -1)[0], self.audio)
        self.assertIs(match_voice(self.audio, None, 100, 100)[0], self.audio)

    def test_growl_is_repeatable_and_respects_gaps(self):
        x = self.audio.copy()
        x[6000:18000] = 0
        y, _, _ = match_voice(x, self.ref, 0, 65)
        self.assertFalse(np.array_equal(x, y))
        np.testing.assert_array_equal(y, match_voice(x, self.ref, 0, 65)[0])
        np.testing.assert_array_equal(y[6000:18000], 0)
        clean, _, _ = match_voice(x, self.ref, 80, 0)
        auto, _, _ = match_voice(x, self.ref, 80, -1)
        np.testing.assert_allclose(clean, auto, atol=1e-6)

    def test_pauses_keep_complete_audio(self):
        x = np.ones(RATE * 30)
        for t in (10, 20):
            x[t * RATE + 4000 : t * RATE + 10000] = 0
        parts = split_reference(x, RATE)
        self.assertEqual(len(parts), 3)
        self.assertTrue(all(p[-1] == 0 for p in parts[:-1]))
        np.testing.assert_array_equal(np.concatenate(parts), x)

    def test_profile_and_raw_cache(self):
        v = Voice(
            "Страж",
            "VoiceClone",
            engine="clone",
            reference="a" * 64,
            timbre=70,
            growl=63,
        )
        self.assertEqual(read_profiles(json.dumps([asdict(v)])), [v])
        for bad in [{"growl": -2}, {"timbre": True}, {"growl": 101}]:
            self.assertFalse(read_profiles(json.dumps([asdict(v) | bad])))
        task = v.task("Да.") | {"reuse": True}
        with TemporaryDirectory() as root:
            cached_audio(Path(root), task, lambda _: self.audio)
            _, hit = cached_audio(
                Path(root), task | {"timbre": 0, "growl": 0}, self.fail
            )
            self.assertTrue(hit)
