"""Отправка готового видео владельцу в Telegram (Bot API, только stdlib).

Токен и chat_id берутся ТОЛЬКО из переменных окружения
TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID (в CI их задаёт владелец через
GitHub Actions Secrets). Токен нельзя передавать аргументом командной
строки, класть в репозиторий или печатать в лог.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable

CAPTION_LIMIT = 1024  # лимит подписи Telegram к видео


def build_multipart(fields: dict[str, str], files: dict[str, Path]) -> tuple[bytes, str]:
    boundary = f"----englishdaily{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.append(f"--{boundary}\r\n".encode())
        chunks.append(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
        chunks.append(value.encode("utf-8") + b"\r\n")
    for name, path in files.items():
        data = path.read_bytes()
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        chunks.append(f"--{boundary}\r\n".encode())
        chunks.append(
            f'Content-Disposition: form-data; name="{name}"; filename="{path.name}"\r\n'.encode()
        )
        chunks.append(f"Content-Type: {mime}\r\n\r\n".encode())
        chunks.append(data + b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode())
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def _post(token: str, method: str, body: bytes, content_type: str,
          opener: Callable[..., Any] = urllib.request.urlopen) -> dict[str, Any]:
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=body,
        headers={"Content-Type": content_type},
        method="POST",
    )
    try:
        with opener(request, timeout=120) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Telegram API недоступен ({method}): {exc.reason}") from exc
    if not payload.get("ok"):
        raise RuntimeError(f"Telegram отклонил запрос ({method}): {payload.get('description', 'без описания')}")
    return payload


def send_video(token: str, chat_id: str, video_path: Path, caption: str = "",
               opener: Callable[..., Any] = urllib.request.urlopen) -> dict[str, Any]:
    if not video_path.is_file():
        raise FileNotFoundError(f"Не найден файл видео: {video_path}")
    fields = {"chat_id": chat_id}
    if caption:
        fields["caption"] = caption[:CAPTION_LIMIT]
    body, content_type = build_multipart(fields, {"video": video_path})
    return _post(token, "sendVideo", body, content_type, opener=opener)


def send_message(token: str, chat_id: str, text: str,
                 opener: Callable[..., Any] = urllib.request.urlopen) -> dict[str, Any]:
    import urllib.parse

    body = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode()
    return _post(token, "sendMessage", body, "application/x-www-form-urlencoded", opener=opener)


def caption_for_lesson(lesson_path: Path) -> str:
    lesson = json.loads(lesson_path.read_text(encoding="utf-8"))
    title = str(lesson.get("youtube", {}).get("title", "")).strip()
    letter = str(lesson.get("letter", "")).strip()
    text = f"{title}\n\nГотов ролик урока {letter}. Проверь видео перед публикацией на YouTube."
    return text[:CAPTION_LIMIT]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Отправить готовое видео в Telegram владельцу.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    send = subparsers.add_parser("send")
    send.add_argument("--video", type=Path, required=True)
    send.add_argument("--lesson", type=Path, default=None, help="JSON урока для подписи из youtube.title")
    send.add_argument("--caption", default="", help="Явная подпись (если нет --lesson)")
    send.add_argument("--description-file", type=Path, default=None,
                      help="Файл description.txt: отправить владельцу следующим сообщением (название, описание, хештеги для YouTube)")
    args = parser.parse_args(argv)

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID не заданы в окружении.", file=sys.stderr)
        return 2
    caption = caption_for_lesson(args.lesson) if args.lesson else args.caption
    try:
        send_video(token, chat_id, args.video, caption=caption)
        if args.description_file is not None and args.description_file.is_file():
            description = args.description_file.read_text(encoding="utf-8").strip()
            if description:
                send_message(token, chat_id, description[:4096])
    except (OSError, RuntimeError, json.JSONDecodeError) as exc:
        print(f"Ошибка отправки в Telegram: {exc}", file=sys.stderr)
        return 1
    print("Видео отправлено в Telegram.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
