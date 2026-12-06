from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

router = Router()

@router.message(Command("help"))
@router.message(Command("helpme"))
@router.message(Command("commands"))
async def command(message: Message) -> None:
    await message.answer("Список команд:\n/start\n/help\n/tasks")
