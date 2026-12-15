"""Матування: функції-предикати для маршрутизації оновлень."""
from __future__ import annotations

from app.dispatcher import Context


def _command(ctx: Context) -> str:
    if ctx.is_callback or not ctx.text.startswith("/"):
        return ""
    return ctx.text.split()[0].split("@")[0].lower()


def cmd(name: str):
    def matcher(ctx: Context) -> bool:
        return _command(ctx) == f"/{name}"
    return matcher


def any_command():
    def matcher(ctx: Context) -> bool:
        return bool(_command(ctx))
    return matcher


def text_state(state: str):
    def matcher(ctx: Context) -> bool:
        return (not ctx.is_callback and ctx.state == state and bool(ctx.text)
                and not ctx.text.startswith("/"))
    return matcher


def doc_state(state: str):
    def matcher(ctx: Context) -> bool:
        return not ctx.is_callback and ctx.state == state and ctx.document is not None
    return matcher


def text_in_state(state: str):
    """Будь-яке текстове повідомлення у стані (для підказок про файл)."""
    def matcher(ctx: Context) -> bool:
        return not ctx.is_callback and ctx.state == state and bool(ctx.text)
    return matcher


def cb(prefix: str):
    def matcher(ctx: Context) -> bool:
        return ctx.is_callback and ctx.callback_data.startswith(prefix)
    return matcher


def cb_exact(value: str):
    def matcher(ctx: Context) -> bool:
        return ctx.is_callback and ctx.callback_data == value
    return matcher


def any_callback():
    def matcher(ctx: Context) -> bool:
        return ctx.is_callback
    return matcher


def any_text():
    def matcher(ctx: Context) -> bool:
        return not ctx.is_callback and bool(ctx.text) and not ctx.text.startswith("/")
    return matcher
