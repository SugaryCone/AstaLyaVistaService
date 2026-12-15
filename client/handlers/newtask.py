import asyncio
from dataclasses import dataclass, field, asdict
from datetime import date, datetime
from typing import Any

import aiogram
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message, Update
from aiogram.utils.keyboard import InlineKeyboardBuilder, InlineKeyboardButton
import aiogram.utils.formatting as fmt

import api
from api import DBAPIException, TaskCreate, TaskStatus, TaskType
from .employee import format_employee_link
from loguru import logger
from .task import TASK_STATUS_STR, TASK_TYPE_STR, _build_task_view, format_info
from .util.states import Employees, NewTask, Projects, Start, Tasks, Task

router = Router()


@dataclass
class TaskDraft:
    type: str = TaskType.task
    status: str = TaskStatus.registered
    project_id: str | None = None
    stage_id: str | None = None
    assignee_id: str | None = None
    description: str | None = None
    due_date: str | None = field(default_factory=lambda: date.today().isoformat())
    spent_minutes: int = 0
    linked_task_ids: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "TaskDraft":
        if not raw:
            return cls()
        return cls(**raw)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def missing_fields(self) -> list[str]:
        missing = []
        if not self.project_id:
            missing.append("Проект")
        if not self.description:
            missing.append("Описание")
        return missing

    def to_task_create(self) -> TaskCreate:
        return TaskCreate(
            type=TaskType(self.type),
            status=TaskStatus(self.status),
            project_id=self.project_id,
            stage_id=self.stage_id,
            assignee_id=self.assignee_id,
            description=self.description,
            due_date=self.due_date,
            spent_minutes=self.spent_minutes,
            linked_task_ids=self.linked_task_ids,
        )


def _back_markup() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Назад", callback_data="newtask:back")
    ]])


async def _get_draft(state: FSMContext) -> TaskDraft:
    data = await state.get_data()
    return TaskDraft.from_dict(data.get("newtask_draft"))


async def _save_draft(state: FSMContext, draft: TaskDraft) -> None:
    await state.update_data(newtask_draft=draft.to_dict())


async def _build_overview(draft: TaskDraft, bot: Bot) -> dict[str, Any]:
    if draft.project_id is None:
        project_display: Any = fmt.Italic("Не выбран (обязательно)")
    else:
        try:
            project = await api.get_search_project(draft.project_id)
            project_display = f"[{project.code}] {project.name}"
        except DBAPIException as e:
            if e.status_code == 404:
                project_display = fmt.Italic("Проект не найден")
            else:
                raise

    if draft.assignee_id is None:
        assignee_display: Any = fmt.Italic("Не назначен")
    else:
        try:
            employee = await api.get_search_employee(draft.assignee_id)
            assignee_display = await format_employee_link(employee, bot)
        except DBAPIException as e:
            if e.status_code == 404:
                assignee_display = fmt.Italic("Сотрудник не найден")
            else:
                raise

    if draft.stage_id is None:
        stage_display: Any = fmt.Italic("Не указана")
    else:
        stages = await api.get_stages()
        matched_stage = next((s for s in stages if s.id == draft.stage_id), None)
        stage_display = matched_stage.name if matched_stage else fmt.Italic("Стадия не найдена")

    text = fmt.as_list(
        fmt.Bold("Создание новой задачи. Текущие поля:"),
        fmt.as_key_value("Тип", TASK_TYPE_STR[TaskType(draft.type)]),
        fmt.as_key_value("Статус", TASK_STATUS_STR[TaskStatus(draft.status)]),
        fmt.as_key_value("Проект", project_display),
        fmt.as_key_value("Стадия", stage_display),
        fmt.as_key_value("Исполнитель", assignee_display),
        fmt.as_key_value("Описание", draft.description or fmt.Italic("Не заполнено (обязательно)")),
        fmt.as_key_value("Выполнить до", draft.due_date or fmt.Italic("Не указано")),
        fmt.as_key_value("Затрачено времени (мин)", draft.spent_minutes),
        fmt.as_key_value(
            f"Связанные задачи ({len(draft.linked_task_ids)})",
            ", ".join(draft.linked_task_ids) if draft.linked_task_ids else fmt.Italic("Отсутствуют")
        ),
    )

    builder = InlineKeyboardBuilder()
    builder.button(text="Тип", callback_data="newtask:edit:type")
    builder.button(text="Статус", callback_data="newtask:edit:status")
    builder.button(text="Проект", callback_data="newtask:edit:project")
    builder.button(text="Стадия", callback_data="newtask:edit:stage")
    builder.button(text="Исполнитель", callback_data="newtask:edit:assignee")
    if draft.assignee_id is not None:
        builder.button(text="Сбросить исполнителя", callback_data="newtask:clear:assignee")
    builder.button(text="Описание", callback_data="newtask:edit:description")
    builder.button(text="Выполнить до", callback_data="newtask:edit:due_date")
    builder.button(text="Затрачено минут", callback_data="newtask:edit:spent_minutes")
    builder.button(text="Связанные задачи", callback_data="newtask:edit:linked_tasks")
    builder.button(text="Отмена", callback_data="newtask:cancel")
    builder.button(text="Сохранить и создать", callback_data="newtask:save")
    builder.adjust(2)

    kwargs = text.as_kwargs()
    kwargs["reply_markup"] = builder.as_markup()
    return kwargs


