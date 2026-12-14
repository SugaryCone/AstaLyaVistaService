from typing import Any
from aiogram.filters import BaseFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State
from aiogram.types import TelegramObject

class ContextFilter(BaseFilter):
    def __init__(self, *expected_states: State):
        self.expected_states = expected_states

    async def __call__(self, event: TelegramObject, state: FSMContext) -> bool:
        state_stack = (await state.get_data())["state_stack"]
        return len(state_stack) != 0 and (state_stack[-1] in self.expected_states)
