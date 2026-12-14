"""Генерация отдельных аудиофрагментов урока через локальный Piper TTS."""

from __future__ import annotations

import argparse
import json
import re
import sys
import wave
from pathlib import Path
from typing import Any

VOICE_CONFIG = {
    "en": {
        "model": "en_US-kristin-medium",
        "required_card_terms": ("public domain", "trained from scratch"),
        "license_summary": "Public domain; voice card must confirm training from scratch.",
        "source": "https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/kristin/medium",
    },
    "ru": {
        "model": "ru_RU-denis-medium",
        "required_card_terms": ("cc0", "rdh"),
        "license_summary": "CC0 dataset and CC0 rdh base; voice card must confirm this training chain.",
        "source": "https://huggingface.co/rhasspy/piper-voices/tree/main/ru/ru_RU/denis/medium",
    },
}

# IPA-записи в тексте для озвучки: TTS буквально читает слэши и символы
# транскрипции («slash small cap I slash»), поэтому экранный текст и
# TTS-текст разделяем: известные IPA заменяем произносимыми фразами,
# остальные /.../ вырезаем целиком.
IPA_SPOKEN_REPLACEMENTS = {
    "/eɪ/": "ay",
    "/æ/": "a as in apple",
}

# Произносимые названия букв (для сегмента letter_name.ipa в intro).
LETTER_NAME_SPOKEN = {
    "A": "ay", "B": "bee", "C": "cee", "D": "dee", "E": "ee", "F": "ef",
    "G": "gee", "H": "aitch", "I": "eye", "J": "jay", "K": "kay", "L": "el",
    "M": "em", "N": "en", "O": "oh", "P": "pee", "Q": "cue", "R": "ar",
    "S": "ess", "T": "tee", "U": "you", "V": "vee", "W": "double-u",
    "X": "ex", "Y": "wy", "Z": "zee",
}


def _clean_spoken_punctuation(text: str) -> str:
    text = re.sub(r",(?=\s*[.!?])", "", text)
    text = re.sub(r"\s+([,.!?])", r"\1", text)
    text = re.sub(r"([,.!?])\s*([,.!?])", r"\2", text)
    text = re.sub(r"\s{2,}", " ", text).strip()
    return text.rstrip(":,").strip()


def spoken_text_for_scene(lesson: dict[str, Any], scene: dict[str, Any], language: str) -> str:
    """Текст именно для TTS (не экранный): без IPA-слэшей и чужого алфавита."""
    field = "english" if language == "en" else "russian"
    text = str(scene.get(field, "")).strip()
    words = [w for w in lesson.get("words", []) if isinstance(w, dict) and w.get("word")]
    first_word = str(words[0]["word"]).lower() if words else ""
    letter_ipa = str(lesson.get("letter_name", {}).get("ipa", ""))
    letter = str(lesson.get("letter", "")).lower()

    def replace_ipa(match: re.Match[str]) -> str:
        segment = match.group(0)
        if segment in IPA_SPOKEN_REPLACEMENTS:
            return IPA_SPOKEN_REPLACEMENTS[segment]
        inner = segment.strip("/")
        # Название буквы — произносимым словом (C -> «cee»); короткие фонемы —
        # примером первого слова (/b/ -> «b as in bee»).
        if segment == letter_ipa and letter.upper() in LETTER_NAME_SPOKEN:
            return LETTER_NAME_SPOKEN[letter.upper()]
        if first_word and len(inner) == 1:
            ascii_letters = [ch for ch in inner if ch.isascii() and ch.isalpha()]
            if ascii_letters:
                return f"{ascii_letters[0]} as in {first_word}"
        return ""

    text = re.sub(r"/[^/\s][^/]*/", replace_ipa, text)
    if language == "en":
        # Кириллические слова в английской дорожке заменяем переводами из
        # урока (яблоко -> apple), остаток кириллицы вырезаем: иначе
        # английский синтезатор читает её по буквам.
        for word in lesson.get("words", []):
            if isinstance(word, dict) and word.get("translation") and word.get("word"):
                text = re.sub(
                    re.escape(str(word["translation"])),
                    str(word["word"]).lower(),
                    text,
                    flags=re.IGNORECASE,
                )
        text = re.sub(r"[А-Яа-яЁё]+", "", text)
    return _clean_spoken_punctuation(text)


def _find_model(models_dir: Path, model_name: str) -> tuple[Path, Path]:
    matches = list(models_dir.rglob(f"{model_name}.onnx"))
    if len(matches) != 1:
        raise FileNotFoundError(
            f"Ожидалась ровно одна модель {model_name}.onnx в {models_dir}, найдено: {len(matches)}."
        )
    model_path = matches[0]
    # CLI Piper скачивает ONNX-файлы непосредственно в --data-dir. Карточки
    # лицензий workflow загружает отдельно и именует по модели, чтобы не смешать голоса.
    card_candidates = (
        model_path.parent / "MODEL_CARD",
        models_dir / f"MODEL_CARD_{model_name}",
    )
    card_path = next((path for path in card_candidates if path.is_file()), card_candidates[-1])
    config_path = model_path.with_name(model_path.name + ".json")
    if not config_path.is_file():
        raise FileNotFoundError(f"Не найден конфиг голоса: {config_path}")
    if not card_path.is_file():
        raise FileNotFoundError(
            f"Не найдена MODEL_CARD голоса {model_name}. Проверены: "
            + ", ".join(str(path) for path in card_candidates)
        )
    return model_path, card_path


