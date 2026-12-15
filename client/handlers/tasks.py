import asyncio
from dataclasses import dataclass, asdict
from typing import Any

import aiogram
from aiogram import Router, F, Bot, Dispatcher
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, Update
from aiogram.utils.keyboard import InlineKeyboardBuilder
import aiogram.utils.formatting as fmt

import api
from api import DBAPIException, TaskStatus
from .employee import format_employee_link
from .task import TASK_STATUS_STR
from .util.pager import Pager
from .util.states import Employees, Projects, Tasks, Task

router = Router()
pager = Pager(
    context_prefix="tasks",
    router=router,
    context_state=(Tasks.overview, Tasks.select),
)

@dataclass
class TaskFilter:
    assignee_id: str | None = None
    project_id: str | None = None
    stage_id: str | None = None
    status: str | None = None
    open_only: bool = False
    overdue: bool | None = None

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "TaskFilter":
        if not raw:
            return cls()
        return cls(**raw)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def is_active(self) -> bool:
        return any([
            self.assignee_id is not None,
            self.project_id is not None,
            self.stage_id is not None,
            self.status is not None,
            self.open_only,
            self.overdue is True,
        ])

    def to_api_params(self) -> dict[str, Any]:
        return {
            "assignee_id": self.assignee_id,
            "project_id": self.project_id,
            "stage_id": self.stage_id,
            "status": self.status,
            "open_only": self.open_only,
            "overdue": self.overdue,
        }

async def _get_filter(state: FSMContext) -> TaskFilter:
    data = await state.get_data()
    return TaskFilter.from_dict(data.get("tasks_filter"))

async def _save_filter(state: FSMContext, flt: TaskFilter) -> None:
    await state.update_data(tasks_filter=flt.to_dict())

async def _overview(
    flt: TaskFilter,
    select_mode: bool = False,
    selected_ids: set[str] | None = None,
    exclude_ids: set[str] | None = None,
) -> dict[str, Any]:
    groups = await api.get_tasks(**flt.to_api_params())
    selected = selected_ids or set()
    excluded = exclude_ids or set()

    content = []
    total_visible = 0
    for group in groups:
        for task in group.tasks:
            if task.id in excluded:
                continue
            total_visible += 1
            prefix = "* " if (select_mode and task.id in selected) else ""
            stage_tag = f"[{group.stage_name}] " if group.stage_id else ""
            content.append(
                Pager.Entry(id=task.id, content=f"{prefix}[{task.id}] {stage_tag}{task.description}")
            )

    builder = InlineKeyboardBuilder()
    filter_label = "Фильтрация *" if flt.is_active() else "Фильтрация"

    if select_mode:
        builder.button(text=f"Готово ({len(selected)})", callback_data="tasks:select_done")
        builder.button(text="Отмена", callback_data="tasks:select_back")
        builder.button(text=filter_label, callback_data="tasks:filter")
        builder.adjust(2, 1)
        header = f"Выберите связанные задачи (выбрано: {len(selected)}):"
    else:
        builder.button(text=filter_label, callback_data="tasks:filter")
        header = f"Всего задач: {total_visible}"

    if content:
        pager.render(builder, content)

    return {"text": header, "reply_markup": builder.as_markup()}

