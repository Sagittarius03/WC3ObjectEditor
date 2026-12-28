import json
import unittest
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from core.map_db import MapSession
from core.release_optimizer import read_import_table
from core.voice_studio import EFFECTS, Voice, dialogue, import_take, read_profiles
from voice.worker import cached_audio, process, verify, write_audio


class VoiceStudioTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.hero = Voice("Герой", "ru_igor", speed=90)
        self.raw = np.random.default_rng(1).normal(size=24000).astype(np.float32)

    def test_roles_and_current_settings(self):
        other = Voice("Страж", "ru_dmitriy", effect="helmet")
        tasks = dialogue("Стой!\n\n[страж] Кто здесь?", self.hero, [other])
        self.assertEqual(tasks, [self.hero.task("Стой!"), other.task("Кто здесь?")])
        for invalid in ("", "[Страж]", "[Другой] Кто?", "я" * 351, "да\n" * 101):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                dialogue(invalid, self.hero, [other])

    def test_profile_validation(self):
        self.assertEqual(read_profiles(json.dumps([asdict(self.hero)])), [self.hero])
        for data in (
            "{",
            "null",
            "[{}]",
            json.dumps([dict(asdict(self.hero), speed=0)]),
        ):
            self.assertEqual(read_profiles(data), [])

    def test_cache_reuses_source_only_for_same_voice_and_line(self):
        task = dict(self.hero.task("Привет"), reuse=True)

        def render(_):
            return self.raw

        self.assertFalse(cached_audio(self.root, task, render)[1])
        data, hit = cached_audio(
            self.root, dict(task, pitch=3, effect="ghost"), self.fail
        )
        self.assertTrue(hit)
        np.testing.assert_array_equal(data, self.raw)
        for changes in (
            {"reuse": False},
            {"text": "Ура"},
            {"speaker": "ru_dmitriy"},
        ):
            self.assertFalse(cached_audio(self.root, dict(task, **changes), render)[1])

    def test_effects_and_tempo(self):
        for effect in EFFECTS:
            with self.subTest(effect=effect):
                pcm = process(self.raw, 125, -2, 80, effect)
                self.assertEqual(pcm.dtype, np.dtype("<i2"))
                self.assertTrue(pcm.any())
                if effect == "clean":
                    self.assertAlmostEqual(len(pcm), 17640, delta=2)
        with self.assertRaises(ValueError):
            process(np.zeros(1024), 100, 0, 100, "clean")

    def test_model_integrity(self):
        path = self.root / "broken.pt"
        path.write_bytes(b"broken")
        with self.assertRaises(ValueError):
            verify(path)

    def test_import_preserves_previous_take(self):
        path = self.root / "scene.w3x"
        path.touch()
        session = MapSession(path)
        session.extracted_dir.mkdir(parents=True)
        take = self.root / "batch" / "0.wav"
        take.parent.mkdir()
        write_audio(take, process(self.raw, 100, 0, 100, "clean"))
        first = import_take(session, take)
        original = take.read_bytes()
        write_audio(take, process(self.raw, 100, 0, 100, "ghost"))
        second = import_take(session, take)
        self.assertNotEqual(first, second)
        names = read_import_table(session.extracted_dir / "war3map.imp")[1]
        self.assertEqual({name for _, name in names}, {first, second})
        self.assertEqual(
            session.extracted_dir.joinpath(*first.split("\\")).read_bytes(), original
        )


class VoiceEngineTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.actor = Voice(
            "Вестник",
            "VoiceDesign",
            engine="design",
            prompt="Мягкий голос",
            seed=999999,
        )
        self.task = self.actor.task("Ветер стих.")

    def test_profiles_and_old_settings(self):
        self.assertEqual(read_profiles(json.dumps([asdict(self.actor)])), [self.actor])
        self.assertEqual(
            read_profiles('[{"name":"A","speaker":"ru_igor"}]')[0].engine, "silero"
        )
        with self.assertRaises(ValueError):
            Voice("Герой", "VoiceDesign", engine="design").task("Стой!")

    def test_separate_runtime_and_candidates(self):
        from core.voice_studio import QWEN, interpreter, plan_batch

        cpu = interpreter(self.root)
        cpu.parent.mkdir(parents=True)
        cpu.touch()
        (self.root / "v5_cis_base.pt").touch()
        basic = Voice("A", "ru_igor").task("Стой!")
        self.assertEqual(plan_batch(self.root, [basic])[0], cpu)
        with self.assertRaisesRegex(ValueError, "Qwen"):
            plan_batch(self.root, [self.task])
        gpu = interpreter(self.root, True)
        gpu.parent.mkdir(parents=True)
        gpu.touch()
        model = self.root / QWEN["design"]["folder"]
        (model / "speech_tokenizer").mkdir(parents=True)
        for name in (
            "model.safetensors",
            "speech_tokenizer/model.safetensors",
            ".ready",
        ):
            (model / name).touch()
        exe, tasks = plan_batch(self.root, [self.task], 3)
        self.assertEqual(exe, gpu)
        self.assertEqual([t["seed"] for t in tasks], [999999, 1, 2])
        self.assertEqual(plan_batch(self.root, [basic, self.task])[0], gpu)
        with self.assertRaises(ValueError):
            plan_batch(self.root, [basic, self.task], 3)

    def test_memory_limits(self):
        from voice.worker import check_memory

        check_memory("custom", 4096)
        with self.assertRaisesRegex(ValueError, "Silero"):
            check_memory("design", 4096)

    def test_different_prompts_and_seeds_do_not_share_cache(self):
        task = dict(self.task, reuse=True)

        def render(_):
            return np.ones(1024, dtype=np.float32)

        for changes in ({}, {"prompt": "Резкий голос"}, {"seed": 4}):
            self.assertFalse(cached_audio(self.root, dict(task, **changes), render)[1])
        self.assertTrue(cached_audio(self.root, task, self.fail)[1])
