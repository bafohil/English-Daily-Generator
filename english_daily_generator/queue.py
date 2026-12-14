"""Выбор уроков для ручного запуска сборочного workflow.

Владелец вводит только букву (например, B) — файл урока находит сам код.
Без буквы берутся следующие по алфавиту уроки после `queue_after_letter`
из progress.json (агент обновляет его при приёмке урока владельцем).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

MAX_COUNT = 5


def load_lessons(lessons_dir: Path) -> list[dict[str, Any]]:
    lessons: list[dict[str, Any]] = []
    for path in sorted(lessons_dir.glob("lesson_*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        lessons.append({
            "path": path,
            "letter": str(data.get("letter", "")).upper(),
            "lesson_id": int(data.get("lesson_id", 0)),
        })
    lessons.sort(key=lambda item: item["lesson_id"])
    return lessons


def resolve_lessons(lessons_dir: Path, progress_path: Path | None,
                    letter: str = "", count: int = 1) -> list[Path]:
    lessons = load_lessons(lessons_dir)
    if not lessons:
        raise ValueError(f"В {lessons_dir} нет файлов уроков lesson_*.json.")
    letter = (letter or "").strip().upper()
    if letter:
        if len(letter) != 1 or not letter.isalpha():
            raise ValueError("Поле letter должно быть одной буквой, например B.")
        matches = [item for item in lessons if item["letter"] == letter]
        if not matches:
            available = ", ".join(item["letter"] for item in lessons)
            raise ValueError(f"Урок для буквы {letter} не найден. Доступные уроки: {available}.")
        return [matches[0]["path"]]
    if not (1 <= count <= MAX_COUNT):
        raise ValueError(f"count должно быть от 1 до {MAX_COUNT}.")
    after = ""
    if progress_path is not None and progress_path.is_file():
        progress = json.loads(progress_path.read_text(encoding="utf-8"))
        after = str(progress.get("queue_after_letter", "")).upper()
    candidates = [item for item in lessons if not after or item["letter"] > after]
    chosen = candidates[:count]
    if not chosen:
        raise ValueError(
            f"Нет уроков после буквы {after or '—'}: следующий урок ещё не создан "
            "(агент добавляет lessons/lesson_NNN_<буква>.json)."
        )
    return [item["path"] for item in chosen]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Выбрать уроки для сборки (буква или очередь).")
    parser.add_argument("--lessons-dir", type=Path, default=Path("lessons"))
    parser.add_argument("--progress", type=Path, default=Path("progress.json"))
    parser.add_argument("--letter", default="", help="Одна буква, например B (пусто = следующий по очереди)")
    parser.add_argument("--count", type=int, default=1, help="Сколько следующих уроков взять (1-5)")
    parser.add_argument("--format", choices=("lines", "matrix"), default="lines")
    args = parser.parse_args(argv)
    try:
        resolved = resolve_lessons(args.lessons_dir, args.progress, args.letter, args.count)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"Ошибка выбора урока: {exc}", file=sys.stderr)
        return 2
    if args.format == "matrix":
        print("matrix=" + json.dumps({"lesson_file": [str(p) for p in resolved]}))
    else:
        for path in resolved:
            print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
