import api
from .util.states import Start
from . import helpme

from aiogram import Router, F
from aiogram.filters import CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

router = Router()


@router.message(Start.name, ~F.text.startswith("/"))
async def _process_name(message: Message, state: FSMContext) -> None:
    await state.update_data(register_name=message.text)
    await state.set_state(Start.surname)
    await message.answer("Введите вашу фамилию")


@router.message(Start.surname, ~F.text.startswith("/"))
async def _process_surname(message: Message, state: FSMContext) -> None:
    first_name = (await state.get_data())["register_name"]
    employee = await api.new_employee(api.EmployeeCreate(
        telegram_user_id=message.from_user.id,
        first_name=first_name,
        last_name=message.text
    ))
    await message.answer(f"Вы сотрудник №{employee.id}: {employee.last_name} {first_name}.")
    await helpme.command(message, state)


@router.message(CommandStart())
@router.message(Start.welcome)
@router.message(StateFilter(Start.name, Start.surname), F.text.startswith("/"))
async def command(message: Message, state: FSMContext) -> None:
    is_registered = await api.get_employee_telegram_registered(message.from_user.id)
    if not is_registered:
        await state.set_state(Start.name)
        await message.answer("Вы должны быть зарегистрированы для использования этого сервиса. Введите ваше имя")
        return
    await message.answer("Вы уже зарегистрированы.")
    await helpme.command(message, state)
