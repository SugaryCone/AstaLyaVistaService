import api
import aiogram

from .util.pager import Pager
from .util.states import Tasks, Task
import asyncio

from aiogram import Router, F, Bot, Dispatcher
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message, Update
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.dispatcher.event.bases import SkipHandler

from loguru import logger

router = Router()
pager = Pager(context_prefix="tasks", router=router, context_state=Tasks.overview)

async def _update() -> tuple[str, InlineKeyboardMarkup | None]:
    tasks = await api.get_tasks()
    content = []
    for task in tasks:
        id = task["id"]
        description = task["description"]
        content.append(Pager.Entry(id=id, content=f"[{id}] {description}"))
    markup = None
    if len(tasks) != 0:
        builder = InlineKeyboardBuilder()
        pager.render(builder, content)
        markup = builder.as_markup()
    return (f"Всего задач: {len(tasks)}", markup)

@router.message(Command("tasks"))
@router.message(Tasks.overview, ~F.message.startswith("/"))
async def command(message: Message, state: FSMContext) -> None:
    await state.set_state(Tasks.overview)
    text, markup = await _update()
    await message.answer(text, reply_markup=markup)

@router.callback_query(Tasks.overview, Pager.ControlCallback.filter(F.action == Pager.Action.select))
async def _callback_entry(callback: CallbackQuery, callback_data: Pager.ControlCallback, dispatcher: Dispatcher, state: FSMContext, bot: Bot, event_update: Update) -> None:
    await state.set_state(Task.overview)
    asyncio.create_task(dispatcher.feed_update(bot=bot, update=event_update, callback_data=callback_data))

@router.callback_query(Tasks.overview)
async def _callback_contextual(callback: CallbackQuery, state: FSMContext) -> None:
    text, markup = await _update()
    try:
        await callback.message.edit_text(text, reply_markup=markup)
    except aiogram.exceptions.TelegramAPIError:
        pass
    finally:
        await callback.answer()
