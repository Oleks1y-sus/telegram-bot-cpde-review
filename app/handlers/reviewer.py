"""Кабінет рев'юера: черга, картка роботи, рішення з причиною та правками."""
from __future__ import annotations

import logging

from app import keyboards as kb
from app import services, texts
from app.dispatcher import Context
from app.handlers import states as st
from app.handlers.base import cb, cb_exact, text_state

log = logging.getLogger(__name__)

DECISIONS = {"ok": "approved", "fix": "changes_requested", "no": "rejected"}


async def _guard(ctx: Context) -> bool:
    if ctx.user and ctx.user.role in ("reviewer", "admin"):
        return True
    await ctx.answer("Ця дія доступна лише рев'юеру.", alert=True)
    return False


async def show_queue(ctx: Context) -> None:
    if not await _guard(ctx):
        return
    items = await services.queue(ctx.db)
    if not items:
        await ctx.edit("🧾 Черга порожня — усі роботи опрацьовано.", kb.back_to_menu())
        await ctx.answer()
        return
    rows: list[list[dict]] = []
    lines = [f"<b>Черга рев'ю</b> (на розгляді: {len(items)})", ""]
    for item in items[:10]:
        lines.append(f"№{item.id} · {texts.fmt_dt(item.created_at)}\n<i>{texts.esc(item.title)}</i>")
        rows.append([{"text": f"№{item.id} · {item.title[:32]}",
                      "callback_data": f"rev:card:{item.id}"}])
    rows.append([{"text": "⬅️ До меню", "callback_data": "menu"}])
    await ctx.edit("\n".join(lines), {"inline_keyboard": rows})
    await ctx.answer()


async def show_card(ctx: Context) -> None:
    if not await _guard(ctx):
        return
    submission_id = int(ctx.callback_data.rsplit(":", 1)[-1])
    view = await services.submission_with_author(ctx.db, submission_id)
    if not view:
        await ctx.answer("Роботу не знайдено.", alert=True)
        return
    text = texts.submission_card(view.submission.id, view.submission, view.author_name)
    if view.submission.status != "pending":
        text += f"\n\n<i>Статус: {texts.STATUS_LABELS.get(view.submission.status)}</i>"
    await ctx.edit(text, kb.review_actions(view.submission.id))
    await ctx.answer()


async def start_decision(ctx: Context) -> None:
    if not await _guard(ctx):
        return
    _, kind, raw_id = ctx.callback_data.split(":")
    submission_id = int(raw_id)
    item = await services.get_submission(ctx.db, submission_id)
    if not item or item.status != "pending":
        await ctx.answer("Робота вже опрацьована.", alert=True)
        return
    ctx.clear_state()
    ctx.update_data(submission_id=submission_id, decision=DECISIONS[kind])
    ctx.set_state(st.REV_REASON)

    if kind == "ok":
        await ctx.reply(f"✅ Схвалення роботи №{submission_id}.\n"
                        "Додайте короткий коментар для автора або натисніть «Пропустити».",
                        kb.skip_comment())
    else:
        title = "🔁 Повернення на переробку" if kind == "fix" else "⛔ Відхилення"
        await ctx.reply(f"{title} роботи №{submission_id}.\n"
                        "Вкажіть <b>причину</b> рішення (мінімум 10 символів).",
                        kb.cancel(f"rev:card:{submission_id}"))
    await ctx.answer()


async def step_reason(ctx: Context) -> None:
    reason = ctx.text.strip()
    if len(reason) < 10:
        await ctx.reply("Причина занадто коротка: мінімум 10 символів.")
        return
    if len(reason) > 1_000:
        await ctx.reply("Причина задовга: максимум 1000 символів.")
        return
    ctx.update_data(reason=reason)
    if ctx.data().get("decision") == "approved":
        await finish_decision(ctx, action_items="")
        return
    ctx.set_state(st.REV_ACTIONS)
    await ctx.reply("Тепер опишіть, <b>що саме переробити</b> (мінімум 10 символів): "
                    "конкретні правки, на які має звернути увагу автор.",
                    kb.cancel(f"rev:card:{ctx.data().get('submission_id')}"))


async def skip_reason(ctx: Context) -> None:
    if ctx.data().get("decision") != "approved":
        await ctx.answer("Пропустити можна лише для схвалення.", alert=True)
        return
    ctx.update_data(reason="Схвалено без зауважень.")
    await finish_decision(ctx, action_items="")
    await ctx.answer("Схвалено")


async def step_actions(ctx: Context) -> None:
    items = ctx.text.strip()
    if len(items) < 10:
        await ctx.reply("Опишіть правки детальніше (мінімум 10 символів).")
        return
    if len(items) > 1_000:
        await ctx.reply("Задовго: максимум 1000 символів.")
        return
    await finish_decision(ctx, action_items=items)


async def finish_decision(ctx: Context, action_items: str) -> None:
    data = ctx.data()
    submission_id = int(data.get("submission_id", 0))
    decision = data.get("decision", "")
    reason = data.get("reason", "")

    try:
        submission = await services.decide(
            ctx.db,
            submission_id=submission_id,
            reviewer=ctx.user,
            decision=decision,
            reason=reason,
            action_items=action_items,
        )
        author = await services.get_user_by_id(ctx.db, submission.author_id)
    except services.ServiceError as exc:
        ctx.clear_state()
        await ctx.reply(f"❌ {exc}", kb.back_to_menu())
        return

    ctx.clear_state()
    await ctx.reply(texts.decision_message(decision, reason, action_items), kb.back_to_menu())
    if author:
        await ctx.send_to(
            author.telegram_id,
            f"<b>Рішення щодо роботи №{submission_id}</b>\n\n"
            + texts.decision_message(decision, reason, action_items),
        )


async def show_history(ctx: Context) -> None:
    if not await _guard(ctx):
        return
    reviews = await services.reviewer_history(ctx.db, ctx.user.id)
    if not reviews:
        await ctx.edit("Ви ще не ухвалювали рішень.", kb.back_to_menu())
        await ctx.answer()
        return
    lines = ["<b>Останні рішення</b>", ""]
    for review in reviews[:10]:
        item = await services.get_submission(ctx.db, review.submission_id)
        lines.append(texts.review_history_item(review, item))
        lines.append("")
    await ctx.edit("\n".join(lines), kb.back_to_menu())
    await ctx.answer()


HANDLERS = [
    (cb_exact("rev:queue"), show_queue),
    (cb("rev:card:"), show_card),
    (cb("rev:ok:"), start_decision),
    (cb("rev:fix:"), start_decision),
    (cb("rev:no:"), start_decision),
    (cb_exact("rev:skip"), skip_reason),
    (text_state(st.REV_REASON), step_reason),
    (text_state(st.REV_ACTIONS), step_actions),
    (cb_exact("rev:history"), show_history),
]
