"""Тести бізнес-логіки та маршрутизації (stdlib unittest, без мережі)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import repo, services  # noqa: E402
from app.config import Settings  # noqa: E402
from app.db import Database  # noqa: E402
from app.security import (  # noqa: E402
    SlidingWindowLimiter, hash_password, login_problem, password_problems, verify_password,
)
from app.storage import StorageError, inspect_extension, save_upload  # noqa: E402


def make_settings(tmp_dir: Path) -> Settings:
    return Settings(
        bot_token="123456:TEST",
        database_url="sqlite:///:memory:",
        admin_ids={1},
        admin_password="AdminPass123",
        reviewer_invite_code="secret-code",
        upload_dir=tmp_dir,
        max_file_mb=1,
        throttle_messages=1000,
        throttle_window_seconds=10,
    )


class BaseCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = Path(__file__).parent / "_tmp"
        self.tmp.mkdir(exist_ok=True)
        self.settings = make_settings(self.tmp)
        self.db = Database("sqlite:///:memory:")
        await self.db.connect()

    async def asyncTearDown(self) -> None:
        await self.db.close()
        for path in self.tmp.glob("*"):
            path.unlink(missing_ok=True)
        if self.tmp.exists():
            self.tmp.rmdir()


class TestSecurity(unittest.TestCase):
    def test_password_hash_roundtrip(self):
        stored = hash_password("StrongPass123")
        self.assertTrue(stored.startswith("scrypt$"))
        self.assertTrue(verify_password("StrongPass123", stored))
        self.assertFalse(verify_password("StrongPass124", stored))

    def test_password_policy(self):
        self.assertTrue(password_problems("short1"))
        self.assertTrue(password_problems("nodigitshere"))
        self.assertTrue(password_problems("1234567890"))
        self.assertEqual(password_problems("StrongPass123"), [])

    def test_login_policy(self):
        self.assertIsNone(login_problem("ivan_2026"))
        self.assertIsNotNone(login_problem("a"))
        self.assertIsNotNone(login_problem("ivan petrenko"))
        self.assertIsNotNone(login_problem("іван"))

    def test_limiter(self):
        limiter = SlidingWindowLimiter(limit=2, window_seconds=60)
        self.assertTrue(limiter.check(1).allowed)
        self.assertTrue(limiter.check(1).allowed)
        self.assertFalse(limiter.check(1).allowed)
        self.assertTrue(limiter.check(2).allowed)


class TestRegistrationAndLogin(BaseCase):
    async def test_register_developer_and_login(self):
        user = await services.register_user(
            self.db, telegram_id=100, full_name="Іван Петренко", login="ivan",
            password="StrongPass123", role="developer", settings=self.settings)
        self.assertEqual(user.role, "developer")
        self.assertEqual(user.login, "ivan")

        token = await services.issue_session(self.db, user, 12)
        self.assertTrue(token)
        self.assertIsNotNone(await services.current_user(self.db, 100))

        logged = await services.login_user(
            self.db, telegram_id=100, login="ivan", password="StrongPass123",
            settings=self.settings)
        self.assertEqual(logged.id, user.id)

    async def test_duplicate_login_rejected(self):
        await services.register_user(
            self.db, telegram_id=100, full_name="Іван Петренко", login="ivan",
            password="StrongPass123", role="developer", settings=self.settings)
        with self.assertRaises(services.ServiceError):
            await services.register_user(
                self.db, telegram_id=101, full_name="Петро Іванов", login="ivan",
                password="StrongPass123", role="developer", settings=self.settings)

    async def test_reviewer_requires_invite(self):
        with self.assertRaises(services.ServiceError):
            await services.register_user(
                self.db, telegram_id=100, full_name="Рев'юер", login="rev1",
                password="StrongPass123", role="reviewer", settings=self.settings)
        user = await services.register_user(
            self.db, telegram_id=100, full_name="Рев'юер", login="rev1",
            password="StrongPass123", role="reviewer", invite_code="secret-code",
            settings=self.settings)
        self.assertEqual(user.role, "reviewer")

    async def test_login_lockout_after_failures(self):
        await services.register_user(
            self.db, telegram_id=100, full_name="Іван Петренко", login="ivan",
            password="StrongPass123", role="developer", settings=self.settings)
        for _ in range(self.settings.login_max_attempts):
            with self.assertRaises(services.ServiceError):
                await services.login_user(
                    self.db, telegram_id=100, login="ivan", password="WrongPass123",
                    settings=self.settings)
        with self.assertRaises(services.ServiceError) as ctx:
            await services.login_user(
                self.db, telegram_id=100, login="ivan", password="StrongPass123",
                settings=self.settings)
        self.assertIn("Забагато", str(ctx.exception))

    async def test_blocked_user_cannot_login(self):
        user = await services.register_user(
            self.db, telegram_id=100, full_name="Іван Петренко", login="ivan",
            password="StrongPass123", role="developer", settings=self.settings)
        await repo.set_blocked(self.db, user.id, True)
        with self.assertRaises(services.ServiceError):
            await services.login_user(
                self.db, telegram_id=100, login="ivan", password="StrongPass123",
                settings=self.settings)

    async def test_logout_revokes_session(self):
        user = await services.register_user(
            self.db, telegram_id=100, full_name="Іван Петренко", login="ivan",
            password="StrongPass123", role="developer", settings=self.settings)
        await services.issue_session(self.db, user, 12)
        await services.logout_user(self.db, user)
        self.assertIsNone(await services.current_user(self.db, 100))

    async def test_admin_seed_and_block_rules(self):
        created = await services.seed_admin(self.db, self.settings)
        self.assertEqual(created[0][0], 1)
        users = await services.list_users(self.db)
        self.assertEqual(len(users), 1)
        stats = await services.stats(self.db)
        self.assertEqual(stats["users"], 1)
        with self.assertRaises(services.ServiceError):
            await services.set_blocked(self.db, users[0], users[0].id, True)


class TestSubmissions(BaseCase):
    async def _user(self, tg=100, login="ivan", role="developer"):
        return await services.register_user(
            self.db, telegram_id=tg, full_name="Іван Петренко", login=login,
            password="StrongPass123", role=role, invite_code="secret-code",
            settings=self.settings)

    async def test_create_and_queue(self):
        dev = await self._user()
        sub = await services.create_submission(
            self.db, author=dev, title="Рефакторинг парсера",
            description="Потрібно перевірити обробку помилок під час читання файлу.",
            language="python", code_text="def parse(path):\n    return open(path).read()\n",
            file_name=None, file_path=None, file_size=0, settings=self.settings)
        self.assertEqual(sub.status, "pending")
        self.assertEqual(len(await services.queue(self.db)), 1)

    async def test_short_description_rejected(self):
        dev = await self._user()
        with self.assertRaises(services.ServiceError):
            await services.create_submission(
                self.db, author=dev, title="Короткий опис", description="мало",
                language="python", code_text="print(1)", file_name=None,
                file_path=None, file_size=0, settings=self.settings)

    async def test_duplicate_code_rejected(self):
        dev = await self._user()
        kwargs = dict(
            author=dev, title="Однаковий код", language="python",
            description="Опис достатньої довжини для перевірки дублювання коду.",
            code_text="print('hello world')", file_name=None, file_path=None,
            file_size=0, settings=self.settings)
        await services.create_submission(self.db, **kwargs)
        with self.assertRaises(services.ServiceError):
            await services.create_submission(self.db, **kwargs)

    async def test_review_flow(self):
        dev = await self._user()
        rev = await self._user(tg=200, login="rev", role="reviewer")
        sub = await services.create_submission(
            self.db, author=dev, title="Перевірка рев'ю",
            description="Треба перевірити коректність обробки винятків у коді.",
            language="python", code_text="try:\n    pass\nexcept Exception:\n    pass\n",
            file_name=None, file_path=None, file_size=0, settings=self.settings)

        with self.assertRaises(services.ServiceError):
            await services.decide(self.db, submission_id=sub.id, reviewer=rev,
                                  decision="changes_requested", reason="short",
                                  action_items="fix it")
        reviewed = await services.decide(
            self.db, submission_id=sub.id, reviewer=rev, decision="changes_requested",
            reason="Не оброблено конкретні типи винятків.",
            action_items="Розділіть except на конкретні класи помилок.")
        self.assertEqual(reviewed.status, "changes_requested")

        with self.assertRaises(services.ServiceError):
            await services.decide(self.db, submission_id=sub.id, reviewer=rev,
                                  decision="approved", reason="Повторне рішення",
                                  action_items="")

    async def test_cannot_review_own_work(self):
        dev = await self._user()
        sub = await services.create_submission(
            self.db, author=dev, title="Власна робота",
            description="Опис достатньої довжини для перевірки правила рев'ю.",
            language="python", code_text="print('x')", file_name=None,
            file_path=None, file_size=0, settings=self.settings)
        with self.assertRaises(services.ServiceError):
            await services.decide(self.db, submission_id=sub.id, reviewer=dev,
                                  decision="approved", reason="Схвалюю власну роботу",
                                  action_items="")


class TestStorage(BaseCase):
    async def test_extension_whitelist(self):
        with self.assertRaises(StorageError):
            inspect_extension("payload.exe", self.settings.allowed_extensions)
        self.assertEqual(inspect_extension("main.py", self.settings.allowed_extensions), ".py")

    async def test_save_upload_uses_random_name(self):
        stored = save_upload(b"print(1)\n", "../../evil.py", self.settings)
        self.assertTrue(stored.path.exists())
        self.assertNotIn("..", stored.path.name)
        self.assertEqual(stored.path.suffix, ".py")
        stored.path.unlink()

    async def test_size_limit(self):
        with self.assertRaises(StorageError):
            save_upload(b"a" * (2 * 1024 * 1024), "big.txt", self.settings)


if __name__ == "__main__":
    unittest.main(verbosity=2)
