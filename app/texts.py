"""Тексти повідомлень і картки робіт (HTML із екрануванням)."""
from __future__ import annotations

from datetime import datetime

from app.repo import Review, Submission, User, parse_dt
from app.security import code_block, esc

STATUS_LABELS = {
    "pending": "🕒 на розгляді",
    "changes_requested": "🔁 на переробку",
    "approved": "✅ схвалено",
    "rejected": "⛔ відхилено",
}
DECISION_LABELS = {
    "approved": "✅ схвалено",
    "changes_requested": "🔁 на переробку",
    "rejected": "⛔ відхилено",
}
ROLE_LABELS = {"developer": "розробник", "reviewer": "рев'юер", "admin": "адміністратор"}


def fmt_dt(value: datetime | str | None) -> str:
    parsed = parse_dt(value) if isinstance(value, str) else value
    return parsed.strftime("%d.%m.%Y %H:%M") if parsed else "—"


def start_guest() -> str:
    return (
        "<b>Вітаю у Code Review Bot!</b>\n\n"
        "Це внутрішній інструмент для подання коду на рев'ю та ухвалення рішень.\n\n"
        "• <b>Розробник</b> надсилає файл або фрагмент коду, описує, навіщо він потрібен, "
        "і отримує рішення рев'юера.\n"
        "• <b>Рев'юер</b> переглядає чергу, схвалює роботу, повертає на переробку або "
        "відхиляє із зазначенням причини та переліку правок.\n\n"
        "Щоб почати, увійдіть або зареєструйтеся."
    )


def start_user(user: User) -> str:
    name = esc(user.full_name)
    return (
        f"<b>Вітаю, {name}!</b>\n"
        f"Роль: <b>{ROLE_LABELS.get(user.role, user.role)}</b>, логін: <code>{esc(user.login)}</code>\n\n"
        "Оберіть дію в меню нижче."
    )


def help_text(settings) -> str:
    return (
        "<b>Як це працює</b>\n\n"
        "1. Розробник подає роботу: назва, опис (навіщо потрібен код), мова, файл або "
        "фрагмент коду. Усі подання зберігаються в базі з версіями.\n"
        "2. Робота потрапляє в чергу рев'юера.\n"
        "3. Рев'юер ухвалює рішення: <b>схвалити</b>, <b>на переробку</b> або "
        "<b>відхилити</b>. Для двох останніх обов'язково вказуються причина та що саме "
        "переробити.\n"
        "4. Розробник отримує повідомлення і може подати нову версію.\n\n"
        f"<b>Обмеження:</b> файл до {settings.max_file_mb} МБ, текст коду до "
        f"{settings.max_text_chars} символів, до {settings.submissions_per_day} подань на добу.\n\n"
        "<i>Не надсилайте паролі, ключі доступу та персональні дані в описах робіт.</i>"
    )


def registration_intro() -> str:
    return (
        "<b>Реєстрація</b>\n\n"
        "Оберіть свою роль. Рев'юеру потрібен код запрошення від адміністратора."
    )


def ask_full_name() -> str:
    return "Крок 1/4. Введіть ім'я та прізвище (2–120 символів)."


def ask_login() -> str:
    return ("Крок 2/4. Придумайте логін: 3–32 символи, латиниця, цифри, <code>_ . -</code>.")


def ask_password() -> str:
    return (
        "Крок 3/4. Придумайте пароль:\n"
        "• мінімум 10 символів;\n"
        "• хоча б одна літера та одна цифра;\n"
        "• не надсилайте пароль повторно — після введення повідомлення буде видалено."
    )


def ask_password_confirm() -> str:
    return "Крок 4/4. Повторіть пароль."


def ask_invite() -> str:
    return "Введіть код запрошення для рев'юера."


def login_intro() -> str:
    return "<b>Вхід</b>\n\nВведіть логін."


def ask_password_login() -> str:
    return "Введіть пароль. Повідомлення буде видалено після перевірки."


def profile(user: User) -> str:
    return (
        "<b>Профіль</b>\n\n"
        f"Ім'я: {esc(user.full_name)}\n"
        f"Логін: <code>{esc(user.login)}</code>\n"
        f"Роль: {ROLE_LABELS.get(user.role, user.role)}\n"
        f"Зареєстровано: {fmt_dt(user.created_at)}\n"
        f"Останній вхід: {fmt_dt(user.last_login_at)}"
    )


def submission_card(number: int, sub: Submission, author_name: str = "") -> str:
    lines = [
        f"<b>Робота №{sub.id}</b> · версія {sub.version}",
        f"Статус: {STATUS_LABELS.get(sub.status, sub.status)}",
    ]
    if author_name:
        lines.append(f"Автор: {esc(author_name)}")
    lines += [
        f"Назва: <b>{esc(sub.title)}</b>",
        f"Мова: {esc(sub.language)}",
        f"Створено: {fmt_dt(sub.created_at)}",
        "",
        "<b>Опис:</b>",
        esc(sub.description),
        "",
    ]
    if sub.file_name:
        lines.append(f"📎 Файл: <code>{esc(sub.file_name)}</code> ({_kb(sub.file_size)})")
    if sub.code_text:
        lines.append("📝 Фрагмент коду:")
        lines.append(code_block(sub.code_text))
    return "\n".join(lines)


def review_history_item(review: Review, sub: Submission | None) -> str:
    title = esc(sub.title) if sub else "—"
    return (
        f"№{review.submission_id} · {DECISION_LABELS.get(review.decision, review.decision)} · "
        f"{fmt_dt(review.created_at)}\n"
        f"<i>{title}</i>\n"
        f"Причина: {esc(review.reason[:200])}"
    )


def decision_message(decision: str, reason: str, action_items: str) -> str:
    head = {
        "approved": "✅ <b>Роботу схвалено</b>",
        "changes_requested": "🔁 <b>Роботу повернуто на переробку</b>",
        "rejected": "⛔ <b>Роботу відхилено</b>",
    }[decision]
    parts = [head, "", f"<b>Причина:</b> {esc(reason)}"]
    if action_items:
        parts += ["", f"<b>Що переробити:</b> {esc(action_items)}"]
    return "\n".join(parts)


def _kb(size: int) -> str:
    if size < 1024:
        return f"{size} Б"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} КБ"
    return f"{size / (1024 * 1024):.2f} МБ"


def admin_users_list(users: list[User]) -> str:
    rows = ["<b>Користувачі</b>", ""]
    for u in users:
        flags = " 🚫" if u.is_blocked else ""
        rows.append(
            f"<code>{u.id:>3}</code> {esc(u.full_name)[:30]} · {esc(u.login)} · "
            f"{ROLE_LABELS.get(u.role, u.role)}{flags}"
        )
    rows.append("")
    rows.append("Натисніть на користувача, щоб змінити роль або блокування.")
    return "\n".join(rows)


def admin_stats(data: dict[str, int]) -> str:
    return (
        "<b>Статистика</b>\n\n"
        f"Користувачів: {data['users']} (розробників: {data['developers']}, "
        f"рев'юерів: {data['reviewers']})\n\n"
        f"На розгляді: {data['pending']}\n"
        f"Схвалено: {data['approved']}\n"
        f"На переробці: {data['changes']}\n"
        f"Відхилено: {data['rejected']}"
    )
