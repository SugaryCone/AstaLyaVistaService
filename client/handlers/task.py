from . import api

from aiogram import Dispatcher
from aiogram.filters import Command
from aiogram.types import Message, InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder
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

def format_info(task: dict) -> str:
    try:
        project_name = api.get_search_project(task["project_id"])["name"]
    except api.APIError:
        project_name = "<i>Без названия</i>"
    
    try:
        employee_name = f"<a href=\"https://t.me/{task["assignee_id"]}\">{api.get_search_employee(task["assignee_id"])["name"]}</a>"
    except api.APIError:
        employee_name = "<i>Не установлен</i>"

    return (f"<b>Задача:</b> {task["id"]} ({task["number"]})\n"
            f"<b>Статус:</b> {TASK_STATUS[task["status"]]}\n"
            f"<b>Тип:</b> {TASK_TYPE[task["type"]]}\n"
            f"<b>Проект:</b> {project_name}\n"
            f"<b>Исполнитель:</b> {employee_name}\n"
            "\n"
            f"<b>Описание:</b> {task["description"]}\n"
            "\n"
            f"<b>Открыта:</b> {"да" if task["is_open"] else "нет"}\n"
            f"<b>Просрочена:</b> {"да" if task["is_overdue"] else "нет"}\n"
            f"<b>Времени затрачено (мин):</b> {task["spent_minutes"]}\n"
            f"<b>Выполнить до:</b> {task["due_date"]}\n"
            "\n"
            f"<b>Связанные задачи: ({len(task["linked_task_ids"])})</b> \n")

@router.message(Command("task"))
async def cmd_task(message: Message) -> None:
    parts = message.text.split(" ")
    if len(parts) != 2:
        await message.answer("Использование: /task <code>номер задачи</code>")
        return
    try:
        task = api.get_task(parts[1])
        info = format_info(task)
        linked_tasks = get_tasks_keyboard(1, api.get_linked_tasks(task))
        await message.answer(text=info, reply_markup=None if len(task["linked_task_ids"]) == 0 else linked_tasks.as_markup())
    except api.APIError as exc:
        await message.answer(f"Увы и ах! {exc.status_code} \"{repr(exc)}\"")

async def register(dp: Dispatcher):
    dp.include_router(router)