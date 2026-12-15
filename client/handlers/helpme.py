from .util.states import Help
from aiogram import Router, F
from aiogram.fsm.context import FSMContext
from aiogram.filters import Command
from aiogram.types import Message
import aiogram.utils.formatting as fmt

router = Router()

@router.message(Command("help"))
@router.message(Command("helpme"))
@router.message(Command("commands"))
@router.message(Help.overview, ~F.text.startswith("/"))
async def command(message: Message, state: FSMContext) -> None:
    await state.set_state(Help.overview)
    await message.answer(**fmt.as_list(
        fmt.Bold("Список команд:"),
        fmt.as_key_value("/start", "Проверить статус регистрации"),
        fmt.as_key_value("/help", "Вывести это сообщение"),
        fmt.as_key_value("/tasks", "Вывести список задач"),
        fmt.as_key_value("/projects", "Вывести список проектов"),
        fmt.as_key_value("/employees", "Вывести список сотрудников"),
        fmt.as_key_value(fmt.Text("/task ", fmt.Code("ID задачи")), "Получить информацию о задаче"),
        fmt.as_key_value(fmt.Text("/project ", fmt.Code("ID проекта")), "Получить информацию о проекте"),
        fmt.as_key_value(fmt.Text("/employee ", fmt.Code("ID сотрудника")), "Получить информацию о сотруднике"),
        fmt.as_key_value("/newtask", "Начать создание новой задачи")
    ).as_kwargs())
