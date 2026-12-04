from dotenv import load_dotenv
from os import getenv
import sys

import asyncio
from handlers import start, hhelp
from loguru import logger

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.client.session.aiohttp import AiohttpSession

async def main() -> None:
    proxy = getenv("CLIENT_BOT_PROXY")
    if proxy is not None: logger.info(f"Proxy is used: {proxy}")
    bot = Bot(
        token=getenv("CLIENT_BOT_TOKEN"),
        session=AiohttpSession(proxy=proxy),
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()
    dp.include_routers(start.router, hhelp.router)
    logger.info("Polling started")
    await dp.start_polling(bot)

if __name__ == "__main__":
    load_dotenv()
    logger.configure(handlers=[
        {"sink": sys.stderr, "format": "{level:8s} | {message}", "level": "INFO"}
    ])
    asyncio.run(main())