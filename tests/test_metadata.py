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


class MetadataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with LESSON_PATH.open(encoding="utf-8") as file:
            cls.lesson = json.load(file)

    def test_description_contains_title_and_description(self):
        result = build_description(self.lesson)
        self.assertTrue(result.startswith(self.lesson["youtube"]["title"]))
        self.assertIn(self.lesson["youtube"]["description"], result)

    def test_description_is_utf8_ready_and_ends_with_newline(self):
        self.assertTrue(build_description(self.lesson).endswith("\n"))

    def test_srt_has_sequential_cue_numbers(self):
        result = build_subtitles(self.lesson)
        self.assertIn("\n1\n", "\n" + result)
        self.assertIn("\n9\n", "\n" + result)
        self.assertIn(" --> ", result)

    def test_srt_contains_both_languages_and_word_options(self):
        result = build_subtitles(self.lesson)
        self.assertIn("Hello!", result)
        self.assertIn("Привет!", result)
        self.assertIn("Яблоко • Самолёт • Муравей", result)

    def test_quiz_answer_appears_after_three_second_pause(self):
        result = build_subtitles(self.lesson)
        lines = result.splitlines()
        quiz_index = next(i for i, line in enumerate(lines) if "What does apple mean?" in line)
        start_time = lines[quiz_index - 1].split(" --> ")[0]
        reveal_index = next(i for i, line in enumerate(lines) if "Correct answer:" in line)
        reveal_time = lines[reveal_index - 1].split(" --> ")[0]
        start_ms = self._to_ms(start_time)
        reveal_ms = self._to_ms(reveal_time)
        self.assertEqual(reveal_ms - start_ms, 3000)

    def test_srt_ends_at_middle_of_target_duration_range(self):
        result = build_subtitles(self.lesson)
        final_range = [line for line in result.splitlines() if " --> " in line][-1]
        end_time = final_range.split(" --> ")[1]
        self.assertEqual(self._to_ms(end_time), 57_500)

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
