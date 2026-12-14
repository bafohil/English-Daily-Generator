"""Сборка MP4 урока из аудио-манифеста Piper, ассетов и текста сцен.

Сегмент = статичная карточка (фон, картинка, крупный текст) длительностью
по фактическому таймлайну из metadata.build_timeline. Аудио en/ru идёт
последовательно без наложения; речь не обрезается под целевой диапазон.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import textwrap
import unicodedata
from pathlib import Path
from typing import Any

from english_daily_generator.metadata import build_timeline
from english_daily_generator.validator import validate_lesson

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp")
VIDEO_W = 1080
VIDEO_H = 1920
FPS = 30

SCENE_ASSETS = {
    "intro": "blocks",
    "ending": "trophy",
}

# Эталон стиля: docs/VISUAL_STYLE.md (midcentury-toon из lemo-opuscar —
# адаптированные принципы, текст источника не копируется).
SCENE_BACKGROUNDS = [
    "0xFBF0DC",  # intro: кремовая бумага
    "0xFBE3D3",  # apple: коралловый оттенок
    "0xEDE3C8",  # ant: песок / овсянка
    "0xDDEBD9",  # alligator: оливково-мятный оттенок
    "0xFBF0DC",  # target_sound
    "0xFBE3D3",  # example
    "0xE4EAF2",  # quiz: пудрово-голубой оттенок
    "0xFBF0DC",  # ending
]
INK = "0x2B2118"       # тёплый почти-чёрный
INK_SOFT = "0x5A4632"  # тёплый коричневато-серый для подписей

FONT_CANDIDATES_BOLD = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
)
FONT_CANDIDATES_REGULAR = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
)


def find_asset(assets_dir: Path, asset_id: str) -> Path:
    matches = sorted(
        path
        for path in assets_dir.rglob(f"{asset_id}.*")
        if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
    )
    if len(matches) != 1:
        raise FileNotFoundError(
            f"Ожидался ровно один файл ассета {asset_id}.* в {assets_dir}, найдено: {len(matches)}."
        )
    return matches[0]


def asset_id_for_scene(lesson: dict[str, Any], scene: dict[str, Any]) -> str:
    name = scene["name"]
    words = [w for w in lesson.get("words", []) if isinstance(w, dict) and w.get("image")]
    first_word_image = str(words[0]["image"]) if words else None
    # Звук и викторина привязаны к первому слову урока (A: apple, B: bee и т.д.).
    if name in ("target_sound", "quiz") and first_word_image:
        return first_word_image
    if name == "example":
        # У урока A под предложение есть отдельный ассет яблони; у остальных
        # картинка слова, упомянутого в предложении примера (B: banana).
        if str(lesson.get("letter", "")).upper() == "A":
            return "apple_tree"
        example_text = str(scene.get("english", "")).casefold()
        for word in words:
            if str(word.get("word", "")).casefold() in example_text:
                return str(word["image"])
        return first_word_image or "blocks"
    if name in SCENE_ASSETS:
        return SCENE_ASSETS[name]
    for word in words:
        if str(word.get("word", "")).lower() == name:
            return str(word["image"])
    raise ValueError(f"Неизвестно, какой ассет нужен сцене {name}.")


def sanitize_display_text(text: str) -> str:
    """Оставить для экрана только обычные символы и переносы строк.

    Убираем невидимые управляющие символы (\r, \t, zero-width, BOM, ...)
    и combining-диакритики (например, U+032C под «t» в IPA Alligator):
    шрифт/рендер показывает их пустыми прямоугольниками в концах строк.
    Любые нестандартные пробелы превращаем в обычный пробел, разделитель
    «•» и ударение «ˈ» — в ASCII. Сам JSON урока и SRT не меняются —
    чистка только для экранного текста; строки дополнительно rstripped.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    kept: list[str] = []
    for ch in text:
        category = unicodedata.category(ch)
        if ch == "\n":
            kept.append(ch)
        elif category == "Zs":  # любые пробелы кроме обычного -> обычный
            kept.append(" ")
        elif category in ("Mn", "Me", "Cc", "Cf", "Co", "Cn"):
            continue
        else:
            kept.append(ch)
    cleaned = "".join(kept).replace("•", "|").replace("ˈ", "'")
    return "\n".join(re.sub(r" {2,}", " ", line.strip()) for line in cleaned.split("\n"))


def wrap_text(text: str, width: int) -> str:
    text = sanitize_display_text(text)
    lines: list[str] = []
    for paragraph in text.strip().split("\n"):
        lines.extend(textwrap.wrap(paragraph, width=width, break_long_words=False) or [""])
    return "\n".join(lines)


