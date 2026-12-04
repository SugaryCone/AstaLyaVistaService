from .states import Start
from . import hhelp

from aiogram import Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from loguru import logger

router = Router()

async def _is_registered() -> bool:
    # FIXME:
    return True

@router.message(Start.name)
async def _process_name(message: Message, state: FSMContext) -> None:
    await state.update_data(register_name=message.text)
    await state.set_state(Start.surname)
    await message.answer("Введите вашу фамилию")

@router.message(Start.surname)
async def _process_surname(message: Message, state: FSMContext) -> None:
    name = (await state.get_data())["register_name"]
    await state.clear()
    surname = message.text
    # TODO: actally register the user
    logger.info(f"New user was registered: {message.from_user.id} as {surname} {name} @{message.from_user.username}")
    await message.answer(f"Вы зарегистрированы: {surname} {name}.")
    await hhelp.command(message)

@router.message(CommandStart())
async def command(message: Message, state: FSMContext) -> None:
    is_registered = await _is_registered()
    if not is_registered:
        await message.answer("Вы должны быть зарегистрированы для использования этого сервиса.")
        await state.set_state(Start.name)
        await message.answer("Введите ваше имя")
        return
    await message.answer("Вы уже зарегистрированы.")
