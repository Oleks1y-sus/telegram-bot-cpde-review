"""Inline-клавіатури у форматі Telegram Bot API (звичайні dict)."""
from __future__ import annotations

from typing import Any

LANGUAGES = [
    ("Python", "lang:python"),
    ("JavaScript", "lang:javascript"),
    ("TypeScript", "lang:typescript"),
    ("C#", "lang:csharp"),
    ("Java", "lang:java"),
    ("C++", "lang:cpp"),
    ("Go", "lang:go"),
    ("SQL", "lang:sql"),
    ("Інша", "lang:other"),
]


def _btn(text: str, data: str) -> dict[str, str]:
    return {"text": text, "callback_data": data}


def _markup(rows: list[list[dict[str, str]]]) -> dict[str, Any]:
    return {"inline_keyboard": rows}


def main_menu(is_authenticated: bool, role: str | None = None) -> dict[str, Any]:
    rows: list[list[dict[str, str]]] = []
    if not is_authenticated:
        rows.append([_btn("🔐 Увійти", "auth:login")])
        rows.append([_btn("📝 Зареєструватися", "auth:register")])
        rows.append([_btn("ℹ️ Довідка", "help")])
    else:
        if role == "developer":
            rows.append([_btn("➕ Нова робота", "dev:new")])
            rows.append([_btn("📂 Мої роботи", "dev:list")])
        if role in ("reviewer", "admin"):
            rows.append([_btn("🧾 Черга рев'ю", "rev:queue")])
            rows.append([_btn("📜 Історія рішень", "rev:history")])
        if role == "admin":
            rows.append([_btn("⚙️ Адміністрування", "adm:menu")])
        rows.append([_btn("👤 Профіль", "profile")])
        rows.append([_btn("🚪 Вийти", "auth:logout")])
    return _markup(rows)


def back_to_menu() -> dict[str, Any]:
    return _markup([[_btn("⬅️ До меню", "menu")]])


def cancel(callback: str = "menu") -> dict[str, Any]:
    return _markup([[_btn("✖️ Скасувати", callback)]])


def roles() -> dict[str, Any]:
    return _markup([
        [_btn("👨‍💻 Я розробник", "reg:role:developer")],
        [_btn("🧑‍⚖️ Я рев'юер (є код запрошення)", "reg:role:reviewer")],
        [_btn("⬅️ Назад", "auth:back")],
    ])


def languages() -> dict[str, Any]:
    rows: list[list[dict[str, str]]] = []
    for i in range(0, len(LANGUAGES), 3):
        rows.append([_btn(title, data) for title, data in LANGUAGES[i:i + 3]])
    rows.append([_btn("✖️ Скасувати", "menu")])
    return _markup(rows)


def code_input() -> dict[str, Any]:
    return _markup([
        [_btn("📎 Надіслати файл", "sub:file")],
        [_btn("📝 Вставити текст", "sub:text")],
        [_btn("✖️ Скасувати", "menu")],
    ])


def submission_confirm() -> dict[str, Any]:
    return _markup([
        [_btn("✅ Надіслати на рев'ю", "sub:confirm")],
        [_btn("✖️ Скасувати", "sub:cancel")],
    ])


def review_actions(submission_id: int) -> dict[str, Any]:
    return _markup([
        [_btn("✅ Схвалити", f"rev:ok:{submission_id}")],
        [_btn("🔁 На переробку", f"rev:fix:{submission_id}")],
        [_btn("⛔ Відхилити", f"rev:no:{submission_id}")],
        [_btn("⬅️ До черги", "rev:queue")],
    ])


def skip_comment() -> dict[str, Any]:
    return _markup([
        [_btn("➡️ Пропустити", "rev:skip")],
        [_btn("✖️ Скасувати", "menu")],
    ])


def my_submission_actions(submission_id: int, can_resubmit: bool) -> dict[str, Any]:
    rows = [[_btn("🔍 Деталі", f"dev:view:{submission_id}")]]
    if can_resubmit:
        rows.append([_btn("🔁 Подати нову версію", f"dev:retry:{submission_id}")])
    rows.append([_btn("⬅️ До списку", "dev:list")])
    return _markup(rows)


def admin_menu() -> dict[str, Any]:
    return _markup([
        [_btn("📊 Статистика", "adm:stats")],
        [_btn("👥 Користувачі", "adm:users")],
        [_btn("⬅️ До меню", "menu")],
    ])


def user_actions(user_id: int, is_blocked: bool, is_self: bool) -> dict[str, Any]:
    rows: list[list[dict[str, str]]] = []
    if not is_self:
        rows.append([_btn("🔓 Розблокувати" if is_blocked else "🔒 Заблокувати",
                          f"adm:block:{user_id}:{str(not is_blocked).lower()}")])
        rows.append([
            _btn("👨‍💻 Розробник", f"adm:role:{user_id}:developer"),
            _btn("🧑‍⚖️ Рев'юер", f"adm:role:{user_id}:reviewer"),
        ])
    rows.append([_btn("⬅️ До списку", "adm:users")])
    return _markup(rows)