def _check_model_card(card_path: Path, language: str) -> str:
    card = card_path.read_text(encoding="utf-8")
    normalized = card.casefold()
    missing = [
        term for term in VOICE_CONFIG[language]["required_card_terms"]
        if term.casefold() not in normalized
    ]
    if missing:
        raise ValueError(
            f"Лицензионная карточка {card_path} не подтверждает ожидаемую цепочку. "
            f"Не найдены признаки: {', '.join(missing)}. Генерация остановлена."
        )
    return card


def generate_audio(
    lesson_path: Path,
    models_dir: Path,
    output_dir: Path,
) -> Path:
    """Создать отдельные WAV для каждой сцены и JSON-манифест фактической длительности."""
    lesson = json.loads(lesson_path.read_text(encoding="utf-8"))
    scenes = lesson.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        raise ValueError("В JSON урока отсутствует непустой список scenes.")

    # Сначала проверяем все MODEL_CARD. При неподходящей лицензии не загружаем движок и не синтезируем речь.
    verified_models: dict[str, tuple[Path, str]] = {}
    for language, settings in VOICE_CONFIG.items():
        model_path, card_path = _find_model(models_dir, settings["model"])
        verified_models[language] = (model_path, _check_model_card(card_path, language))

    # Импорт выполняется только при запуске генерации, чтобы обычные тесты не требовали Piper.
    try:
        from piper_tts import PiperVoice
    except ImportError as exc:
        raise RuntimeError(
            "Piper не установлен. В GitHub Actions установите piper-tts==1.9.0."
        ) from exc

    output_dir.mkdir(parents=True, exist_ok=True)
    audio_dir = output_dir / "audio"
    licenses_dir = output_dir / "licenses"
    audio_dir.mkdir(parents=True, exist_ok=True)
    licenses_dir.mkdir(parents=True, exist_ok=True)

    voices: dict[str, Any] = {}
    model_metadata: dict[str, dict[str, str]] = {}
    for language, settings in VOICE_CONFIG.items():
        model_path, card = verified_models[language]
        voices[language] = PiperVoice.load(str(model_path))
        (licenses_dir / f"MODEL_CARD_{settings['model']}.txt").write_text(
            card, encoding="utf-8"
        )
        model_metadata[language] = {
            "model": settings["model"],
            "source": settings["source"],
            "license_summary": settings["license_summary"],
            "model_card_copy": f"licenses/MODEL_CARD_{settings['model']}.txt",
        }

    manifest_scenes = []
    for index, scene in enumerate(scenes, start=1):
        scene_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(scene.get("name", f"scene_{index}")))
        scene_files: dict[str, dict[str, Any]] = {}
        for language, field in (("en", "english"), ("ru", "russian")):
            spoken_text = spoken_text_for_scene(lesson, scene, language)
            if not spoken_text:
                raise ValueError(f"В сцене {index} отсутствует текст {field}.")
            filename = f"scene_{index:02d}_{scene_name}_{language}.wav"
            wav_path = audio_dir / filename
            with wave.open(str(wav_path), "wb") as wav_file:
                voices[language].synthesize_wav(spoken_text, wav_file)
            with wave.open(str(wav_path), "rb") as wav_file:
                frames = wav_file.getnframes()
                sample_rate = wav_file.getframerate()
                duration = frames / sample_rate
                if frames <= 0 or sample_rate <= 0:
                    raise ValueError(f"Piper создал пустой или некорректный WAV: {wav_path}")
            scene_files[language] = {
                "file": f"audio/{filename}",
                "text": spoken_text,
                "duration_seconds": round(duration, 3),
                "sample_rate": sample_rate,
                "channels": 1,
            }
        manifest_scenes.append({
            "scene": index,
            "name": scene.get("name", scene_name),
            "audio": scene_files,
        })

    manifest = {
        "lesson_id": lesson.get("lesson_id"),
        "title": lesson.get("title"),
        "generator": "Piper TTS 1.9.0",
        "voices": model_metadata,
        "scenes": manifest_scenes,
        "total_audio_seconds": {
            language: round(
                sum(scene["audio"][language]["duration_seconds"] for scene in manifest_scenes),
                3,
            )
            for language in ("en", "ru")
        },
        "note": "Длительности измерены по фактическим WAV-файлам. Субтитры пока не пересчитаны этим модулем.",
    }
    manifest_path = output_dir / "audio_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest_path


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Создать отдельные английские и русские WAV-фрагменты урока через Piper."
    )
    parser.add_argument("lesson", type=Path, help="Путь к JSON урока")
    parser.add_argument("--models-dir", type=Path, default=Path("models"))
    parser.add_argument("--output-dir", type=Path, default=Path("output/lesson_001_A"))
    args = parser.parse_args()
    try:
        manifest = generate_audio(args.lesson, args.models_dir, args.output_dir)
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(f"Ошибка генерации аудио: {exc}", file=sys.stderr)
        return 1
    print(f"Аудио и манифест созданы: {manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
