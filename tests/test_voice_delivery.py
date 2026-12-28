import json
import sqlite3
import unittest
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

from core.unit_voices import sound_sets, unit_rows
from core.voice_reference import RATE, prepare_sample, store_sample
from core.voice_studio import Voice, dialogue, read_profiles
from voice.worker import cached_audio, clone_prompt, process, read_reference


class VoiceDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.voice = Voice("Страж", "ru_dmitriy", emotion="calm")
        self.audio = 0.2 * np.sin(np.arange(RATE) * 0.05)

    def test_catalogue_uses_unit_sound_and_localized_object(self):
        rows = [
            {
                "SoundName": "FootmanYesAttack",
                "DirectoryBase": "Units/Human/Footman",
                "FileNames": "A.wav,a.wav,../outside.wav,B.wav,missing.wav",
            }
        ]
        sets = sound_sets(rows, lambda name: None if "missing" in name else "game.mpq")
        db = self.root / "units.db"
        con = sqlite3.connect(db)
        con.executescript("""CREATE TABLE unit (object_id,name,Propernames,campaign,"comment(s)",Art,race,unitSound,_level);
        INSERT INTO unit VALUES ('hfoo','Пехотинец','',0,'Footman','BTNFoot.blp','human','FOOTMAN',1),
        ('xxxx','Другой','',0,'Other','Other.blp','human','Other',1);""")
        con.close()
        (unit,) = unit_rows(db, sets, "ru")
        self.assertEqual(
            (unit.label, unit.art, unit.race), ("Пехотинец", "BTNFoot.blp", "human")
        )
        self.assertEqual(len(unit.clips), 2)
        self.assertEqual(unit_rows(db, sets, "en")[0].label, "Footman")

    def test_pool_all_segments(self):
        payload, seconds, _ = prepare_sample(
            [(self.audio * 32000).astype("<i2").tobytes()] * 24, unit=True
        )
        self.assertGreater(seconds, 25)
        recording = read_reference(self.root, store_sample(self.root, payload))

        class Vector(np.ndarray):
            def float(self):
                return self

            def to(self, dtype):
                return self.astype(dtype)

        chunks = []

        def encode(ref_audio, ref_text, x_vector_only_mode):
            chunks.append(len(ref_audio[0]))
            self.assertTrue(x_vector_only_mode)
            self.assertIsNone(ref_text)
            return [
                SimpleNamespace(
                    ref_spk_embedding=np.array([float(len(chunks))]).view(Vector)
                )
            ]

        (item,) = clone_prompt(
            SimpleNamespace(create_voice_clone_prompt=encode), recording, ""
        )
        self.assertEqual(sum(chunks), len(recording[0]))
        self.assertEqual(len(chunks), 3)
        self.assertEqual(item.ref_spk_embedding[0], 2)

    def test_emotion_override(self):
        tasks = dialogue(
            "[Страж] {Ярость} Стой!\n{Нейтрально} Иди.\nЗдесь.", self.voice, []
        )
        self.assertEqual([t["emotion"] for t in tasks], ["anger", "neutral", "calm"])
        self.assertEqual(tasks[0]["text"], "Стой!")
        with self.assertRaisesRegex(ValueError, "Строка 2"):
            dialogue("Да.\n{Ошибка} Нет.", self.voice, [])

    def test_profiles(self):
        data = asdict(self.voice)
        del data["emotion"], data["effect_amount"]
        (old,) = read_profiles(json.dumps([data]))
        self.assertEqual((old.emotion, old.effect_amount), ("neutral", 100))
        for invalid in [
            {"effect_amount": 101},
            {"effect_amount": True},
            {"emotion": "bad"},
        ]:
            self.assertFalse(read_profiles(json.dumps([data | invalid])))

    def test_effect_bypass_and_emotions(self):
        def audio(*args):
            return process(self.audio, 100, 0, 100, *args)

        clean = audio("clean")
        np.testing.assert_array_equal(clean, audio("dragon", "neutral", 0))
        self.assertFalse(
            np.array_equal(audio("dragon", "neutral", 50), audio("dragon"))
        )
        for key in ("anger", "fear", "sadness", "joy", "whisper", "calm"):
            self.assertFalse(np.array_equal(clean, audio("clean", key)))

    def test_only_design_recomputes_emotional_speech(self):
        for engine in ("design", "silero"):
            render = Mock(return_value=self.audio)
            task = Voice("Страж", "ru_dmitriy", engine=engine, prompt="Low").task(
                "Стой!"
            ) | {"reuse": True}
            cached_audio(self.root, task, render)
            _, hit = cached_audio(self.root, task | {"emotion": "joy"}, render)
            self.assertEqual(hit, engine == "silero")
