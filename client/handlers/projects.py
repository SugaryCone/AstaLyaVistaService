import aiohttp
import aiogram
import api

from .util.pager import Pager
from .util.states import Projects
import asyncio

from aiogram import Router, F, Bot, Dispatcher
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message, Update
from aiogram.utils.keyboard import InlineKeyboardBuilder, InlineKeyboardButton
from typing import Any

from loguru import logger

router = Router()
pager = Pager(context_prefix="projects", router=router, context_state=Projects.overview)

async def _overview() -> dict[str, Any]:
    projects = await api.get_projects()
    content = []
    for project in projects:
        id = project["id"]
        code = project["code"]
        name = project["name"]
        content.append(Pager.Entry(id=id, content=f"[{id}] [{code}] {name}"))
    builder = InlineKeyboardBuilder()
    builder.button(text="Создать проект", callback_data="projects:new")
    if len(projects) != 0:
        pager.render(builder, content)
    return {"text": f"Всего проектов: {len(projects)}", "reply_markup": builder.as_markup()}

@router.callback_query(Projects.overview, F.data == "projects:new")
async def _callback_projects_new(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(Projects.new)
    await callback.message.edit_text(text="Введите название нового проекта", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Отмена", callback_data="projects:cancel")
    ]]))
    await callback.answer()

@router.callback_query(StateFilter(Projects.new, Projects.new_code), F.data == "projects:cancel")
async def _callback_projects_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(Projects.overview)
    await _callback_contextual(callback)

@router.callback_query(Projects.overview)
async def _callback_contextual(callback: CallbackQuery) -> None:
    kwargs = await _overview()
    try:
        await callback.message.edit_text(**kwargs)
    except aiogram.exceptions.TelegramAPIError:
        pass
    finally:
        await callback.answer()

@router.message(Projects.new, ~F.text.startswith("/"))
async def _message_projects_new(message: Message, state: FSMContext) -> None:
    await state.set_state(Projects.new_code)
    await state.update_data(new_project_name=message.text)
    await message.answer(
        text=f"Проект будет называться \"{message.text}\". Теперь введите уникальный код проекта",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="Отмена", callback_data="projects:cancel")
        ]])
    )

@router.message(Projects.new_code, ~F.text.startswith("/"))
async def _message_projects_new_code(message: Message, state: FSMContext) -> None:
    name = (await state.get_data())["new_project_name"]
    code = message.text
    try:
        id = await api.new_project(code, name)
        await message.answer(text=f"Проект №{id} успешно создан")
        await command(message, state)
    except aiohttp.ClientResponseError as err:
        if err.code == 409:
            await message.answer("Такой код уже существует. Введите уникальный код проекта")
        else:
            state.set_state(Projects.overview)
            await message.answer("Неизвестная ошибка при создании проекта")
            await command(message, state)

@router.message(Command("projects"))
@router.message(Projects.overview, ~F.text.startswith("/"))
async def command(message: Message, state: FSMContext) -> None:
    await state.set_state(Projects.overview)
    kwargs = await _overview()
    await message.answer(**kwargs)

# @router.callback_query(Projects.select, Pager.ControlCallback.filter(
#     (F.context_prefix == "tasks") & (F.action == Pager.Action.select)))
# async def _callback_entry(
#     callback: CallbackQuery, callback_data: Pager.ControlCallback, state: FSMContext,
#     dispatcher: Dispatcher, bot: Bot, event_update: Update
# ) -> None:
#     data = await state.get_data()
#     entry_stack = data["entry_stack"]
#     entry_stack = [callback_data.entry_id]
#     state_stack = data["state_stack"]
#     state_stack.append(Tasks.overview)
#     await state.update_data(entry_stack=entry_stack, state_stack=state_stack)
#     await state.set_state(Task.overview)
#     asyncio.create_task(dispatcher.feed_update(bot=bot, update=event_update))