"""Кабінет розробника: подання коду, список робіт, нові версії."""
from __future__ import annotations

import logging

from app import keyboards as kb
from app import services, texts
from app.dispatcher import Context
from app.handlers import states as st
from app.handlers.base import cb, cb_exact, doc_state, text_in_state, text_state
from app.security import code_block, esc
from app.storage import StorageError, delete_upload, save_upload
from app.telegram import TelegramError

log = logging.getLogger(__name__)


async def _guard(ctx: Context) -> bool:
    if ctx.user and ctx.user.role in ("developer", "admin"):
        return True
    await ctx.answer("Ця дія доступна лише розробнику.", alert=True)
    return False


async def new_submission(ctx: Context) -> None:
    if not await _guard(ctx):
        return
    ctx.clear_state()
    ctx.set_state(st.SUB_TITLE)
    await ctx.edit("➕ <b>Нова робота</b>\n\nКрок 1/4. Введіть коротку назву роботи "
                   "(5–120 символів).", kb.cancel())
    await ctx.answer()


async def step_title(ctx: Context) -> None:
    title = ctx.text.strip()
    limit = ctx.settings.max_title_chars
    if len(title) < 5 or len(title) > limit:
        await ctx.reply(f"Назва має містити 5–{limit} символів.")
        return
    ctx.update_data(title=title)
    ctx.set_state(st.SUB_DESC)
    await ctx.reply("Крок 2/4. Опишіть, <b>навіщо потрібен цей код</b>: яку задачу вирішує, "
                    "де використовується, що перевірити рев'юеру (мінімум 20 символів).",
                    kb.cancel())


async def step_description(ctx: Context) -> None:
    description = ctx.text.strip()
    if len(description) < 20:
        await ctx.reply("Опис занадто короткий: мінімум 20 символів.")
        return
    if len(description) > ctx.settings.max_description_chars:
        await ctx.reply(f"Опис задовгий: максимум {ctx.settings.max_description_chars} символів.")
        return
    ctx.update_data(description=description)
    ctx.set_state(st.SUB_LANG)
    await ctx.reply("Крок 3/4. Оберіть мову програмування:", kb.languages())


async def step_language(ctx: Context) -> None:
    language = ctx.callback_data.split(":", 1)[1]
    ctx.update_data(language=language)
    ctx.set_state(st.SUB_KIND)
    await ctx.edit("Крок 4/4. Надішліть файл із кодом або вставте фрагмент текстом.",
                   kb.code_input())
    await ctx.answer()


async def choose_file(ctx: Context) -> None:
    ctx.set_state(st.SUB_FILE)
    await ctx.edit(f"📎 Надішліть файл із кодом (до {ctx.settings.max_file_mb} МБ).\n"
                   "Дозволені розширення: .py, .js, .ts, .java, .cs, .cpp, .go, .sql тощо.",
                   kb.cancel())
    await ctx.answer()


async def choose_text(ctx: Context) -> None:
    ctx.set_state(st.SUB_TEXT)
    await ctx.edit(f"📝 Вставте фрагмент коду одним повідомленням "
                   f"(до {ctx.settings.max_text_chars} символів).", kb.cancel())
    await ctx.answer()


async def receive_file(ctx: Context) -> None:
    document = ctx.document or {}
    try:
        data = await ctx.api.download(document["file_id"], ctx.settings.max_file_mb * 1024 * 1024)
        stored = save_upload(data, document.get("file_name") or "code.txt", ctx.settings)
    except TelegramError as exc:
        await ctx.reply(f"❌ Не вдалося отримати файл: {exc.description}")
        return
    except StorageError as exc:
        await ctx.reply(f"❌ {exc}")
        return

    ctx.update_data(file_path=str(stored.path), file_name=stored.original_name,
                    file_size=stored.size, code_text=None)
    ctx.set_state(st.SUB_PREVIEW)
    await show_preview(ctx)


async def receive_text(ctx: Context) -> None:
    code = ctx.text
    if len(code) < 10:
        await ctx.reply("Фрагмент занадто короткий. Додайте більше коду.")
        return
    if len(code) > ctx.settings.max_text_chars:
        await ctx.reply(f"Фрагмент задовгий: максимум {ctx.settings.max_text_chars} символів.")
        return
    ctx.update_data(code_text=code, file_path=None, file_name=None, file_size=0)
    ctx.set_state(st.SUB_PREVIEW)
    await show_preview(ctx)


async def show_preview(ctx: Context) -> None:
    data = ctx.data()
    lines = [
        "🔎 <b>Перевірте дані перед відправленням</b>",
        "",
        f"Назва: <b>{esc(data.get('title', ''))}</b>",
        f"Мова: {esc(data.get('language', ''))}",
        "",
        "<b>Опис:</b>",
        esc(data.get("description", "")),
        "",
    ]
    if data.get("file_name"):
        lines.append(f"📎 Файл: <code>{esc(data['file_name'])}</code>")
    if data.get("code_text"):
        lines.append("📝 Фрагмент коду:")
        lines.append(code_block(data["code_text"]))
    await ctx.reply("\n".join(lines), kb.submission_confirm())


