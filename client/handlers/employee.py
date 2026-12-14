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
from api import DBAPIException, EmployeeRead
from .util.states import Employee

router = Router()

async def format_employee_link(employee: EmployeeRead, bot: Bot) -> fmt.TextLink | str:
    full_name = f"{employee.first_name} {employee.last_name}"
    try:
        chat = await bot.get_chat(employee.telegram_user_id)
        if chat.username:
            return fmt.TextLink(full_name, url=f"https://t.me/{chat.username}")
    except aiogram.exceptions.TelegramAPIError:
        pass
    return full_name

async def format_info(employee: EmployeeRead, bot: Bot) -> fmt.Text:
    name_node = await format_employee_link(employee, bot)
    return fmt.as_list(
        fmt.as_key_value("Номер", employee.id),
        fmt.as_key_value("Сотрудник", name_node),
        fmt.as_key_value("Имя", employee.first_name),
        fmt.as_key_value("Фамилия", employee.last_name),
        fmt.as_key_value("Telegram ID", employee.telegram_user_id),
    )

async def _build_employee_view(state: FSMContext, bot: Bot) -> dict[str, Any]:
    data = await state.get_data()
    entry_stack: list[str] = data.get("entry_stack", [])
    state_stack: list[str] = data.get("state_stack", [])

    if not entry_stack:
        return {"text": "Этот контекст больше недоступен"}

    employee_id = entry_stack[-1]
    builder = InlineKeyboardBuilder()
    if state_stack:
        builder.button(text="Назад", callback_data="employee:back")
    markup = builder.as_markup() if state_stack else None

    try:
        employee = await api.get_search_employee(employee_id)
        kwargs = (await format_info(employee, bot)).as_kwargs()
        kwargs["reply_markup"] = markup
        return kwargs
    except DBAPIException as e:
        if e.status_code == 404:
            return {
                "text": "Сотрудник не найден или больше не существует",
                "reply_markup": markup,
            }
        return {
            "text": "Сервис базы данных временно недоступен",
            "reply_markup": markup,
        }

@router.callback_query(Employee.overview, F.data == "employee:back")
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

    if previous_state == Employee.overview:
        await _as_callback(callback, state, bot)
    else:
        asyncio.create_task(dispatcher.feed_update(bot=bot, update=event_update))

@router.callback_query(Employee.overview)
async def _as_callback(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    kwargs = await _build_employee_view(state, bot)
    try:
        await callback.message.edit_text(**kwargs)
    except aiogram.exceptions.TelegramAPIError:
        pass
    finally:
        await callback.answer()

@router.message(Employee.overview, F.text, ~F.text.startswith("/"))
async def _as_restore(message: Message, state: FSMContext, bot: Bot) -> None:
    kwargs = await _build_employee_view(state, bot)
    await message.answer(**kwargs)

@router.message(Command("employee"))
async def command(message: Message, state: FSMContext, bot: Bot) -> None:
    parts = (message.text or "").split()
    if len(parts) != 2:
        await message.answer("Использование: /employee <code>номер сотрудника</code>")
        return

    await state.set_state(Employee.overview)
    await state.update_data(entry_stack=[parts[1]], state_stack=[])
    kwargs = await _build_employee_view(state, bot)
    await message.answer(**kwargs)
