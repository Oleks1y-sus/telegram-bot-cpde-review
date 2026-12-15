"""Бізнес-логіка: користувачі, сесії, подання робіт, рев'ю, аудит.

Не залежить від Telegram — тому тестується напряму (tests/test_services.py).
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from app import repo
from app.db import Database
from app.repo import Review, Submission, SubmissionView, User
from app.security import (
    clean_text, hash_password, login_problem, new_session_token, password_problems,
    token_digest, verify_password,
)

STATUS_LABELS = {
    "pending": "на розгляді",
    "changes_requested": "на переробку",
    "approved": "схвалено",
    "rejected": "відхилено",
}
DECISION_TO_STATUS = {
    "approved": "approved",
    "changes_requested": "changes_requested",
    "rejected": "rejected",
}
ROLES = {"developer", "reviewer", "admin"}


class ServiceError(Exception):
    """Помилка, безпечна для показу користувачу."""


@dataclass(slots=True)
class Created:
    user: User
    token: str


async def audit(db: Database, user_id: int | None, action: str, details: str = "") -> None:
    await repo.audit(db, user_id, action, details)


# -------------------------------------------------------------- користувачі
async def get_user_by_telegram(db: Database, telegram_id: int) -> User | None:
    return await repo.user_by_telegram(db, telegram_id)


async def get_user_by_login(db: Database, login: str) -> User | None:
    return await repo.user_by_login(db, login)


async def get_user_by_id(db: Database, user_id: int) -> User | None:
    return await repo.user_by_id(db, user_id)


async def register_user(
    db: Database,
    *,
    telegram_id: int,
    full_name: str,
    login: str,
    password: str,
    role: str,
    invite_code: str = "",
    settings,
) -> User:
    full_name = clean_text(full_name, 120)
    login = (login or "").strip().lower()

    if len(full_name) < 3:
        raise ServiceError("Ім'я занадто коротке (мінімум 3 символи).")
    if problem := login_problem(login):
        raise ServiceError(problem)
    if problems := password_problems(password):
        raise ServiceError("Пароль ненадійний: " + "; ".join(problems) + ".")
    if role not in ("developer", "reviewer"):
        raise ServiceError("Невірна роль.")

    if role == "reviewer":
        expected = settings.reviewer_invite_code
        if not expected:
            raise ServiceError(
                "Реєстрація рев'юерів вимкнена: адміністратор має задати REVIEWER_INVITE_CODE.")
        if invite_code.strip() != expected:
            await audit(db, None, "register.bad_invite", f"tg={telegram_id}")
            raise ServiceError("Невірний код запрошення для рев'юера.")

    if await repo.user_by_telegram(db, telegram_id):
        raise ServiceError("Цей Telegram-акаунт уже зареєстрований.")
    if await repo.user_by_login(db, login):
        raise ServiceError("Такий логін уже зайнятий, оберіть інший.")

    user = await repo.create_user(
        db, telegram_id=telegram_id, login=login, full_name=full_name,
        password_hash=hash_password(password), role=role)
    await audit(db, user.id, "register", f"role={role}, login={login}")
    return user


async def login_user(db: Database, *, telegram_id: int, login: str, password: str,
                     settings) -> User:
    login = (login or "").strip().lower()
    fails = await repo.failed_attempts(db, login, settings.login_lock_minutes)
    if fails >= settings.login_max_attempts:
        raise ServiceError(
            f"Забагато невдалих спроб. Спробуйте через {settings.login_lock_minutes} хв.")

    user = await repo.user_by_login(db, login)
    ok = bool(user) and not user.is_blocked and verify_password(password, user.password_hash)
    await repo.add_attempt(db, login, telegram_id, ok)

    if not ok:
        if user and user.is_blocked:
            raise ServiceError("Акаунт заблоковано адміністратором.")
        raise ServiceError("Невірний логін або пароль.")
    if user.telegram_id != telegram_id:
        raise ServiceError(
            "Цей акаунт прив'язаний до іншого Telegram. Зверніться до адміністратора.")

    await repo.touch_login(db, user.id)
    await audit(db, user.id, "login", f"tg={telegram_id}")
    user.last_login_at = repo.now_iso()
    return user


async def issue_session(db: Database, user: User, ttl_hours: int) -> str:
    token = new_session_token()
    await repo.create_session(db, token_digest(token), user.id, ttl_hours)
    return token


async def current_user(db: Database, telegram_id: int) -> User | None:
    return await repo.active_user(db, telegram_id)


async def logout_user(db: Database, user: User) -> None:
    await repo.revoke_user_sessions(db, user.id)
    await audit(db, user.id, "logout")


# ------------------------------------------------------------------ роботи
async def submissions_today(db: Database, author_id: int) -> int:
    return await repo.count_today(db, author_id)


async def create_submission(
    db: Database,
    *,
    author: User,
    title: str,
    description: str,
    language: str,
    code_text: str | None,
    file_name: str | None,
    file_path: str | None,
    file_size: int,
    settings,
    parent: Submission | None = None,
) -> Submission:
    title = clean_text(title, settings.max_title_chars)
    description = clean_text(description, settings.max_description_chars)
    code_text = clean_text(code_text or "", settings.max_text_chars) or None

    if len(title) < 5:
        raise ServiceError("Назва занадто коротка (мінімум 5 символів).")
    if len(description) < 20:
        raise ServiceError("Опис має містити щонайменше 20 символів: навіщо цей код потрібен.")
    if not code_text and not file_path:
        raise ServiceError("Додайте файл із кодом або вставте фрагмент текстом.")
    if await repo.count_today(db, author.id) >= settings.submissions_per_day:
        raise ServiceError(
            f"Денний ліміт подань ({settings.submissions_per_day}) вичерпано. Спробуйте завтра.")

    payload = (code_text or "").encode("utf-8")
    if file_path:
        payload += Path(file_path).read_bytes()
    code_hash = hashlib.sha256(payload).hexdigest()

    duplicate = await repo.find_by_hash(db, author.id, code_hash)
    if duplicate and not parent:
        raise ServiceError(
            f"Такий самий код уже подано (робота №{duplicate.id}, статус: "
            f"{STATUS_LABELS.get(duplicate.status, duplicate.status)}).")

    submission = await repo.create_submission(
        db,
        author_id=author.id,
        title=title,
        description=description,
        language=language[:32],
        code_text=code_text,
        file_name=clean_text(file_name, 160) if file_name else None,
        file_path=file_path,
        file_size=file_size,
        code_hash=code_hash,
        version=(parent.version + 1) if parent else 1,
        parent_id=parent.id if parent else None,
    )
    await audit(db, author.id, "submission.create", f"id={submission.id}, v{submission.version}")
    return submission


async def author_submissions(db: Database, author_id: int, limit: int = 20) -> list[Submission]:
    return await repo.by_author(db, author_id, limit)


async def queue(db: Database, limit: int = 20) -> list[Submission]:
    return await repo.queue(db, limit)


async def reviewer_history(db: Database, reviewer_id: int, limit: int = 20) -> list[Review]:
    return await repo.reviews_by_reviewer(db, reviewer_id, limit)


async def get_submission(db: Database, submission_id: int) -> Submission | None:
    return await repo.submission_by_id(db, submission_id)


async def submission_with_author(db: Database, submission_id: int) -> SubmissionView | None:
    return await repo.submission_view(db, submission_id)


async def reviews_for(db: Database, submission_id: int) -> list[Review]:
    return await repo.reviews_for(db, submission_id)


async def decide(
    db: Database,
    *,
    submission_id: int,
    reviewer: User,
    decision: str,
    reason: str,
    action_items: str,
) -> Submission:
    if reviewer.role not in ("reviewer", "admin"):
        raise ServiceError("Лише рев'юер може ухвалювати рішення.")
    if decision not in DECISION_TO_STATUS:
        raise ServiceError("Невідоме рішення.")
    reason = clean_text(reason, 1_000)
    action_items = clean_text(action_items, 1_000)
    if len(reason) < 10:
        raise ServiceError("Вкажіть причину рішення (мінімум 10 символів).")
    if decision in ("rejected", "changes_requested") and len(action_items) < 10:
        raise ServiceError("Опишіть, що саме потрібно переробити (мінімум 10 символів).")

    submission = await repo.submission_by_id(db, submission_id)
    if not submission:
        raise ServiceError("Роботу не знайдено.")
    if submission.status != "pending":
        raise ServiceError(
            f"Робота вже опрацьована (статус: {STATUS_LABELS.get(submission.status)}).")
    if submission.author_id == reviewer.id:
        raise ServiceError("Не можна рев'юїти власну роботу.")

    await repo.add_review(db, submission.id, reviewer.id, decision, reason, action_items)
    await repo.set_status(db, submission.id, DECISION_TO_STATUS[decision])
    await audit(db, reviewer.id, f"review.{decision}", f"submission={submission.id}")
    return await repo.submission_by_id(db, submission.id) or submission


# --------------------------------------------------------------- адміністратор
async def list_users(db: Database, limit: int = 50) -> list[User]:
    return await repo.list_users(db, limit)


async def set_blocked(db: Database, admin: User, user_id: int, blocked: bool) -> User:
    user = await repo.user_by_id(db, user_id)
    if not user:
        raise ServiceError("Користувача не знайдено.")
    if user.id == admin.id:
        raise ServiceError("Не можна заблокувати самого себе.")
    await repo.set_blocked(db, user_id, blocked)
    if blocked:
        await repo.revoke_user_sessions(db, user_id)
    await audit(db, admin.id, "admin.block" if blocked else "admin.unblock", f"user={user_id}")
    user.is_blocked = blocked
    return user


async def set_role(db: Database, admin: User, user_id: int, role: str) -> User:
    if role not in ROLES:
        raise ServiceError("Невідома роль.")
    user = await repo.user_by_id(db, user_id)
    if not user:
        raise ServiceError("Користувача не знайдено.")
    if user.id == admin.id and role != "admin":
        raise ServiceError("Не можна зняти роль адміністратора із себе.")
    await repo.set_role(db, user_id, role)
    await audit(db, admin.id, "admin.role", f"user={user_id}, role={role}")
    user.role = role
    return user


async def stats(db: Database) -> dict[str, int]:
    return await repo.stats(db)


async def seed_admin(db: Database, settings) -> list[tuple[int, str]]:
    """Створює адміністраторів із ADMIN_TELEGRAM_IDS; повертає (tg_id, пароль)."""
    created: list[tuple[int, str]] = []
    for tg_id in sorted(settings.admin_ids):
        existing = await repo.user_by_telegram(db, tg_id)
        if existing:
            if existing.role != "admin":
                await repo.set_role(db, existing.id, "admin")
            continue
        password = settings.admin_password or new_session_token()[:20]
        await repo.create_user(
            db, telegram_id=tg_id, login=f"admin_{tg_id}"[:32],
            full_name="Адміністратор", password_hash=hash_password(password), role="admin")
        created.append((tg_id, password))
    return created
