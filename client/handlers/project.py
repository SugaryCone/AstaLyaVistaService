import asyncio
from typing import Any
import aiogram
from aiogram import Router, F, Bot, Dispatcher
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message, Update
from aiogram.fsm.context import FSMContext
from aiogram.utils.keyboard import InlineKeyboardBuilder
import aiogram.utils.formatting as fmt

import api
from api import DBAPIException, Project as ProjectModel
from .util.states import Project

router = Router()

def format_info(project: ProjectModel) -> fmt.Text:
    return fmt.as_list(
        fmt.as_key_value("Номер", project.id),
        fmt.as_key_value("Код", project.code),
        fmt.as_key_value("Название", project.name),
    )

async def _build_project_view(state: FSMContext) -> dict[str, Any]:
    data = await state.get_data()
    entry_stack: list[str] = data.get("entry_stack", [])
    state_stack: list[str] = data.get("state_stack", [])

    if not entry_stack:
        return {"text": "Этот контекст больше недоступен"}

    project_id = entry_stack[-1]
    builder = InlineKeyboardBuilder()
    if state_stack:
        builder.button(text="Назад", callback_data="project:back")
    markup = builder.as_markup() if state_stack else None

    try:
        project = await api.get_search_project(project_id)
        kwargs = format_info(project).as_kwargs()
        kwargs["reply_markup"] = markup
        return kwargs
    except DBAPIException as e:
        if e.status_code == 404:
            return {
                "text": "Проект не найден или больше не существует",
                "reply_markup": markup,
            }
        return {
            "text": "Сервис базы данных временно недоступен",
            "reply_markup": markup,
        }

@router.callback_query(Project.overview, F.data == "project:back")
async def _callback_back(
    callback: CallbackQuery,
    state: FSMContext,
    dispatcher: Dispatcher,
    bot: Bot,
    event_update: Update,
) -> None:
    data = await state.get_data()
    entry_stack: list[str] = list(data.get("entry_stack", []))
    state_stack: list[str] = list(data.get("state_stack", []))

    if entry_stack:
        entry_stack.pop()
    previous_state = state_stack.pop() if state_stack else None

    await state.update_data(entry_stack=entry_stack, state_stack=state_stack)
    await state.set_state(previous_state)

    if previous_state == Project.overview:
        await _as_callback(callback, state)
    else:
        asyncio.create_task(dispatcher.feed_update(bot=bot, update=event_update))

@router.callback_query(Project.overview)
async def _as_callback(callback: CallbackQuery, state: FSMContext) -> None:
    kwargs = await _build_project_view(state)
    try:
        await callback.message.edit_text(**kwargs)
    except aiogram.exceptions.TelegramAPIError:
        pass
    finally:
        await callback.answer()

@router.message(Project.overview, F.text, ~F.text.startswith("/"))
async def _as_restore(message: Message, state: FSMContext) -> None:
    kwargs = await _build_project_view(state)
    await message.answer(**kwargs)

@router.message(Command("project"))
async def command(message: Message, state: FSMContext) -> None:
    parts = (message.text or "").split()
    if len(parts) != 2:
        await message.answer("Использование: /project <code>номер проекта</code>")
        return

    await state.set_state(Project.overview)
    await state.update_data(entry_stack=[parts[1]], state_stack=[])
    kwargs = await _build_project_view(state)
    await message.answer(**kwargs)
