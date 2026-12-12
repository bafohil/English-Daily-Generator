import copy
import json
import tempfile
import unittest
from pathlib import Path

from english_daily_generator.validator import validate_lesson


LESSON_PATH = Path(__file__).resolve().parents[1] / "lessons" / "lesson_001_A.json"


class LessonValidatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with LESSON_PATH.open(encoding="utf-8") as file:
            cls.lesson = json.load(file)

    def test_reference_lesson_is_valid(self):
        self.assertEqual(validate_lesson(self.lesson), [])

    def test_non_object_root_is_rejected(self):
        self.assertTrue(any("Корень JSON" in error for error in validate_lesson([])))

    def test_missing_required_field_is_reported(self):
        lesson = copy.deepcopy(self.lesson)
        del lesson["letter"]
        self.assertTrue(any("letter" in error for error in validate_lesson(lesson)))

    def test_letter_case_must_match(self):
        lesson = copy.deepcopy(self.lesson)
        lesson["lowercase"] = "b"
        self.assertTrue(any("строчным вариантом" in error for error in validate_lesson(lesson)))

    def test_day_cannot_exceed_total_days(self):
        lesson = copy.deepcopy(self.lesson)
        lesson["day"] = 27
        self.assertTrue(any("day не может" in error for error in validate_lesson(lesson)))

    def test_wrong_scene_order_is_reported(self):
        lesson = copy.deepcopy(self.lesson)
        lesson["scenes"][1]["name"] = "ant"
        self.assertTrue(any("Порядок сцен" in error for error in validate_lesson(lesson)))

    def test_scene_text_must_match_word(self):
        lesson = copy.deepcopy(self.lesson)
        lesson["scenes"][1]["english"] = "Orange!"
        self.assertTrue(any("должна содержать слово Apple" in error for error in validate_lesson(lesson)))

    def test_example_scene_must_match_example_data(self):
        lesson = copy.deepcopy(self.lesson)
        lesson["scenes"][5]["english"] = "An apple is green."
        self.assertTrue(any("совпадать с example.english" in error for error in validate_lesson(lesson)))

    def test_quiz_answer_must_be_an_option(self):
        lesson = copy.deepcopy(self.lesson)
        lesson["quiz"]["correct_answer"] = "Неизвестный ответ"
        self.assertTrue(any("правильный ответ" in error.lower() for error in validate_lesson(lesson)))

    def test_quiz_options_must_be_unique(self):
        lesson = copy.deepcopy(self.lesson)
        lesson["quiz"]["options"] = ["Яблоко", "Яблоко", "Муравей"]
        self.assertTrue(any("уникальными" in error for error in validate_lesson(lesson)))

    def test_quiz_delay_must_be_finite_non_negative_number(self):
        lesson = copy.deepcopy(self.lesson)
        lesson["quiz"]["answer_delay_seconds"] = float("nan")
        self.assertTrue(any("answer_delay_seconds" in error for error in validate_lesson(lesson)))

    def test_exactly_three_words_are_required(self):
        lesson = copy.deepcopy(self.lesson)
        lesson["words"].pop()
        self.assertTrue(any("ровно три слова" in error for error in validate_lesson(lesson)))

    def test_video_resolution_must_be_vertical_9_16(self):
        lesson = copy.deepcopy(self.lesson)
        lesson["video"]["resolution"]["width"] = 1920
        lesson["video"]["resolution"]["height"] = 1080
        self.assertTrue(any("9:16" in error for error in validate_lesson(lesson)))

    def test_video_output_settings_are_fixed(self):
        lesson = copy.deepcopy(self.lesson)
        lesson["video"]["fps"] = 60
        self.assertTrue(any("video.fps" in error for error in validate_lesson(lesson)))

    def test_image_id_cannot_contain_path_components(self):
        lesson = copy.deepcopy(self.lesson)
        lesson["words"][0]["image"] = "../apple"
        self.assertTrue(any("безопасным идентификатором" in error for error in validate_lesson(lesson)))

    def test_resources_are_checked_when_directory_is_provided(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            resource_dir = Path(temp_dir)
            (resource_dir / "apple.png").write_bytes(b"test")
            (resource_dir / "ant.webp").write_bytes(b"test")
            (resource_dir / "alligator.jpg").write_bytes(b"test")
            self.assertEqual(validate_lesson(self.lesson, resources_dir=resource_dir), [])

    def test_missing_resource_is_reported(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            errors = validate_lesson(self.lesson, resources_dir=Path(temp_dir))
        self.assertTrue(any("Не найден ресурс" in error for error in errors))


if __name__ == "__main__":
    unittest.main()
