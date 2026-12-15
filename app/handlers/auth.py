"""Реєстрація та вхід за логіном і паролем."""
from __future__ import annotations

import logging

from app import keyboards as kb
from app import services, texts
from app.dispatcher import Context
from app.handlers import states as st
from app.handlers.base import cb, cb_exact, text_state
from app.handlers.common import show_menu
from app.security import login_problem, password_problems

log = logging.getLogger(__name__)


async def register_intro(ctx: Context) -> None:
    if ctx.user:
        await ctx.answer("Ви вже авторизовані.", alert=True)
        return
    ctx.clear_state()
    await ctx.edit(texts.registration_intro(), kb.roles())
    await ctx.answer()


async def choose_role(ctx: Context) -> None:
    role = ctx.callback_data.rsplit(":", 1)[-1]
    if role not in ("developer", "reviewer"):
        await ctx.answer("Невідома роль.", alert=True)
        return
    ctx.clear_state()
    ctx.update_data(role=role)
    ctx.set_state(st.REG_NAME)
    await ctx.edit(texts.ask_full_name(), kb.cancel("auth:back"))
    await ctx.answer()


async def step_name(ctx: Context) -> None:
    value = ctx.text.strip()
    if len(value) < 3 or len(value) > 120:
        await ctx.reply("Ім'я має містити 3–120 символів. Спробуйте ще раз.")
        return
    ctx.update_data(full_name=value)
    ctx.set_state(st.REG_LOGIN)
    await ctx.reply(texts.ask_login(), kb.cancel("auth:back"))


async def step_login(ctx: Context) -> None:
    login = ctx.text.strip().lower()
    if problem := login_problem(login):
        await ctx.reply(problem + ". Спробуйте ще раз.")
        return
    if await services.get_user_by_login(ctx.db, login):
        await ctx.reply("Такий логін уже зайнятий. Оберіть інший.")
        return
    ctx.update_data(login=login)
    ctx.set_state(st.REG_PASSWORD)
    await ctx.reply(texts.ask_password(), kb.cancel("auth:back"))


async def step_password(ctx: Context) -> None:
    password = ctx.text.strip()
    problems = password_problems(password)
    await ctx.delete_trigger()
    if problems:
        await ctx.reply("Пароль ненадійний: " + "; ".join(problems) + ".\nСпробуйте ще раз.")
        return
    ctx.update_data(password=password)
    ctx.set_state(st.REG_CONFIRM)
    await ctx.reply(texts.ask_password_confirm(), kb.cancel("auth:back"))


async def step_confirm(ctx: Context) -> None:
    confirm = ctx.text.strip()
    await ctx.delete_trigger()
    data = ctx.data()
    if confirm != data.get("password"):
        await ctx.reply("Паролі не збігаються. Введіть пароль ще раз.")
        ctx.set_state(st.REG_PASSWORD)
        return
    if data.get("role") == "reviewer":
        ctx.set_state(st.REG_INVITE)
        await ctx.reply(texts.ask_invite(), kb.cancel("auth:back"))
        return
    await finish_registration(ctx, invite_code="")


async def step_invite(ctx: Context) -> None:
    code = ctx.text.strip()
    await ctx.delete_trigger()
    await finish_registration(ctx, invite_code=code)


async def finish_registration(ctx: Context, invite_code: str) -> None:
    data = ctx.data()
    try:
        user = await services.register_user(
            ctx.db,
            telegram_id=ctx.chat_id,
            full_name=data.get("full_name", ""),
            login=data.get("login", ""),
            password=data.get("password", ""),
            role=data.get("role", "developer"),
            invite_code=invite_code,
            settings=ctx.settings,
        )
    except services.ServiceError as exc:
        ctx.clear_state()
        await ctx.reply(f"❌ {exc}", kb.main_menu(False))
        return

    await services.issue_session(ctx.db, user, ctx.settings.session_ttl_hours)
    ctx.clear_state()
    ctx.user = user
    log.info("registered user id=%s role=%s", user.id, user.role)
    await ctx.reply("✅ Реєстрацію завершено, ви автоматично увійшли в систему.\n"
                    f"Логін: <code>{user.login}</code>", kb.main_menu(True, user.role))
    await show_menu(ctx)


async def login_intro(ctx: Context) -> None:
    if ctx.user:
        await ctx.answer("Ви вже авторизовані.", alert=True)
        return
    ctx.clear_state()
    ctx.set_state(st.LOGIN_LOGIN)
    await ctx.edit(texts.login_intro(), kb.cancel("auth:back"))
    await ctx.answer()


async def step_login_name(ctx: Context) -> None:
    login = ctx.text.strip().lower()
    if not login or len(login) > 32:
        await ctx.reply("Введіть логін (до 32 символів).")
        return
    ctx.update_data(login=login)
    ctx.set_state(st.LOGIN_PASSWORD)
    await ctx.reply(texts.ask_password_login(), kb.cancel("auth:back"))


async def step_login_password(ctx: Context) -> None:
    password = ctx.text.strip()
    await ctx.delete_trigger()
    data = ctx.data()
    try:
        user = await services.login_user(
            ctx.db,
            telegram_id=ctx.chat_id,
            login=data.get("login", ""),
            password=password,
            settings=ctx.settings,
        )
    except services.ServiceError as exc:
        ctx.clear_state()
        await ctx.reply(f"❌ {exc}")
        await ctx.reply("Увійдіть ще раз або зверніться до адміністратора.",
                        kb.main_menu(False))
        return

    await services.issue_session(ctx.db, user, ctx.settings.session_ttl_hours)
    ctx.clear_state()
    ctx.user = user
    await ctx.reply("✅ Вхід виконано.", kb.main_menu(True, user.role))
    await show_menu(ctx)


HANDLERS = [
    (cb_exact("auth:register"), register_intro),
    (cb_exact("auth:login"), login_intro),
    (cb("reg:role:"), choose_role),
    (text_state(st.REG_NAME), step_name),
    (text_state(st.REG_LOGIN), step_login),
    (text_state(st.REG_PASSWORD), step_password),
    (text_state(st.REG_CONFIRM), step_confirm),
    (text_state(st.REG_INVITE), step_invite),
    (text_state(st.LOGIN_LOGIN), step_login_name),
    (text_state(st.LOGIN_PASSWORD), step_login_password),
]
