import .api
import .pager
from .states import Tasks

from aiogram import Router
from aiogram.filters import Command
from aiogram.filters.callback_data import CallbackData
from aiogram.types import Message, CallbackQuery
# from aiogram.utils.keyboard import InlineKeyboardBuilder

from loguru import logger

router = Router()

@router.message(Command("tasks"))
async def command(message: Message, state: FSMContext) -> None:
    await state.set_state(Tasks.overview)
    await message.answer()

@router.callback_query(Tasks.overview, F.data.startswith(""))
async def _callback_filter(message: Message, state: FSMContext) -> None:

@router.callback_query(Tasks.overview, pager.ControlCallback.filter())
async def _callback_pager_pagination(message: Message, state: FSMContext) -> None:

@router.message(Tasks.overview)
async def _callback_pagination_back(message: Message, state: FSMContext) -> None:

async def update() -> dict:
    settings = context.get_settings()
    data = api.call(settings.my_set)
    return _markup(data)


def _markup() -> dict:
    
    text = "Всего X задач"
    markup.append(mar1.generate())
    markup.append(mar2.generate())
    return complete_message
