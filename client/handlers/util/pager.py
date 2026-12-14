from __future__ import annotations

from .userscope import UserScopeBase
from .ctxfilter import ContextFilter
from . import states

from enum import Enum
from typing import TypedDict
import asyncio

from aiogram.utils.keyboard import InlineKeyboardBuilder, InlineKeyboardButton
from aiogram.filters import StateFilter
from aiogram.filters.callback_data import CallbackData
from aiogram import F, Router
from aiogram.fsm.state import State
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.types import CallbackQuery, Message, Update
from dataclasses import dataclass

from loguru import logger

class Pager(UserScopeBase):
    page_current: int
    entries_per_page: int
    characters_per_entry: int

    @dataclass
    class Entry():
        id: str
        content: str

    class Action(str, Enum):
        page_next = "page_next"
        page_previous = "page_previous"
        goto = "goto"
        select = "select"

    class ControlCallback(CallbackData, prefix="pager"):
        context_prefix: str
        action: Action
        entry_id: str | None = None
    
    @staticmethod
    def _page_clamp(page: int, num_pages: int) -> int:
        return min(max(1, page), num_pages)

    async def _callback_pagination(self, callback: CallbackQuery, callback_data: Pager.ControlCallback) -> None:
        if callback_data.action == Pager.Action.page_next:
            self.page_current = self.page_current + 1
        elif callback_data.action == Pager.Action.page_previous:
            self.page_current = self.page_current - 1
        raise SkipHandler
    
    async def _callback_goto(self, callback: CallbackQuery, state: FSMContext) -> None:
        state_stack = (await state.get_data())["state_stack"]
        previous_state = await state.get_state()
        state_stack.append(previous_state)
        await state.update_data(state_stack=state_stack)
        await state.set_state(states.Pager.goto)
        await callback.message.edit_text(text="Введите номер страницы")

    async def _callback_goto_page(self, message: Message, state: FSMContext, bot: Bot, dispatcher: Dispatcher, event_update: Update) -> None:
        logger.info(f"_callback_goto_page from {self._instance_key}")
        try:
            page = int(message.text)
        except Exception:
            await message.answer(text="Номер. Страницы.")
            return
        self.page_current = page
        state_stack = (await state.get_data())["state_stack"]
        previous_state = state_stack.pop()
        await state.update_data(state_stack=state_stack)
        await state.set_state(previous_state)
        asyncio.create_task(dispatcher.feed_update(bot=bot, update=event_update))
        
    def __init__(
        self,
        context_prefix: str,
        router: Router,
        context_state: State | tuple[State, ...],
        page_current: int = 1,
        entries_per_page: int = 10,
        characters_per_entry: int = 50,
    ):
        super().__init__(instance_key=context_prefix)
        self.page_current = page_current
        self.entries_per_page = entries_per_page
        self.characters_per_entry = characters_per_entry

        target_states = context_state if isinstance(context_state, tuple) else (context_state,)

        router.callback_query.register(
            self._callback_pagination,
            Pager.ControlCallback.filter((F.context_prefix == self._instance_key) & (F.action == Pager.Action.page_next)),
            StateFilter(*target_states),
        )
        router.callback_query.register(
            self._callback_pagination,
            Pager.ControlCallback.filter((F.context_prefix == self._instance_key) & (F.action == Pager.Action.page_previous)),
            StateFilter(*target_states),
        )
        router.callback_query.register(
            self._callback_goto,
            Pager.ControlCallback.filter((F.context_prefix == self._instance_key) & (F.action == Pager.Action.goto)),
            StateFilter(*target_states),
        )
        router.message.register(
            self._callback_goto_page,
            ~F.text.startswith("/"),
            StateFilter(states.Pager.goto),
            ContextFilter(*target_states),
        )


    def render(self, builder: InlineKeyboardBuilder, content: list[Entry]) -> InlineKeyboardBuilder:
        num_pages = (len(content) + self.entries_per_page - 1) // self.entries_per_page
        self.page_current = self._page_clamp(self.page_current, num_pages)
        row_controls = [
            InlineKeyboardButton(text="<",
                callback_data=Pager.ControlCallback(context_prefix=self._instance_key, action=Pager.Action.page_previous).pack()
            ),
            InlineKeyboardButton(text=f"{self.page_current}/{num_pages}",
                callback_data=Pager.ControlCallback(context_prefix=self._instance_key, action=Pager.Action.goto).pack()
            ),
            InlineKeyboardButton(text=">",
                callback_data=Pager.ControlCallback(context_prefix=self._instance_key, action=Pager.Action.page_next).pack()
            )
        ]

        builder.row(*row_controls)
        i_begin = (self.page_current - 1) * self.entries_per_page
        i_end = i_begin + self.entries_per_page
        for entry in content[i_begin:i_end]:
            content = entry.content
            if len(content) > self.characters_per_entry:
                content = content[:self.characters_per_entry] + "…"
            builder.row(InlineKeyboardButton(text=content,
                callback_data=Pager.ControlCallback(context_prefix=self._instance_key, action=Pager.Action.select, entry_id=entry.id).pack()
            ))
        builder.row(*row_controls)

        return builder
