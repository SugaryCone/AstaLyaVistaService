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
from .util.states import Employees, Employee

router = Router()
pager = Pager(
    context_prefix="employees",
    router=router,
    context_state=(Employees.overview, Employees.select),
)


def _cancel_markup() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Отмена", callback_data="employees:cancel")
    ]])


async def _overview(select_mode: bool = False) -> dict[str, Any]:
    employees = await api.get_employees()
    content = [
        Pager.Entry(id=emp.id, content=f"[{emp.id}] {emp.last_name} {emp.first_name}")
        for emp in employees
    ]
    builder = InlineKeyboardBuilder()
    if select_mode:
        builder.button(text="Назад", callback_data="employees:select_back")
        header = f"Выберите сотрудника (всего: {len(employees)}):"
    else:
        builder.button(text="Создать сотрудника", callback_data="employees:new")
        header = f"Всего сотрудников: {len(employees)}"

    if content:
        pager.render(builder, content)

    return {"text": header, "reply_markup": builder.as_markup()}


@router.callback_query(Employees.overview, F.data == "employees:new")
async def _callback_employees_new(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(Employees.new)
    await callback.message.edit_text(
        text="Введите имя нового сотрудника",
        reply_markup=_cancel_markup(),
    )
    await callback.answer()


@router.callback_query(
    StateFilter(Employees.new, Employees.new_last_name, Employees.new_telegram_id),
    F.data == "employees:cancel",
)
async def _callback_employees_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(Employees.overview)
    await _callback_contextual(callback, state)


@router.callback_query(Employees.select, F.data == "employees:select_back")
async def _callback_select_back(
    callback: CallbackQuery,
    state: FSMContext,
    dispatcher: Dispatcher,
    bot: Bot,
    event_update: Update,
) -> None:
    data = await state.get_data()
    state_stack: list[str] = list(data.get("state_stack", []))
    previous_state = state_stack.pop() if state_stack else None

    await state.update_data(state_stack=state_stack)
    await state.set_state(previous_state)
    asyncio.create_task(dispatcher.feed_update(bot=bot, update=event_update))


@router.callback_query(
    Employees.select,
    Pager.ControlCallback.filter((F.context_prefix == "employees") & (F.action == Pager.Action.select)),
)
async def _callback_select_entry(
    callback: CallbackQuery,
    callback_data: Pager.ControlCallback,
    state: FSMContext,
    dispatcher: Dispatcher,
    bot: Bot,
    event_update: Update,
) -> None:
    data = await state.get_data()
    state_stack: list[str] = list(data.get("state_stack", []))
    entry_stack: list[str] = [*data.get("entry_stack", []), callback_data.entry_id]
    previous_state = state_stack.pop() if state_stack else None

    await state.update_data(entry_stack=entry_stack, state_stack=state_stack)
    await state.set_state(previous_state)
    asyncio.create_task(dispatcher.feed_update(bot=bot, update=event_update))


@router.callback_query(
    Employees.overview,
    Pager.ControlCallback.filter((F.context_prefix == "employees") & (F.action == Pager.Action.select)),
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
    state_stack = [*data.get("state_stack", []), Employees.overview]
    await state.update_data(entry_stack=[callback_data.entry_id], state_stack=state_stack)
    await state.set_state(Employee.overview)
    asyncio.create_task(dispatcher.feed_update(bot=bot, update=event_update))


@router.callback_query(StateFilter(Employees.overview, Employees.select))
async def _callback_contextual(callback: CallbackQuery, state: FSMContext) -> None:
    current_state = await state.get_state()
    kwargs = await _overview(select_mode=(current_state == Employees.select))
    try:
        await callback.message.edit_text(**kwargs)
    except aiogram.exceptions.TelegramAPIError:
        pass
    finally:
        await callback.answer()


@router.message(Employees.new, F.text, ~F.text.startswith("/"))
async def _message_employees_new(message: Message, state: FSMContext) -> None:
    await state.set_state(Employees.new_last_name)
    await state.update_data(new_employee_first_name=message.text)
    await message.answer(
        text=f"Имя: \"{message.text}\". Теперь введите фамилию сотрудника",
        reply_markup=_cancel_markup(),
    )


@router.message(Employees.new_last_name, F.text, ~F.text.startswith("/"))
async def _message_employees_new_last_name(message: Message, state: FSMContext) -> None:
    await state.set_state(Employees.new_telegram_id)
    await state.update_data(new_employee_last_name=message.text)
    await message.answer(
        text=f"Фамилия: \"{message.text}\". Теперь введите числовой Telegram ID сотрудника",
        reply_markup=_cancel_markup(),
    )


@router.message(Employees.new_telegram_id, F.text, ~F.text.startswith("/"))
async def _message_employees_new_telegram_id(message: Message, state: FSMContext) -> None:
    if not message.text.isdigit():
        await message.answer(
            text="Telegram ID должен быть положительным целым числом. Попробуйте ещё раз",
            reply_markup=_cancel_markup(),
        )
        return

    data = await state.get_data()
    try:
        payload = api.EmployeeCreate(
            first_name=data["new_employee_first_name"],
            last_name=data["new_employee_last_name"],
            telegram_user_id=int(message.text),
        )
    except ValidationError:
        await state.set_state(Employees.overview)
        await message.answer("Некорректные данные сотрудника (превышена длина или неверный формат)")
        await command(message, state)
        return

    try:
        created = await api.new_employee(payload)
        await message.answer(text=f"Сотрудник №{created.id} успешно создан")
        await command(message, state)
    except api.DBAPIException as e:
        if e.status_code == 409:
            await message.answer(
                text="Этот Telegram ID уже занят. Введите другой Telegram ID",
                reply_markup=_cancel_markup(),
            )
        elif e.status_code == 422:
            await state.set_state(Employees.overview)
            await message.answer("Ошибка валидации данных на сервере")
            await command(message, state)
        else:
            await state.set_state(Employees.overview)
            await message.answer("Неизвестная ошибка при создании сотрудника")
            await command(message, state)


@router.message(Command("employees"))
@router.message(Employees.overview, F.text, ~F.text.startswith("/"))
async def command(message: Message, state: FSMContext) -> None:
    await state.set_state(Employees.overview)
    kwargs = await _overview()
    await message.answer(**kwargs)


@router.message(Employees.select, F.text, ~F.text.startswith("/"))
async def _message_select_restore(message: Message) -> None:
    kwargs = await _overview(select_mode=True)
    await message.answer(**kwargs)
