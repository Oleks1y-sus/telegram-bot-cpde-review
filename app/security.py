"""Безпека: хешування паролів, токени сесій, валідація вводу, антиспам.

Принципи:
  * паролі зберігаються лише як scrypt-хеш із випадковою сіллю (stdlib, без bcrypt);
  * токени сесій зберігаються як SHA-256 від токена, сам токен у БД не лежить;
  * будь-який текст користувача екранується перед відправкою в HTML;
  * довжини повідомлень, логінів і паролів обмежені;
  * не використовуються eval/exec, динамічні SQL-запити та шляхи з імен файлів.
"""
from __future__ import annotations

import hashlib
import html
import re
import secrets
import time
import unicodedata
from collections import defaultdict, deque
from dataclasses import dataclass

LOGIN_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,32}$")
CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
MANY_NEWLINES_RE = re.compile(r"\n{3,}")

# Пароль: 10–128 символів, літера + цифра, без пробілів на початку/в кінці.
PASSWORD_MIN = 10
PASSWORD_MAX = 128

COMMON_PASSWORDS = {
    "1234567890", "qwerty12345", "password12", "administrator", "qwertyuiop",
    "12345678901", "password123", "admin12345", "1qaz2wsx3edc", "qazwsxedc1",
}


# --------------------------------------------------------------- паролі
def hash_password(password: str) -> str:
    """scrypt-хеш у форматі scrypt$N$r$p$salt_hex$hash_hex."""
    salt = secrets.token_bytes(16)
    n, r, p = 2 ** 14, 8, 1
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """Постійне за часом порівняння хешу."""
    try:
        scheme, n_s, r_s, p_s, salt_hex, digest_hex = stored.split("$")
        if scheme != "scrypt":
            return False
        digest = hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(salt_hex),
            n=int(n_s), r=int(r_s), p=int(p_s), dklen=len(bytes.fromhex(digest_hex)),
        )
        return secrets.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


def password_problems(password: str) -> list[str]:
    problems: list[str] = []
    if len(password) < PASSWORD_MIN:
        problems.append(f"мінімум {PASSWORD_MIN} символів")
    if len(password) > PASSWORD_MAX:
        problems.append(f"максимум {PASSWORD_MAX} символів")
    if not re.search(r"[A-Za-zА-Яа-яЇїІіЄєҐґ]", password):
        problems.append("потрібна хоча б одна літера")
    if not re.search(r"\d", password):
        problems.append("потрібна хоча б одна цифра")
    if password.strip() != password:
        problems.append("без пробілів на початку та в кінці")
    if password.lower() in COMMON_PASSWORDS:
        problems.append("пароль занадто поширений")
    return problems


def login_problem(login: str) -> str | None:
    if not LOGIN_RE.fullmatch(login or ""):
        return "логін: 3–32 символи, латиниця, цифри, _ . -"
    return None


# --------------------------------------------------------------- токени
def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    return secrets.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


# --------------------------------------------------------------- текст
def clean_text(value: str, limit: int) -> str:
    """Нормалізує текст: прибирає керівні символи, зайві порожні рядки, обрізає."""
    value = unicodedata.normalize("NFC", value or "")
    value = CONTROL_CHARS_RE.sub("", value).replace("\r\n", "\n").replace("\r", "\n")
    value = MANY_NEWLINES_RE.sub("\n\n", value).strip()
    return value[:limit]


def esc(value: str) -> str:
    """Екранування для parse_mode=HTML."""
    return html.escape(value or "", quote=False)


def code_block(value: str, limit: int = 3_500) -> str:
    """Безпечний <pre> з екрануванням і обрізанням (для прев'ю коду)."""
    snippet = value[:limit]
    return f"<pre>{esc(snippet)}</pre>"


# --------------------------------------------------------------- антиспам
@dataclass(slots=True)
class RateDecision:
    allowed: bool
    retry_after: float = 0.0


class SlidingWindowLimiter:
    """Ковзне вікно в пам'яті: обмежує кількість подій на користувача."""

    def __init__(self, limit: int, window_seconds: int) -> None:
        self.limit = limit
        self.window = window_seconds
        self._events: dict[int, deque[float]] = defaultdict(deque)

    def check(self, key: int) -> RateDecision:
        now = time.monotonic()
        events = self._events[key]
        while events and now - events[0] > self.window:
            events.popleft()
        if len(events) >= self.limit:
            retry = self.window - (now - events[0])
            return RateDecision(False, max(retry, 0.5))
        events.append(now)
        return RateDecision(True)

    def reset(self, key: int) -> None:
        self._events.pop(key, None)
