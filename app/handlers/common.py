"""Загальні екрани: старт, меню, довідка, профіль, вихід."""
from __future__ import annotations

from app import keyboards as kb
from app import services, texts
from app.dispatcher import Context
from app.handlers.base import cb_exact, cmd


async def show_menu(ctx: Context) -> None:
    markup = kb.main_menu(bool(ctx.user), ctx.user.role if ctx.user else None)
    text = texts.start_user(ctx.user) if ctx.user else texts.start_guest()
    if ctx.is_callback:
        await ctx.edit(text, markup)
        await ctx.answer()
    else:
        await ctx.reply(text, markup)


async def on_start(ctx: Context) -> None:
    ctx.clear_state()
    await show_menu(ctx)


async def on_menu(ctx: Context) -> None:
    ctx.clear_state()
    await show_menu(ctx)


async def on_help(ctx: Context) -> None:
    markup = kb.back_to_menu()
    text = texts.help_text(ctx.settings)
    if ctx.is_callback:
        await ctx.edit(text, markup)
        await ctx.answer()
    else:
        await ctx.reply(text, markup)


async def on_profile(ctx: Context) -> None:
    if not ctx.user:
        await ctx.answer("Спочатку увійдіть.", alert=True)
        return
    await ctx.edit(texts.profile(ctx.user), kb.back_to_menu())
    await ctx.answer()


async def on_whoami(ctx: Context) -> None:
    await ctx.reply(texts.profile(ctx.user) if ctx.user else "Ви не авторизовані.")


async def on_logout(ctx: Context) -> None:
    ctx.clear_state()
    if ctx.user:
        await services.logout_user(ctx.db, ctx.user)
    await ctx.edit("Ви вийшли із системи.", kb.main_menu(False))
    await ctx.answer()


async def on_unknown_callback(ctx: Context) -> None:
    await ctx.answer("Кнопка застаріла. Відкрийте меню /menu.", alert=True)


async def on_unknown_text(ctx: Context) -> None:
    await ctx.reply("Не зрозумів. Скористайтеся меню /menu.")


HANDLERS = [
    (cmd("start"), on_start),
    (cmd("menu"), on_menu),
    (cmd("help"), on_help),
    (cmd("whoami"), on_whoami),
    (cb_exact("menu"), on_menu),
    (cb_exact("help"), on_help),
    (cb_exact("profile"), on_profile),
    (cb_exact("auth:logout"), on_logout),
    (cb_exact("auth:back"), on_menu),
]
