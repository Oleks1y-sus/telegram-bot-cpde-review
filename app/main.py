"""Точка входу.

    python -m app.main          # запуск (long polling або webhook)
    python -m app.main --check  # перевірка конфігурації та БД без мережі
"""
from __future__ import annotations

import asyncio
import logging
import sys

from app.config import get_settings
from app.db import Database
from app.dispatcher import Dispatcher, run_webhook
from app.handlers import register_all
from app.services import seed_admin
from app.telegram import TelegramAPI, TelegramError

log = logging.getLogger("code_review_bot")


def setup_logging(level: str) -> None:
    logging.basicConfig(level=getattr(logging, level, logging.INFO),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


async def prepare(settings) -> Database:
    db = Database(settings.database_url)
    await db.connect()
    created = await seed_admin(db, settings)
    for tg_id, password in created:
        print("=" * 64)
        print(f"Створено адміністратора: telegram_id={tg_id}")
        print(f"Логін: admin_{tg_id}")
        print(f"Пароль: {password}")
        print("Збережіть пароль. Далі він змінюється через ADMIN_PASSWORD у .env.")
        print("=" * 64)
    return db


def build_dispatcher(settings, db: Database, api: TelegramAPI) -> Dispatcher:
    dispatcher = Dispatcher(api, db, settings)
    register_all(dispatcher)
    return dispatcher


async def check(settings, db: Database) -> int:
    from app.telegram import FakeTelegramAPI

    problems = settings.validate()
    if problems:
        for problem in problems:
            print(f"[!] {problem}")
        return 2
    dispatcher = build_dispatcher(settings, db, FakeTelegramAPI())
    print(f"[+] БД доступна: {settings.database_url}")
    print(f"[+] Обробників зареєстровано: {len(dispatcher.handlers)}")
    print("[+] Конфігурація коректна")
    return 0


async def main() -> int:
    settings = get_settings()
    setup_logging(settings.log_level)

    problems = settings.validate()
    if problems and "--check" not in sys.argv:
        for problem in problems:
            print(f"[!] {problem}")
        print("Заповніть .env (зразок — .env.example) і повторіть запуск.")
        return 2

    db = await prepare(settings)
    try:
        if "--check" in sys.argv:
            return await check(settings, db)

        api = TelegramAPI(settings.bot_token, timeout=40)
        dispatcher = build_dispatcher(settings, db, api)
        try:
            me = await api.get_me()
            log.info("Підключено як @%s", me.get("username"))
        except TelegramError as exc:
            print(f"[!] Не вдалося підключитися до Telegram: {exc.description}")
            print("Перевірте BOT_TOKEN і доступ до api.telegram.org")
            return 3

        if settings.use_webhook:
            if not settings.webhook_secret:
                print("[!] Для вебхука обов'язковий WEBHOOK_SECRET")
                return 2
            await run_webhook(dispatcher, settings)
        else:
            await dispatcher.run()
    finally:
        await db.close()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main()))
    except KeyboardInterrupt:
        raise SystemExit(0) from None