async def _build_filter_view(flt: TaskFilter, bot: Bot) -> dict[str, Any]:
    if flt.assignee_id is None:
        assignee_display: Any = fmt.Italic("Любой")
    else:
        try:
            emp = await api.get_search_employee(flt.assignee_id)
            assignee_display = await format_employee_link(emp, bot)
        except DBAPIException as e:
            if e.status_code == 404:
                assignee_display = fmt.Italic("Не найден")
            else:
                raise

    if flt.project_id is None:
        project_display: Any = fmt.Italic("Любой")
    else:
        try:
            proj = await api.get_search_project(flt.project_id)
            project_display = f"[{proj.code}] {proj.name}"
        except DBAPIException as e:
            if e.status_code == 404:
                project_display = fmt.Italic("Не найден")
            else:
                raise

    if flt.stage_id is None:
        stage_display: Any = fmt.Italic("Любая")
    else:
        stages = await api.get_stages()
        matched = next((s for s in stages if s.id == flt.stage_id), None)
        stage_display = matched.name if matched else fmt.Italic("Не найдена")

    status_display: Any = (
        TASK_STATUS_STR[TaskStatus(flt.status)] if flt.status else fmt.Italic("Любой")
    )

    text = fmt.as_list(
        fmt.Bold("Настройки фильтрации задач:"),
        fmt.as_key_value("Исполнитель", assignee_display),
        fmt.as_key_value("Проект", project_display),
        fmt.as_key_value("Стадия", stage_display),
        fmt.as_key_value("Статус", status_display),
        fmt.as_key_value("Только открытые", "да" if flt.open_only else "нет"),
        fmt.as_key_value("Только просроченные", "да" if flt.overdue else "нет"),
    )

    builder = InlineKeyboardBuilder()
    builder.button(text="Сбросить фильтры", callback_data="tasks:filter:reset")
    builder.button(text="Исполнитель", callback_data="tasks:filter:assignee")
    if flt.assignee_id is not None:
        builder.button(text="Сбросить исполнителя", callback_data="tasks:filter:clear_assignee")
    builder.button(text="Проект", callback_data="tasks:filter:project")
    builder.button(text="Стадия", callback_data="tasks:filter:stage")
    if flt.project_id is not None:
        builder.button(text="Сбросить проект", callback_data="tasks:filter:clear_project")
    builder.button(text="Статус", callback_data="tasks:filter:status")

    open_label = "* Только открытые" if flt.open_only else "Только открытые"
    overdue_label = "* Только просроченные" if flt.overdue else "Только просроченные"
    builder.button(text=open_label, callback_data="tasks:filter:toggle_open")
    builder.button(text=overdue_label, callback_data="tasks:filter:toggle_overdue")
    builder.button(text="Назад", callback_data="tasks:filter:back")
    builder.adjust(1, 2)

    kwargs = text.as_kwargs()
    kwargs["reply_markup"] = builder.as_markup()
    return kwargs

# --- Entry & Open Filter Menu ---

@router.message(Command("tasks"))
@router.message(Tasks.overview, F.text, ~F.text.startswith("/"))
async def command(message: Message, state: FSMContext) -> None:
    await state.set_state(Tasks.overview)
    flt = await _get_filter(state)
    kwargs = await _overview(flt)
    await message.answer(**kwargs)

