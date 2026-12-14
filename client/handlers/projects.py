import asyncio
from typing import Any
import aiogram
from aiogram import Router, F, Bot, Dispatcher
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message, Update
from aiogram.utils.keyboard import InlineKeyboardBuilder, InlineKeyboardButton
from pydantic import ValidationError

import api
from .util.pager import Pager
from .util.states import Project, Projects

router = Router()
pager = Pager(context_prefix="projects", router=router, context_state=Projects.overview)

def _cancel_markup() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Отмена", callback_data="projects:cancel")
    ]])

async def _overview() -> dict[str, Any]:
    projects = await api.get_projects()
    content = [
        Pager.Entry(id=project.id, content=f"[{project.id}] [{project.code}] {project.name}")
        for project in projects
    ]
    builder = InlineKeyboardBuilder()
    builder.button(text="Создать проект", callback_data="projects:new")
    if len(projects) != 0:
        pager.render(builder, content)
    return {"text": f"Всего проектов: {len(projects)}", "reply_markup": builder.as_markup()}

@router.callback_query(Projects.overview, F.data == "projects:new")
async def _callback_projects_new(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(Projects.new)
    await callback.message.edit_text(
        text="Введите название нового проекта",
        reply_markup=_cancel_markup(),
    )
    await callback.answer()

@router.callback_query(StateFilter(Projects.new, Projects.new_code), F.data == "projects:cancel")
async def _callback_projects_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(Projects.overview)
    await _callback_contextual(callback)


@router.callback_query(
    Projects.overview,
    Pager.ControlCallback.filter((F.context_prefix == "projects") & (F.action == Pager.Action.select)),
)
async def _callback_entry(
    callback: CallbackQuery,
    callback_data: Pager.ControlCallback,
    state: FSMContext,
    dispatcher: Dispatcher,
    bot: Bot,
    event_update: Update,
) -> None:
    data = await state.get_data()
    state_stack = [*data.get("state_stack", []), Projects.overview]
    await state.update_data(entry_stack=[callback_data.entry_id], state_stack=state_stack)
    await state.set_state(Project.overview)
    asyncio.create_task(dispatcher.feed_update(bot=bot, update=event_update))


@router.callback_query(Projects.overview)
async def _callback_contextual(callback: CallbackQuery) -> None:
    kwargs = await _overview()
    try:
        await callback.message.edit_text(**kwargs)
    except aiogram.exceptions.TelegramAPIError:
        pass
    finally:
        await callback.answer()

@router.message(Projects.new, F.text, ~F.text.startswith("/"))
async def _message_projects_new(message: Message, state: FSMContext) -> None:
    await state.set_state(Projects.new_code)
    await state.update_data(new_project_name=message.text)
    await message.answer(
        text=f"Проект будет называться \"{message.text}\". Теперь введите уникальный код проекта",
        reply_markup=_cancel_markup(),
    )

@router.message(Projects.new_code, F.text, ~F.text.startswith("/"))
async def _message_projects_new_code(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    try:
        payload = api.ProjectCreate(code=message.text, name=data["new_project_name"])
    except ValidationError:
        await message.answer(
            text="Некорректные данные (код до 32 символов, название до 255). Введите код проекта заново",
            reply_markup=_cancel_markup(),
        )
        return

    try:
        created = await api.new_project(payload)
        await message.answer(text=f"Проект №{created.id} успешно создан")
        await command(message, state)
    except api.DBAPIException as e:
        if e.status_code == 409:
            await message.answer(
                text="Такой код уже существует. Введите уникальный код проекта",
                reply_markup=_cancel_markup(),
            )
        elif e.status_code == 422:
            await state.set_state(Projects.overview)
            await message.answer("Ошибка валидации данных на сервере")
            await command(message, state)
        else:
            await state.set_state(Projects.overview)
            await message.answer("Неизвестная ошибка при создании проекта")
            await command(message, state)

@router.message(Command("projects"))
@router.message(Projects.overview, F.text, ~F.text.startswith("/"))
async def command(message: Message, state: FSMContext) -> None:
    await state.set_state(Projects.overview)
    kwargs = await _overview()
    await message.answer(**kwargs)
