from enum import Enum
from typing import TypedDict
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.filters.callback_data import CallbackData

class Entry(TypedDict):
    entry_id: str
    content: str

class Action(str, Enum):
    page = "page"
    goto = "goto"
    select = "select"

class ControlCallback(CallbackData, prefix="pager"):
    action: Action
    page: int | None
    entry_id: str | None

def _page_clamp(page: int, num_pages: int) -> int:
    if page < 1:
        return 1
    if page > num_pages:
        return num_pages
    return page

def append_pager(
    builder: InlineKeyboardBuilder
    content: list[PagerEntry],
    page_current: int = 1,
    entries_per_page: int = 10,
    characters_per_entry: int = 50
) -> InlineKeyboardBuilder:
    num_pages = (len(content) + entries_per_page - 1) // entries_per_page
    page_current = _page_clamp(page_current, num_pages)
    page_previous = _page_clamp(page_current - 1, num_pages)
    page_next = _page_clamp(page_current + 1)
    row_controls = (
        InlineKeyboardButton("<", callback_data=ControlCallback(action=Action.page, page=page_previous).pack()),
        InlineKeyboardButton(f"{page_current}/{num_pages}", callback_data=ControlCallback(action=Action.goto)),
        InlineKeyboardButton(">", callback_data=ControlCallback(action=Action.page, page=page_next).pack())
    )

    # one at the top of the list
    builder.row(row_controls)
    # entries
    for entry in content:
        content = entry["content"][:characters_per_entry] + "…"
        entry_id = entry["entry_id"]
        builder.row(InlineKeyboardButton(content, callback_data=ControlCallback(action=Action.select, entry_id=entry_id)))
    # and one at the bottom
    builder.row(row_controls)

    return builder

# @router.callback_query(ControlCallback.filter(F.action == Action.page))
# async def _callback_pagination(callback: CallbackQuery, callback_data: ControlCallback, state: FSMContext):
#     page = callback_data.page
#     total_count = len(MOCK_TASKS)
    
#     kb_builder = get_tasks_keyboard(page=page, total_tasks=api.get_tasks())
    
#     await callback.message.edit_text(
#         text=f"Всего {total_count} задач.",
#         reply_markup=kb_builder.as_markup()
#     )
#     await callback.answer()