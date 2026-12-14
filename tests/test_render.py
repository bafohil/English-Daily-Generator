import json
import struct
import tempfile
import unittest
from pathlib import Path

from english_daily_generator.asset_art import ASSETS, draw_apple
from english_daily_generator.metadata import build_timeline
from english_daily_generator.render import (
    _segment_command,
    asset_id_for_scene,
    build_audio_filter,
    build_segment_filter,
    display_for_scene,
    find_asset,
    fit_fontsize,
    sanitize_display_text,
    wrap_text,
)
from english_daily_generator.validator import validate_lesson

ROOT = Path(__file__).resolve().parent.parent
LESSON = json.loads((ROOT / "lessons" / "lesson_001_A.json").read_text(encoding="utf-8"))


def fake_manifest(lesson, en_ms=1000, ru_ms=1200):
    return {
        "scenes": [
            {
                "scene": index,
                "name": scene["name"],
                "audio": {
                    "en": {"text": scene["english"], "duration_seconds": en_ms / 1000},
                    "ru": {"text": scene["russian"], "duration_seconds": ru_ms / 1000},
                },
            }
            for index, scene in enumerate(lesson["scenes"], start=1)
        ]
    }


class RenderTest(unittest.TestCase):
    def test_wrap_text(self):
        wrapped = wrap_text("Hello! Let's learn English! This is the letter A.", 12)
        self.assertTrue(all(len(line) <= 12 for line in wrapped.splitlines()))

    def test_sanitize_display_text_removes_combining_and_rare_symbols(self):
        # U+032C под «t» в IPA Alligator рендер мог показать чёрным квадратом.
        cleaned = sanitize_display_text("/ˈæl.ɪ.ɡeɪ.t̬ɚ/  •  Аллигатор")
        self.assertNotIn("̬", cleaned)
        self.assertNotIn("•", cleaned)
        self.assertNotIn("ˈ", cleaned)
        self.assertIn("Аллигатор", cleaned)
        self.assertIn("æ", cleaned)  # базовые IPA-символы не трогаем

    def test_sanitize_display_text_removes_invisible_control_chars(self):
        cleaned = sanitize_display_text("слово\u00a0\u200b\tдругое\r\nтретья\ufeff строка   \n")
        for ch in ("\u00a0", "\u200b", "\t", "\r", "\ufeff"):
            self.assertNotIn(ch, cleaned)
        self.assertNotIn("   \n", cleaned)  # хвостовые пробелы в конце строк срезаны
        self.assertIn("слово другое", cleaned)
        self.assertIn("третья строка", cleaned)

    def test_display_word_scene(self):
        title, subtitle = display_for_scene(LESSON, LESSON["scenes"][1])
        self.assertEqual(title, "Apple")
        self.assertIn("Яблоко", subtitle)

    def test_fit_fontsize_shrinks_overflowing_line(self):
        # «What does duck mean?» при кегле 92 вылезала за края кадра 1080.
        fitted = fit_fontsize("What does duck mean?", 92, char_factor=0.66)
        self.assertLess(fitted, 92)
        self.assertEqual(fitted, int(1000 / (20 * 0.66)))
        self.assertEqual(fit_fontsize("Bee", 150, char_factor=0.66), 150)
        self.assertEqual(fit_fontsize("mean?", 92, char_factor=0.66), 92)

    def test_display_intro_and_quiz(self):
        title, _ = display_for_scene(LESSON, LESSON["scenes"][0])
        self.assertEqual(title, "Aa")
        title, _ = display_for_scene(LESSON, LESSON["scenes"][6])
        self.assertIn("What does apple mean?", title.replace("\n", " "))
        # Вопрос с коротким словом (duck) тоже обязан переноситься на 2 строки.
        lesson_d = json.loads((ROOT / "lessons" / "lesson_004_D.json").read_text(encoding="utf-8"))
        quiz_title, _ = display_for_scene(lesson_d, lesson_d["scenes"][6])
        self.assertEqual(len(quiz_title.splitlines()), 2)
        self.assertTrue(all(len(line) <= 16 for line in quiz_title.splitlines()))

    def test_lesson_b_validates_and_maps_assets(self):
        lesson_b = json.loads((ROOT / "lessons" / "lesson_002_B.json").read_text(encoding="utf-8"))
        self.assertEqual(validate_lesson(lesson_b, ROOT / "assets" / "objects"), [])
        by_name = {scene["name"]: scene for scene in lesson_b["scenes"]}
        self.assertEqual(asset_id_for_scene(lesson_b, by_name["target_sound"]), "bee")
        self.assertEqual(asset_id_for_scene(lesson_b, by_name["quiz"]), "bee")
        self.assertEqual(asset_id_for_scene(lesson_b, by_name["example"]), "banana")
        self.assertEqual(asset_id_for_scene(lesson_b, by_name["ball"]), "ball")

    def test_lesson_c_validates_and_maps_assets(self):
        lesson_c = json.loads((ROOT / "lessons" / "lesson_003_C.json").read_text(encoding="utf-8"))
        self.assertEqual(validate_lesson(lesson_c, ROOT / "assets" / "objects"), [])
        by_name = {scene["name"]: scene for scene in lesson_c["scenes"]}
        self.assertEqual(asset_id_for_scene(lesson_c, by_name["target_sound"]), "cat")
        self.assertEqual(asset_id_for_scene(lesson_c, by_name["quiz"]), "cat")
        self.assertEqual(asset_id_for_scene(lesson_c, by_name["example"]), "cat")
        self.assertEqual(asset_id_for_scene(lesson_c, by_name["car"]), "car")

    def test_lesson_d_validates_and_maps_assets(self):
        lesson_d = json.loads((ROOT / "lessons" / "lesson_004_D.json").read_text(encoding="utf-8"))
        self.assertEqual(validate_lesson(lesson_d, ROOT / "assets" / "objects"), [])
        by_name = {scene["name"]: scene for scene in lesson_d["scenes"]}
        self.assertEqual(asset_id_for_scene(lesson_d, by_name["target_sound"]), "dog")
        self.assertEqual(asset_id_for_scene(lesson_d, by_name["quiz"]), "dog")
        self.assertEqual(asset_id_for_scene(lesson_d, by_name["example"]), "dog")
        self.assertEqual(asset_id_for_scene(lesson_d, by_name["door"]), "door")

    def test_asset_mapping_covers_all_scenes(self):
        for scene in LESSON["scenes"]:
            asset_id = asset_id_for_scene(LESSON, scene)
            self.assertIn(asset_id, ASSETS)

    def test_find_asset(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "objects"
            root.mkdir()
            (root / "apple.png").write_bytes(b"x")
            self.assertEqual(find_asset(Path(tmp), "apple"), root / "apple.png")
            with self.assertRaises(FileNotFoundError):
                find_asset(Path(tmp), "ant")

    def test_timeline_uses_manifest_and_quiz_delay(self):
        timeline = build_timeline(LESSON, fake_manifest(LESSON))
        self.assertEqual(len(timeline), 8)
        quiz = timeline[6]
        quiz_delay_ms = int(LESSON["quiz"]["answer_delay_seconds"] * 1000)
        # Слот викторины не короче en + ru + пауза + гарантированные 4 с на ответ.
        self.assertGreaterEqual(quiz["slot_ms"], quiz["en_ms"] + quiz["ru_ms"] + quiz_delay_ms + 4000)
        answer_display_ms = quiz["slot_ms"] - (quiz["en_ms"] + quiz["ru_ms"] + quiz_delay_ms)
        self.assertGreaterEqual(answer_display_ms, 4000)
        starts = [item["start_ms"] for item in timeline]
        self.assertEqual(starts, sorted(starts))
        self.assertEqual(starts[0], 0)

    def test_timeline_rejects_mismatched_manifest_text(self):
        manifest = fake_manifest(LESSON)
        manifest["scenes"][0]["audio"]["en"]["text"] = "другой текст"
        with self.assertRaises(ValueError):
            build_timeline(LESSON, manifest)

    def test_segment_filter_quiz_timing(self):
        graph = build_segment_filter(
            duration_s=10.0,
            title_files=[Path("t0.txt"), Path("t1.txt")], subtitle_files=[Path("s.txt")],
            quiz_files=([Path("o0.txt"), Path("o1.txt")], [Path("a0.txt"), Path("a1.txt")]),
            quiz_ru_end_s=2.2, quiz_answer_s=5.2, answer_fontsize=48,
            bold="font=DejaVu Sans:", regular="font=DejaVu Sans:",
        )
        # По одному drawtext на строку: внутренний \n в textfile давал tofu-квадраты.
        self.assertEqual(graph.count("drawtext="), 2 + 1 + 2 + 2)
        self.assertIn("fontsize=48", graph)  # ответ уменьшен, чтобы не вылезал за экран
        self.assertIn(":y=1510:", graph)  # плашка ответа ниже заголовка, без перекрытия
        self.assertIn(":y=1150:", graph)  # заголовок викторины поднят выше обычного
        self.assertIn("between(t,2.200,5.200)", graph)
        self.assertIn("gte(t,5.200)", graph)
        self.assertIn("lt(t,2.200)", graph)  # русский текст не перекрывает варианты
        self.assertIn("fade=t=in", graph)

    def test_first_and_last_segment_have_no_black_fade(self):
        # Первый кадр с fade-in чёрный — предпросмотр загрузки показывал чёрный экран.
        graph = build_segment_filter(
            duration_s=5.0,
            title_files=[Path("t.txt")], subtitle_files=[Path("s.txt")],
            quiz_files=None, quiz_ru_end_s=0.0, quiz_answer_s=0.0,
            bold="font=DejaVu Sans:", regular="font=DejaVu Sans:",
            fade_in=False, fade_out=False,
        )
        self.assertNotIn("fade=", graph)
        self.assertIn("format=yuv420p[v]", graph)

    def test_segment_command_tags_bt709(self):
        # Без явных цветовых тегов часть предпросмотров показывала чёрный экран.
        command = _segment_command(
            "ffmpeg", duration_s=1.0, background="0xFBF0DC", asset=Path("a.png"),
            filter_graph="[0:v]format=yuv420p[v]", output=Path("out.mp4"),
        )
        for option in ("-colorspace", "-color_primaries", "-color_trc", "-color_range"):
            self.assertIn(option, command)
        self.assertEqual(command[command.index("-colorspace") + 1], "bt709")
        self.assertEqual(command[command.index("-color_range") + 1], "tv")

    def test_audio_filter_offsets(self):
        timeline = build_timeline(LESSON, fake_manifest(LESSON))
        graph, _ = build_audio_filter(timeline, 16)
        self.assertIn("amix=inputs=16", graph)
        self.assertIn(f"adelay={timeline[1]['start_ms']}|{timeline[1]['start_ms']}", graph)
        ru_offset = timeline[0]["start_ms"] + timeline[0]["en_ms"]
        self.assertIn(f"adelay={ru_offset}|{ru_offset}", graph)

    def test_target_sound_audio_is_russian_first(self):
        timeline = build_timeline(LESSON, fake_manifest(LESSON))
        target = timeline[4]
        self.assertEqual(target["name"], "target_sound")
        self.assertEqual(target["first_language"], "ru")
        self.assertEqual(timeline[0]["first_language"], "en")
        graph, _ = build_audio_filter(timeline, 16)
        # Позиция 4 (0-based): en-вход 9, ru-вход 10; ru стартует сразу, en — после ru.
        self.assertIn(f"[10:a]aresample=44100,adelay={target['start_ms']}|{target['start_ms']}", graph)
        en_offset = target["start_ms"] + target["ru_ms"]
        self.assertIn(f"[9:a]aresample=44100,adelay={en_offset}|{en_offset}", graph)

    def test_asset_generator_produces_valid_png(self):
        data = draw_apple().to_png_bytes()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        width, height = struct.unpack(">II", data[16:24])
        self.assertEqual((width, height), (1024, 1024))

    def test_registry_matches_files_on_disk(self):
        registry = json.loads((ROOT / "assets" / "registry.json").read_text(encoding="utf-8"))
        entries = registry["assets"]
        ids = [entry["id"] for entry in entries]
        self.assertEqual(len(ids), len(set(ids)))
        registered_paths = {entry["path"] for entry in entries}
        for entry in entries:
            self.assertTrue((ROOT / entry["path"]).is_file(), entry["path"])
            self.assertIn(entry["id"], ASSETS)
        on_disk = {
            str(path.relative_to(ROOT))
            for path in (ROOT / "assets" / "objects").glob("*.png")
        }
        self.assertEqual(registered_paths, on_disk)
        for word in LESSON["words"]:
            self.assertIn(word["image"], ids)


if __name__ == "__main__":
    unittest.main()
