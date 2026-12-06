import api
import aiogram

from .util.pager import Pager
from .util.states import Tasks

from aiogram import Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

router = Router()
pager = Pager(context_prefix="tasks", router=router, state=Tasks.overview)

async def _update() -> tuple[str, InlineKeyboardMarkup | None]:
    tasks = await api.get_tasks()
    content = []
    for task in tasks:
        content.append(Pager.Entry(id=task["id"], content=task["description"]))
    markup = None
    if len(tasks) != 0:
        builder = InlineKeyboardBuilder()
        pager.render(builder, content)
        markup = builder.as_markup()
    return (f"Всего задач: {len(tasks)}", markup)

@router.message(Command("tasks"))
@router.message(Tasks.overview)
async def command(message: Message, state: FSMContext) -> None:
    await state.set_state(Tasks.overview)
    text, markup = await _update()
    await message.answer(text, reply_markup=markup)

@router.callback_query(Tasks.overview)
async def _callback_contextual(callback: CallbackQuery, state: FSMContext) -> None:
    text, markup = await _update()
    try:
        await callback.message.edit_text(text, reply_markup=markup)
    except aiogram.exceptions.TelegramAPIError:
        pass
    finally:
        await callback.answer()