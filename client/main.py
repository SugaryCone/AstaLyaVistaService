import sys
import asyncio
from os import getenv
from pathlib import Path
from tempfile import gettempdir
from typing import Any, Optional

from loguru import logger
def _custom_loguru_format(record):
    level_with_colon = f"{record['level'].name}:"
    return f"<level>{level_with_colon:<9}</level> {{message}}\n"

logger.configure(handlers=[
        {"sink": sys.stderr, "format": _custom_loguru_format, "level": "INFO"},
    ])

# Import api first to load .env, fetch OpenAPI spec, and bind dynamic schemas
import api

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.storage.base import StorageKey

from handlers.util.userscope import UserScopeMiddleware
from handlers.util.states import Start
from handlers import start, helpme, tasks, task, newtask, projects, project, employees, employee


class CustomMemoryStorage(MemoryStorage):
    async def get_data(self, key: StorageKey) -> dict[str, Any]:
        data = await super().get_data(key)
        if "state_stack" not in data:
            await self.set_state(key, Start.welcome)
            data = {**data, "state_stack": [], "entry_stack": []}
            await self.set_data(key, data)
        return data

    async def get_state(self, key: StorageKey) -> Optional[str]:
        state = await super().get_state(key)
        if state is None:
            return Start.welcome
        return state


ready_file = Path(gettempdir()) / "client-ready"


async def on_startup(bot: Bot) -> None:
    # Confirm Telegram accepts the token before Helm considers the Pod ready.
    await bot.me()
    ready_file.touch()
    logger.info("Polling started")


async def on_shutdown() -> None:
    ready_file.unlink(missing_ok=True)
    await api.close_api_session()


async def main() -> None:
    ready_file.unlink(missing_ok=True)
    proxy = getenv("CLIENT_BOT_PROXY")
    if proxy:
        logger.info("Using Telegram proxy")

    token = getenv("CLIENT_BOT_TOKEN")
    if not token:
        raise RuntimeError("CLIENT_BOT_TOKEN is not set")

    bot = Bot(
        token=token,
        session=AiohttpSession(proxy=proxy if proxy else None),
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=CustomMemoryStorage())
    dp.startup.register(on_startup)
    dp.shutdown.register(on_shutdown)
    dp.update.middleware(UserScopeMiddleware())
    dp.include_routers(
        start.router,
        helpme.router,
        tasks.router,
        task.router,
        newtask.router,
        projects.router,
        project.router,
        employees.router,
        employee.router
    )

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
