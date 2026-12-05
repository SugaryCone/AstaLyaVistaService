from .util.pager import Pager
from .util.states import Help

from aiogram import Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

router = Router()
pager = Pager(context_prefix="help", router=router, state=Help.overview)

def _update(user_id: int, state: FSMContext) -> tuple[str, InlineKeyboardMarkup]:
    # imagine I made an API call...
    some_data = []
    for i in range(47):
        some_data.append(Pager.Entry(id=f"Entry{i + 1}", content=f"MyEntry{i + 1}"))

    builder = InlineKeyboardBuilder()
    pager.render(builder, some_data)
    return (f"Всего {len(some_data)} задач", builder.as_markup())

@router.message(Command("help"))
@router.message(Command("helpme"))
@router.message(Command("commands"))
@router.message(Help.overview)
async def command(message: Message, state: FSMContext) -> None:
    await state.set_state(Help.overview)
    text, markup = _update(message.from_user.id, state)
    await message.answer(text, reply_markup=markup)

@router.callback_query(Help.overview)
async def callback(callback: CallbackQuery, state: FSMContext) -> None:
    text, markup = _update(callback.from_user.id, state)
    try:
        await callback.message.edit_text(text, reply_markup=markup)
    except Exception:
        await callback.answer("Без изменений")
    await callback.answer()