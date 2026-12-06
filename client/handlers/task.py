from .util.pager import Pager
from .util.states import Task

import api
import aiohttp
import asyncio

from aiogram import html, Bot, Router, F, Dispatcher
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message, Update
from aiogram.fsm.context import FSMContext
from aiogram.utils.keyboard import InlineKeyboardBuilder, InlineKeyboardButton, InlineKeyboardMarkup
import aiogram.utils.formatting as fmt
from typing import Any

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

async def _update(task_id: str, bot: Bot, builder: InlineKeyboardBuilder) -> (fmt.Text, InlineKeyboardBuilder | None):
    try:
        task = await api.get_task(task_id)
        info = await format_info(task, bot)
        linked_tasks_content = []
        for linked_task_id in task["linked_task_ids"]:
            linked_task = await api.get_task(linked_task_id)
            linked_tasks_content.append(Pager.Entry(id=linked_task["id"], content=linked_task["description"]))
        if len(linked_tasks_content) > 0:
            pager.render(builder, linked_tasks_content)
        answer = info.as_kwargs()
        answer["reply_markup"] = builder.as_markup()
        return answer
    except aiohttp.ClientResponseError:
        return {"text": "Задача не найдена или больше не существует"}

async def _as_message(message: Message, state: FSMContext, bot: Bot, task_id: str) -> None:
    data = await state.get_data()
    entry_stack = data["entry_stack"]
    entry_stack.append(task_id)
    await state.update_data(entry_stack=entry_stack)
    kwargs = await _update(task_id, bot, InlineKeyboardBuilder())
    await message.answer(**kwargs)

@router.callback_query(Task.overview, F.data == "task:back")
async def _callback_back(
    callback: CallbackQuery, state: FSMContext,
    dispatcher: Dispatcher, bot: Bot, event_update: Update
) -> None:
    data = await state.get_data()
    entry_stack = data["entry_stack"]
    entry_stack.pop()
    state_stack = data["state_stack"]
    logger.info(f"(_callback_back) state_stack: {state_stack}")
    previous_state = state_stack.pop()
    await state.update_data(entry_stack=entry_stack, state_stack=state_stack)
    await state.set_state(previous_state)
    if previous_state == Task.overview:
        await _as_callback(callback, state, bot)
    else:
        asyncio.create_task(dispatcher.feed_update(bot=bot, update=event_update))

@router.callback_query(Task.overview, Pager.ControlCallback.filter(
    (F.context_prefix == "task") & (F.action == Pager.Action.select)))
async def _callback_entry(callback: CallbackQuery, callback_data: Pager.ControlCallback, state: FSMContext, bot: Bot) -> None:
    logger.info("Here!")
    data = await state.get_data()
    entry_stack = data["entry_stack"]
    entry_stack.append(callback_data.entry_id)
    state_stack = data["state_stack"]
    state_stack.append(Task.overview)
    logger.info(f"(_callback_entry) state_stack: {state_stack}")
    await state.update_data(entry_stack=entry_stack, state_stack=state_stack)
    await state.set_state(Task.overview)
    await _as_callback(callback, state, bot)

@router.callback_query(Task.overview)
async def _as_callback(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    data = await state.get_data()
    entry_stack = data["entry_stack"]
    if len(entry_stack) == 0:
        await callback.message.edit_text("Этот контекст больше недоступен")
        return
    task_id = entry_stack[-1]
    builder = InlineKeyboardBuilder()
    if len(data["state_stack"]) > 0:
        builder.button(text="Назад", callback_data="task:back")
    kwargs = await _update(task_id, bot, builder)
    await callback.message.edit_text(**kwargs)

# FIXME: it's literally the same as `_as_callback`
@router.message(Task.overview, ~F.text.startswith("/"))
async def _as_restore(message: Message, state: FSMContext, bot: Bot) -> None:
    entry_stack = (await state.get_data())["entry_stack"]
    if len(entry_stack) == 0:
        await callback.message.edit_text("Этот контекст больше недоступен")
        return
    task_id = entry_stack[-1]
    builder = InlineKeyboardBuilder()
    builder.button(text="Назад", callback_data="task:back")
    kwargs = await _update(task_id, bot, builder)
    await message.answer(**kwargs)

@router.message(Command("task"))
async def command(message: Message, state: FSMContext, bot: Bot) -> None:
    await state.set_state(Task.overview)
    parts = message.text.split(" ")
    if len(parts) != 2:
        await message.answer("Использование: /task <code>номер задачи</code>")
        return
    await _as_message(message, state, bot, parts[1])
