"""Формирование описания YouTube и черновых двуязычных субтитров."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from english_daily_generator.validator import validate_lesson


def format_srt_time(milliseconds: int) -> str:
    """Преобразовать миллисекунды в формат времени SRT."""
    if milliseconds < 0:
        raise ValueError("Время SRT не может быть отрицательным.")
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, millis = divmod(remainder, 1_000)
    return f"{hours:02}:{minutes:02}:{seconds:02},{millis:03}"


def build_description(lesson: dict[str, Any]) -> str:
    """Собрать файл описания из утверждённых полей youtube."""
    youtube = lesson["youtube"]
    title = youtube["title"].strip()
    description = youtube["description"].strip()
    return f"{title}\n\n{description}\n"


def _scene_durations(lesson: dict[str, Any], total_seconds: float | None = None) -> list[int]:
    video = lesson["video"]["target_duration_seconds"]
    if total_seconds is None:
        total_seconds = (video["min"] + video["max"]) / 2
    if total_seconds <= 0:
        raise ValueError("Общая длительность должна быть положительной.")

    scenes = lesson["scenes"]
    quiz_delay = float(lesson["quiz"]["answer_delay_seconds"])
    minimums = [3.0, 2.5, 2.5, 2.5, 3.0, 3.0, quiz_delay + 2.0, 3.0]
    if len(scenes) != len(minimums):
        raise ValueError("Ожидается ровно восемь сцен.")
    minimum_total = sum(minimums)
    if total_seconds < minimum_total:
        raise ValueError(
            f"Длительность {total_seconds:g} с меньше минимальной для сцен "
            f"({minimum_total:g} с)."
        )

    weights = [
        max(len(scene["english"]), len(scene["russian"]), 1)
        for scene in scenes
    ]
    remaining = total_seconds - minimum_total
    weight_total = sum(weights)
    exact = [
        (minimum + remaining * weight / weight_total) * 1000
        for minimum, weight in zip(minimums, weights)
    ]
    durations = [int(value) for value in exact]
    target_ms = round(total_seconds * 1000)
    durations[-1] += target_ms - sum(durations)
    return durations


def build_subtitles(lesson: dict[str, Any], total_seconds: float | None = None) -> str:
    """Собрать предварительный двуязычный SRT с расчётными таймингами."""
    durations = _scene_durations(lesson, total_seconds)
    cues: list[tuple[int, int, str]] = []
    cursor = 0

    for index, (scene, duration_ms) in enumerate(zip(lesson["scenes"], durations)):
        end = cursor + duration_ms
        english = scene["english"].strip()
        russian = scene["russian"].strip()

        if scene["name"] == "quiz":
            options = lesson["quiz"]["options"]
            question_text = f"{english}\n{russian}\n" + " • ".join(options)
            delay_ms = round(float(lesson["quiz"]["answer_delay_seconds"]) * 1000)
            reveal_start = cursor + delay_ms
            if reveal_start >= end:
                raise ValueError("Для показа ответа викторины не осталось времени.")
            cues.append((cursor, reveal_start, question_text))
            answer = lesson["quiz"]["correct_answer"]
            cues.append((
                reveal_start,
                end,
                f"Correct answer: {answer}\nПравильный ответ: {answer}",
            ))
        else:
            cues.append((cursor, end, f"{english}\n{russian}"))
        cursor = end

    blocks = []
    for number, (start, end, text) in enumerate(cues, start=1):
        blocks.append(
            f"{number}\n{format_srt_time(start)} --> {format_srt_time(end)}\n{text}\n"
        )
    return "\n".join(blocks)


def generate_metadata(lesson_path: Path, output_dir: Path) -> tuple[Path, Path]:
    """Проверить урок и создать description.txt и subtitles.srt."""
    with lesson_path.open("r", encoding="utf-8") as file:
        lesson = json.load(file)

    errors = validate_lesson(lesson)
    if errors:
        raise ValueError("Данные урока не прошли проверку:\n- " + "\n- ".join(errors))

    output_dir.mkdir(parents=True, exist_ok=True)
    description_path = output_dir / "description.txt"
    subtitles_path = output_dir / "subtitles.srt"
    description_path.write_text(build_description(lesson), encoding="utf-8")
    subtitles_path.write_text(build_subtitles(lesson), encoding="utf-8")
    return description_path, subtitles_path


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Создать описание YouTube и черновые субтитры из JSON урока."
    )
    parser.add_argument("lesson", type=Path, help="Путь к JSON-файлу урока")
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Каталог результата; по умолчанию output/lesson_NNN_A.",
    )
    args = parser.parse_args()

    try:
        with args.lesson.open("r", encoding="utf-8") as file:
            lesson = json.load(file)
        output_dir = args.output_dir
        if output_dir is None:
            lesson_id = int(lesson["lesson_id"])
            letter = str(lesson["letter"])
            if not re.fullmatch(r"[A-Z]", letter):
                raise ValueError("letter должен быть одной заглавной латинской буквой.")
            output_dir = Path("output") / f"lesson_{lesson_id:03d}_{letter}"
        description_path, subtitles_path = generate_metadata(args.lesson, output_dir)
    except FileNotFoundError as exc:
        print(f"Файл не найден: {exc.filename}", file=sys.stderr)
        return 2
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        print(f"Не удалось создать материалы: {exc}", file=sys.stderr)
        return 1

    print("Материалы созданы:")
    print(f"- {description_path}")
    print(f"- {subtitles_path}")
    print("Временные метки субтитров предварительные и требуют синхронизации с аудио.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
