import asyncio
from typing import Any
import aiogram
from aiogram import Router, F, Bot, Dispatcher
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, Update
from aiogram.utils.keyboard import InlineKeyboardBuilder

import api
from .util.pager import Pager
from .util.states import Tasks, Task

router = Router()
pager = Pager(
    context_prefix="tasks",
    router=router,
    context_state=(Tasks.overview, Tasks.select),
)

async def _overview(
    select_mode: bool = False,
    selected_ids: set[str] | None = None,
    exclude_ids: set[str] | None = None,
) -> dict[str, Any]:
    tasks = await api.get_tasks()
    selected = selected_ids or set()
    excluded = exclude_ids or set()

    visible_tasks = [t for t in tasks if t.id not in excluded]
    content = []
    for task in visible_tasks:
        prefix = "* " if (select_mode and task.id in selected) else ""
        content.append(Pager.Entry(id=task.id, content=f"{prefix}[{task.id}] {task.description}"))

    builder = InlineKeyboardBuilder()
    if select_mode:
        builder.button(text=f"Готово ({len(selected)})", callback_data="tasks:select_done")
        builder.button(text="Отмена", callback_data="tasks:select_back")
        builder.adjust(2)
        header = f"Выберите связанные задачи (выбрано: {len(selected)}):"
    else:
        header = f"Всего задач: {len(visible_tasks)}"

    if content:
        pager.render(builder, content)

    markup = builder.as_markup() if (select_mode or content) else None
    return {"text": header, "reply_markup": markup}

@router.message(Command("tasks"))
@router.message(Tasks.overview, F.text, ~F.text.startswith("/"))
async def command(message: Message, state: FSMContext) -> None:
    await state.set_state(Tasks.overview)
    kwargs = await _overview()
    await message.answer(**kwargs)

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
    is_select = current_state == Tasks.select
    kwargs = await _overview(
        select_mode=is_select,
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
    kwargs = await _overview(
        select_mode=True,
        selected_ids=set(data.get("tasks_selected_ids", [])),
        exclude_ids=set(data.get("tasks_exclude_ids", [])),
    )
    await message.answer(**kwargs)