def fontsize_for(text: str, *, short: int, medium: int, long: int) -> int:
    max_line = max((len(line) for line in text.splitlines()), default=0)
    if max_line <= 10:
        return short
    if max_line <= 20:
        return medium
    return long


def fit_fontsize(text: str, preferred: int, *, char_factor: float,
                 max_width: int = 1000, minimum: int = 36) -> int:
    """Уменьшить кегль, если расчётная ширина самой длинной строки шире кадра.

    char_factor — консервативная средняя ширина символа в долях кегля
    (bold ~0.66, regular ~0.58): «What does duck mean?» одной строкой при
    кегле 92 измерялась шире 1080 и срезалась краями кадра.
    """
    max_line = max((len(line) for line in text.splitlines()), default=0)
    if max_line == 0:
        return preferred
    fitted = int(max_width / (max_line * char_factor))
    return max(minimum, min(preferred, fitted))


def display_for_scene(lesson: dict[str, Any], scene: dict[str, Any]) -> tuple[str, str]:
    """Крупный заголовок и подпись кадра (не дублируют построчно весь SRT)."""
    name = scene["name"]
    for word in lesson.get("words", []):
        if isinstance(word, dict) and str(word.get("word", "")).lower() == name:
            return str(word["word"]), sanitize_display_text(f"{word['ipa']}  •  {word['translation']}")
    if name == "intro":
        letter = str(lesson.get("letter", "A"))
        return f"{letter}{letter.lower()}", wrap_text(scene["english"], 26)
    if name == "target_sound":
        return sanitize_display_text(str(lesson["target_sound"]["ipa"])), wrap_text(scene["russian"], 26)
    if name == "example":
        return wrap_text(scene["english"], 18), wrap_text(scene["russian"], 26)
    if name == "quiz":
        return wrap_text(scene["english"], 16), wrap_text(scene["russian"], 26)
    if name == "ending":
        return "Great job!", wrap_text(scene["english"], 26)
    return wrap_text(scene["english"], 20), wrap_text(scene["russian"], 26)


def _font_option(candidates: tuple[str, ...]) -> str:
    for candidate in candidates:
        if Path(candidate).is_file():
            return f"fontfile={candidate}:"
    return ""  # в runner-е DejaVu/Liberation есть; иначе сработает шрифт по умолчанию


def _drawtext(textfile: Path, *, fontsize: int, y: int, color: str, alpha: str,
              font_option: str, enable: str | None = None) -> str:
    enable_part = f":enable='{enable}'" if enable else ""
    return (
        f"drawtext={font_option}textfile='{textfile}':fontsize={fontsize}:"
        f"x=(w-text_w)/2:y={y}:line_spacing=14:fontcolor={color}:"
        f"box=1:boxcolor=white@{alpha}:boxborderw=22{enable_part}"
    )


