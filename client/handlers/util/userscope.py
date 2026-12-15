""" Немного чёрной магии для возможности создания классов, поля которых будут уникальны между пользователями """

from contextvars import ContextVar
from copy import deepcopy
from typing import Any, Callable

from aiogram import BaseMiddleware
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage

_current_user_store: ContextVar[dict | None] = ContextVar("current_user_store", default=None)

class UserScopeBase:
    _instance_key: str

    def __init__(self, instance_key: str):
        object.__setattr__(self, "_instance_key", instance_key)

    def _get_user_dict(self) -> dict[str, Any] | None:
        store = _current_user_store.get()
        if store is None:
            return None
        if self._instance_key not in store:
            store[self._instance_key] = {}
        return store[self._instance_key]

    def _get_default(self, name: str) -> Any:
        # 1. Сначала проверяем, не задано ли значение для этого экземпляра в __init__
        inst_dict = object.__getattribute__(self, "__dict__")
        if name in inst_dict:
            return deepcopy(inst_dict[name])

        # 2. Иначе ищем значение по умолчанию на уровне класса
        for cls in type(self).__mro__:
            if name in cls.__dict__:
                val = cls.__dict__[name]
                if callable(val) and not isinstance(val, type):
                    return val()
                if val in (list, dict, set):
                    return val()
                return deepcopy(val)

        raise AttributeError(f"'{type(self).__name__}' не имеет атрибута '{name}'")

    def __getattribute__(self, name: str) -> Any:
        if name.startswith("__") or name in ("_instance_key", "_get_user_dict", "_get_default", "reset_user_data"):
            return object.__getattribute__(self, name)

        # Проверяем, является ли это методом класса
        for cls in type(self).__mro__:
            if name in cls.__dict__ and callable(cls.__dict__[name]) and cls.__dict__[name] not in (list, dict, set):
                return object.__getattribute__(self, name)

        # Если мы вне запроса пользователя (например, в __init__) — отдаем атрибут самого экземпляра
        user_dict = object.__getattribute__(self, "_get_user_dict")()
        if user_dict is None:
            return object.__getattribute__(self, name)

        # Внутри запроса: берем значение юзера или копируем стартовое значение из экземпляра/класса
        if name not in user_dict:
            user_dict[name] = object.__getattribute__(self, "_get_default")(name)
        return user_dict[name]

    def __setattr__(self, name: str, value: Any) -> None:
        if name == "_instance_key":
            object.__setattr__(self, name, value)
            return

        user_dict = object.__getattribute__(self, "_get_user_dict")()
        if user_dict is None:
            # Мы в __init__ (вне апдейта): сохраняем как стартовое значение экземпляра
            object.__setattr__(self, name, value)
        else:
            # Мы внутри хендлера: пишем в изолированное хранилище пользователя
            user_dict[name] = value

    def reset_user_data(self) -> None:
        user_dict = self._get_user_dict()
        if user_dict is not None:
            user_dict.clear()


class UserScopeMiddleware(BaseMiddleware):
    """Связывает FSM пользователя с ContextVar на время обработки события."""
    async def __call__(self, handler, event, data):
        state: FSMContext | None = data.get("state")
        if not state:
            return await handler(event, data)

        fsm_data = await state.get_data()
        user_store = fsm_data.get("_scoped_instances", {})

        token = _current_user_store.set(user_store)
        try:
            result = await handler(event, data)
            # Сохраняем обновленные данные всех экземпляров обратно в FSM
            await state.update_data(_scoped_instances=user_store)
            return result
        finally:
            _current_user_store.reset(token)