async def confirm_submission(ctx: Context) -> None:
    if not await _guard(ctx):
        return
    if ctx.state != st.SUB_PREVIEW:
        await ctx.answer("Сесія подання застаріла. Почніть заново.", alert=True)
        return
    data = ctx.data()
    parent = None
    if data.get("parent_id"):
        candidate = await services.get_submission(ctx.db, int(data["parent_id"]))
        if candidate and candidate.author_id == ctx.user.id:
            parent = candidate

    try:
        submission = await services.create_submission(
            ctx.db,
            author=ctx.user,
            title=data.get("title", ""),
            description=data.get("description", ""),
            language=data.get("language", ""),
            code_text=data.get("code_text"),
            file_name=data.get("file_name"),
            file_path=data.get("file_path"),
            file_size=int(data.get("file_size", 0)),
            settings=ctx.settings,
            parent=parent,
        )
    except services.ServiceError as exc:
        await ctx.reply(f"❌ {exc}", kb.back_to_menu())
        await ctx.answer()
        return

    ctx.clear_state()
    await ctx.edit(f"✅ Роботу №{submission.id} надіслано на рев'ю.\n"
                   f"Версія: {submission.version}. Статус: "
                   f"{texts.STATUS_LABELS['pending']}.", kb.back_to_menu())
    await ctx.answer("Надіслано")


async def cancel_submission(ctx: Context) -> None:
    data = ctx.data()
    delete_upload(data.get("file_path"))
    ctx.clear_state()
    await ctx.edit("Подання скасовано.", kb.back_to_menu())
    await ctx.answer()


async def list_submissions(ctx: Context) -> None:
    if not await _guard(ctx):
        return
    items = await services.author_submissions(ctx.db, ctx.user.id)
    if not items:
        await ctx.edit("У вас ще немає робіт. Натисніть «Нова робота», щоб подати код.",
                       kb.back_to_menu())
        await ctx.answer()
        return

    rows: list[list[dict]] = []
    lines = ["<b>Мої роботи</b>", ""]
    for item in items[:10]:
        lines.append(f"№{item.id} · {texts.STATUS_LABELS.get(item.status, item.status)} · "
                     f"v{item.version} · {texts.fmt_dt(item.created_at)}\n<i>{esc(item.title)}</i>")
        rows.append([{"text": f"№{item.id} · {item.title[:30]}",
                      "callback_data": f"dev:view:{item.id}"}])
    rows.append([{"text": "⬅️ До меню", "callback_data": "menu"}])
    await ctx.edit("\n".join(lines), {"inline_keyboard": rows})
    await ctx.answer()


async def view_submission(ctx: Context) -> None:
    if not await _guard(ctx):
        return
    submission_id = int(ctx.callback_data.rsplit(":", 1)[-1])
    item = await services.get_submission(ctx.db, submission_id)
    if not item or item.author_id != ctx.user.id:
        await ctx.answer("Роботу не знайдено.", alert=True)
        return
    text = texts.submission_card(item.id, item)
    reviews = await services.reviews_for(ctx.db, item.id)
    if reviews:
        last = reviews[-1]
        text += "\n\n" + texts.decision_message(last.decision, last.reason, last.action_items)
    can_resubmit = item.status in ("changes_requested", "rejected")
    await ctx.edit(text, kb.my_submission_actions(item.id, can_resubmit))
    await ctx.answer()


async def retry_submission(ctx: Context) -> None:
    if not await _guard(ctx):
        return
    submission_id = int(ctx.callback_data.rsplit(":", 1)[-1])
    item = await services.get_submission(ctx.db, submission_id)
    if not item or item.author_id != ctx.user.id:
        await ctx.answer("Роботу не знайдено.", alert=True)
        return
    ctx.clear_state()
    ctx.update_data(parent_id=item.id, title=item.title, description=item.description,
                    language=item.language)
    ctx.set_state(st.SUB_KIND)
    await ctx.edit(f"🔁 Нова версія роботи №{item.id}.\n"
                   "Надішліть оновлений файл або вставте виправлений фрагмент коду.",
                   kb.code_input())
    await ctx.answer()


HANDLERS = [
    (cb_exact("dev:new"), new_submission),
    (cb_exact("dev:list"), list_submissions),
    (cb("dev:view:"), view_submission),
    (cb("dev:retry:"), retry_submission),
    (text_state(st.SUB_TITLE), step_title),
    (text_state(st.SUB_DESC), step_description),
    (cb("lang:"), step_language),
    (cb_exact("sub:file"), choose_file),
    (cb_exact("sub:text"), choose_text),
    (doc_state(st.SUB_FILE), receive_file),
    (text_in_state(st.SUB_FILE), lambda ctx: ctx.reply(
        "Очікую файл із кодом як документ. Натисніть «Скасувати», щоб вийти.")),
    (text_state(st.SUB_TEXT), receive_text),
    (cb_exact("sub:confirm"), confirm_submission),
    (cb_exact("sub:cancel"), cancel_submission),
]
