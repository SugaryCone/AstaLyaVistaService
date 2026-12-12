from .util.states import Help
from aiogram import Router, F
from aiogram.fsm.context import FSMContext
from aiogram.filters import Command
from aiogram.types import Message

router = Router()

@router.message(Command("help"))
@router.message(Command("helpme"))
@router.message(Command("commands"))
@router.message(Help.overview, ~F.text.startswith("/"))
async def command(message: Message, state: FSMContext) -> None:
    await state.set_state(Help.overview)
    await message.answer("Список команд:\n/start\n/help\n/tasks")
