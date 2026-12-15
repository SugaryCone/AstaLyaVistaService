import asyncio
from typing import Any
import aiogram
from aiogram import html, Bot, Router, F, Dispatcher
from aiogram.filters import Command, StateFilter
from aiogram.types import CallbackQuery, Message, Update
from aiogram.fsm.context import FSMContext
from aiogram.utils.keyboard import InlineKeyboardBuilder
import aiogram.utils.formatting as fmt

import api
from api import DBAPIException, TaskRead, TaskType, TaskStatus
from .employee import format_employee_link
from .util.pager import Pager
from .util.states import Task

TASK_TYPE_STR = {
    TaskType.task: "Задача",
    TaskType.bug: "Ошибка",
    TaskType.requirement: "Требование",
}

TASK_STATUS_STR = {
    TaskStatus.registered: "Зарегистрирован",
    TaskStatus.in_progress: "В реализации",
    TaskStatus.in_review: "На проверке",
    TaskStatus.rework: "На исправлении ошибок",
    TaskStatus.closed: "Закрыт",
}

router = Router()
pager = Pager(context_prefix="task", router=router, context_state=Task.overview)

async def format_info(task: TaskRead, bot: Bot) -> fmt.Text:
    try:
        project = await api.get_search_project(task.project_id)
        project_name: Any = project.name
    except DBAPIException as e:
        if e.status_code == 404:
            project_name = fmt.Italic("Без названия")
        else:
            raise

    if task.stage_id is None:
        stage_name: Any = fmt.Italic("Не указана")
    else:
        stages = await api.get_stages()
        matched_stage = next((s for s in stages if s.id == task.stage_id), None)
        stage_name = matched_stage.name if matched_stage else fmt.Italic("Не найдена")

    if task.assignee_id is None:
        employee_name: Any = fmt.Italic("Не установлен")
    else:
        try:
            employee = await api.get_search_employee(task.assignee_id)
            employee_name = await format_employee_link(employee, bot)
        except DBAPIException as e:
            if e.status_code == 404:
                employee_name = fmt.Italic("Не установлен")
            else:
                raise

    return fmt.as_list(
        fmt.as_key_value("Задача", f"{task.number} (ID: {task.id})"),
        fmt.as_key_value("Статус", TASK_STATUS_STR[task.status]),
        fmt.as_key_value("Тип", TASK_TYPE_STR[task.type]),
        fmt.as_key_value("Проект", project_name),
        fmt.as_key_value("Стадия", stage_name),
        fmt.as_key_value("Исполнитель", employee_name),
        fmt.as_key_value("Описание", task.description),
        fmt.as_key_value("Открыта", "да" if task.is_open else "нет"),
        fmt.as_key_value("Просрочена", "да" if task.is_overdue else "нет"),
        fmt.as_key_value("Времени затрачено (мин)", task.spent_minutes),
        fmt.as_key_value("Выполнить до", task.due_date or "не указано"),
        fmt.as_key_value("Связанных задач", len(task.linked_task_ids)),
    )

async def _build_task_view(state: FSMContext, bot: Bot) -> dict[str, Any]:
    data = await state.get_data()
    entry_stack: list[str] = data.get("entry_stack", [])
    state_stack: list[str] = data.get("state_stack", [])

    if not entry_stack:
        return {"text": "Этот контекст больше недоступен"}

    task_id = entry_stack[-1]
    builder = InlineKeyboardBuilder()
    if state_stack:
        builder.button(text="Назад", callback_data="task:back")
    builder.button(text="Изменить статус", callback_data="task:edit:status")
    builder.adjust(2)

    try:
        task = await api.get_task(task_id)
        info = await format_info(task, bot)

        if task.linked_task_ids:
            linked_content = []
            for lt_id in task.linked_task_ids:
                lt = await api.get_task(lt_id)
                linked_content.append(Pager.Entry(id=lt.id, content=f"[{lt.id}] {lt.description}"))
            pager.render(builder, linked_content)

        kwargs = info.as_kwargs()
        kwargs["reply_markup"] = builder.as_markup()
        return kwargs

    except DBAPIException as e:
        if e.status_code == 404:
            return {
                "text": "Задача не найдена или больше не существует",
                "reply_markup": builder.as_markup() if state_stack else None,
            }
        return {
            "text": "Сервис базы данных временно недоступен",
            "reply_markup": builder.as_markup() if state_stack else None,
        }

