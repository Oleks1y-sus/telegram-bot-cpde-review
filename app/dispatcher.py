"""Мінімальний диспетчер оновлень: маршрутизація, FSM, антифлуд, авторизація."""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from app import services
from app.config import Settings
from app.db import Database
from app.repo import User
from app.security import SlidingWindowLimiter
from app.telegram import TelegramAPI, TelegramError

log = logging.getLogger(__name__)

Matcher = Callable[["Context"], bool]
Handler = Callable[["Context"], Awaitable[None]]


class FSM:
    """Стан діалогу в пам'яті (для одного процесу бота цього достатньо)."""

    def __init__(self) -> None:
        self._data: dict[int, dict[str, Any]] = {}

    def get(self, chat_id: int) -> dict[str, Any]:
        return self._data.setdefault(chat_id, {"state": None, "data": {}})

    def set_state(self, chat_id: int, state: str | None) -> None:
        self.get(chat_id)["state"] = state

    def state(self, chat_id: int) -> str | None:
        return self.get(chat_id)["state"]

    def data(self, chat_id: int) -> dict[str, Any]:
        return self.get(chat_id)["data"]

    def clear(self, chat_id: int) -> None:
        self._data.pop(chat_id, None)


@dataclass(slots=True)
class Context:
    api: TelegramAPI
    db: Database
    settings: Settings
    update: dict[str, Any]
    user: User | None
    fsm: FSM
    _message: dict[str, Any] | None = None
    _callback: dict[str, Any] | None = None
    responses: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    # ---------------------------------------------------------- побудова
    @classmethod
    def from_update(cls, api: TelegramAPI, db: Database, settings: Settings,
                    update: dict[str, Any], user: User | None, fsm: FSM) -> "Context":
        ctx = cls(api=api, db=db, settings=settings, update=update, user=user, fsm=fsm)
        if "message" in update:
            ctx._message = update["message"]
        if "callback_query" in update:
            ctx._callback = update["callback_query"]
            ctx._message = ctx._callback.get("message") or {}
        return ctx

    # ---------------------------------------------------------- доступ
    @property
    def is_callback(self) -> bool:
        return self._callback is not None

    @property
    def text(self) -> str:
        if self.is_callback:
            return ""
        return (self._message or {}).get("text") or ""

    @property
    def callback_data(self) -> str:
        return (self._callback or {}).get("data", "") if self.is_callback else ""

    @property
    def document(self) -> dict[str, Any] | None:
        if self.is_callback:
            return None
        return (self._message or {}).get("document")

    @property
    def chat_id(self) -> int:
        source = (self._callback or {}).get("from") if self.is_callback else (self._message or {}).get("from")
        if source:
            return int(source["id"])
        chat = (self._message or {}).get("chat") or {}
        return int(chat.get("id", 0))

    @property
    def message_id(self) -> int:
        return int((self._message or {}).get("message_id", 0))

    @property
    def callback_id(self) -> str:
        return (self._callback or {}).get("id", "")

    @property
    def username(self) -> str:
        source = ((self._callback or {}).get("from") if self.is_callback
                  else (self._message or {}).get("from")) or {}
        return source.get("username") or source.get("first_name") or ""

    # ---------------------------------------------------------- FSM
    @property
    def state(self) -> str | None:
        return self.fsm.state(self.chat_id)

    def set_state(self, state: str | None) -> None:
        self.fsm.set_state(self.chat_id, state)

    def data(self) -> dict[str, Any]:
        return self.fsm.data(self.chat_id)

    def update_data(self, **values: Any) -> None:
        self.data().update(values)

    def clear_state(self) -> None:
        self.fsm.clear(self.chat_id)

    # ---------------------------------------------------------- відповіді
    async def reply(self, text: str, markup: dict | None = None) -> dict[str, Any] | None:
        try:
            sent = await self.api.send_message(self.chat_id, text, markup)
            self.responses.append(("send", sent))
            return sent
        except TelegramError as exc:
            log.error("send failed: %s", exc)
            return None

    async def edit(self, text: str, markup: dict | None = None) -> None:
        if not self.is_callback:
            await self.reply(text, markup)
            return
        try:
            await self.api.edit_message_text(self.chat_id, self.message_id, text, markup)
        except TelegramError as exc:
            log.warning("edit failed (%s), fallback to send", exc)
            await self.reply(text, markup)

    async def answer(self, text: str | None = None, alert: bool = False) -> None:
        if not self.is_callback:
            if text:
                await self.reply(text)
            return
        try:
            await self.api.answer_callback_query(self.callback_id, text, alert)
        except TelegramError as exc:
            log.warning("answerCallbackQuery failed: %s", exc)

    async def delete_trigger(self) -> None:
        if self.message_id:
            await self.api.delete_message(self.chat_id, self.message_id)

    async def send_to(self, chat_id: int, text: str, markup: dict | None = None) -> None:
        try:
            await self.api.send_message(chat_id, text, markup)
        except TelegramError as exc:
            log.warning("send_to %s failed: %s", chat_id, exc)


