"""
Если прилетает команда, то состояние сбрасывается.
Так обеспечивается приоритет выполнения команд над фильтрацией по текущему состоянию.
"""

from typing import Callable, Dict, Any, Awaitable
from aiogram import BaseMiddleware
from aiogram.types import Message
from aiogram.fsm.context import FSMContext
from loguru import logger

class CommandPriorityMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[Message, Dict[str, Any]], Awaitable[Any]],
        event: Message,
        data: Dict[str, Any]
    ) -> Any:
        if event.text and event.text.startswith("/"):
            state: FSMContext | None = data.get("state")
            if state:
                await state.set_state(None)
                # does not matter if `state` was reset, `raw_state` is still set
                data["raw_state"] = None
        return await handler(event, data)
