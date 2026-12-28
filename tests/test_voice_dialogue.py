import json
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from core.voice_dialogue import Line, mix_dialogue, signature, subtitles, timeline
from core.voice_reference import prepare_sample, speech_passages, store_sample
from core.voice_studio import Voice, read_profiles
from core.voice_takes import RATE, read_pcm
from voice.worker import cached_audio, passage, write_audio


class DialogueTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.voice = Voice("Страж", "ru_dmitriy")

    def test_mix_silence_and_both_subtitles(self):
        lines = []
        for i in range(2):
            path = self.root / f"{i}.wav"
            write_audio(path, np.full(RATE, 500 + i, dtype="<i2"))
            line = Line(
                self.voice.task("Стой!"),
                subtitle="Стой!",
                translation="Stop!",
                pause=400 if not i else 0,
            )
            line.bind(path)
            lines.append(line)
        self.assertEqual(list(timeline(lines)), [(0, 22050), (30870, 52920)])
        target = self.root / "out.wav"
        mix_dialogue(lines, target)
        x = read_pcm(target)
        self.assertEqual(len(x), 52920)
        self.assertFalse(x[RATE:30870].any())
        self.assertEqual(x[-1], 501)
        self.assertIn("00:00:01,400 --> 00:00:02,400", subtitles(lines))
        self.assertIn("Страж: Stop!", subtitles(lines, True))
        lines[0].translation = ""
        with self.assertRaises(ValueError):
            subtitles(lines, True)
        lines[0].frames = 1
        with self.assertRaises(ValueError):
            mix_dialogue(lines, target)
        np.testing.assert_array_equal(read_pcm(target), x)

    def test_reuse_keys(self):
        t = self.voice.task("Реплика")
        self.assertEqual(
            signature(t), signature(t | {"seconds": 1, "reuse": True, "original": "A"})
        )
        for field, value in [
            ("speed", 101),
            ("text", "замена"),
            ("emotion", "joy"),
            ("role", "Другой"),
        ]:
            self.assertNotEqual(signature(t), signature(t | {field: value}))

    def test_context_prompt_and_cache(self):
        pcm = np.full(24000 * 3, 1600, dtype="<i2").tobytes()
        payload, *_ = prepare_sample([pcm] * 9, unit=True)
        key = store_sample(self.root, payload)
        full, rate = passage(self.root, key, 0, 0)
        spans = speech_passages((full * 32768).astype("<i2").tobytes())
        self.assertGreater(len(spans), 2)
        self.assertEqual(sum(b - a for a, b in spans), len(full))
        self.assertTrue(all(full[a] == 0 for a, b in spans[1:]))
        v = Voice(
            "Герой", "VoiceClone", engine="clone", reference=key, transcript="В путь!"
        )
        for start, end in spans[:2]:
            sample, _ = passage(self.root, key, start, end)
            np.testing.assert_array_equal(sample, full[start:end])
            current = replace(v, start_frame=start, end_frame=end)
            self.assertEqual(read_profiles(json.dumps([asdict(current)])), [current])
            task = current.task("Да!") | {"reuse": True}
            self.assertFalse(
                cached_audio(self.root, task, lambda _, sample=sample: sample)[1]
            )
            self.assertTrue(cached_audio(self.root, task, self.fail)[1])
        self.assertFalse(read_profiles(json.dumps([asdict(replace(v, end_frame=-5))])))
        with self.assertRaises(ValueError):
            passage(self.root, key, rate, len(full) + 1)
