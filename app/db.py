"""Доступ до БД без зовнішніх залежностей.

Локально — SQLite (stdlib sqlite3), на AWS — PostgreSQL (якщо встановлено psycopg).
Один connection + asyncio.Lock: навантаження бота невелике, цього достатньо.
"""
from __future__ import annotations

import asyncio
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Iterable

SCHEMA_SQLITE = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    telegram_id INTEGER UNIQUE NOT NULL,
    login TEXT UNIQUE NOT NULL,
    full_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'developer',
    is_blocked BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TEXT NOT NULL,
    last_login_at TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    token_hash TEXT UNIQUE NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE TABLE IF NOT EXISTS submissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    author_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    language TEXT NOT NULL,
    code_text TEXT,
    file_name TEXT,
    file_path TEXT,
    file_size INTEGER NOT NULL DEFAULT 0,
    code_hash TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    version INTEGER NOT NULL DEFAULT 1,
    parent_id INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_sub_status ON submissions(status, created_at);
CREATE INDEX IF NOT EXISTS ix_sub_author ON submissions(author_id);
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    submission_id INTEGER NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
    reviewer_id INTEGER,
    decision TEXT NOT NULL,
    reason TEXT NOT NULL,
    action_items TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS login_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    login TEXT NOT NULL,
    telegram_id INTEGER NOT NULL,
    success BOOLEAN NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_login_login ON login_attempts(login, created_at);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    action TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
"""

SCHEMA_POSTGRES = """
CREATE TABLE IF NOT EXISTS users (
    id BIGSERIAL PRIMARY KEY,
    telegram_id BIGINT UNIQUE NOT NULL,
    login VARCHAR(32) UNIQUE NOT NULL,
    full_name VARCHAR(120) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    role VARCHAR(16) NOT NULL DEFAULT 'developer',
    is_blocked BOOLEAN NOT NULL DEFAULT FALSE,
    created_at VARCHAR(32) NOT NULL,
    last_login_at VARCHAR(32)
);
CREATE TABLE IF NOT EXISTS sessions (
    id BIGSERIAL PRIMARY KEY,
    token_hash VARCHAR(64) UNIQUE NOT NULL,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at VARCHAR(32) NOT NULL,
    expires_at VARCHAR(32) NOT NULL,
    revoked BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE TABLE IF NOT EXISTS submissions (
    id BIGSERIAL PRIMARY KEY,
    author_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title VARCHAR(120) NOT NULL,
    description TEXT NOT NULL,
    language VARCHAR(32) NOT NULL,
    code_text TEXT,
    file_name VARCHAR(160),
    file_path VARCHAR(255),
    file_size INTEGER NOT NULL DEFAULT 0,
    code_hash VARCHAR(64) NOT NULL,
    status VARCHAR(24) NOT NULL DEFAULT 'pending',
    version INTEGER NOT NULL DEFAULT 1,
    parent_id BIGINT,
    created_at VARCHAR(32) NOT NULL,
    updated_at VARCHAR(32) NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_sub_status ON submissions(status, created_at);
CREATE INDEX IF NOT EXISTS ix_sub_author ON submissions(author_id);
CREATE TABLE IF NOT EXISTS reviews (
    id BIGSERIAL PRIMARY KEY,
    submission_id BIGINT NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
    reviewer_id BIGINT,
    decision VARCHAR(24) NOT NULL,
    reason TEXT NOT NULL,
    action_items TEXT NOT NULL DEFAULT '',
    created_at VARCHAR(32) NOT NULL
);
CREATE TABLE IF NOT EXISTS login_attempts (
    id BIGSERIAL PRIMARY KEY,
    login VARCHAR(32) NOT NULL,
    telegram_id BIGINT NOT NULL,
    success BOOLEAN NOT NULL,
    created_at VARCHAR(32) NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_login_login ON login_attempts(login, created_at);
CREATE TABLE IF NOT EXISTS audit_log (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT,
    action VARCHAR(64) NOT NULL,
    details VARCHAR(400) NOT NULL DEFAULT '',
    created_at VARCHAR(32) NOT NULL
);
"""


class Database:
    def __init__(self, url: str) -> None:
        self.url = url
        self.is_postgres = url.startswith("postgres")
        self._lock = asyncio.Lock()
        self._conn: Any = None
        self._driver = None

    # ---------------------------------------------------------- connect
    def _connect(self) -> Any:
        if self.is_postgres:
            try:
                import psycopg  # type: ignore
            except ImportError as exc:  # pragma: no cover - залежить від середовища
                raise RuntimeError(
                    "Для PostgreSQL встановіть psycopg: pip install 'psycopg[binary]'"
                ) from exc
            self._driver = "psycopg"
            return psycopg.connect(self.url.replace("postgresql+psycopg://", "postgresql://"))
        path = self.url.replace("sqlite:///", "").replace("sqlite://", "")
        path = path or ":memory:"
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._driver = "sqlite"
        return sqlite3.connect(path, check_same_thread=False)

    async def connect(self) -> None:
        if self._conn is None:
            self._conn = await asyncio.to_thread(self._connect)
            await self.init_schema()

    async def close(self) -> None:
        if self._conn is not None:
            await asyncio.to_thread(self._conn.close)
            self._conn = None

    async def init_schema(self) -> None:
        script = SCHEMA_POSTGRES if self.is_postgres else SCHEMA_SQLITE
        for statement in [s.strip() for s in script.split(";") if s.strip()]:
            await self.execute(statement)

    # ---------------------------------------------------------- helpers
    def _sql(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.is_postgres else sql

    def _execute_sync(self, sql: str, params: Iterable[Any]) -> tuple[Any, list[tuple]]:
        assert self._conn is not None
        cursor = self._conn.cursor()
        cursor.execute(self._sql(sql), tuple(params))
        rows: list[tuple] = []
        if cursor.description:
            rows = cursor.fetchall()
        if not self.is_postgres:
            self._conn.commit()
        else:
            self._conn.commit()
        last_id = cursor.lastrowid if not self.is_postgres else None
        cursor.close()
        return last_id, rows

    async def execute(self, sql: str, params: Iterable[Any] = ()) -> Any:
        async with self._lock:
            last_id, _ = await asyncio.to_thread(self._execute_sync, sql, params)
            return last_id

    async def fetchall(self, sql: str, params: Iterable[Any] = ()) -> list[tuple]:
        async with self._lock:
            _, rows = await asyncio.to_thread(self._execute_sync, sql, params)
            return rows

    async def fetchone(self, sql: str, params: Iterable[Any] = ()) -> tuple | None:
        rows = await self.fetchall(sql, params)
        return rows[0] if rows else None

    async def insert_returning_id(self, sql: str, params: Iterable[Any] = ()) -> int:
        if self.is_postgres:
            row = await self.fetchone(sql + " RETURNING id", params)
            return int(row[0]) if row else 0
        return int(await self.execute(sql, params))

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator["Database"]:
        """Для SQLite кожен execute комітиться; тут — сумісний інтерфейс."""
        if self.is_postgres:
            async with self._lock:
                self._conn.autocommit = False
                try:
                    yield self
                    await asyncio.to_thread(self._conn.commit)
                except Exception:
                    await asyncio.to_thread(self._conn.rollback)
                    raise
        else:
            yield self
