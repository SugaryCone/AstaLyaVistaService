class ListKeyboard:
    MAX_BUTTON_TEXT_LEN = 50
    TASKS_PER_PAGE = 10

    @abstractmethod
    def get_list_content() -> list[str]:
        # btn_text = f"#{task["id"]} {description}"
        pass

    def __init__(self, context_prefix):
        self.context_prefix = context_prefix
    
    def register(self, dp: Dispatcher):
        # register callbacks??
        pass

    def append_keyboard(self, page: int, content: list[str]) -> InlineKeyboardBuilder:
        builder = InlineKeyboardBuilder()
        
        builder.row(
            InlineKeyboardButton(text="Фильтрация", callback_data="task:filter_next"),
            InlineKeyboardButton(text="Сортировка", callback_data="task:sort_next"),
        )

        total_pages = (len(content) + TASKS_PER_PAGE - 1) // TASKS_PER_PAGE
        if page < 1: page = 1
        if page > total_pages: page = total_pages
        
        prev_page = page - 1 if page > 1 else total_pages
        next_page = page + 1 if page < total_pages else 1
        
        pagination_row = [
            InlineKeyboardButton(text="<", callback_data=f"{self.content_prefix}:page:{prev_page}"),
            InlineKeyboardButton(text=f"{page}/{total_pages}", callback_data=f"{self.content_prefix}:set_page"),
            InlineKeyboardButton(text=">", callback_data=f"{self.content_prefix}:page:{next_page}")
        ]
        
        builder.row(*pagination_row)
        
        start_idx = (page - 1) * TASKS_PER_PAGE
        end_idx = start_idx + TASKS_PER_PAGE
        page_tasks = tasks[start_idx:end_idx]
        
        for row in content:
            cropped_row = row[:MAX_BUTTON_TEXT_LEN] + "…"
            builder.row(InlineKeyboardButton(text=cropped_row, callback_data=f"{self.content_prefix}:select:{task["id"]}"))

        builder.row(*pagination_row)
        
        return builder

    async def process_pagination(callback: CallbackQuery) -> None:
        page = int(callback.data.split(":")[1])

        content = get_list_content()
        total_count = len(get_list_content())
        
        kb_builder = get_tasks_keyboard(page=page, total_tasks=api.get_tasks())
        
        await callback.message.edit_text(
            text=f"Всего {total_count} задач.",
            reply_markup=kb_builder.as_markup()
        )
        await callback.answer()
        logger.info(f"{self.context_prefix} Page select callback")

    async def process_task_select(callback: CallbackQuery):
        logger.info("task: Task select callback")