"""Наскрізні тести діалогів: реєстрація, подання, рев'ю — через Dispatcher.

Telegram не використовується: FakeTelegramAPI записує виклики.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import services  # noqa: E402
from app.config import Settings  # noqa: E402
from app.db import Database  # noqa: E402
from app.dispatcher import Dispatcher  # noqa: E402
from app.handlers import register_all  # noqa: E402
from app.telegram import FakeTelegramAPI  # noqa: E402

DEV_ID = 1001
REV_ID = 1002


def make_settings(tmp: Path) -> Settings:
    return Settings(
        bot_token="123456:TEST",
        database_url="sqlite:///:memory:",
        admin_ids={900},
        admin_password="AdminPass123",
        reviewer_invite_code="secret-code",
        upload_dir=tmp,
        max_file_mb=1,
        throttle_messages=1000,
        throttle_window_seconds=10,
    )


class BotFlowTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = Path(__file__).parent / "_tmp_flow"
        self.tmp.mkdir(exist_ok=True)
        self.settings = make_settings(self.tmp)
        self.db = Database("sqlite:///:memory:")
        await self.db.connect()
        await services.seed_admin(self.db, self.settings)
        self.api = FakeTelegramAPI()
        self.dp = Dispatcher(self.api, self.db, self.settings)
        register_all(self.dp)
        self.update_id = 0

    async def asyncTearDown(self) -> None:
        await self.db.close()
        for path in self.tmp.glob("*"):
            path.unlink(missing_ok=True)
        if self.tmp.exists():
            self.tmp.rmdir()

    # ---------------------------------------------------------- helpers
    async def send(self, user_id: int, text: str) -> None:
        self.update_id += 1
        await self.dp.handle_update({
            "update_id": self.update_id,
            "message": {
                "message_id": 10_000 + self.update_id,
                "date": 0,
                "from": {"id": user_id, "is_bot": False, "first_name": "Test"},
                "chat": {"id": user_id, "type": "private"},
                "text": text,
            },
        })

    async def click(self, user_id: int, data: str) -> None:
        self.update_id += 1
        await self.dp.handle_update({
            "update_id": self.update_id,
            "callback_query": {
                "id": f"cb{self.update_id}",
                "from": {"id": user_id, "is_bot": False, "first_name": "Test"},
                "data": data,
                "message": {"message_id": 20_000 + self.update_id,
                            "chat": {"id": user_id, "type": "private"}, "date": 0},
            },
        })

    async def send_document(self, user_id: int, file_id: str, name: str) -> None:
        self.update_id += 1
        await self.dp.handle_update({
            "update_id": self.update_id,
            "message": {
                "message_id": 30_000 + self.update_id,
                "date": 0,
                "from": {"id": user_id, "is_bot": False, "first_name": "Test"},
                "chat": {"id": user_id, "type": "private"},
                "document": {"file_id": file_id, "file_name": name, "file_size": 10},
            },
        })

    def last_text(self) -> str:
        return self.api.messages[-1]["text"] if self.api.messages else ""

    def last_markup(self) -> str:
        markup = self.api.messages[-1].get("reply_markup") if self.api.messages else None
        return str(markup or "")

    def alerts(self) -> str:
        return "\n".join(str(payload.get("text", "")) for method, payload in self.api.calls
                         if method == "answerCallbackQuery")

    def all_text(self) -> str:
        return "\n".join(m["text"] for m in self.api.messages)

    async def register_developer(self, user_id: int = DEV_ID, login: str = "dev1") -> None:
        await self.send(user_id, "/start")
        await self.click(user_id, "auth:register")
        await self.click(user_id, "reg:role:developer")
        await self.send(user_id, "Олексій Дуда")
        await self.send(user_id, login)
        await self.send(user_id, "StrongPass123")
        await self.send(user_id, "StrongPass123")

    async def login(self, user_id: int, login: str, password: str) -> None:
        await self.click(user_id, "auth:login")
        await self.send(user_id, login)
        await self.send(user_id, password)

    # ------------------------------------------------------------ tests
    async def test_registration_and_menu(self):
        await self.register_developer()
        self.assertIn("Реєстрацію завершено", self.all_text())
        user = await services.get_user_by_telegram(self.db, DEV_ID)
        self.assertIsNotNone(user)
        self.assertEqual(user.role, "developer")
        self.assertIn("Нова робота", self.last_markup())

    async def test_password_validation_and_mismatch(self):
        await self.send(DEV_ID, "/start")
        await self.click(DEV_ID, "auth:register")
        await self.click(DEV_ID, "reg:role:developer")
        await self.send(DEV_ID, "Олексій Дуда")
        await self.send(DEV_ID, "dev2")
        await self.send(DEV_ID, "short")
        self.assertIn("Пароль ненадійний", self.last_text())
        await self.send(DEV_ID, "StrongPass123")
        await self.send(DEV_ID, "OtherPass123")
        self.assertIn("не збігаються", self.last_text())
        await self.send(DEV_ID, "StrongPass123")
        await self.send(DEV_ID, "StrongPass123")
        self.assertIn("Реєстрацію завершено", self.all_text())

    async def test_login_flow_and_wrong_password(self):
        await self.register_developer()
        await self.click(DEV_ID, "auth:logout")
        await self.login(DEV_ID, "dev1", "WrongPass123")
        self.assertIn("Невірний логін або пароль", self.all_text())
        await self.login(DEV_ID, "dev1", "StrongPass123")
        self.assertIn("Вхід виконано", self.all_text())

    async def test_reviewer_requires_invite(self):
        await self.send(REV_ID, "/start")
        await self.click(REV_ID, "auth:register")
        await self.click(REV_ID, "reg:role:reviewer")
        await self.send(REV_ID, "Марія Рев'юер")
        await self.send(REV_ID, "rev1")
        await self.send(REV_ID, "StrongPass123")
        await self.send(REV_ID, "StrongPass123")
        await self.send(REV_ID, "wrong-code")
        self.assertIn("Невірний код запрошення", self.all_text())
        # після помилки стан скидається — реєструємось знову з правильним кодом
        await self.click(REV_ID, "auth:register")
        await self.click(REV_ID, "reg:role:reviewer")
        await self.send(REV_ID, "Марія Рев'юер")
        await self.send(REV_ID, "rev2")
        await self.send(REV_ID, "StrongPass123")
        await self.send(REV_ID, "StrongPass123")
        await self.send(REV_ID, "secret-code")
        user = await services.get_user_by_telegram(self.db, REV_ID)
        self.assertIsNotNone(user)
        self.assertEqual(user.role, "reviewer")

    async def test_full_submission_and_review(self):
        await self.register_developer()
        await self.send(REV_ID, "/start")
        await self.click(REV_ID, "auth:register")
        await self.click(REV_ID, "reg:role:reviewer")
        await self.send(REV_ID, "Марія Рев'юер")
        await self.send(REV_ID, "rev1")
        await self.send(REV_ID, "StrongPass123")
        await self.send(REV_ID, "StrongPass123")
        await self.send(REV_ID, "secret-code")

        # розробник подає роботу файлом
        self.api.downloads["file-1"] = b"def add(a, b):\n    return a + b\n"
        await self.click(DEV_ID, "dev:new")
        await self.send(DEV_ID, "Функція додавання")
        await self.send(DEV_ID, "Потрібно перевірити коректність додавання чисел та типи.")
        await self.click(DEV_ID, "lang:python")
        await self.click(DEV_ID, "sub:file")
        await self.send_document(DEV_ID, "file-1", "main.py")
        self.assertIn("Перевірте дані", self.last_text())
        await self.click(DEV_ID, "sub:confirm")
        self.assertIn("надіслано на рев'ю", self.last_text())

        dev = await services.get_user_by_telegram(self.db, DEV_ID)
        submissions = await services.author_submissions(self.db, dev.id)
        self.assertEqual(len(submissions), 1)
        sub = submissions[0]
        self.assertEqual(sub.status, "pending")
        self.assertEqual(sub.file_name, "main.py")

        # рев'юер бачить чергу і повертає на переробку
        await self.click(REV_ID, "rev:queue")
        self.assertIn("Черга рев'ю", self.last_text())
        await self.click(REV_ID, f"rev:card:{sub.id}")
        self.assertIn("Функція додавання", self.last_text())
        await self.click(REV_ID, f"rev:fix:{sub.id}")
        await self.send(REV_ID, "Немає перевірки типів аргументів.")
        await self.send(REV_ID, "Додайте перевірку типів і тести.")
        updated = await services.get_submission(self.db, sub.id)
        self.assertEqual(updated.status, "changes_requested")
        self.assertIn("на переробку", self.all_text())

        # розробник отримує повідомлення і подає нову версію
        self.assertIn("Рішення щодо роботи", self.all_text())
        await self.click(DEV_ID, f"dev:retry:{sub.id}")
        self.api.downloads["file-2"] = b"def add(a: int, b: int) -> int:\n    return a + b\n"
        await self.click(DEV_ID, "sub:file")
        await self.send_document(DEV_ID, "file-2", "main_v2.py")
        await self.click(DEV_ID, "sub:confirm")
        versions = await services.author_submissions(self.db, dev.id)
        self.assertEqual(len(versions), 2)
        self.assertEqual(max(v.version for v in versions), 2)

    async def test_cannot_decide_twice(self):
        await self.register_developer()
        await self.send(REV_ID, "/start")
        await self.click(REV_ID, "auth:register")
        await self.click(REV_ID, "reg:role:reviewer")
        await self.send(REV_ID, "Марія Рев'юер")
        await self.send(REV_ID, "rev1")
        await self.send(REV_ID, "StrongPass123")
        await self.send(REV_ID, "StrongPass123")
        await self.send(REV_ID, "secret-code")

        await self.click(DEV_ID, "dev:new")
        await self.send(DEV_ID, "Текстова робота")
        await self.send(DEV_ID, "Опис роботи для перевірки повторного рішення.")
        await self.click(DEV_ID, "lang:python")
        await self.click(DEV_ID, "sub:text")
        await self.send(DEV_ID, "print('hello world')")
        await self.click(DEV_ID, "sub:confirm")

        dev = await services.get_user_by_telegram(self.db, DEV_ID)
        sub = (await services.author_submissions(self.db, dev.id))[0]
        await self.click(REV_ID, f"rev:ok:{sub.id}")
        await self.click(REV_ID, "rev:skip")
        self.assertEqual((await services.get_submission(self.db, sub.id)).status, "approved")

        await self.click(REV_ID, f"rev:ok:{sub.id}")
        self.assertIn("вже опрацьована", self.alerts())

    async def test_access_control(self):
        await self.register_developer()
        await self.click(DEV_ID, "rev:queue")
        self.assertIn("лише рев'юеру", self.alerts())
        await self.click(DEV_ID, "adm:menu")
        self.assertIn("лише для адміністратора", self.alerts())

    async def test_blocked_user_cannot_use_bot(self):
        await self.register_developer()
        from app import repo
        user = await services.get_user_by_telegram(self.db, DEV_ID)
        await repo.set_blocked(self.db, user.id, True)
        await self.click(DEV_ID, "dev:new")
        self.assertIn("лише розробнику", self.alerts())


if __name__ == "__main__":
    unittest.main(verbosity=2)
