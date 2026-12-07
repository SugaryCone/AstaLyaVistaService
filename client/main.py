from handlers.util.userscope import UserScopeMiddleware
# from handlers.util.cmdpriority import CommandPriorityMiddleware
from api import close_api_session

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
            # that means new user is talking to us, so we add all the fields
            data = {**data, "state_stack": [], "entry_stack": []}
            await self.set_data(key, data)
        return data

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