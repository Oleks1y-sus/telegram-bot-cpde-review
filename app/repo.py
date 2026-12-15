"""Репозиторій: SQL-запити та перетворення рядків у dataclass-моделі."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from app.db import Database


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


@dataclass(slots=True)
class User:
    id: int
    telegram_id: int
    login: str
    full_name: str
    password_hash: str
    role: str = "developer"
    is_blocked: bool = False
    created_at: str = ""
    last_login_at: str | None = None


@dataclass(slots=True)
class Submission:
    id: int
    author_id: int
    title: str
    description: str
    language: str
    code_text: str | None
    file_name: str | None
    file_path: str | None
    file_size: int
    code_hash: str
    status: str = "pending"
    version: int = 1
    parent_id: int | None = None
    created_at: str = ""
    updated_at: str = ""


@dataclass(slots=True)
class Review:
    id: int
    submission_id: int
    reviewer_id: int | None
    decision: str
    reason: str
    action_items: str
    created_at: str


@dataclass(slots=True)
class SubmissionView:
    submission: Submission
    author_name: str
    author_login: str


def _user(row: tuple) -> User:
    return User(id=row[0], telegram_id=row[1], login=row[2], full_name=row[3],
                password_hash=row[4], role=row[5], is_blocked=bool(row[6]),
                created_at=row[7], last_login_at=row[8])


def _submission(row: tuple) -> Submission:
    return Submission(id=row[0], author_id=row[1], title=row[2], description=row[3],
                      language=row[4], code_text=row[5], file_name=row[6], file_path=row[7],
                      file_size=row[8], code_hash=row[9], status=row[10], version=row[11],
                      parent_id=row[12], created_at=row[13], updated_at=row[14])


def _review(row: tuple) -> Review:
    return Review(id=row[0], submission_id=row[1], reviewer_id=row[2], decision=row[3],
                  reason=row[4], action_items=row[5], created_at=row[6])


USER_COLS = ("id, telegram_id, login, full_name, password_hash, role, is_blocked, "
             "created_at, last_login_at")
SUB_COLS = ("id, author_id, title, description, language, code_text, file_name, file_path, "
            "file_size, code_hash, status, version, parent_id, created_at, updated_at")
REVIEW_COLS = "id, submission_id, reviewer_id, decision, reason, action_items, created_at"


# ---------------------------------------------------------------- users
async def user_by_telegram(db: Database, telegram_id: int) -> User | None:
    row = await db.fetchone(f"SELECT {USER_COLS} FROM users WHERE telegram_id = ?", (telegram_id,))
    return _user(row) if row else None


async def user_by_login(db: Database, login: str) -> User | None:
    row = await db.fetchone(f"SELECT {USER_COLS} FROM users WHERE login = ?", (login,))
    return _user(row) if row else None


async def user_by_id(db: Database, user_id: int) -> User | None:
    row = await db.fetchone(f"SELECT {USER_COLS} FROM users WHERE id = ?", (user_id,))
    return _user(row) if row else None


async def create_user(db: Database, *, telegram_id: int, login: str, full_name: str,
                      password_hash: str, role: str) -> User:
    stamps = now_iso()
    user_id = await db.insert_returning_id(
        "INSERT INTO users (telegram_id, login, full_name, password_hash, role, is_blocked, "
        "created_at) VALUES (?, ?, ?, ?, ?, FALSE, ?)",
        (telegram_id, login, full_name, password_hash, role, stamps),
    )
    user = await user_by_id(db, user_id)
    assert user is not None
    return user


async def touch_login(db: Database, user_id: int) -> None:
    await db.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (now_iso(), user_id))


async def set_blocked(db: Database, user_id: int, blocked: bool) -> None:
    await db.execute("UPDATE users SET is_blocked = ? WHERE id = ?", (blocked, user_id))


async def set_role(db: Database, user_id: int, role: str) -> None:
    await db.execute("UPDATE users SET role = ? WHERE id = ?", (role, user_id))


async def list_users(db: Database, limit: int = 50) -> list[User]:
    rows = await db.fetchall(f"SELECT {USER_COLS} FROM users ORDER BY created_at DESC LIMIT ?",
                             (limit,))
    return [_user(row) for row in rows]


# ---------------------------------------------------------------- sessions
async def create_session(db: Database, token_hash: str, user_id: int, ttl_hours: int) -> None:
    created = now_iso()
    expires = (datetime.now(timezone.utc) + timedelta(hours=ttl_hours)).isoformat(timespec="seconds")
    await db.execute(
        "INSERT INTO sessions (token_hash, user_id, created_at, expires_at, revoked) "
        "VALUES (?, ?, ?, ?, FALSE)", (token_hash, user_id, created, expires))


async def active_user(db: Database, telegram_id: int) -> User | None:
    row = await db.fetchone(
        f"SELECT {', '.join('u.' + c.strip() for c in USER_COLS.split(','))} "
        "FROM users u JOIN sessions s ON s.user_id = u.id "
        "WHERE u.telegram_id = ? AND u.is_blocked = FALSE AND s.revoked = FALSE AND s.expires_at > ? "
        "ORDER BY s.expires_at DESC LIMIT 1",
        (telegram_id, now_iso()),
    )
    return _user(row) if row else None


async def revoke_user_sessions(db: Database, user_id: int) -> None:
    await db.execute("UPDATE sessions SET revoked = TRUE WHERE user_id = ? AND revoked = FALSE", (user_id,))


# ---------------------------------------------------------------- attempts
async def add_attempt(db: Database, login: str, telegram_id: int, success: bool) -> None:
    await db.execute(
        "INSERT INTO login_attempts (login, telegram_id, success, created_at) VALUES (?, ?, ?, ?)",
        (login, telegram_id, success, now_iso()))


async def failed_attempts(db: Database, login: str, minutes: int) -> int:
    since = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat(timespec="seconds")
    row = await db.fetchone(
        "SELECT COUNT(*) FROM login_attempts WHERE login = ? AND success = FALSE AND created_at >= ?",
        (login, since))
    return int(row[0]) if row else 0


# ------------------------------------------------------------ submissions
async def create_submission(db: Database, **data) -> Submission:
    stamps = now_iso()
    submission_id = await db.insert_returning_id(
        "INSERT INTO submissions (author_id, title, description, language, code_text, file_name, "
        "file_path, file_size, code_hash, status, version, parent_id, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?)",
        (data["author_id"], data["title"], data["description"], data["language"],
         data.get("code_text"), data.get("file_name"), data.get("file_path"),
         int(data.get("file_size") or 0), data["code_hash"], int(data.get("version") or 1),
         data.get("parent_id"), stamps, stamps),
    )
    submission = await submission_by_id(db, submission_id)
    assert submission is not None
    return submission


async def submission_by_id(db: Database, submission_id: int) -> Submission | None:
    row = await db.fetchone(f"SELECT {SUB_COLS} FROM submissions WHERE id = ?", (submission_id,))
    return _submission(row) if row else None


async def submission_view(db: Database, submission_id: int) -> SubmissionView | None:
    row = await db.fetchone(
        f"SELECT {', '.join('s.' + c.strip() for c in SUB_COLS.split(','))}, u.full_name, u.login "
        "FROM submissions s JOIN users u ON u.id = s.author_id WHERE s.id = ?", (submission_id,))
    if not row:
        return None
    return SubmissionView(submission=_submission(row[:15]), author_name=row[15], author_login=row[16])


async def by_author(db: Database, author_id: int, limit: int = 20) -> list[Submission]:
    rows = await db.fetchall(
        f"SELECT {SUB_COLS} FROM submissions WHERE author_id = ? "
        "ORDER BY created_at DESC LIMIT ?", (author_id, limit))
    return [_submission(row) for row in rows]


async def queue(db: Database, limit: int = 20) -> list[Submission]:
    rows = await db.fetchall(
        f"SELECT {SUB_COLS} FROM submissions WHERE status = 'pending' "
        "ORDER BY created_at ASC LIMIT ?", (limit,))
    return [_submission(row) for row in rows]


async def count_today(db: Database, author_id: int) -> int:
    since = datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00+00:00")
    row = await db.fetchone(
        "SELECT COUNT(*) FROM submissions WHERE author_id = ? AND created_at >= ?",
        (author_id, since))
    return int(row[0]) if row else 0


async def find_by_hash(db: Database, author_id: int, code_hash: str) -> Submission | None:
    row = await db.fetchone(
        f"SELECT {SUB_COLS} FROM submissions WHERE author_id = ? AND code_hash = ? "
        "AND status != 'rejected' ORDER BY created_at DESC LIMIT 1", (author_id, code_hash))
    return _submission(row) if row else None


async def set_status(db: Database, submission_id: int, status: str) -> None:
    await db.execute("UPDATE submissions SET status = ?, updated_at = ? WHERE id = ?",
                     (status, now_iso(), submission_id))


# ---------------------------------------------------------------- reviews
async def add_review(db: Database, submission_id: int, reviewer_id: int | None, decision: str,
                     reason: str, action_items: str) -> Review:
    review_id = await db.insert_returning_id(
        "INSERT INTO reviews (submission_id, reviewer_id, decision, reason, action_items, "
        "created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (submission_id, reviewer_id, decision, reason, action_items, now_iso()))
    review = await review_by_id(db, review_id)
    assert review is not None
    return review


async def review_by_id(db: Database, review_id: int) -> Review | None:
    row = await db.fetchone(f"SELECT {REVIEW_COLS} FROM reviews WHERE id = ?", (review_id,))
    return _review(row) if row else None


async def reviews_for(db: Database, submission_id: int) -> list[Review]:
    rows = await db.fetchall(
        f"SELECT {REVIEW_COLS} FROM reviews WHERE submission_id = ? ORDER BY created_at ASC",
        (submission_id,))
    return [_review(row) for row in rows]


async def reviews_by_reviewer(db: Database, reviewer_id: int, limit: int = 20) -> list[Review]:
    rows = await db.fetchall(
        f"SELECT {REVIEW_COLS} FROM reviews WHERE reviewer_id = ? "
        "ORDER BY created_at DESC LIMIT ?", (reviewer_id, limit))
    return [_review(row) for row in rows]


# ---------------------------------------------------------------- misc
async def audit(db: Database, user_id: int | None, action: str, details: str = "") -> None:
    await db.execute(
        "INSERT INTO audit_log (user_id, action, details, created_at) VALUES (?, ?, ?, ?)",
        (user_id, action[:64], details[:400], now_iso()))


async def stats(db: Database) -> dict[str, int]:
    async def count(sql: str, params: tuple = ()) -> int:
        row = await db.fetchone(sql, params)
        return int(row[0]) if row else 0

    return {
        "users": await count("SELECT COUNT(*) FROM users"),
        "developers": await count("SELECT COUNT(*) FROM users WHERE role = 'developer'"),
        "reviewers": await count("SELECT COUNT(*) FROM users WHERE role = 'reviewer'"),
        "pending": await count("SELECT COUNT(*) FROM submissions WHERE status = 'pending'"),
        "approved": await count("SELECT COUNT(*) FROM submissions WHERE status = 'approved'"),
        "changes": await count(
            "SELECT COUNT(*) FROM submissions WHERE status = 'changes_requested'"),
        "rejected": await count("SELECT COUNT(*) FROM submissions WHERE status = 'rejected'"),
    }
