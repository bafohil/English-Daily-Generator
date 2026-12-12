import copy
import json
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

    def test_missing_required_field_is_reported(self):
        lesson = copy.deepcopy(self.lesson)
        del lesson["letter"]
        errors = validate_lesson(lesson)
        self.assertTrue(any("letter" in error for error in errors))

    def test_wrong_scene_order_is_reported(self):
        lesson = copy.deepcopy(self.lesson)
        lesson["scenes"][1]["name"] = "ant"
        errors = validate_lesson(lesson)
        self.assertTrue(any("Порядок сцен" in error for error in errors))

    def test_quiz_answer_must_be_an_option(self):
        lesson = copy.deepcopy(self.lesson)
        lesson["quiz"]["correct_answer"] = "Неизвестный ответ"
        errors = validate_lesson(lesson)
        self.assertTrue(any("правильный ответ" in error.lower() for error in errors))

    def test_exactly_three_words_are_required(self):
        lesson = copy.deepcopy(self.lesson)
        lesson["words"].pop()
        errors = validate_lesson(lesson)
        self.assertTrue(any("ровно три слова" in error for error in errors))


if __name__ == "__main__":
    unittest.main()
