"""Мінімальний клієнт Telegram Bot API на стандартній бібліотеці.

Жодних зовнішніх залежностей: urllib + asyncio.to_thread.
"""
from __future__ import annotations

import asyncio
import json
import logging
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

API_BASE = "https://api.telegram.org"
FILE_BASE = "https://api.telegram.org/file"


class TelegramError(Exception):
    def __init__(self, method: str, description: str, code: int | None = None) -> None:
        super().__init__(f"{method}: {description}")
        self.method = method
        self.description = description
        self.code = code


class TelegramAPI:
    def __init__(self, token: str, timeout: float = 30.0) -> None:
        if ":" not in token:
            raise ValueError("Некоректний BOT_TOKEN")
        self.token = token
        self.timeout = timeout
        self._base = f"{API_BASE}/bot{token}"

    # ------------------------------------------------------------ core
    def _call_sync(self, method: str, payload: dict[str, Any], timeout: float) -> Any:
        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            f"{self._base}/{method}", data=data,
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            text = exc.read().decode("utf-8", "ignore")
            try:
                description = json.loads(text).get("description", text)
            except json.JSONDecodeError:
                description = text
            raise TelegramError(method, description, exc.code) from exc
        except urllib.error.URLError as exc:
            raise TelegramError(method, f"network error: {exc.reason}") from exc
        if not body.get("ok"):
            raise TelegramError(method, body.get("description", "unknown error"), body.get("error_code"))
        return body.get("result")

    async def call(self, method: str, request_timeout: float | None = None, **payload: Any) -> Any:
        return await asyncio.to_thread(self._call_sync, method, payload, request_timeout or self.timeout)

    # ---------------------------------------------------------- methods
    async def get_me(self) -> dict[str, Any]:
        return await self.call("getMe")

    async def set_my_commands(self, commands: list[dict[str, str]]) -> bool:
        return await self.call("setMyCommands", commands=commands)

    async def get_updates(self, offset: int, timeout: int = 25,
                          allowed_updates: list[str] | None = None) -> list[dict[str, Any]]:
        payload: dict[str, Any] = {"offset": offset, "timeout": timeout}
        if allowed_updates:
            payload["allowed_updates"] = allowed_updates
        return await self.call("getUpdates", request_timeout=timeout + 10, **payload)


    async def send_message(self, chat_id: int, text: str,
                           reply_markup: dict | None = None,
                           disable_web_page_preview: bool = True) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "chat_id": chat_id, "text": text[:4096],
            "parse_mode": "HTML", "disable_web_page_preview": disable_web_page_preview,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        return await self.call("sendMessage", **payload)

    async def edit_message_text(self, chat_id: int, message_id: int, text: str,
                                reply_markup: dict | None = None) -> dict[str, Any] | bool:
        payload: dict[str, Any] = {
            "chat_id": chat_id, "message_id": message_id, "text": text[:4096],
            "parse_mode": "HTML", "disable_web_page_preview": True,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        try:
            return await self.call("editMessageText", **payload)
        except TelegramError as exc:
            if "message is not modified" in exc.description:
                return False
            raise

    async def answer_callback_query(self, callback_id: str, text: str | None = None,
                                   show_alert: bool = False) -> bool:
        payload: dict[str, Any] = {"callback_query_id": callback_id}
        if text:
            payload["text"] = text[:200]
        if show_alert:
            payload["show_alert"] = True
        return await self.call("answerCallbackQuery", **payload)

    async def delete_message(self, chat_id: int, message_id: int) -> bool:
        try:
            return await self.call("deleteMessage", chat_id=chat_id, message_id=message_id)
        except TelegramError:
            return False

    async def send_document(self, chat_id: int, path: str | Path,
                            caption: str | None = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._send_document_sync, chat_id, Path(path), caption)

    def _send_document_sync(self, chat_id: int, path: Path, caption: str | None) -> dict[str, Any]:
        boundary = "----codeReviewBotBoundary"
        parts: list[bytes] = []
        for name, value in (("chat_id", str(chat_id)), ("caption", caption or "")):
            if value:
                parts.append(
                    f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n"
                    f"{value}\r\n".encode("utf-8"))
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"document\"; "
            f"filename=\"{path.name}\"\r\nContent-Type: application/octet-stream\r\n\r\n"
            .encode("utf-8"))
        parts.append(path.read_bytes())
        parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
        body = b"".join(parts)
        request = urllib.request.Request(
            f"{self._base}/sendDocument", data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise TelegramError("sendDocument", exc.read().decode("utf-8", "ignore"), exc.code) from exc
        if not payload.get("ok"):
            raise TelegramError("sendDocument", payload.get("description", "unknown"))
        return payload["result"]

    async def get_file(self, file_id: str) -> dict[str, Any]:
        return await self.call("getFile", file_id=file_id)

    async def download(self, file_id: str, max_bytes: int) -> bytes:
        info = await self.get_file(file_id)
        file_path = info.get("file_path")
        if not file_path:
            raise TelegramError("getFile", "file_path відсутній")
        size = int(info.get("file_size") or 0)
        if size and size > max_bytes:
            raise TelegramError("getFile", "file too large")

        def _fetch() -> bytes:
            url = f"{FILE_BASE}/bot{self.token}/{file_path}"
            with urllib.request.urlopen(url, timeout=60) as response:
                data = response.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise TelegramError("download", "file too large")
            return data

        return await asyncio.to_thread(_fetch)

    async def delete_webhook(self, drop_pending_updates: bool = False) -> bool:
        return await self.call("deleteWebhook", drop_pending_updates=drop_pending_updates)

    async def set_webhook(self, url: str, secret_token: str,
                          allowed_updates: list[str] | None = None) -> bool:
        payload: dict[str, Any] = {"url": url, "secret_token": secret_token}
        if allowed_updates:
            payload["allowed_updates"] = allowed_updates
        return await self.call("setWebhook", **payload)


class FakeTelegramAPI(TelegramAPI):
    """Використовується у тестах: записує виклики замість мережі."""

    def __init__(self) -> None:  # noqa: D107 - навмисно без токена
        self.token = "0:test"
        self.timeout = 1
        self._base = "fake"
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.messages: list[dict[str, Any]] = []
        self.downloads: dict[str, bytes] = {}

    async def call(self, method: str, timeout: float | None = None, **payload: Any) -> Any:
        self.calls.append((method, payload))
        if method in ("sendMessage", "editMessageText"):
            self.messages.append(payload)
        if method == "getFile":
            return {"file_path": "files/test.txt", "file_size": len(
                self.downloads.get(payload["file_id"], b""))}
        return True

    async def download(self, file_id: str, max_bytes: int) -> bytes:
        data = self.downloads.get(file_id, b"")
        if len(data) > max_bytes:
            raise TelegramError("download", "file too large")
        return data

    async def get_updates(self, offset: int, timeout: int = 25,
                          allowed_updates: list[str] | None = None) -> list[dict[str, Any]]:
        return []

    async def set_my_commands(self, commands: list[dict[str, str]]) -> bool:
        return True

    async def delete_webhook(self, drop_pending_updates: bool = False) -> bool:
        return True