class Dispatcher:
    def __init__(self, api: TelegramAPI, db: Database, settings: Settings) -> None:
        self.api = api
        self.db = db
        self.settings = settings
        self.fsm = FSM()
        self.throttle = SlidingWindowLimiter(settings.throttle_messages,
                                             settings.throttle_window_seconds)
        self.handlers: list[tuple[Matcher, Handler]] = []

    def add(self, matcher: Matcher, handler: Handler) -> None:
        self.handlers.append((matcher, handler))

    def include(self, handlers: list[tuple[Matcher, Handler]]) -> None:
        self.handlers.extend(handlers)

    async def handle_update(self, update: dict[str, Any]) -> None:
        user_id = None
        source = update.get("message") or update.get("callback_query") or {}
        if isinstance(source, dict):
            user_id = (source.get("from") or {}).get("id")

        decision = self.throttle.check(int(user_id)) if user_id else None
        if decision and not decision.allowed:
            ctx = Context.from_update(self.api, self.db, self.settings, update, None, self.fsm)
            await ctx.answer(f"Забагато запитів. Спробуйте через {decision.retry_after:.0f} с.",
                             alert=True)
            return

        user = await services.current_user(self.db, int(user_id)) if user_id else None
        ctx = Context.from_update(self.api, self.db, self.settings, update, user, self.fsm)

        for matcher, handler in self.handlers:
            try:
                if not matcher(ctx):
                    continue
            except Exception:  # noqa: BLE001 - некоректний update не має валити бота
                continue
            try:
                await handler(ctx)
            except Exception:  # noqa: BLE001
                log.exception("handler failed: update=%s", update.get("update_id"))
                await ctx.reply("Сталася помилка. Спробуйте ще раз або зверніться до адміністратора.",
                                None)
            return

        if ctx.text or ctx.document:
            await ctx.reply("Не зрозумів команду. Скористайтеся меню /menu.")

    async def run(self, stop: asyncio.Event | None = None) -> None:
        """Long polling."""
        offset = 0
        await self.api.delete_webhook(drop_pending_updates=False)
        await self.api.set_my_commands(COMMANDS)
        log.info("Бот запущено (long polling)")
        while not (stop and stop.is_set()):
            try:
                updates = await self.api.get_updates(offset, timeout=25,
                                                     allowed_updates=ALLOWED_UPDATES)
            except TelegramError as exc:
                log.error("getUpdates failed: %s", exc)
                await asyncio.sleep(3)
                continue
            for update in updates:
                offset = max(offset, int(update.get("update_id", 0)) + 1)
                await self.handle_update(update)


ALLOWED_UPDATES = ["message", "callback_query"]
COMMANDS = [
    {"command": "start", "description": "Головне меню"},
    {"command": "menu", "description": "Повернутися до меню"},
    {"command": "help", "description": "Довідка"},
    {"command": "whoami", "description": "Мій профіль"},
]


async def run_webhook(dispatcher: Dispatcher, settings: Settings) -> None:
    """Мінімальний HTTP-сервер для вебхука на stdlib (для AWS)."""
    import json
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    loop = asyncio.get_running_loop()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")
            else:
                self.send_response(404)
                self.end_headers()

        def do_POST(self) -> None:  # noqa: N802
            if not self.path.startswith("/webhook/"):
                self.send_response(404)
                self.end_headers()
                return
            secret = self.path.rsplit("/", 1)[-1]
            if secret != settings.webhook_secret:
                self.send_response(403)
                self.end_headers()
                return
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length)
            try:
                update = json.loads(body)
            except json.JSONDecodeError:
                self.send_response(400)
                self.end_headers()
                return
            asyncio.run_coroutine_threadsafe(dispatcher.handle_update(update), loop)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, fmt: str, *args: Any) -> None:  # тихіше
            log.debug("http: " + fmt, *args)

    port = int(__import__("os").getenv("PORT", "8080"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    await dispatcher.api.set_webhook(
        f"{settings.webhook_base}/webhook/{settings.webhook_secret}",
        settings.webhook_secret, ALLOWED_UPDATES)
    log.info("Вебхук на порту %s", port)
    await asyncio.to_thread(server.serve_forever)
