from aiogram import Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

router = Router()

@router.message(Command("help"))
async def command(message: Message) -> None:
    await message.answer("Добро пожаловать! Добро пожаловать в Сити 17!")