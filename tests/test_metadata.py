import json
import tempfile
import unittest
from pathlib import Path

from english_daily_generator.metadata import (
    build_description,
    build_subtitles,
    format_srt_time,
    generate_metadata,
)

LESSON_PATH = Path(__file__).resolve().parents[1] / "lessons" / "lesson_001_A.json"

# Фактические длительности WAV из успешного Piper run после merge PR №7.
PIPER_DURATIONS = [
    (7.314, 7.338),
    (0.731, 1.022),
    (0.639, 1.103),
    (0.848, 1.231),
    (4.807, 2.345),
    (1.625, 1.544),
    (1.289, 1.916),
    (4.203, 5.956),
]


class MetadataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with LESSON_PATH.open(encoding="utf-8") as file:
            cls.lesson = json.load(file)

    def make_manifest(self):
        scenes = []
        for scene, (english_duration, russian_duration) in zip(
            self.lesson["scenes"], PIPER_DURATIONS
        ):
            scenes.append({
                "scene": scene["scene"],
                "name": scene["name"],
                "audio": {
                    "en": {
                        "file": f"audio/scene_{scene['scene']:02d}_{scene['name']}_en.wav",
                        "text": scene["english"],
                        "duration_seconds": english_duration,
                    },
                    "ru": {
                        "file": f"audio/scene_{scene['scene']:02d}_{scene['name']}_ru.wav",
                        "text": scene["russian"],
                        "duration_seconds": russian_duration,
                    },
                },
            })
        return {"lesson_id": 1, "scenes": scenes}

    def parse_cues(self, srt):
        cues = []
        blocks = [block for block in srt.strip().split("\n\n") if block]
        for block in blocks:
            lines = block.splitlines()
            start, end = lines[1].split(" --> ")
            cues.append((self._to_ms(start), self._to_ms(end), "\n".join(lines[2:])))
        return cues

    def test_description_contains_title_and_description(self):
        result = build_description(self.lesson)
        self.assertTrue(result.startswith(self.lesson["youtube"]["title"]))
        self.assertIn(self.lesson["youtube"]["description"], result)

    def test_description_is_utf8_ready_and_ends_with_newline(self):
        self.assertTrue(build_description(self.lesson).endswith("\n"))

    def test_legacy_srt_has_sequential_cue_numbers(self):
        result = build_subtitles(self.lesson)
        self.assertIn("\n1\n", "\n" + result)
        self.assertIn("\n2\n", result)
        self.assertIn(" --> ", result)

    def test_legacy_srt_contains_both_languages_and_word_options(self):
        result = build_subtitles(self.lesson)
        self.assertIn("Hello!", result)
        self.assertIn("Привет!", result)
        self.assertIn("Яблоко • Самолёт • Муравей", result)

    def test_legacy_quiz_answer_appears_after_three_second_pause(self):
        cues = self.parse_cues(build_subtitles(self.lesson))
        quiz_index = next(i for i, cue in enumerate(cues) if "What does apple mean?" in cue[2])
        answer_index = next(i for i, cue in enumerate(cues) if "Correct answer:" in cue[2])
        self.assertEqual(cues[answer_index][0] - cues[quiz_index][0], 3000)

    def test_manifest_srt_uses_real_sequential_audio_durations(self):
        cues = self.parse_cues(build_subtitles(self.lesson, audio_manifest=self.make_manifest()))
        # Первая сцена: английская реплика начинается с нуля и длится ровно 7.314 с.
        self.assertEqual(cues[0][0:2], (0, 7314))
        self.assertEqual(cues[0][2], self.lesson["scenes"][0]["english"])
        # Русская дорожка начинается сразу после английской, без наложения.
        self.assertEqual(cues[1][0], 7314)
        self.assertEqual(cues[1][2], self.lesson["scenes"][0]["russian"])
        self.assertGreater(cues[1][1], cues[1][0])

    def test_manifest_quiz_has_three_second_pause_after_both_questions(self):
        cues = self.parse_cues(build_subtitles(self.lesson, audio_manifest=self.make_manifest()))
        english_index = next(i for i, cue in enumerate(cues) if cue[2] == "What does apple mean?")
        russian_index = english_index + 1
        options_index = russian_index + 1
        answer_index = options_index + 1
        self.assertEqual(cues[russian_index][0], cues[english_index][1])
        self.assertEqual(cues[options_index][0], cues[russian_index][1])
        self.assertEqual(cues[options_index][1] - cues[options_index][0], 3000)
        self.assertEqual(cues[answer_index][0], cues[options_index][1])
        self.assertIn("Correct answer: Яблоко", cues[answer_index][2])
        # Ответ держится на экране минимум 4 с (раньше оставалось <1 с).
        self.assertGreaterEqual(cues[answer_index][1] - cues[answer_index][0], 4000)

    def test_manifest_target_sound_speaks_russian_first(self):
        # Сцена звука: сначала русская инструкция, затем английская озвучка.
        cues = self.parse_cues(build_subtitles(self.lesson, audio_manifest=self.make_manifest()))
        target = self.lesson["scenes"][4]
        ru_index = next(i for i, cue in enumerate(cues) if cue[2] == target["russian"])
        self.assertEqual(cues[ru_index + 1][2], target["english"])
        self.assertEqual(cues[ru_index + 1][0], cues[ru_index][1])

    def test_manifest_srt_is_sequential_and_targets_57_5_seconds(self):
        cues = self.parse_cues(build_subtitles(self.lesson, audio_manifest=self.make_manifest()))
        self.assertEqual(cues[0][0], 0)
        for previous, current in zip(cues, cues[1:]):
            self.assertEqual(previous[1], current[0])
        self.assertEqual(cues[-1][1], 57_500)

    def test_manifest_accepts_spoken_tts_text_without_ipa(self):
        # Манифест после правки TTS хранит озвученный текст (без слэшей/IPA,
        # для en — без кириллицы); metadata обязана его принимать.
        from english_daily_generator.audio import spoken_text_for_scene

        manifest = self.make_manifest()
        for scene_data, manifest_scene in zip(self.lesson["scenes"], manifest["scenes"]):
            for language, field in (("en", "english"), ("ru", "russian")):
                manifest_scene["audio"][language]["text"] = spoken_text_for_scene(
                    self.lesson, scene_data, language
                )
        cues = self.parse_cues(build_subtitles(self.lesson, audio_manifest=manifest))
        self.assertEqual(cues[-1][1], 57_500)

    def test_manifest_rejects_scene_order_mismatch(self):
        manifest = self.make_manifest()
        manifest["scenes"][0]["name"] = "wrong"
        with self.assertRaisesRegex(ValueError, "Порядок или имя сцены"):
            build_subtitles(self.lesson, audio_manifest=manifest)

    def test_manifest_rejects_text_mismatch(self):
        manifest = self.make_manifest()
        manifest["scenes"][0]["audio"]["en"]["text"] = "Different text"
        with self.assertRaisesRegex(ValueError, "не совпадает"):
            build_subtitles(self.lesson, audio_manifest=manifest)

    def test_manifest_rejects_missing_language_track(self):
        manifest = self.make_manifest()
        del manifest["scenes"][0]["audio"]["ru"]
        with self.assertRaisesRegex(ValueError, "отсутствует дорожка ru"):
            build_subtitles(self.lesson, audio_manifest=manifest)

    def test_manifest_rejects_non_positive_duration(self):
        manifest = self.make_manifest()
        manifest["scenes"][0]["audio"]["en"]["duration_seconds"] = 0
        with self.assertRaisesRegex(ValueError, "должна быть положительной"):
            build_subtitles(self.lesson, audio_manifest=manifest)

    def test_manifest_rejects_non_object_root(self):
        with self.assertRaisesRegex(ValueError, "должен быть JSON-объектом"):
            build_subtitles(self.lesson, audio_manifest=[])

    def test_manifest_rejects_duration_shorter_than_one_millisecond(self):
        manifest = self.make_manifest()
        manifest["scenes"][0]["audio"]["en"]["duration_seconds"] = 0.0001
        with self.assertRaisesRegex(ValueError, "меньше 1 мс"):
            build_subtitles(self.lesson, audio_manifest=manifest)

    def test_time_formatter(self):
        self.assertEqual(format_srt_time(3_650_007), "01:00:50,007")

    def test_time_formatter_rejects_negative_values(self):
        with self.assertRaises(ValueError):
            format_srt_time(-1)

    def test_generate_metadata_writes_both_files(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            description, subtitles = generate_metadata(LESSON_PATH, Path(temp_dir) / "lesson")
            self.assertTrue(description.is_file())
            self.assertTrue(subtitles.is_file())
            self.assertIn(self.lesson["youtube"]["title"], description.read_text(encoding="utf-8"))
            self.assertIn("Apple!", subtitles.read_text(encoding="utf-8"))

    def test_generate_metadata_accepts_audio_manifest(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            manifest_path = root / "audio_manifest.json"
            manifest_path.write_text(
                json.dumps(self.make_manifest(), ensure_ascii=False), encoding="utf-8"
            )
            _, subtitles = generate_metadata(
                LESSON_PATH, root / "output", audio_manifest_path=manifest_path
            )
            cues = self.parse_cues(subtitles.read_text(encoding="utf-8"))
            self.assertEqual(cues[0][1], 7314)
            self.assertEqual(cues[-1][1], 57_500)

    @staticmethod
    def _to_ms(value):
        hours, minutes, seconds = value.split(":")
        seconds, millis = seconds.split(",")
        return (
            int(hours) * 3_600_000
            + int(minutes) * 60_000
            + int(seconds) * 1000
            + int(millis)
        )


if __name__ == "__main__":
    unittest.main()
