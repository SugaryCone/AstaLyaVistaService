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
    task
)
from loguru import logger

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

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
    dp = Dispatcher(storage=MemoryStorage())
    dp.shutdown.register(on_shutdown)
    # dp.message.outer_middleware(CommandPriorityMiddleware())
    dp.update.middleware(UserScopeMiddleware())
    dp.include_routers(start.router, helpme.router, tasks.router, task.router)

    logger.info("Polling started")
    await dp.start_polling(bot)

if __name__ == "__main__":
    load_dotenv()
    logger.configure(handlers=[
        {"sink": sys.stderr, "format": "{level:8s} | {message}", "level": "INFO"}
    ])
    asyncio.run(main())