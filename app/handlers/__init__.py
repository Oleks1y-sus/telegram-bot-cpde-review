"""Збирання всіх обробників у правильному порядку."""
from __future__ import annotations

from app.dispatcher import Dispatcher
from app.handlers import admin, auth, common, developer, reviewer
from app.handlers.base import any_callback, any_text

ORDER = [
    common.HANDLERS,
    auth.HANDLERS,
    developer.HANDLERS,
    reviewer.HANDLERS,
    admin.HANDLERS,
]


def register_all(dispatcher: Dispatcher) -> None:
    for group in ORDER:
        dispatcher.include(group)
    dispatcher.add(any_callback(), common.on_unknown_callback)
    dispatcher.add(any_text(), common.on_unknown_text)