def build_segment_filter(*, duration_s: float, title_files: list[Path], subtitle_files: list[Path],
                         quiz_files: tuple[list[Path], list[Path]] | None, quiz_ru_end_s: float,
                         quiz_answer_s: float, bold: str, regular: str,
                         title_fontsize: int = 140, subtitle_fontsize: int = 54,
                         answer_fontsize: int = 80, options_fontsize: int = 66,
                         fade_in: bool = True, fade_out: bool = True) -> str:
    # Каждая строка текста — отдельный drawtext со своим файлом: внутренний
    # перенос строки (\n) внутри textfile в этом FFmpeg рендерится пустым
    # прямоугольником (tofu) в конце строки, что видно на кадрах сцен.
    def lines(files: list[Path], *, fontsize: int, y: int, color: str, alpha: str,
              font_option: str, enable: str | None = None) -> list[str]:
        # Шаг строк = кегль + рамка плашки (boxborderw=22 x2) + зазор: иначе
        # плашка следующей строки накрывает descenders (g, y) предыдущей.
        step = fontsize + 50
        return [
            _drawtext(path, fontsize=fontsize, y=y + i * step, color=color,
                      alpha=alpha, font_option=font_option, enable=enable)
            for i, path in enumerate(files)
        ]

    # Длинный блок подписей (intro, 4 строки) поднимаем, чтобы не упирался в низ кадра.
    subtitle_y = 1520
    if len(subtitle_files) > 1:
        block_bottom = (len(subtitle_files) - 1) * (subtitle_fontsize + 50) + subtitle_fontsize + 44
        subtitle_y = min(subtitle_y, 1830 - block_bottom)

    title_y = 1150 if quiz_files is not None else 1180
    drawtexts = lines(title_files, fontsize=title_fontsize, y=title_y, color=INK,
                      alpha="0.85", font_option=bold)
    if quiz_files is not None:
        options_files, answer_files = quiz_files
        ru_end = f"{quiz_ru_end_s:.3f}"
        ans = f"{quiz_answer_s:.3f}"
        drawtexts += lines(subtitle_files, fontsize=subtitle_fontsize, y=subtitle_y, color=INK_SOFT,
                           alpha="0.65", font_option=regular, enable=f"lt(t,{ru_end})")
        drawtexts += lines(options_files, fontsize=options_fontsize, y=1520, color=INK, alpha="0.9",
                           font_option=regular, enable=f"between(t,{ru_end},{ans})")
        # Ответ ниже заголовка и на месте вариантов (варианты к этому моменту
        # уже скрыты): раньше плашка ответа перекрывала низ заголовка.
        drawtexts += lines(answer_files, fontsize=answer_fontsize, y=1510, color="0x3E6B34",
                           alpha="0.95", font_option=bold, enable=f"gte(t,{ans})")
    else:
        drawtexts += lines(subtitle_files, fontsize=subtitle_fontsize, y=subtitle_y, color=INK_SOFT,
                           alpha="0.65", font_option=regular)
    fade_out_start = max(duration_s - 0.4, 0.0)
    # Fade только на внутренних границах: первый сегмент без fade-in (иначе
    # первый кадр чёрный — превью загрузки показывает чёрный экран), последний
    # без fade-out (конец не уходит в чёрный).
    fade_parts: list[str] = []
    if fade_in:
        fade_parts.append("fade=t=in:st=0:d=0.4")
    if fade_out:
        fade_parts.append(f"fade=t=out:st={fade_out_start:.3f}:d=0.4")
    fade_parts.append("format=yuv420p[v]")
    # Лейблы обязательны: цепочка после [base] не подхватится без входных меток.
    parts = [
        "[1:v]scale=980:980:force_original_aspect_ratio=decrease[img]",
        "[0:v]noise=alls=6:allf=u[bg]",  # усреднённое зерно: текстура бумаги без убийства сжатия
        "[bg][img]overlay=(W-w)/2:170[base]",
    ]
    previous = "base"
    for index, drawtext in enumerate(drawtexts):
        label = "v_in" if index == len(drawtexts) - 1 else f"t{index}"
        parts.append(f"[{previous}]{drawtext}[{label}]")
        previous = label
    parts.append(f"[v_in]{','.join(fade_parts)}")
    return ",".join(parts)


def build_audio_filter(timeline: list[dict[str, Any]], wav_inputs: int) -> tuple[str, int]:
    """adelay каждого WAV в его слот + amix. Возвращает (граф, метка выхода)."""
    parts: list[str] = []
    labels: list[str] = []
    for position, item in enumerate(timeline):
        en_input = 1 + position * 2
        ru_input = en_input + 1
        # Порядок реплик сцены: в сцене звука сначала русская инструкция.
        if item.get("first_language") == "ru":
            offsets = (
                (en_input, item["start_ms"] + item["ru_ms"]),
                (ru_input, item["start_ms"]),
            )
        else:
            offsets = (
                (en_input, item["start_ms"]),
                (ru_input, item["start_ms"] + item["en_ms"]),
            )
        for input_index, offset_ms in offsets:
            label = f"a{input_index}"
            # Без apad: бесконечный пад до amix(duration=longest) не даст закончить поток.
            parts.append(f"[{input_index}:a]aresample=44100,adelay={offset_ms}|{offset_ms}[{label}]")
            labels.append(f"[{label}]")
    parts.append(f"{''.join(labels)}amix=inputs={wav_inputs}:duration=longest:normalize=0")
    return ",".join(parts), wav_inputs


def _run(command: list[str]) -> None:
    print("+ " + " ".join(command), flush=True)
    completed = subprocess.run(command, check=False)
    if completed.returncode != 0:
        raise RuntimeError(f"Команда завершилась с кодом {completed.returncode}: {command[0]} ...")