@router.callback_query(Task.overview, F.data == "task:back")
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

    if previous_state == Task.overview:
        await _as_callback(callback, state, bot)
    else:
        asyncio.create_task(dispatcher.feed_update(bot=bot, update=event_update))

@router.callback_query(
    Task.overview,
    Pager.ControlCallback.filter((F.context_prefix == "task") & (F.action == Pager.Action.select)),
)
async def _callback_entry(
    callback: CallbackQuery,
    callback_data: Pager.ControlCallback,
    state: FSMContext,
    bot: Bot,
) -> None:
    data = await state.get_data()
    entry_stack = [*data.get("entry_stack", []), callback_data.entry_id]
    state_stack = [*data.get("state_stack", []), Task.overview]
    await state.update_data(entry_stack=entry_stack, state_stack=state_stack)
    await state.set_state(Task.overview)
    await _as_callback(callback, state, bot)

@router.callback_query(Task.overview, F.data == "task:edit:status")
async def _callback_edit_status(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    if not data.get("entry_stack"):
        await callback.answer("Этот контекст больше недоступен", show_alert=True)
        return

    await state.set_state(Task.edit_status)
    builder = InlineKeyboardBuilder()
    for t_status, label in TASK_STATUS_STR.items():
        builder.button(text=label, callback_data=f"task:set_status:{t_status.value}")
    builder.button(text="Назад", callback_data="task:status_back")
    builder.adjust(1)

    await callback.message.edit_text("Выберите новый статус задачи:", reply_markup=builder.as_markup())
    await callback.answer()

@router.callback_query(Task.edit_status, F.data == "task:status_back")
async def _callback_status_back(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    await state.set_state(Task.overview)
    await _as_callback(callback, state, bot)

@router.callback_query(Task.edit_status, F.data.startswith("task:set_status:"))
async def _callback_set_status(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    data = await state.get_data()
    entry_stack: list[str] = data.get("entry_stack", [])
    if not entry_stack:
        await state.set_state(Task.overview)
        await callback.message.edit_text("Этот контекст больше недоступен")
        await callback.answer()
        return

    task_id = entry_stack[-1]
    new_status = TaskStatus(callback.data.split(":", 2)[2])

    try:
        await api.change_task_status(task_id, new_status)
    except DBAPIException as e:
        await callback.answer(f"Ошибка при смене статуса: {e.message}", show_alert=True)
        return

    await state.set_state(Task.overview)
    await _as_callback(callback, state, bot)

@router.callback_query(Task.overview)
async def _as_callback(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    kwargs = await _build_task_view(state, bot)
    try:
        await callback.message.edit_text(**kwargs)
    except aiogram.exceptions.TelegramAPIError:
        pass
    finally:
        await callback.answer()

@router.message(StateFilter(Task.overview, Task.edit_status), F.text, ~F.text.startswith("/"))
async def _as_restore(message: Message, state: FSMContext, bot: Bot) -> None:
    kwargs = await _build_task_view(state, bot)
    await message.answer(**kwargs)

@router.message(Command("task"))
async def command(message: Message, state: FSMContext, bot: Bot) -> None:
    parts = (message.text or "").split()
    if len(parts) != 2:
        await message.answer("Использование: /task <code>номер задачи</code>")
        return

    await state.set_state(Task.overview)
    await state.update_data(entry_stack=[parts[1]], state_stack=[])
    kwargs = await _build_task_view(state, bot)
    await message.answer(**kwargs)
