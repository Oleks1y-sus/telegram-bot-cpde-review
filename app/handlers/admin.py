"""Адміністрування: статистика, користувачі, блокування, ролі."""
from __future__ import annotations

from app import keyboards as kb
from app import services, texts
from app.dispatcher import Context
from app.handlers.base import cb, cb_exact


async def _guard(ctx: Context) -> bool:
    if ctx.user and ctx.user.role == "admin":
        return True
    await ctx.answer("Доступ лише для адміністратора.", alert=True)
    return False


async def open_menu(ctx: Context) -> None:
    if not await _guard(ctx):
        return
    await ctx.edit("⚙️ <b>Адміністрування</b>", kb.admin_menu())
    await ctx.answer()


async def show_stats(ctx: Context) -> None:
    if not await _guard(ctx):
        return
    data = await services.stats(ctx.db)
    await ctx.edit(texts.admin_stats(data), kb.admin_menu())
    await ctx.answer()


async def list_users(ctx: Context) -> None:
    if not await _guard(ctx):
        return
    users = await services.list_users(ctx.db)
    rows = [[{"text": f"#{u.id} {u.login}", "callback_data": f"adm:user:{u.id}"}]
            for u in users[:20]]
    rows.append([{"text": "⬅️ Назад", "callback_data": "adm:menu"}])
    await ctx.edit(texts.admin_users_list(users), {"inline_keyboard": rows})
    await ctx.answer()


async def show_user(ctx: Context, user_id: int | None = None) -> None:
    if not await _guard(ctx):
        return
    if user_id is None:
        user_id = int(ctx.callback_data.rsplit(":", 1)[-1])
    target = await services.get_user_by_id(ctx.db, user_id)
    if not target:
        await ctx.answer("Користувача не знайдено.", alert=True)
        return
    text = (
        f"<b>Користувач #{target.id}</b>\n\n"
        f"Ім'я: {texts.esc(target.full_name)}\n"
        f"Логін: <code>{texts.esc(target.login)}</code>\n"
        f"Роль: {texts.ROLE_LABELS.get(target.role, target.role)}\n"
        f"Telegram ID: <code>{target.telegram_id}</code>\n"
        f"Стан: {'заблокований' if target.is_blocked else 'активний'}\n"
        f"Створено: {texts.fmt_dt(target.created_at)}"
    )
    await ctx.edit(text, kb.user_actions(target.id, target.is_blocked, target.id == ctx.user.id))
    await ctx.answer()


async def toggle_block(ctx: Context) -> None:
    if not await _guard(ctx):
        return
    _, _, raw_id, raw_flag = ctx.callback_data.split(":")
    target_id = int(raw_id)
    blocked = raw_flag.lower() == "true"
    try:
        await services.set_blocked(ctx.db, ctx.user, target_id, blocked)
    except services.ServiceError as exc:
        await ctx.answer(str(exc), alert=True)
        return
    await ctx.answer("Заблоковано" if blocked else "Розблоковано")
    await show_user(ctx, target_id)


async def change_role(ctx: Context) -> None:
    if not await _guard(ctx):
        return
    _, _, raw_id, role = ctx.callback_data.split(":")
    try:
        await services.set_role(ctx.db, ctx.user, int(raw_id), role)
    except services.ServiceError as exc:
        await ctx.answer(str(exc), alert=True)
        return
    await ctx.answer("Роль змінено")
    await show_user(ctx, int(raw_id))


HANDLERS = [
    (cb_exact("adm:menu"), open_menu),
    (cb_exact("adm:stats"), show_stats),
    (cb_exact("adm:users"), list_users),
    (cb("adm:user:"), show_user),
    (cb("adm:block:"), toggle_block),
    (cb("adm:role:"), change_role),
]
