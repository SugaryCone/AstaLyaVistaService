import loguru
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Awaitable, Callable, Generic, Sequence, TypeVar

from aiogram import Dispatcher, F
from aiogram.types import CallbackQuery, InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder

T = TypeVar("T")

@dataclass(frozen=True)
class ListItem:
    """Один элемент списка, пригодный для отображения и выбора."""
    id: str | int
    text: str


class ListKeyboard(ABC, Generic[T]):
    """
    Базовый класс для постраничного inline-списка.
    Наследник реализует:
      - fetch_page / fetch_count  (источник данных)
      - to_item                    (преобразование T -> ListItem)
    """
    per_page: int = 10
    max_text_len: int = 50

    def __init__(self, prefix: str):
        self.prefix = prefix  # напр. "task", "project", "user"

    # -------- данные (переопределяются наследником) --------
    @abstractmethod
    async def fetch_page(self, page: int, per_page: int) -> list[T]: ...

    @abstractmethod
    async def fetch_count(self) -> int: ...

    @abstractmethod
    def to_item(self, obj: T) -> ListItem: ...

    # -------- клавиатура --------
    def _crop(self, text: str) -> str:
        if len(text) <= self.max_text_len:
            return text
        return text[: self.max_text_len - 1] + "…"

    def build(
        self,
        page: int,
        total: int,
        items: Sequence[T],
        *,
        extra_top_rows: list[InlineKeyboardButton] | None = None,
    ) -> InlineKeyboardBuilder:
        total_pages = max(1, (total + self.per_page - 1) // self.per_page)
        page = min(max(page, 1), total_pages)

        builder = InlineKeyboardBuilder()

        # верхний ряд действий (фильтр/сортировка и т.п.)
        if extra_top_rows:
            builder.row(*extra_top_rows)

        # пагинация (сверху)
        builder.row(*self._pagination_row(page, total_pages))

        # элементы текущей страницы
        for obj in items:
            item = self.to_item(obj)
            builder.row(InlineKeyboardButton(
                text=self._crop(item.text),
                callback_data=f"{self.prefix}:select:{item.id}",
            ))

        # пагинация (снизу)
        builder.row(*self._pagination_row(page, total_pages))
        return builder

    def _pagination_row(self, page: int, total_pages: int) -> list[InlineKeyboardButton]:
        prev_page = page - 1 if page > 1 else total_pages
        next_page = page + 1 if page < total_pages else 1
        return [
            InlineKeyboardButton(text="<", callback_data=f"{self.prefix}:page:{prev_page}"),
            InlineKeyboardButton(text=f"{page}/{total_pages}", callback_data=f"{self.prefix}:noop"),
            InlineKeyboardButton(text=">", callback_data=f"{self.prefix}:page:{next_page}"),
        ]

    # -------- регистрация хэндлеров --------
    def register(
        self,
        dp: Dispatcher,
        render: Callable[[int, InlineKeyboardBuilder, int], Awaitable[None]],
    ) -> None:
        """
        render(page, keyboard, total) — как отрисовать сообщение (edit_text и т.п.).
        Обработчик навигации регистрируется один раз под этот prefix.
        """
        prefix = self.prefix

        @dp.callback_query(F.data.startswith(f"{prefix}:page:"))
        async def _on_page(callback: CallbackQuery) -> None:
            page = int(callback.data.split(":")[-1])
            total = await self.fetch_count()
            items = await self.fetch_page(page, self.per_page)
            builder = self.build(page, total, items)
            await render(page, builder, total)
            await callback.answer()

        @dp.callback_query(F.data == f"{prefix}:noop")
        async def _on_noop(callback: CallbackQuery) -> None:
            await callback.answer()

        logger.info("Registered handlers for prefix %r", prefix)