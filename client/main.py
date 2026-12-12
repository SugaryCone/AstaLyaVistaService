from handlers.util.userscope import UserScopeMiddleware
# from handlers.util.cmdpriority import CommandPriorityMiddleware
from handlers.util.states import Start
from api import close_api_session
from typing import Optional

from dotenv import load_dotenv
from os import getenv
import sys

import asyncio
from handlers import (
    util,
    start,
    helpme,
    tasks,
    task,
    projects
)
from loguru import logger

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.storage.base import StorageKey
from typing import Any

class CustomMemoryStorage(MemoryStorage):
    async def get_data(self, key: StorageKey) -> dict[str, Any]:
        data = await super().get_data(key)
        if "state_stack" not in data:
            await self.set_state(Start.welcome)
            data = {**data, "state_stack": [], "entry_stack": []}
            await self.set_data(key, data)
        return data
    
    async def get_state(self, key: StorageKey) -> Optional[str]:
        state = await super().get_state(key)
        if state is None:
            return Start.welcome
        return state

async def on_shutdown():
    await close_api_session()

async def main() -> None:
    proxy = getenv("CLIENT_BOT_PROXY")
    if proxy is not None: logger.info(f"Proxy is used: {proxy}")
    bot = Bot(
        token=getenv("CLIENT_BOT_TOKEN"),
        session=AiohttpSession(proxy=proxy),
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=CustomMemoryStorage())
    dp.shutdown.register(on_shutdown)
    # dp.message.outer_middleware(CommandPriorityMiddleware())
    dp.update.middleware(UserScopeMiddleware())
    dp.include_routers(start.router, helpme.router, tasks.router, task.router, projects.router)

    logger.info("Polling started")
    await dp.start_polling(bot)

if __name__ == "__main__":
    load_dotenv()
    logger.configure(handlers=[
        {"sink": sys.stderr, "format": "{level:8s} | {message}", "level": "INFO"}
    ])
    asyncio.run(main())