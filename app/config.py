"""Конфігурація застосунку: читання та перевірка змінних середовища.

Усі секрети зберігаються лише у змінних середовища (файл .env не комітиться).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def load_dotenv(path: Path) -> None:
    """Мінімальний парсер .env (KEY=VALUE), без зовнішніх залежностей."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        # не перетираємо вже задані змінні оточення
        os.environ.setdefault(key, value)


def _int(name: str, default: int) -> int:
    value = os.getenv(name, "").strip()
    try:
        return int(value) if value else default
    except ValueError:
        return default


def _ids(name: str) -> set[int]:
    raw = os.getenv(name, "")
    result: set[int] = set()
    for chunk in raw.replace(";", ",").split(","):
        chunk = chunk.strip()
        if chunk.isdigit():
            result.add(int(chunk))
    return result


@dataclass(slots=True)
class Settings:
    bot_token: str
    database_url: str
    admin_ids: set[int] = field(default_factory=set)
    admin_password: str = ""
    reviewer_invite_code: str = ""
    upload_dir: Path = Path("data/uploads")
    max_file_mb: int = 2
    max_text_chars: int = 20_000
    max_title_chars: int = 120
    max_description_chars: int = 2_000
    session_ttl_hours: int = 12
    login_max_attempts: int = 5
    login_lock_minutes: int = 15
    submissions_per_day: int = 10
    throttle_messages: int = 20
    throttle_window_seconds: int = 10
    webhook_base: str = ""
    webhook_secret: str = ""
    log_level: str = "INFO"
    allowed_extensions: set[str] = field(default_factory=lambda: {
        ".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".kt", ".cs", ".cpp", ".c", ".h", ".hpp",
        ".go", ".rb", ".php", ".rs", ".swift", ".sql", ".sh", ".html", ".css", ".scss",
        ".json", ".yml", ".yaml", ".xml", ".md", ".txt", ".ini", ".toml", ".cfg",
    })

    @property
    def use_webhook(self) -> bool:
        return bool(self.webhook_base)

    def validate(self) -> list[str]:
        problems: list[str] = []
        if not self.bot_token:
            problems.append("BOT_TOKEN не задано")
        elif ":" not in self.bot_token:
            problems.append("BOT_TOKEN має формат 123456:ABC-DEF...")
        if not self.database_url:
            problems.append("DATABASE_URL не задано")
        if not self.admin_ids:
            problems.append("ADMIN_TELEGRAM_IDS не задано (хоча б один Telegram ID)")
        if self.max_file_mb <= 0 or self.max_file_mb > 10:
            problems.append("MAX_FILE_MB має бути в межах 1–10")
        if self.session_ttl_hours <= 0:
            problems.append("SESSION_TTL_HOURS має бути додатним")
        return problems


def get_settings(root: Path | None = None) -> Settings:
    root = root or Path(__file__).resolve().parent.parent
    load_dotenv(root / ".env")

    upload_dir = Path(os.getenv("UPLOAD_DIR", "data/uploads"))
    if not upload_dir.is_absolute():
        upload_dir = root / upload_dir

    settings = Settings(
        bot_token=os.getenv("BOT_TOKEN", "").strip(),
        database_url=os.getenv("DATABASE_URL", "sqlite+aiosqlite:///data/bot.db").strip(),
        admin_ids=_ids("ADMIN_TELEGRAM_IDS"),
        admin_password=os.getenv("ADMIN_PASSWORD", "").strip(),
        reviewer_invite_code=os.getenv("REVIEWER_INVITE_CODE", "").strip(),
        upload_dir=upload_dir,
        max_file_mb=_int("MAX_FILE_MB", 2),
        max_text_chars=_int("MAX_TEXT_CHARS", 20_000),
        session_ttl_hours=_int("SESSION_TTL_HOURS", 12),
        login_max_attempts=_int("LOGIN_MAX_ATTEMPTS", 5),
        login_lock_minutes=_int("LOGIN_LOCK_MINUTES", 15),
        submissions_per_day=_int("SUBMISSIONS_PER_DAY", 10),
        throttle_messages=_int("THROTTLE_MESSAGES", 20),
        throttle_window_seconds=_int("THROTTLE_WINDOW_SECONDS", 10),
        webhook_base=os.getenv("WEBHOOK_BASE", "").strip().rstrip("/"),
        webhook_secret=os.getenv("WEBHOOK_SECRET", "").strip(),
        log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper(),
    )
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    return settings
