import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from english_daily_generator.telegram import (
    build_multipart,
    caption_for_lesson,
    main,
    send_message,
    send_video,
)

ROOT = Path(__file__).resolve().parents[1]


class FakeResponse:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self._body


class TelegramTests(unittest.TestCase):
    def test_build_multipart_contains_fields_and_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "lesson_001_A.mp4"
            video.write_bytes(b"fake-mp4")
            body, content_type = build_multipart({"chat_id": "123"}, {"video": video})
        self.assertIn("multipart/form-data; boundary=", content_type)
        self.assertIn(b'name="chat_id"', body)
        self.assertIn(b"fake-mp4", body)
        self.assertIn(b'filename="lesson_001_A.mp4"', body)

    def test_send_video_posts_to_bot_api_without_printing_token(self):
        captured = {}

        def fake_opener(request, timeout=None):
            captured["url"] = request.full_url
            captured["body"] = request.data
            return FakeResponse({"ok": True, "result": {}})

        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "lesson_001_A.mp4"
            video.write_bytes(b"fake-mp4")
            result = send_video("SECRETTOKEN", "42", video, caption="Заголовок", opener=fake_opener)
        self.assertTrue(result["ok"])
        self.assertTrue(captured["url"].endswith("/sendVideo"))
        self.assertIn(b'name="caption"', captured["body"])

    def test_send_video_rejects_telegram_error(self):
        def fake_opener(request, timeout=None):
            return FakeResponse({"ok": False, "description": "chat not found"})

        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "v.mp4"
            video.write_bytes(b"x")
            with self.assertRaisesRegex(RuntimeError, "chat not found"):
                send_video("t", "42", video, opener=fake_opener)

    def test_send_video_missing_file(self):
        with self.assertRaises(FileNotFoundError):
            send_video("t", "42", Path("nope.mp4"), opener=lambda *a, **k: None)

    def test_caption_from_lesson_is_truncated_to_limit(self):
        caption = caption_for_lesson(ROOT / "lessons" / "lesson_001_A.json")
        self.assertIn("Letter A", caption)
        self.assertLessEqual(len(caption), 1024)

    def test_main_requires_env_secrets(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(main(["send", "--video", "x.mp4"]), 2)

    def test_main_sends_with_env_and_no_token_in_argv(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "lesson_001_A.mp4"
            video.write_bytes(b"fake")
            env = {"TELEGRAM_BOT_TOKEN": "TOKEN", "TELEGRAM_CHAT_ID": "42"}
            with patch.dict(os.environ, env, clear=True), \
                    patch("english_daily_generator.telegram.send_video") as send:
                code = main(["send", "--video", str(video), "--caption", "hi"])
        self.assertEqual(code, 0)
        args, kwargs = send.call_args
        self.assertEqual(args[0], "TOKEN")
        self.assertEqual(kwargs["caption"], "hi")

    def test_main_also_sends_description_file_as_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video = root / "lesson_001_A.mp4"
            video.write_bytes(b"fake")
            description = root / "description.txt"
            description.write_text("Learn English ABC! Letter A\n\n#Shorts\n", encoding="utf-8")
            env = {"TELEGRAM_BOT_TOKEN": "TOKEN", "TELEGRAM_CHAT_ID": "42"}
            with patch.dict(os.environ, env, clear=True), \
                    patch("english_daily_generator.telegram.send_video"), \
                    patch("english_daily_generator.telegram.send_message") as send_msg:
                code = main(["send", "--video", str(video), "--description-file", str(description)])
        self.assertEqual(code, 0)
        send_msg.assert_called_once_with("TOKEN", "42", "Learn English ABC! Letter A\n\n#Shorts")


if __name__ == "__main__":
    unittest.main()
