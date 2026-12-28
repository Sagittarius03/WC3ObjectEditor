import json
import unittest
import zipfile
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from core.pronunciation import pronounce, validate_rules
from core.voice_pack import additions, export_pack, install_samples, read_pack
from core.voice_reference import RATE, prepare_sample, store_sample
from core.voice_studio import Voice, dialogue, read_profiles


class DictionaryTests(unittest.TestCase):
    def test_personal_rules_roles_and_original(self):
        leader = Voice("Командир", "ru_igor", lexicon={"замок": "з+амок"})
        guard = Voice("Страж", "ru_dmitriy")
        tasks = dialogue(
            "[Командир] Замок!\n[Страж] Замок!",
            leader,
            [guard],
            {"Замок": "зам+ок", "Страж": "Дозорный"},
        )
        self.assertEqual([t["text"] for t in tasks], ["з+амок!", "зам+ок!"])
        self.assertEqual([t["role"] for t in tasks], ["Командир", "Страж"])
        self.assertTrue(all(t["original"] == "Замок!" for t in tasks))
        self.assertEqual(read_profiles(json.dumps([asdict(leader)])), [leader])
        self.assertEqual(
            read_profiles('[{"name":"A","speaker":"ru_igor"}]')[0].lexicon, {}
        )

    def test_priority_boundaries_and_non_recursive_rules(self):
        rules = {"горн": "рог", "горн войны": "сигнал", "сигнал": "шум", "А.Б.": "аб"}
        self.assertEqual(
            pronounce("Горн войны и горн. Горный А.Б.", rules, {}, "silero"),
            "сигнал и рог. Горный аб",
        )
        self.assertEqual(
            pronounce("Замок, зам+ок, C++", {"замок": "з+амок"}, {}, "custom"),
            "замок, замок, C++",
        )

    def test_reject_invalid_rules_and_too_long_lines(self):
        for rules in ({"": "x"}, {"X": "x", "x": "y"}, {"x": None}, {"x": "a\nb"}):
            with self.assertRaises(ValueError):
                validate_rules(rules)
        with self.assertRaises(ValueError):
            dialogue("а а а а", Voice("A", "ru_igor"), [], {"а": "б" * 100})


class PackTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.root / "voices.zip"
        self.profile = Voice("Герой", "ru_igor", folder="Глава 1", favorite=True)
        self.common = {"Земли": "З+емли"}

    def test_reimport_does_not_duplicate(self):
        export_pack(self.path, self.root, [self.profile], self.common)
        imported, samples = read_pack(self.path)
        self.assertFalse(samples)
        self.assertEqual(imported[0].lexicon, self.common)
        self.assertEqual(additions([self.profile], imported, self.common), [])
        conflict = replace(self.profile, speed=85)
        new = additions([conflict], imported)
        self.assertEqual(new[0].name, "Герой (2)")
        self.assertFalse(additions([conflict, *new], imported))

    def test_shared_recording_survives_transfer(self):
        pcm = np.random.default_rng(9).normal(0, 2000, RATE * 2).astype("<i2").tobytes()
        payload, _, _ = prepare_sample([pcm])
        key = store_sample(self.root, payload)
        a = Voice("A", "VoiceClone", engine="clone", reference=key, transcript="Привет")
        b = replace(a, name="B", effect="demon")
        export_pack(self.path, self.root, [a, b], {})
        profiles, samples = read_pack(self.path)
        self.assertEqual(profiles, [a, b])
        self.assertEqual(list(samples), [key])
        dest = self.root / "chapter"
        install_samples(dest, profiles, samples)
        self.assertEqual((dest / "references" / (key + ".wav")).read_bytes(), payload)

    def test_damaged_or_unexpected_contents(self):
        for name in ("../bad", "references/bad.wav", "unexpected.py"):
            export_pack(self.path, self.root, [self.profile], {})
            with zipfile.ZipFile(self.path, "a") as z:
                z.writestr(name, b"extra")
            with self.assertRaises(ValueError):
                read_pack(self.path)
        self.assertFalse((self.root / "bad").exists())
        with zipfile.ZipFile(self.path, "w") as z:
            key = "a" * 64
            z.writestr(
                "voices.json",
                json.dumps(
                    {
                        "version": 1,
                        "profiles": [
                            asdict(
                                Voice("A", "VoiceClone", engine="clone", reference=key)
                            )
                        ],
                    }
                ),
            )
            z.writestr("references/" + key + ".wav", b"not a sample")
        with self.assertRaises(ValueError):
            read_pack(self.path)

    def test_missing_sample_cannot_destroy_existing_pack(self):
        self.path.write_bytes(b"old")
        with self.assertRaises(FileNotFoundError):
            export_pack(
                self.path,
                self.root,
                [Voice("A", "VoiceClone", engine="clone", reference="a" * 64)],
                {},
            )
        self.assertEqual(self.path.read_bytes(), b"old")