async def _notify_assignee(task: api.TaskRead, bot: Bot) -> None:
    if not task.assignee_id:
        return
    try:
        employee = await api.get_search_employee(task.assignee_id)
        info = await format_info(task, bot)
        await bot.send_message(
            chat_id=employee.telegram_user_id,
            text="Вам назначена новая задача:",
        )
        await bot.send_message(
            chat_id=employee.telegram_user_id,
            **info.as_kwargs(),
        )
    except DBAPIException as e:
        logger.warning(f"Failed to fetch assignee {task.assignee_id} for notification: {e}")
    except aiogram.exceptions.TelegramAPIError as e:
        logger.info(f"Cannot notify assignee {task.assignee_id} via Telegram: {e}")


@router.message(Command("newtask"))
async def command(message: Message, state: FSMContext, bot: Bot) -> None:
    draft = TaskDraft()
    await state.set_state(NewTask.overview)
    await state.update_data(newtask_draft=draft.to_dict(), newtask_selecting=None)
    kwargs = await _build_overview(draft, bot)
    await message.answer(**kwargs)


# --- Return to overview from sub-states ---

@router.callback_query(
    StateFilter(
        NewTask.edit_type,
        NewTask.edit_status,
        NewTask.edit_stage,
        NewTask.edit_description,
        NewTask.edit_due_date,
        NewTask.edit_spent_minutes,
    ),
    F.data == "newtask:back",
)
async def _callback_back_to_overview(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    await state.set_state(NewTask.overview)
    await _callback_overview(callback, state, bot)


# --- Edit Type ---

@router.callback_query(NewTask.overview, F.data == "newtask:edit:type")
async def _callback_edit_type(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(NewTask.edit_type)
    builder = InlineKeyboardBuilder()
    for t_type, label in TASK_TYPE_STR.items():
        builder.button(text=label, callback_data=f"newtask:set_type:{t_type.value}")
    builder.button(text="Назад", callback_data="newtask:back")
    builder.adjust(1)
    await callback.message.edit_text("Выберите тип задачи:", reply_markup=builder.as_markup())
    await callback.answer()


@router.callback_query(NewTask.edit_type, F.data.startswith("newtask:set_type:"))
async def _callback_set_type(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    new_val = callback.data.split(":", 2)[2]
    draft = await _get_draft(state)
    draft.type = new_val
    await _save_draft(state, draft)
    await state.set_state(NewTask.overview)
    await _callback_overview(callback, state, bot)


# --- Edit Status ---

@router.callback_query(NewTask.overview, F.data == "newtask:edit:status")
async def _callback_edit_status(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(NewTask.edit_status)
    builder = InlineKeyboardBuilder()
    for t_status, label in TASK_STATUS_STR.items():
        builder.button(text=label, callback_data=f"newtask:set_status:{t_status.value}")
    builder.button(text="Назад", callback_data="newtask:back")
    builder.adjust(1)
    await callback.message.edit_text("Выберите статус задачи:", reply_markup=builder.as_markup())
    await callback.answer()


@router.callback_query(NewTask.edit_status, F.data.startswith("newtask:set_status:"))
async def _callback_set_status(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    new_val = callback.data.split(":", 2)[2]
    draft = await _get_draft(state)
    draft.status = new_val
    await _save_draft(state, draft)
    await state.set_state(NewTask.overview)
    await _callback_overview(callback, state, bot)


# --- Edit Stage

@router.callback_query(NewTask.overview, F.data == "newtask:edit:stage")
async def _callback_edit_stage(callback: CallbackQuery, state: FSMContext) -> None:
    stages = await api.get_stages()
    await state.set_state(NewTask.edit_stage)
    builder = InlineKeyboardBuilder()
    builder.button(text="Без стадии", callback_data="newtask:set_stage:")
    for st in stages:
        builder.button(text=st.name, callback_data=f"newtask:set_stage:{st.id}")
    builder.button(text="Назад", callback_data="newtask:back")
    builder.adjust(1)
    await callback.message.edit_text("Выберите стадию задачи:", reply_markup=builder.as_markup())
    await callback.answer()

@router.callback_query(NewTask.edit_stage, F.data.startswith("newtask:set_stage:"))
async def _callback_set_stage(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    raw = callback.data.split(":", 2)[2]
    draft = await _get_draft(state)
    draft.stage_id = raw if raw else None
    await _save_draft(state, draft)
    await state.set_state(NewTask.overview)
    await _callback_overview(callback, state, bot)

# --- Select Project / Assignee / Linked tasks via external contexts ---

@router.callback_query(NewTask.overview, F.data == "newtask:edit:project")
async def _callback_edit_project(
    callback: CallbackQuery,
    state: FSMContext,
    dispatcher: Dispatcher,
    bot: Bot,
    event_update: Update,
) -> None:
    data = await state.get_data()
    state_stack = [*data.get("state_stack", []), NewTask.overview]
    await state.update_data(state_stack=state_stack, newtask_selecting="project")
    await state.set_state(Projects.select)
    asyncio.create_task(dispatcher.feed_update(bot=bot, update=event_update))


@router.callback_query(NewTask.overview, F.data == "newtask:edit:assignee")
async def _callback_edit_assignee(
    callback: CallbackQuery,
    state: FSMContext,
    dispatcher: Dispatcher,
    bot: Bot,
    event_update: Update,
) -> None:
    data = await state.get_data()
    state_stack = [*data.get("state_stack", []), NewTask.overview]
    await state.update_data(state_stack=state_stack, newtask_selecting="employee")
    await state.set_state(Employees.select)
    asyncio.create_task(dispatcher.feed_update(bot=bot, update=event_update))


@router.callback_query(NewTask.overview, F.data == "newtask:clear:assignee")
async def _callback_clear_assignee(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    draft = await _get_draft(state)
    draft.assignee_id = None
    await _save_draft(state, draft)
    await _callback_overview(callback, state, bot)

@router.callback_query(NewTask.overview, F.data == "newtask:edit:linked_tasks")
async def _callback_edit_linked_tasks(
    callback: CallbackQuery,
    state: FSMContext,
    dispatcher: Dispatcher,
    bot: Bot,
    event_update: Update,
) -> None:
    data = await state.get_data()
    draft = TaskDraft.from_dict(data.get("newtask_draft"))
    state_stack = [*data.get("state_stack", []), NewTask.overview]
    await state.update_data(
        state_stack=state_stack,
        newtask_selecting="linked_tasks",
        tasks_selected_ids=list(draft.linked_task_ids),
        tasks_exclude_ids=[],
        tasks_select_cancelled=False,
    )
    await state.set_state(Tasks.select)
    asyncio.create_task(dispatcher.feed_update(bot=bot, update=event_update))


# --- Edit Description ---

@router.callback_query(NewTask.overview, F.data == "newtask:edit:description")
async def _callback_edit_description(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(NewTask.edit_description)
    await callback.message.edit_text("Введите описание задачи:", reply_markup=_back_markup())
    await callback.answer()


@router.message(NewTask.edit_description, F.text, ~F.text.startswith("/"))
async def _message_edit_description(message: Message, state: FSMContext, bot: Bot) -> None:
    draft = await _get_draft(state)
    draft.description = message.text
    await _save_draft(state, draft)
    await state.set_state(NewTask.overview)
    kwargs = await _build_overview(draft, bot)
    await message.answer(**kwargs)


# --- Edit Due Date ---

@router.callback_query(NewTask.overview, F.data == "newtask:edit:due_date")
async def _callback_edit_due_date(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(NewTask.edit_due_date)
    await callback.message.edit_text(
        "Введите дату выполнения в формате YYYY-MM-DD (не раньше сегодняшнего дня):",
        reply_markup=_back_markup(),
    )
    await callback.answer()


@router.message(NewTask.edit_due_date, F.text, ~F.text.startswith("/"))
async def _message_edit_due_date(message: Message, state: FSMContext, bot: Bot) -> None:
    raw_date = message.text.strip()
    try:
        parsed_date = datetime.strptime(raw_date, "%Y-%m-%d").date()
    except ValueError:
        await message.answer(
            "Неверный формат даты. Введите дату строго в виде YYYY-MM-DD (например, 2026-12-31):",
            reply_markup=_back_markup(),
        )
        return

    if parsed_date < date.today():
        await message.answer(
            f"Дата не может быть меньше текущей ({date.today().isoformat()}). Введите другую дату:",
            reply_markup=_back_markup(),
        )
        return

    draft = await _get_draft(state)
    draft.due_date = parsed_date.isoformat()
    await _save_draft(state, draft)
    await state.set_state(NewTask.overview)
    kwargs = await _build_overview(draft, bot)
    await message.answer(**kwargs)


# --- Edit Spent Minutes ---

@router.callback_query(NewTask.overview, F.data == "newtask:edit:spent_minutes")
async def _callback_edit_spent_minutes(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(NewTask.edit_spent_minutes)
    await callback.message.edit_text(
        "Введите затраченное время в минутах (целое неотрицательное число):",
        reply_markup=_back_markup(),
    )
    await callback.answer()


@router.message(NewTask.edit_spent_minutes, F.text, ~F.text.startswith("/"))
async def _message_edit_spent_minutes(message: Message, state: FSMContext, bot: Bot) -> None:
    raw_val = message.text.strip()
    if not raw_val.isdigit():
        await message.answer(
            "Введите целое неотрицательное число минут:",
            reply_markup=_back_markup(),
        )
        return

    draft = await _get_draft(state)
    draft.spent_minutes = int(raw_val)
    await _save_draft(state, draft)
    await state.set_state(NewTask.overview)
    kwargs = await _build_overview(draft, bot)
    await message.answer(**kwargs)


# --- Cancel & Save ---

@router.callback_query(NewTask.overview, F.data == "newtask:cancel")
async def _callback_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(newtask_draft=None, newtask_selecting=None)
    await state.set_state(Start.welcome)
    await callback.message.edit_text("Создание задачи отменено.")
    await callback.answer()


@router.callback_query(NewTask.overview, F.data == "newtask:save")
async def _callback_save(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    draft = await _get_draft(state)
    missing = draft.missing_fields()
    if missing:
        await callback.answer(
            f"Заполните обязательные поля: {', '.join(missing)}",
            show_alert=True,
        )
        return

    try:
        created = await api.new_task(draft.to_task_create())
    except DBAPIException as e:
        await callback.answer(f"Ошибка при создании задачи: {e.message}", show_alert=True)
        return

    await _notify_assignee(created, bot)
    await callback.answer("Задача создана!")
    await state.update_data(
        newtask_draft=None,
        newtask_selecting=None,
        entry_stack=[created.id],
        state_stack=[],
    )
    await state.set_state(Task.overview)

    kwargs = await _build_task_view(state, bot)
    await callback.message.edit_text(**kwargs)


# --- Contextual Overview (also handles return from Projects.select / Employees.select) ---

@router.callback_query(NewTask.overview)
async def _callback_overview(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    data = await state.get_data()
    selecting = data.get("newtask_selecting")
    entry_stack: list[str] = list(data.get("entry_stack", []))
    draft = TaskDraft.from_dict(data.get("newtask_draft"))

    if selecting:
        if selecting == "linked_tasks":
            if not data.get("tasks_select_cancelled", False):
                draft.linked_task_ids = list(data.get("tasks_selected_ids", []))
        elif entry_stack:
            selected_id = entry_stack.pop()
            if selecting == "project":
                draft.project_id = selected_id
            elif selecting == "employee":
                draft.assignee_id = selected_id
        await state.update_data(
            newtask_draft=draft.to_dict(),
            newtask_selecting=None,
            entry_stack=entry_stack,
            tasks_selected_ids=[],
            tasks_exclude_ids=[],
        )

    kwargs = await _build_overview(draft, bot)
    try:
        await callback.message.edit_text(**kwargs)
    except aiogram.exceptions.TelegramAPIError:
        pass
    finally:
        await callback.answer()


@router.message(NewTask.overview, F.text, ~F.text.startswith("/"))
async def _message_overview_restore(message: Message, state: FSMContext, bot: Bot) -> None:
    draft = await _get_draft(state)
    kwargs = await _build_overview(draft, bot)
    await message.answer(**kwargs)
