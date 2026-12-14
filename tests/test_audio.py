from __future__ import annotations

import json
import sys
import tempfile
import types
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from english_daily_generator.audio import _find_model, generate_audio, spoken_text_for_scene

LESSON_A = json.loads(
    (Path(__file__).resolve().parents[1] / "lessons" / "lesson_001_A.json").read_text(encoding="utf-8")
)


class FakeVoice:
    def synthesize_wav(self, text, wav_file):
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(22050)
        wav_file.writeframes(b"\x00\x00" * 22050)


class AudioGenerationTests(unittest.TestCase):
    def test_spoken_text_removes_ipa_slashes_and_replaces_known_sounds(self):
        intro = spoken_text_for_scene(LESSON_A, LESSON_A["scenes"][0], "en")
        self.assertNotIn("/", intro)
        self.assertNotIn("ɪ", intro)
        self.assertIn("ay", intro)
        target = spoken_text_for_scene(LESSON_A, LESSON_A["scenes"][4], "en")
        self.assertEqual(target, "Listen: a as in apple, a as in apple, a as in apple.")

    def test_spoken_text_lesson_b_phoneme_uses_first_word_example(self):
        lesson_b = json.loads(
            (Path(__file__).resolve().parents[1] / "lessons" / "lesson_002_B.json").read_text(encoding="utf-8")
        )
        target = spoken_text_for_scene(lesson_b, lesson_b["scenes"][4], "en")
        self.assertEqual(target, "Listen: b as in bee, b as in bee, b as in bee.")
        intro = spoken_text_for_scene(lesson_b, lesson_b["scenes"][0], "en")
        self.assertNotIn("/", intro)
        self.assertTrue(intro.endswith("bee."))

    def test_spoken_text_lesson_c_letter_name_and_phoneme(self):
        lesson_c = json.loads(
            (Path(__file__).resolve().parents[1] / "lessons" / "lesson_003_C.json").read_text(encoding="utf-8")
        )
        intro = spoken_text_for_scene(lesson_c, lesson_c["scenes"][0], "en")
        self.assertTrue(intro.endswith("cee."))
        target = spoken_text_for_scene(lesson_c, lesson_c["scenes"][4], "en")
        self.assertEqual(target, "Listen: k as in cat, k as in cat, k as in cat.")

    def test_spoken_text_removes_unknown_ipa_and_cyrillic_from_english(self):
        scene = {"english": "Sound /zʌn/ like Apple means яблоко!", "russian": ""}
        spoken = spoken_text_for_scene(LESSON_A, scene, "en")
        self.assertNotIn("/", spoken)
        self.assertNotIn("ʌ", spoken)
        self.assertEqual(spoken, "Sound like Apple means apple!")

    def test_spoken_text_ending_has_no_cyrillic_and_russian_unchanged(self):
        ending_en = spoken_text_for_scene(LESSON_A, LESSON_A["scenes"][7], "en")
        self.assertEqual(ending_en, "Apple means apple! Great job! See you next time!")
        intro_ru = spoken_text_for_scene(LESSON_A, LESSON_A["scenes"][0], "ru")
        self.assertEqual(intro_ru, LESSON_A["scenes"][0]["russian"])

    def test_generates_scene_wavs_manifest_and_license_copies(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            models = root / "models"
            output = root / "output"
            lesson_path = root / "lesson.json"
            lesson_path.write_text(json.dumps({
                "lesson_id": 1,
                "title": "The Letter A",
                "scenes": [
                    {"name": "intro", "english": "Hello!", "russian": "Привет!"},
                    {"name": "apple", "english": "Apple!", "russian": "Яблоко!"},
                ],
            }), encoding="utf-8")

            model_paths = [
                (models / "en/en_US/kristin/medium", "en_US-kristin-medium",
                 "License: public domain\nTraining: trained from scratch"),
                (models / "ru/ru_RU/denis/medium", "ru_RU-denis-medium",
                 "License: CC0\nTraining: finetuned from the rdh base model"),
            ]
            for folder, name, card in model_paths:
                folder.mkdir(parents=True)
                (folder / f"{name}.onnx").write_bytes(b"model")
                (folder / f"{name}.onnx.json").write_text("{}", encoding="utf-8")
                (folder / "MODEL_CARD").write_text(card, encoding="utf-8")

            fake_module = types.SimpleNamespace(PiperVoice=types.SimpleNamespace(
                load=lambda _path: FakeVoice()
            ))
            with patch.dict(sys.modules, {"piper_tts": fake_module}):
                manifest_path = generate_audio(lesson_path, models, output)

            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(len(manifest["scenes"]), 2)
            self.assertEqual(manifest["scenes"][0]["audio"]["en"]["duration_seconds"], 1.0)
            self.assertEqual(manifest["scenes"][0]["audio"]["ru"]["duration_seconds"], 1.0)
            self.assertTrue((output / "audio/scene_01_intro_en.wav").is_file())
            self.assertTrue((output / "audio/scene_02_apple_ru.wav").is_file())
            self.assertTrue((output / "licenses/MODEL_CARD_en_US-kristin-medium.txt").is_file())
            self.assertTrue((output / "licenses/MODEL_CARD_ru_RU-denis-medium.txt").is_file())


    def test_finds_model_card_downloaded_separately_by_workflow(self):
        with tempfile.TemporaryDirectory() as temporary:
            models = Path(temporary)
            model_name = "en_US-kristin-medium"
            (models / f"{model_name}.onnx").write_bytes(b"model")
            (models / f"{model_name}.onnx.json").write_text("{}", encoding="utf-8")
            card = models / f"MODEL_CARD_{model_name}"
            card.write_text("License: public domain\\nTraining: trained from scratch", encoding="utf-8")

            model_path, card_path = _find_model(models, model_name)

            self.assertEqual(model_path, models / f"{model_name}.onnx")
            self.assertEqual(card_path, card)

    def test_rejects_unverified_model_card(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            models = root / "models"
            folder = models / "en/en_US/kristin/medium"
            folder.mkdir(parents=True)
            (folder / "en_US-kristin-medium.onnx").write_bytes(b"model")
            (folder / "en_US-kristin-medium.onnx.json").write_text("{}", encoding="utf-8")
            (folder / "MODEL_CARD").write_text("License: unknown", encoding="utf-8")
            lesson = root / "lesson.json"
            lesson.write_text(json.dumps({"scenes": [{"english": "Hi", "russian": "Привет"}]}), encoding="utf-8")
            with self.assertRaises(ValueError):
                generate_audio(lesson, models, root / "output")


if __name__ == "__main__":
    unittest.main()
