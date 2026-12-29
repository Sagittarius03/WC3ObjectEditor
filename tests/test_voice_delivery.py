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

    def test_every_mood_has_an_audio_path_and_design_prompt(self):
        from core.voice_studio import EMOTIONS
        from voice.worker import design_instruction

        clean = process(self.audio, 100, 0, 100, "clean")
        for mood, label in EMOTIONS.items():
            task = dialogue("{" + label + "} Стой!", self.voice, [])[0]
            self.assertEqual(task["emotion"], mood)
            if mood != "neutral":
                self.assertNotEqual(design_instruction(task), task["prompt"])
                self.assertFalse(
                    np.array_equal(
                        clean, process(self.audio, 100, 0, 100, "clean", mood)
                    )
                )

    def test_recommended_order_and_localization_guard(self):
        from core.voice_reference import auto_sample, game_pcm, recommended_indices
        from voice.worker import write_audio

        unit = SimpleNamespace(
            sound="Thrall",
            clips=[("What", "x.wav", None), ("Warcry", "ThrallWarcry1.wav", None)]
            + [
                ("YesAttack", f"Units/ThrallYesAttack{i}.wav", None)
                for i in range(1, 5)
            ],
        )
        self.assertEqual(recommended_indices(unit), [2, 3, 4, 5, 1])
        path = self.root / "test.wav"
        write_audio(path, (self.audio[:22050] * 32767).astype("<i2"))
        pcm = game_pcm(path)
        self.assertEqual(len(pcm), RATE * 2)
        self.assertEqual(auto_sample([pcm] * 5, unit.sound)[3], "")
        self.assertEqual(
            auto_sample([pcm] * 5, unit.sound)[0],
            prepare_sample([pcm] * 5, unit=True)[0],
        )

    def test_auto_ignores_noise_and_clipping(self):
        from core.voice_reference import consistent_parts

        clean = (self.audio * 32767).astype("<i2").tobytes()
        clipped = (np.sign(self.audio) * 32767).astype("<i2").tobytes()
        selected = consistent_parts(
            [bytes(RATE * 2), clipped, clean, clean, clean, clean]
        )
        self.assertEqual(selected, [clean] * 4)

    def test_examples_check_reference_before_using_prompt(self):
        from unittest.mock import patch

        from core.voice_examples import EXAMPLES, PHRASE, local_example
        from core.voice_reference import UNIT_PROMPTS

        self.assertEqual(set(EXAMPLES), set(UNIT_PROMPTS))
        self.assertTrue(all(len(v[-1]) == len(v[-2]) == 64 for v in EXAMPLES.values()))
        sample = prepare_sample(
            [(self.audio * 32767).astype("<i2").tobytes()] * 2, unit=True
        )[0]
        key = store_sample(self.root, sample)
        with patch.dict(UNIT_PROMPTS, {"thrall": ([], key, "Один. Два.")}):
            voice, text, digest = local_example(
                self.root, "thrall", False, lambda: self.fail()
            )
            self.assertEqual(text, PHRASE)
            self.assertEqual(
                (voice.seed, voice.emotion, voice.growl, voice.timbre),
                (1, "neutral", 0, 0),
            )
            self.assertEqual(voice.transcript, "Один. Два.")
            self.assertGreater(voice.end_frame, 0)
            second, other, checksum = local_example(
                self.root, "thrall", True, lambda: self.fail()
            )
            self.assertEqual(second.emotion, "command")
            self.assertNotEqual(text, other)
            self.assertNotEqual(digest, checksum)
            (self.root / "references" / (key + ".wav")).write_bytes(b"other audio")
            with self.assertRaises(ValueError):
                local_example(self.root, "thrall", True, list)