def _segment_command(ffmpeg: str, *, duration_s: float, background: str, asset: Path,
                     filter_graph: str, output: Path) -> list[str]:
    return [
        ffmpeg, "-y",
        "-f", "lavfi", "-i", f"color=c={background}:s={VIDEO_W}x{VIDEO_H}:r={FPS}:d={duration_s:.3f}",
        "-loop", "1", "-t", f"{duration_s:.3f}", "-i", str(asset),
        "-filter_complex", filter_graph,
        "-map", "[v]", "-c:v", "libx264", "-preset", "fast", "-crf", "20",
        # Явный BT.709: без тегов предпросмотры части плееров показывают чёрный экран.
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-color_range", "tv",
        "-r", str(FPS), str(output),
    ]


def write_line_files(text_dir: Path, stem: str, kind: str, text: str) -> list[Path]:
    """По файлу на строку текста: drawtext не должен видеть внутренних \\n."""
    paths: list[Path] = []
    for index, line in enumerate(text.split("\n")):
        path = text_dir / f"{stem}_{kind}_{index}.txt"
        path.write_text(line.rstrip() + "\n", encoding="utf-8")
        paths.append(path)
    return paths


def render_video(lesson_path: Path, audio_manifest_path: Path, assets_dir: Path,
                 output_dir: Path, *, ffmpeg: str = "ffmpeg", subtitles_path: Path | None = None) -> Path:
    lesson = json.loads(lesson_path.read_text(encoding="utf-8"))
    errors = validate_lesson(lesson)
    if errors:
        raise ValueError("Данные урока не прошли проверку:\n- " + "\n- ".join(errors))
    if shutil.which(ffmpeg) is None:
        raise RuntimeError(
            f"ffmpeg не найден ({ffmpeg}). В GitHub Actions его ставит workflow "
            "(apt-get install -y ffmpeg); локально на телефоне не ставим."
        )
    manifest = json.loads(audio_manifest_path.read_text(encoding="utf-8"))
    timeline = build_timeline(lesson, manifest)
    video_cfg = lesson["video"]
    width = int(video_cfg["resolution"]["width"])
    height = int(video_cfg["resolution"]["height"])
    if (width, height) != (VIDEO_W, VIDEO_H):
        raise ValueError(f"Шаблон рассчитан на {VIDEO_W}x{VIDEO_H}, в уроке {width}x{height}.")

    bold = _font_option(FONT_CANDIDATES_BOLD)
    regular = _font_option(FONT_CANDIDATES_REGULAR)
    output_dir.mkdir(parents=True, exist_ok=True)
    work_dir = output_dir / "_render_work"
    text_dir = work_dir / "text"
    text_dir.mkdir(parents=True, exist_ok=True)
    segments_dir = work_dir / "segments"
    segments_dir.mkdir(parents=True, exist_ok=True)

    quiz_delay_ms = round(float(lesson["quiz"]["answer_delay_seconds"]) * 1000)
    segment_paths: list[Path] = []
    wav_paths: list[Path] = []
    for item in timeline:
        scene = item["scene_data"]
        asset = find_asset(assets_dir, asset_id_for_scene(lesson, scene))
        title, subtitle = display_for_scene(lesson, scene)
        stem = f"scene_{item['index']:02d}_{scene['name']}"
        title_files = write_line_files(text_dir, stem, "title", title)
        subtitle_files = write_line_files(text_dir, stem, "subtitle", subtitle)

        quiz_files = None
        quiz_ru_end_s = 0.0
        quiz_answer_s = 0.0
        answer_fontsize = 80
        options_fontsize = 66
        if scene["name"] == "quiz":
            options_text = wrap_text(" • ".join(lesson["quiz"]["options"]), 24)
            options_files = write_line_files(text_dir, stem, "options", options_text)
            options_fontsize = fit_fontsize(options_text, 66, char_factor=0.58)
            answer = str(lesson["quiz"]["correct_answer"])
            answer_text = wrap_text(f"Correct answer: {answer}\nПравильный ответ: {answer}", 24)
            answer_files = write_line_files(text_dir, stem, "answer", answer_text)
            # Длинный ответ («Правильный ответ: Яблоко») крупным кеглем вылезал за экран.
            answer_fontsize = fit_fontsize(
                answer_text, fontsize_for(answer_text, short=76, medium=60, long=48),
                char_factor=0.66,
            )
            quiz_files = (options_files, answer_files)
            quiz_ru_end_s = (item["en_ms"] + item["ru_ms"]) / 1000
            quiz_answer_s = quiz_ru_end_s + quiz_delay_ms / 1000

        background = SCENE_BACKGROUNDS[(item["index"] - 1) % len(SCENE_BACKGROUNDS)]
        duration_s = item["slot_ms"] / 1000
        # Заголовок из одной-двух коротких строк крупнее, длинные фразы — мельче.
        graph = build_segment_filter(
            duration_s=duration_s,
            title_files=title_files, subtitle_files=subtitle_files,
            quiz_files=quiz_files, quiz_ru_end_s=quiz_ru_end_s, quiz_answer_s=quiz_answer_s,
            bold=bold, regular=regular,
            title_fontsize=fit_fontsize(
                title,
                min(
                    fontsize_for(title, short=150, medium=108, long=74),
                    92 if scene["name"] == "quiz" else 10_000,
                ),
                char_factor=0.66,
            ),
            subtitle_fontsize=fit_fontsize(
                subtitle,
                fontsize_for(subtitle, short=58, medium=54, long=46),
                char_factor=0.58,
            ),
            answer_fontsize=answer_fontsize,
            options_fontsize=options_fontsize,
            fade_in=item["index"] > 1,
            fade_out=item["index"] < len(timeline),
        )
        segment = segments_dir / f"{stem}.mp4"
        _run(_segment_command(
            ffmpeg, duration_s=duration_s, background=background, asset=asset,
            filter_graph=graph, output=segment,
        ))
        segment_paths.append(segment)

        for language in ("en", "ru"):
            entry = manifest["scenes"][item["index"] - 1]["audio"][language]
            wav = audio_manifest_path.parent / entry["file"]
            if not wav.is_file():
                raise FileNotFoundError(f"Не найден WAV из манифеста: {wav}")
            wav_paths.append(wav)

    concat_list = work_dir / "segments.txt"
    concat_list.write_text(
        "".join(f"file '{path.resolve()}'\n" for path in segment_paths), encoding="utf-8")

    video_only = work_dir / "video_only.mp4"
    _run([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list),
          "-c", "copy", str(video_only)])

    total_s = sum(item["slot_ms"] for item in timeline) / 1000
    audio_graph, _ = build_audio_filter(timeline, len(wav_paths))
    audio_graph += f",apad,atrim=0:{total_s:.3f},aresample=44100[aout]"

    lesson_id = int(lesson["lesson_id"])
    letter = str(lesson["letter"])
    output_path = output_dir / f"lesson_{lesson_id:03d}_{letter}.mp4"
    command = [ffmpeg, "-y", "-i", str(video_only)]
    for wav in wav_paths:
        command += ["-i", str(wav)]
    # Без мягкого сабтитр-трека (mov_text/tx3g) в MP4: экранный текст уже
    # вшит drawtext, а SRT остаётся отдельным файлом в пакете. Часть
    # предпросмотров на файлах с tx3g показывала чёрный экран.
    command += ["-filter_complex", audio_graph, "-map", "0:v", "-map", "[aout]"]
    command += [
        "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-ar", "44100",
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-color_range", "tv",
    ]
    # faststart: moov до mdat, иначе часть предпросмотров (браузер/YouTube
    # при выборе файла) показывает чёрный экран или «предпросмотр недоступен».
    command += ["-movflags", "+faststart"]
    command += ["-metadata", f"title={lesson['youtube']['title']}", str(output_path)]
    _run(command)

    thumbnail = output_dir / f"thumbnail_{letter}.jpg"
    _run([ffmpeg, "-y", "-ss", "1", "-i", str(output_path), "-frames:v", "1", str(thumbnail)])

    # Кадры середины каждой сцены для визуальной проверки без просмотра видео.
    frames_dir = output_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    for item in timeline:
        midpoint_s = (item["start_ms"] + item["slot_ms"] / 2) / 1000
        frame_path = frames_dir / f"scene_{item['index']:02d}_{item['name']}.jpg"
        _run([ffmpeg, "-y", "-ss", f"{midpoint_s:.3f}", "-i", str(output_path),
              "-frames:v", "1", "-q:v", "3", str(frame_path)])
    return output_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Собрать MP4 урока (Python + FFmpeg).")
    parser.add_argument("lesson", type=Path)
    parser.add_argument("--audio-manifest", type=Path, required=True)
    parser.add_argument("--assets-dir", type=Path, default=Path("assets"))
    parser.add_argument("--output-dir", type=Path, default=Path("output/lesson_001_A"))
    parser.add_argument("--subtitles", type=Path, default=None)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    args = parser.parse_args()
    try:
        output = render_video(
            args.lesson, args.audio_manifest, args.assets_dir, args.output_dir,
            ffmpeg=args.ffmpeg, subtitles_path=args.subtitles,
        )
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError, KeyError) as exc:
        print(f"Ошибка сборки видео: {exc}", file=sys.stderr)
        return 1
    print(f"Видео создано: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
