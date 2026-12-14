import asyncio
from typing import Any
import aiogram
from aiogram import Router, F, Bot, Dispatcher
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, Update
from aiogram.utils.keyboard import InlineKeyboardBuilder

import api
from .util.pager import Pager
from .util.states import Tasks, Task

router = Router()
pager = Pager(context_prefix="tasks", router=router, context_state=Tasks.overview)

async def _overview() -> dict[str, Any]:
    tasks = await api.get_tasks()
    content = [
        Pager.Entry(id=task.id, content=f"[{task.id}] {task.description}")
        for task in tasks
    ]
    markup = None
    if content:
        builder = InlineKeyboardBuilder()
        pager.render(builder, content)
        markup = builder.as_markup()
    return {"text": f"Всего задач: {len(tasks)}", "reply_markup": markup}

@router.message(Command("tasks"))
@router.message(Tasks.overview, F.text, ~F.text.startswith("/"))
async def command(message: Message, state: FSMContext) -> None:
    await state.set_state(Tasks.overview)
    kwargs = await _overview()
    await message.answer(**kwargs)

@router.callback_query(
    Tasks.overview,
    Pager.ControlCallback.filter((F.context_prefix == "tasks") & (F.action == Pager.Action.select)),
)
async def _callback_entry(
    callback: CallbackQuery,
    callback_data: Pager.ControlCallback,
    state: FSMContext,
    dispatcher: Dispatcher,
    bot: Bot,
    event_update: Update,
) -> None:
    data = await state.get_data()
    state_stack = [*data.get("state_stack", []), Tasks.overview]
    await state.update_data(entry_stack=[callback_data.entry_id], state_stack=state_stack)
    await state.set_state(Task.overview)
    asyncio.create_task(dispatcher.feed_update(bot=bot, update=event_update))

@router.callback_query(Tasks.overview)
async def _callback_contextual(callback: CallbackQuery) -> None:
    kwargs = await _overview()
    try:
        await callback.message.edit_text(**kwargs)
    except aiogram.exceptions.TelegramAPIError:
        pass
    finally:
        await callback.answer()
