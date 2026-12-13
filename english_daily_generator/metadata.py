"""Формирование описания YouTube и субтитров с синхронизацией по аудио-манифесту."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

from english_daily_generator.audio import spoken_text_for_scene
from english_daily_generator.validator import validate_lesson

# Минимум времени показа правильного ответа викторины после паузы-обдумывания:
# ответ обязан держаться на экране не меньше этого, даже если речь короткая.
ANSWER_DISPLAY_MIN_MS = 4000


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
    """Старый расчёт длительности для чернового SRT без аудио-манифеста."""
    video = lesson["video"]["target_duration_seconds"]
    if total_seconds is None:
        total_seconds = (video["min"] + video["max"]) / 2
    if total_seconds <= 0:
        raise ValueError("Общая длительность должна быть положительной.")

    scenes = lesson["scenes"]
    quiz_delay = float(lesson["quiz"]["answer_delay_seconds"])
    minimums = [3.0, 2.5, 2.5, 2.5, 3.0, 3.0, quiz_delay + ANSWER_DISPLAY_MIN_MS / 1000, 3.0]
    if len(scenes) != len(minimums):
        raise ValueError("Ожидается ровно восемь сцен.")
    minimum_total = sum(minimums)
    if total_seconds < minimum_total:
        raise ValueError(
            f"Длительность {total_seconds:g} с меньше минимальной для сцен "
            f"({minimum_total:g} с)."
        )

    weights = [max(len(scene["english"]), len(scene["russian"]), 1) for scene in scenes]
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


def _manifest_audio(lesson: dict[str, Any], audio_manifest: dict[str, Any]) -> list[dict[str, int]]:
    """Проверить манифест и вернуть фактические длительности en/ru для каждой сцены."""
    if not isinstance(audio_manifest, dict):
        raise ValueError("Корень audio_manifest.json должен быть JSON-объектом.")
    manifest_scenes = audio_manifest.get("scenes")
    lesson_scenes = lesson["scenes"]
    if not isinstance(manifest_scenes, list) or len(manifest_scenes) != len(lesson_scenes):
        raise ValueError("Число сцен в audio_manifest.json не совпадает с JSON урока.")

    result: list[dict[str, int]] = []
    for index, (scene, manifest_scene) in enumerate(zip(lesson_scenes, manifest_scenes), start=1):
        if not isinstance(manifest_scene, dict):
            raise ValueError(f"Некорректная запись сцены {index} в audio_manifest.json.")
        if manifest_scene.get("scene") != index or manifest_scene.get("name") != scene.get("name"):
            raise ValueError(f"Порядок или имя сцены {index} в аудио-манифесте не совпадает с уроком.")

        audio = manifest_scene.get("audio")
        if not isinstance(audio, dict):
            raise ValueError(f"В манифесте отсутствует audio для сцены {index}.")

        durations: dict[str, int] = {}
        for language, lesson_field in (("en", "english"), ("ru", "russian")):
            item = audio.get(language)
            if not isinstance(item, dict):
                raise ValueError(f"В манифесте отсутствует дорожка {language} для сцены {index}.")
            duration = item.get("duration_seconds")
            if isinstance(duration, bool) or not isinstance(duration, (int, float)):
                raise ValueError(f"Некорректная длительность {language} для сцены {index}.")
            if not math.isfinite(duration) or duration <= 0:
                raise ValueError(f"Длительность {language} для сцены {index} должна быть положительной.")
            manifest_text = item.get("text")
            # Манифест хранит именно озвученный TTS-текст (без IPA-слэшей и,
            # для en, без кириллицы); старые манифесты с экранным текстом
            # сцены тоже принимаем для совместимости.
            expected_texts = {
                scene[lesson_field].strip(),
                spoken_text_for_scene(lesson, scene, language),
            }
            if not isinstance(manifest_text, str) or manifest_text.strip() not in expected_texts:
                raise ValueError(
                    f"Текст дорожки {language} в сцене {index} не совпадает с текущим JSON урока."
                )
            duration_ms = round(duration * 1000)
            if duration_ms <= 0:
                raise ValueError(f"Длительность {language} для сцены {index} меньше 1 мс.")
            durations[language] = duration_ms
        result.append(durations)
    return result


def _manifest_scene_slots(
    lesson: dict[str, Any],
    audio_durations: list[dict[str, int]],
    total_seconds: float | None,
) -> list[int]:
    """Распределить длительность ролика, не сжимая речь и паузу викторины."""
    video = lesson["video"]["target_duration_seconds"]
    target_seconds = (
        (video["min"] + video["max"]) / 2 if total_seconds is None else total_seconds
    )
    if isinstance(target_seconds, bool) or not isinstance(target_seconds, (int, float)):
        raise ValueError("Общая длительность должна быть числом.")
    if not math.isfinite(target_seconds) or target_seconds <= 0:
        raise ValueError("Общая длительность должна быть положительной.")

    quiz_delay_ms = round(float(lesson["quiz"]["answer_delay_seconds"]) * 1000)
    # Минимумы сохраняют время на чтение коротких карточек. В каждой сцене
    # сначала звучит английская дорожка, затем русская. Викторина получает
    # полную паузу после обеих реплик, а затем ответ гарантированно держится
    # не меньше ANSWER_DISPLAY_MIN_MS (иначе при короткой речи на ответ могло
    # остаться меньше секунды).
    minimums = [3000, 2500, 2500, 2500, 3000, 3000, quiz_delay_ms + ANSWER_DISPLAY_MIN_MS, 3000]
    speech = [
        item["en"] + item["ru"] + (
            quiz_delay_ms + ANSWER_DISPLAY_MIN_MS
            if lesson["scenes"][index]["name"] == "quiz" else 0
        )
        for index, item in enumerate(audio_durations)
    ]
    base = [max(minimum, spoken) for minimum, spoken in zip(minimums, speech)]
    required_ms = sum(base)
    target_ms = max(round(target_seconds * 1000), required_ms)

    weights = [max(len(scene["english"]), len(scene["russian"]), 1) for scene in lesson["scenes"]]
    remaining = target_ms - required_ms
    weight_total = sum(weights)
    slots = [
        minimum + (remaining * weight // weight_total)
        for minimum, weight in zip(base, weights)
    ]
    slots[-1] += target_ms - sum(slots)
    return slots


def first_language_for_scene(scene_name: str) -> str:
    """Язык первой реплики сцены.

    Обычно сначала английская, затем русская. Исключение — сцена звука:
    сначала русская инструкция («Послушай внимательно этот звук»), затем
    английская озвучка самого звука/примеров (решение владельца по видео).
    """
    return "ru" if scene_name == "target_sound" else "en"


def _build_manifest_subtitles(
    lesson: dict[str, Any],
    audio_manifest: dict[str, Any],
    total_seconds: float | None = None,
) -> str:
    """Построить последовательные субтитры по реальным длительностям WAV."""
    audio_durations = _manifest_audio(lesson, audio_manifest)
    slots = _manifest_scene_slots(lesson, audio_durations, total_seconds)
    cues: list[tuple[int, int, str]] = []
    cursor = 0
    quiz_delay_ms = round(float(lesson["quiz"]["answer_delay_seconds"]) * 1000)

    for index, (scene, audio, slot_ms) in enumerate(
        zip(lesson["scenes"], audio_durations, slots)
    ):
        scene_end = cursor + slot_ms
        english_end = cursor + audio["en"]
        russian_start = english_end
        russian_end = russian_start + audio["ru"]

        if scene["name"] != "quiz" and first_language_for_scene(scene["name"]) == "ru":
            # Русская инструкция первой, английская озвучка звука второй и
            # держится на экране до конца сцены.
            cues.append((cursor, cursor + audio["ru"], scene["russian"].strip()))
            cues.append((cursor + audio["ru"], scene_end, scene["english"].strip()))
            cursor = scene_end
            continue

        cues.append((cursor, english_end, scene["english"].strip()))
        if scene["name"] == "quiz":
            cues.append((russian_start, russian_end, scene["russian"].strip()))
            options_end = russian_end + quiz_delay_ms
            options = " • ".join(lesson["quiz"]["options"])
            cues.append((russian_end, options_end, options))
            answer = lesson["quiz"]["correct_answer"]
            cues.append((
                options_end,
                scene_end,
                f"Correct answer: {answer}\nПравильный ответ: {answer}",
            ))
        else:
            # Русский текст остаётся на экране до конца сцены, чтобы его можно
            # было прочитать после окончания короткой русской реплики.
            cues.append((russian_start, scene_end, scene["russian"].strip()))
        cursor = scene_end

    blocks = []
    for number, (start, end, text) in enumerate(cues, start=1):
        if end <= start:
            raise ValueError(f"Получен пустой интервал субтитров: {start}..{end}.")
        blocks.append(
            f"{number}\n{format_srt_time(start)} --> {format_srt_time(end)}\n{text}\n"
        )
    return "\n".join(blocks)


def build_timeline(
    lesson: dict[str, Any],
    audio_manifest: dict[str, Any],
    total_seconds: float | None = None,
) -> list[dict[str, Any]]:
    """Публичный таймлайн по манифесту: слоты сцен и длительности en/ru в мс."""
    durations = _manifest_audio(lesson, audio_manifest)
    slots = _manifest_scene_slots(lesson, durations, total_seconds)
    timeline: list[dict[str, Any]] = []
    cursor = 0
    for index, (scene, audio, slot_ms) in enumerate(zip(lesson["scenes"], durations, slots), start=1):
        first_language = first_language_for_scene(scene["name"])
        second_language = "ru" if first_language == "en" else "en"
        timeline.append({
            "index": index,
            "name": scene["name"],
            "scene_data": scene,
            "slot_ms": slot_ms,
            "en_ms": audio["en"],
            "ru_ms": audio["ru"],
            "first_language": first_language,
            "first_ms": audio[first_language],
            "second_ms": audio[second_language],
            "start_ms": cursor,
        })
        cursor += slot_ms
    return timeline


def build_subtitles(
    lesson: dict[str, Any],
    total_seconds: float | None = None,
    audio_manifest: dict[str, Any] | None = None,
) -> str:
    """Собрать SRT. Если передан манифест, использовать фактическую длительность WAV."""
    if audio_manifest is not None:
        return _build_manifest_subtitles(lesson, audio_manifest, total_seconds)

    durations = _scene_durations(lesson, total_seconds)
    cues: list[tuple[int, int, str]] = []
    cursor = 0

    for scene, duration_ms in zip(lesson["scenes"], durations):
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
            cues.append((reveal_start, end, f"Correct answer: {answer}\nПравильный ответ: {answer}"))
        else:
            cues.append((cursor, end, f"{english}\n{russian}"))
        cursor = end

    blocks = []
    for number, (start, end, text) in enumerate(cues, start=1):
        blocks.append(
            f"{number}\n{format_srt_time(start)} --> {format_srt_time(end)}\n{text}\n"
        )
    return "\n".join(blocks)


def generate_metadata(
    lesson_path: Path,
    output_dir: Path,
    audio_manifest_path: Path | None = None,
) -> tuple[Path, Path]:
    """Проверить урок и создать description.txt и subtitles.srt."""
    with lesson_path.open("r", encoding="utf-8") as file:
        lesson = json.load(file)

    errors = validate_lesson(lesson)
    if errors:
        raise ValueError("Данные урока не прошли проверку:\n- " + "\n- ".join(errors))

    audio_manifest = None
    if audio_manifest_path is not None:
        with audio_manifest_path.open("r", encoding="utf-8") as file:
            audio_manifest = json.load(file)

    output_dir.mkdir(parents=True, exist_ok=True)
    description_path = output_dir / "description.txt"
    subtitles_path = output_dir / "subtitles.srt"
    description_path.write_text(build_description(lesson), encoding="utf-8")
    subtitles_path.write_text(
        build_subtitles(lesson, audio_manifest=audio_manifest), encoding="utf-8"
    )
    return description_path, subtitles_path


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Создать описание YouTube и субтитры из JSON урока."
    )
    parser.add_argument("lesson", type=Path, help="Путь к JSON-файлу урока")
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Каталог результата; по умолчанию output/lesson_NNN_A.",
    )
    parser.add_argument(
        "--audio-manifest",
        type=Path,
        help="Манифест Piper с фактической длительностью английских и русских WAV.",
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
        description_path, subtitles_path = generate_metadata(
            args.lesson, output_dir, args.audio_manifest
        )
    except FileNotFoundError as exc:
        print(f"Файл не найден: {exc.filename}", file=sys.stderr)
        return 2
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        print(f"Не удалось создать материалы: {exc}", file=sys.stderr)
        return 1

    print("Материалы созданы:")
    print(f"- {description_path}")
    print(f"- {subtitles_path}")
    if args.audio_manifest:
        print(f"- Субтитры синхронизированы по: {args.audio_manifest}")
    else:
        print("Временные метки предварительные: для точной синхронизации передайте --audio-manifest.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
