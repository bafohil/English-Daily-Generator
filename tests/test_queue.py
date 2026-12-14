import json
import tempfile
import unittest
from pathlib import Path

from english_daily_generator.queue import main, resolve_lessons


def make_lessons(root: Path, letters: str) -> Path:
    lessons = root / "lessons"
    lessons.mkdir()
    for index, letter in enumerate(letters, start=1):
        (lessons / f"lesson_{index:03d}_{letter}.json").write_text(
            json.dumps({"lesson_id": index, "letter": letter}), encoding="utf-8"
        )
    return lessons


class QueueTests(unittest.TestCase):
    def test_letter_input_resolves_file_case_insensitive(self):
        with tempfile.TemporaryDirectory() as tmp:
            lessons = make_lessons(Path(tmp), "ABC")
            resolved = resolve_lessons(lessons, None, letter="b")
            self.assertEqual([p.name for p in resolved], ["lesson_002_B.json"])

    def test_missing_letter_lists_available(self):
        with tempfile.TemporaryDirectory() as tmp:
            lessons = make_lessons(Path(tmp), "AB")
            with self.assertRaisesRegex(ValueError, "Доступные уроки: A, B"):
                resolve_lessons(lessons, None, letter="C")

    def test_next_in_queue_after_progress_letter(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lessons = make_lessons(root, "ABCD")
            progress = root / "progress.json"
            progress.write_text(json.dumps({"queue_after_letter": "B"}), encoding="utf-8")
            resolved = resolve_lessons(lessons, progress, count=2)
            self.assertEqual([p.name for p in resolved], ["lesson_003_C.json", "lesson_004_D.json"])

    def test_no_next_lessons_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lessons = make_lessons(root, "AB")
            progress = root / "progress.json"
            progress.write_text(json.dumps({"queue_after_letter": "B"}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Нет уроков после буквы B"):
                resolve_lessons(lessons, progress)

    def test_count_bounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            lessons = make_lessons(Path(tmp), "AB")
            with self.assertRaisesRegex(ValueError, "count должно быть от 1 до 5"):
                resolve_lessons(lessons, None, count=6)

    def test_cli_matrix_format(self):
        import io
        from contextlib import redirect_stdout

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lessons = make_lessons(root, "AB")
            progress = root / "progress.json"
            progress.write_text(json.dumps({"queue_after_letter": "A"}), encoding="utf-8")
            out = io.StringIO()
            with redirect_stdout(out):
                code = main(["--lessons-dir", str(lessons), "--progress", str(progress),
                             "--count", "1", "--format", "matrix"])
            self.assertEqual(code, 0)
            line = out.getvalue().strip()
            self.assertTrue(line.startswith("matrix="))
            payload = json.loads(line[len("matrix="):])
            self.assertEqual(len(payload["lesson_file"]), 1)
            self.assertTrue(payload["lesson_file"][0].endswith("lesson_002_B.json"))


if __name__ == "__main__":
    unittest.main()
