from .util.pager import Pager
from .util.states import Task

import api
import aiohttp

from aiogram import html, Bot, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from aiogram.fsm.context import FSMContext
from aiogram.utils.keyboard import InlineKeyboardBuilder
import aiogram.utils.formatting as fmt

from loguru import logger

TASK_TYPE = {
    "task": "Задача",
    "bug": "Ошибка",
    "requirement": "Требование",
}

TASK_STATUS = {
    "registered": "Зарегистрирован",
    "in_progress": "В реализации",
    "in_review": "На проверке",
    "rework": "На исправлении ошибок",
    "closed": "Закрыт",
}

router = Router()
pager = Pager(context_prefix="task", router=router, context_state=Task.overview)

async def format_info(task: dict, bot: Bot) -> fmt.Text:
    try:
        project = await api.get_search_project(task["project_id"])
        project_name = project["name"]
    except aiohttp.ClientResponseError:
        project_name = html.italic("Без названия")
    
    try:
        # employee = await api.get_search_employee(task["assignee_id"])
        # name = employee["first_name"] + " " + employee["last_name"]
        # telegram_username = (await bot.get_chat(employee["telegram_id"])).username
        # employee_name = html.link(name, f"https://t.me/{telegram_username}") if telegram_username is not None else name + html.italic("(без username)")
        employee_name = (await api.get_search_employee(task["assignee_id"]))["name"]

    except aiohttp.ClientResponseError:
        employee_name = html.italic("Не установлен")

    return fmt.as_list(
        fmt.as_key_value("Задача", task["id"]),
        fmt.as_key_value("Статус", TASK_STATUS[task["status"]]),
        fmt.as_key_value("Тип", TASK_TYPE[task["type"]]),
        fmt.as_key_value("Проект", project_name),
        fmt.as_key_value("Исполнитель", employee_name),
        fmt.as_key_value("Описание", task["description"]),
        fmt.as_key_value("Открыта", "да" if task["is_open"] else "нет"),
        fmt.as_key_value("Просрочена", "да" if task["is_overdue"] else "нет"),
        fmt.as_key_value("Времени затрачено (мин)", task["spent_minutes"]),
        fmt.as_key_value("Выполнить до", task["due_date"]),
        fmt.as_key_value("Связанных задач", len(task["linked_task_ids"]))
    )

async def direct(message: Message, state: FSMContext, bot: Bot, task_id: str) -> None:
    await state.set_state(Task.overview)
    try:
        task = await api.get_task(task_id)
        info = await format_info(task, bot)
        await message.answer(**info.as_kwargs())
    except aiohttp.ClientResponseError:
        await message.answer("Задача не найдена")

@router.callback_query(Task.overview)
async def nondirect(callback: CallbackQuery, callback_data: Pager.ControlCallback, state: FSMContext, bot: Bot) -> None:
    try:
        task = await api.get_task(callback_data.entry_id)
        info = await format_info(task, bot)
        await callback.message.edit_text(**info.as_kwargs())
    except aiohttp.ClientResponseError:
        await callback.message.edit_text("Задача больше не существует")

@router.message(Command("task"))
async def command(message: Message, state: FSMContext, bot: Bot) -> None:
    await state.set_state(Task.overview)
    parts = message.text.split(" ")
    if len(parts) != 2:
        await message.answer("Использование: /task <code>номер задачи</code>")
        return
    await direct(message, state, bot, parts[1])