@router.callback_query(StateFilter(Tasks.overview, Tasks.select), F.data == "tasks:filter")
async def _callback_open_filter(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    current_state = await state.get_state()
    data = await state.get_data()
    state_stack = [*data.get("state_stack", []), current_state]
    await state.update_data(state_stack=state_stack, tasks_filter_selecting=None)
    await state.set_state(Tasks.filter)

    flt = TaskFilter.from_dict(data.get("tasks_filter"))
    kwargs = await _build_filter_view(flt, bot)
    await callback.message.edit_text(**kwargs)
    await callback.answer()

# --- Filter Actions ---

@router.callback_query(Tasks.filter, F.data == "tasks:filter:reset")
async def _callback_filter_reset(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    flt = TaskFilter()
    await _save_filter(state, flt)
    await _callback_filter_overview(callback, state, bot)

@router.callback_query(Tasks.filter, F.data == "tasks:filter:clear_assignee")
async def _callback_filter_clear_assignee(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    flt = await _get_filter(state)
    flt.assignee_id = None
    await _save_filter(state, flt)
    await _callback_filter_overview(callback, state, bot)

@router.callback_query(Tasks.filter, F.data == "tasks:filter:clear_project")
async def _callback_filter_clear_project(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    flt = await _get_filter(state)
    flt.project_id = None
    await _save_filter(state, flt)
    await _callback_filter_overview(callback, state, bot)

@router.callback_query(Tasks.filter, F.data == "tasks:filter:toggle_open")
async def _callback_filter_toggle_open(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    flt = await _get_filter(state)
    flt.open_only = not flt.open_only
    await _save_filter(state, flt)
    await _callback_filter_overview(callback, state, bot)

@router.callback_query(Tasks.filter, F.data == "tasks:filter:toggle_overdue")
async def _callback_filter_toggle_overdue(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    flt = await _get_filter(state)
    flt.overdue = None if flt.overdue else True
    await _save_filter(state, flt)
    await _callback_filter_overview(callback, state, bot)

@router.callback_query(Tasks.filter, F.data == "tasks:filter:assignee")
async def _callback_filter_assignee(
    callback: CallbackQuery,
    state: FSMContext,
    dispatcher: Dispatcher,
    bot: Bot,
    event_update: Update,
) -> None:
    data = await state.get_data()
    state_stack = [*data.get("state_stack", []), Tasks.filter]
    await state.update_data(state_stack=state_stack, tasks_filter_selecting="employee")
    await state.set_state(Employees.select)
    asyncio.create_task(dispatcher.feed_update(bot=bot, update=event_update))

@router.callback_query(Tasks.filter, F.data == "tasks:filter:project")
async def _callback_filter_project(
    callback: CallbackQuery,
    state: FSMContext,
    dispatcher: Dispatcher,
    bot: Bot,
    event_update: Update,
) -> None:
    data = await state.get_data()
    state_stack = [*data.get("state_stack", []), Tasks.filter]
    await state.update_data(state_stack=state_stack, tasks_filter_selecting="project")
    await state.set_state(Projects.select)
    asyncio.create_task(dispatcher.feed_update(bot=bot, update=event_update))

@router.callback_query(Tasks.filter, F.data == "tasks:filter:status")
async def _callback_filter_status(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(Tasks.filter_status)
    builder = InlineKeyboardBuilder()
    builder.button(text="Любой (сбросить)", callback_data="tasks:filter:set_status:")
    for t_status, label in TASK_STATUS_STR.items():
        builder.button(text=label, callback_data=f"tasks:filter:set_status:{t_status.value}")
    builder.button(text="Назад", callback_data="tasks:filter:status_back")
    builder.adjust(1)
    await callback.message.edit_text("Выберите статус для фильтрации:", reply_markup=builder.as_markup())
    await callback.answer()

@router.callback_query(Tasks.filter_status, F.data == "tasks:filter:status_back")
async def _callback_filter_status_back(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    await state.set_state(Tasks.filter)
    await _callback_filter_overview(callback, state, bot)

@router.callback_query(Tasks.filter_status, F.data.startswith("tasks:filter:set_status:"))
async def _callback_filter_set_status(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    raw = callback.data.split(":", 3)[3]
    flt = await _get_filter(state)
    flt.status = raw if raw else None
    await _save_filter(state, flt)
    await state.set_state(Tasks.filter)
    await _callback_filter_overview(callback, state, bot)

@router.callback_query(Tasks.filter, F.data == "tasks:filter:stage")
async def _callback_filter_stage(callback: CallbackQuery, state: FSMContext) -> None:
    stages = await api.get_stages()
    await state.set_state(Tasks.filter_stage)
    builder = InlineKeyboardBuilder()
    builder.button(text="Любая (сбросить)", callback_data="tasks:filter:set_stage:")
    for st in stages:
        builder.button(text=st.name, callback_data=f"tasks:filter:set_stage:{st.id}")
    builder.button(text="Назад", callback_data="tasks:filter:stage_back")
    builder.adjust(1)
    await callback.message.edit_text("Выберите стадию для фильтрации:", reply_markup=builder.as_markup())
    await callback.answer()

@router.callback_query(Tasks.filter_stage, F.data == "tasks:filter:stage_back")
async def _callback_filter_stage_back(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    await state.set_state(Tasks.filter)
    await _callback_filter_overview(callback, state, bot)

@router.callback_query(Tasks.filter_stage, F.data.startswith("tasks:filter:set_stage:"))
async def _callback_filter_set_stage(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    raw = callback.data.split(":", 3)[3]
    flt = await _get_filter(state)
    flt.stage_id = raw if raw else None
    await _save_filter(state, flt)
    await state.set_state(Tasks.filter)
    await _callback_filter_overview(callback, state, bot)

@router.callback_query(Tasks.filter, F.data == "tasks:filter:back")
async def _callback_filter_back(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    state_stack: list[str] = list(data.get("state_stack", []))
    previous_state = state_stack.pop() if state_stack else Tasks.overview
    await state.update_data(state_stack=state_stack)
    await state.set_state(previous_state)
    await _callback_contextual(callback, state)

@router.callback_query(Tasks.filter)
async def _callback_filter_overview(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    data = await state.get_data()
    selecting = data.get("tasks_filter_selecting")
    entry_stack: list[str] = list(data.get("entry_stack", []))
    flt = TaskFilter.from_dict(data.get("tasks_filter"))

    if selecting:
        if entry_stack:
            selected_id = entry_stack.pop()
            if selecting == "project":
                flt.project_id = selected_id
            elif selecting == "employee":
                flt.assignee_id = selected_id
        await state.update_data(
            tasks_filter=flt.to_dict(),
            tasks_filter_selecting=None,
            entry_stack=entry_stack,
        )

    kwargs = await _build_filter_view(flt, bot)
    try:
        await callback.message.edit_text(**kwargs)
    except aiogram.exceptions.TelegramAPIError:
        pass
    finally:
        await callback.answer()

@router.message(Tasks.filter, F.text, ~F.text.startswith("/"))
async def _message_filter_restore(message: Message, state: FSMContext, bot: Bot) -> None:
    flt = await _get_filter(state)
    kwargs = await _build_filter_view(flt, bot)
    await message.answer(**kwargs)

# --- Multi-select Mode (Tasks.select) ---

@router.callback_query(Tasks.select, F.data == "tasks:select_done")
async def _callback_select_done(
    callback: CallbackQuery,
    state: FSMContext,
    dispatcher: Dispatcher,
    bot: Bot,
    event_update: Update,
) -> None:
    data = await state.get_data()
    state_stack: list[str] = list(data.get("state_stack", []))
    previous_state = state_stack.pop() if state_stack else None

    await state.update_data(state_stack=state_stack, tasks_select_cancelled=False)
    await state.set_state(previous_state)
    asyncio.create_task(dispatcher.feed_update(bot=bot, update=event_update))

@router.callback_query(Tasks.select, F.data == "tasks:select_back")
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

    await state.update_data(state_stack=state_stack, tasks_select_cancelled=True)
    await state.set_state(previous_state)
    asyncio.create_task(dispatcher.feed_update(bot=bot, update=event_update))

@router.callback_query(
    Tasks.select,
    Pager.ControlCallback.filter((F.context_prefix == "tasks") & (F.action == Pager.Action.select)),
)
async def _callback_select_toggle(
    callback: CallbackQuery,
    callback_data: Pager.ControlCallback,
    state: FSMContext,
) -> None:
    data = await state.get_data()
    selected: list[str] = list(data.get("tasks_selected_ids", []))
    if callback_data.entry_id in selected:
        selected.remove(callback_data.entry_id)
    else:
        selected.append(callback_data.entry_id)

    await state.update_data(tasks_selected_ids=selected)
    await _callback_contextual(callback, state)

# --- Task Open & Contextual Refresh ---

@router.callback_query(
    Tasks.overview,
    Pager.ControlCallback.filter((F.context_prefix == "tasks") & (F.action == Pager.Action.select)),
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
    state_stack = [*data.get("state_stack", []), Tasks.overview]
    await state.update_data(entry_stack=[callback_data.entry_id], state_stack=state_stack)
    await state.set_state(Task.overview)
    asyncio.create_task(dispatcher.feed_update(bot=bot, update=event_update))

@router.callback_query(StateFilter(Tasks.overview, Tasks.select))
async def _callback_contextual(callback: CallbackQuery, state: FSMContext) -> None:
    current_state = await state.get_state()
    data = await state.get_data()
    flt = TaskFilter.from_dict(data.get("tasks_filter"))
    kwargs = await _overview(
        flt=flt,
        select_mode=(current_state == Tasks.select),
        selected_ids=set(data.get("tasks_selected_ids", [])),
        exclude_ids=set(data.get("tasks_exclude_ids", [])),
    )
    try:
        await callback.message.edit_text(**kwargs)
    except aiogram.exceptions.TelegramAPIError:
        pass
    finally:
        await callback.answer()

@router.message(Tasks.select, F.text, ~F.text.startswith("/"))
async def _message_select_restore(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    flt = TaskFilter.from_dict(data.get("tasks_filter"))
    kwargs = await _overview(
        flt=flt,
        select_mode=True,
        selected_ids=set(data.get("tasks_selected_ids", [])),
        exclude_ids=set(data.get("tasks_exclude_ids", [])),
    )
    await message.answer(**kwargs)
