"""Строгая проверка JSON-данных урока и необязательная проверка ресурсов."""

from __future__ import annotations

import argparse
import json
import math
import re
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
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp")


def _is_number(value: Any) -> bool:
    """Число без bool, NaN и бесконечности."""
    return (isinstance(value, int) and not isinstance(value, bool)) or (isinstance(value, float) and math.isfinite(value))


def _is_positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _required_text(obj: dict[str, Any], field: str, label: str, errors: list[str]) -> None:
    value = obj.get(field)
    if not isinstance(value, str) or not value.strip():
        errors.append(f"{label}: поле {field} должно быть непустой строкой.")


def validate_lesson(data: Any, resources_dir: Path | None = None) -> list[str]:
    """Вернуть список ошибок; пустой список означает, что проверка пройдена."""
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["Корень JSON должен быть объектом."]

    required = (
        "lesson_id", "day", "total_days", "letter", "lowercase", "title",
        "language", "translation_language", "letter_name", "target_sound",
        "words", "example", "quiz", "ending", "video", "scenes", "youtube",
    )
    for key in required:
        if key not in data:
            errors.append(f"Отсутствует обязательное поле: {key}")
    if errors:
        return errors

    for field in ("lesson_id", "day", "total_days"):
        if not _is_positive_int(data[field]):
            errors.append(f"{field} должен быть положительным целым числом.")
    if all(_is_positive_int(data[field]) for field in ("day", "total_days")):
        if data["day"] > data["total_days"]:
            errors.append("day не может быть больше total_days.")

    letter = data["letter"]
    lowercase = data["lowercase"]
    if not isinstance(letter, str) or len(letter) != 1 or not letter.isalpha() or letter != letter.upper():
        errors.append("letter должен содержать одну заглавную букву.")
    if not isinstance(lowercase, str) or len(lowercase) != 1 or not lowercase.isalpha() or lowercase != lowercase.lower():
        errors.append("lowercase должен содержать одну строчную букву.")
    if (
        isinstance(letter, str) and isinstance(lowercase, str)
        and len(letter) == 1 and len(lowercase) == 1
        and letter.lower() != lowercase
    ):
        errors.append("lowercase должен быть строчным вариантом letter.")

    for field in ("title", "language", "translation_language"):
        if not isinstance(data[field], str) or not data[field].strip():
            errors.append(f"{field} должен быть непустой строкой.")

    object_fields = ("letter_name", "target_sound", "example", "quiz", "ending", "video", "youtube")
    for section in object_fields:
        if not isinstance(data[section], dict):
            errors.append(f"{section} должен быть JSON-объектом.")
    if any(not isinstance(data[section], dict) for section in object_fields):
        return errors

    nested_required = {
        "letter_name": ("ipa", "russian_hint"),
        "target_sound": ("ipa", "description_ru"),
        "example": ("english", "ipa", "russian_hint", "translation"),
        "quiz": ("question", "correct_answer"),
        "ending": ("english", "russian"),
        "youtube": ("title", "description"),
    }
    for section, fields in nested_required.items():
        for field in fields:
            _required_text(data[section], field, section, errors)

    words = data["words"]
    valid_words: list[dict[str, Any]] = []
    if not isinstance(words, list) or len(words) != 3:
        errors.append("words должен содержать ровно три слова.")
    else:
        word_fields = ("word", "ipa", "russian_hint", "translation", "image")
        for index, word in enumerate(words, start=1):
            if not isinstance(word, dict):
                errors.append(f"Слово №{index} должно быть объектом.")
                continue
            valid_words.append(word)
            for field in word_fields:
                _required_text(word, field, f"Слово №{index}", errors)
            image_id = word.get("image")
            if isinstance(image_id, str) and image_id.strip():
                if not re.fullmatch(r"[a-z0-9_-]+", image_id):
                    errors.append(f"Слово №{index}: image должен быть безопасным идентификатором латиницей.")
                elif resources_dir is not None:
                    candidates = [resources_dir / f"{image_id}{ext}" for ext in IMAGE_EXTENSIONS]
                    if not any(path.is_file() for path in candidates):
                        errors.append(
                            f"Не найден ресурс для image '{image_id}' в каталоге {resources_dir} "
                            f"(ожидается файл с расширением {', '.join(IMAGE_EXTENSIONS)})."
                        )

        if len(valid_words) == 3:
            names = [word.get("word") for word in valid_words]
            images = [word.get("image") for word in valid_words]
            if all(isinstance(name, str) for name in names) and len({name.casefold() for name in names}) != 3:
                errors.append("Названия трёх слов должны быть уникальными.")
            if all(isinstance(image, str) for image in images) and len(set(images)) != 3:
                errors.append("Идентификаторы иллюстраций трёх слов должны быть уникальными.")

    # Ожидаемые сцены выводятся из слов урока (intro, три слова, звук,
    # пример, викторина, финал), а не из константы урока A.
    expected_scenes = EXPECTED_SCENES
    if len(valid_words) == 3 and all(
        isinstance(word.get("word"), str) and word["word"].strip() for word in valid_words
    ):
        expected_scenes = [
            "intro",
            *[str(word["word"]).strip().lower() for word in valid_words],
            "target_sound",
            "example",
            "quiz",
            "ending",
        ]

    scenes = data["scenes"]
    valid_scenes: list[dict[str, Any]] = []
    if not isinstance(scenes, list) or len(scenes) != len(expected_scenes):
        errors.append(f"scenes должен содержать ровно {len(expected_scenes)} сцен.")
    else:
        actual_names: list[str] = []
        for index, scene in enumerate(scenes, start=1):
            if not isinstance(scene, dict):
                errors.append(f"Сцена №{index} должна быть объектом.")
                continue
            valid_scenes.append(scene)
            if scene.get("scene") != index or isinstance(scene.get("scene"), bool):
                errors.append(f"Номер сцены №{index} должен быть равен {index}.")
            name = scene.get("name")
            if not isinstance(name, str) or not name.strip():
                errors.append(f"У сцены №{index} отсутствует непустое поле name.")
            else:
                actual_names.append(name)
            for field in ("english", "russian", "visual"):
                _required_text(scene, field, f"Сцена №{index}", errors)
        if len(valid_scenes) == len(expected_scenes) and actual_names != expected_scenes:
            errors.append("Порядок сцен должен быть: " + ", ".join(expected_scenes) + ".")

    if len(valid_scenes) == len(expected_scenes):
        for index, word in enumerate(valid_words, start=1):
            if index < 4 and isinstance(word.get("word"), str):
                spoken = valid_scenes[index].get("english", "")
                if isinstance(spoken, str) and word["word"].casefold() not in spoken.casefold():
                    errors.append(f"Сцена {index + 1} должна содержать слово {word['word']}.")
        intro = valid_scenes[0].get("english", "")
        if isinstance(letter, str) and isinstance(intro, str) and letter not in intro:
            errors.append("Сцена intro должна упоминать изучаемую букву.")
        target_ipa = data["target_sound"].get("ipa")
        sound_scene = valid_scenes[4].get("english", "")
        if isinstance(target_ipa, str) and isinstance(sound_scene, str) and target_ipa not in sound_scene:
            errors.append("Сцена target_sound должна содержать целевой IPA-звук.")
        example_text = data["example"].get("english")
        if isinstance(example_text, str) and valid_scenes[5].get("english") != example_text:
            errors.append("Английский текст сцены example должен совпадать с example.english.")
        quiz_question = data["quiz"].get("question")
        if isinstance(quiz_question, str) and valid_scenes[6].get("english") != quiz_question:
            errors.append("Английский текст сцены quiz должен совпадать с quiz.question.")
        ending_text = data["ending"].get("english")
        if isinstance(ending_text, str) and ending_text not in valid_scenes[7].get("english", ""):
            errors.append("Сцена ending должна содержать ending.english.")

    quiz = data["quiz"]
    options = quiz.get("options")
    if not isinstance(options, list) or len(options) < 2:
        errors.append("quiz.options должен содержать не менее двух вариантов.")
    else:
        if any(not isinstance(option, str) or not option.strip() for option in options):
            errors.append("Каждый вариант quiz.options должен быть непустой строкой.")
        elif len({option.casefold() for option in options}) != len(options):
            errors.append("Варианты quiz.options должны быть уникальными.")
        if quiz.get("correct_answer") not in options:
            errors.append("Правильный ответ викторины должен присутствовать в options.")
    delay = quiz.get("answer_delay_seconds")
    if not _is_number(delay) or delay < 0:
        errors.append("quiz.answer_delay_seconds должен быть неотрицательным числом.")

    video = data["video"]
    duration = video.get("target_duration_seconds")
    if not isinstance(duration, dict):
        errors.append("video.target_duration_seconds должен быть объектом.")
    else:
        minimum, maximum = duration.get("min"), duration.get("max")
        if not _is_number(minimum) or not _is_number(maximum) or minimum <= 0 or maximum < minimum:
            errors.append("Диапазон video.target_duration_seconds задан некорректно.")

    resolution = video.get("resolution")
    if not isinstance(resolution, dict):
        errors.append("video.resolution должен быть объектом.")
    else:
        width, height = resolution.get("width"), resolution.get("height")
        if not _is_positive_int(width) or not _is_positive_int(height):
            errors.append("Ширина и высота video.resolution должны быть положительными целыми числами.")
        elif width * 16 != height * 9:
            errors.append("Разрешение видео должно соответствовать вертикальному формату 9:16.")

    if video.get("aspect_ratio") != "9:16":
        errors.append("video.aspect_ratio должен быть равен 9:16.")
    if video.get("fps") != 30 or isinstance(video.get("fps"), bool):
        errors.append("video.fps должен быть равен 30.")
    for field, expected in (
        ("container", "mp4"),
        ("video_codec", "h264"),
        ("audio_codec", "aac"),
        ("audio_sample_rate", 44100),
    ):
        if video.get(field) != expected:
            errors.append(f"video.{field} должен быть равен {expected}.")
    if video.get("burned_in_subtitles") is not True:
        errors.append("video.burned_in_subtitles должен быть true.")
    if video.get("music_enabled") is not False:
        errors.append("video.music_enabled должен быть false.")

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Проверить структуру JSON-данных урока English Daily Generator."
    )
    parser.add_argument("lesson", type=Path, help="Путь к JSON-файлу урока")
    parser.add_argument(
        "--resources-dir",
        type=Path,
        help="Необязательный каталог иллюстраций; проверяет наличие файлов по image ID.",
    )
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

    if args.resources_dir is not None and not args.resources_dir.is_dir():
        print(f"Каталог ресурсов не найден: {args.resources_dir}", file=sys.stderr)
        return 2

    errors = validate_lesson(data, resources_dir=args.resources_dir)
    if errors:
        print("Проверка не пройдена:")
        for error in errors:
            print(f"- {error}")
        return 1

    suffix = " и ресурсы" if args.resources_dir is not None else ""
    print(f"OK: структура урока{suffix} корректна: {args.lesson}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
