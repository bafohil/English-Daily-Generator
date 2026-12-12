"""Проверка структуры JSON-файла урока без сторонних зависимостей."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


EXPECTED_SCENES = [
    "intro",
    "apple",
    "ant",
    "alligator",
    "target_sound",
    "example",
    "quiz",
    "ending",
]


def validate_lesson(data: Any) -> list[str]:
    """Вернуть список ошибок структуры урока. Пустой список означает успех."""
    errors: list[str] = []

    if not isinstance(data, dict):
        return ["Корень JSON должен быть объектом."]

    required = [
        "lesson_id", "day", "total_days", "letter", "lowercase", "title",
        "language", "translation_language", "letter_name", "target_sound",
        "words", "example", "quiz", "ending", "video", "scenes", "youtube",
    ]
    for key in required:
        if key not in data:
            errors.append(f"Отсутствует обязательное поле: {key}")

    if errors:
        return errors

    if not isinstance(data["lesson_id"], int) or data["lesson_id"] < 1:
        errors.append("lesson_id должен быть положительным целым числом.")

    if not isinstance(data["letter"], str) or len(data["letter"]) != 1:
        errors.append("letter должен содержать ровно один символ.")

    if not isinstance(data["lowercase"], str) or len(data["lowercase"]) != 1:
        errors.append("lowercase должен содержать ровно один символ.")

    for section in ("letter_name", "target_sound", "example", "quiz", "ending", "video", "youtube"):
        if not isinstance(data[section], dict):
            errors.append(f"{section} должен быть JSON-объектом.")

    words = data["words"]
    if not isinstance(words, list) or len(words) != 3:
        errors.append("words должен содержать ровно три слова.")
    else:
        required_word_fields = ("word", "ipa", "russian_hint", "translation", "image")
        for index, word in enumerate(words, start=1):
            if not isinstance(word, dict):
                errors.append(f"Слово №{index} должно быть объектом.")
                continue
            for field in required_word_fields:
                if not isinstance(word.get(field), str) or not word[field].strip():
                    errors.append(f"В слове №{index} отсутствует текстовое поле {field}.")

    scenes = data["scenes"]
    if not isinstance(scenes, list) or len(scenes) != len(EXPECTED_SCENES):
        errors.append(f"scenes должен содержать {len(EXPECTED_SCENES)} сцен.")
    else:
        actual_names: list[str] = []
        for index, scene in enumerate(scenes, start=1):
            if not isinstance(scene, dict):
                errors.append(f"Сцена №{index} должна быть объектом.")
                continue
            if scene.get("scene") != index:
                errors.append(f"Номер сцены №{index} должен быть равен {index}.")
            name = scene.get("name")
            if not isinstance(name, str):
                errors.append(f"У сцены №{index} отсутствует текстовое поле name.")
            else:
                actual_names.append(name)
            for field in ("english", "russian", "visual"):
                if not isinstance(scene.get(field), str) or not scene[field].strip():
                    errors.append(f"В сцене №{index} отсутствует непустое поле {field}.")
        if actual_names and actual_names != EXPECTED_SCENES:
            errors.append(
                "Порядок сцен должен быть: " + ", ".join(EXPECTED_SCENES) + "."
            )

    quiz = data["quiz"]
    if isinstance(quiz, dict):
        options = quiz.get("options")
        if not isinstance(options, list) or len(options) < 2:
            errors.append("quiz.options должен содержать не менее двух вариантов.")
        elif quiz.get("correct_answer") not in options:
            errors.append("Правильный ответ викторины должен присутствовать в options.")
        delay = quiz.get("answer_delay_seconds")
        if not isinstance(delay, (int, float)) or delay < 0:
            errors.append("quiz.answer_delay_seconds должен быть неотрицательным числом.")

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Проверить структуру JSON-данных урока English Daily Generator."
    )
    parser.add_argument("lesson", type=Path, help="Путь к JSON-файлу урока")
    args = parser.parse_args()

    try:
        with args.lesson.open("r", encoding="utf-8") as file:
            data = json.load(file)
    except FileNotFoundError:
        print(f"Файл не найден: {args.lesson}", file=sys.stderr)
        return 2
    except json.JSONDecodeError as exc:
        print(
            f"Некорректный JSON: строка {exc.lineno}, столбец {exc.colno}: {exc.msg}",
            file=sys.stderr,
        )
        return 2

    errors = validate_lesson(data)
    if errors:
        print("Проверка не пройдена:")
        for error in errors:
            print(f"- {error}")
        return 1

    print(f"OK: структура урока корректна: {args.lesson}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
