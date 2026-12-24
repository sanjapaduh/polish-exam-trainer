"""Entry point: `python -m polish_exam_trainer` starts the bot with long polling."""

import asyncio
import logging

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.redis import RedisStorage

from polish_exam_trainer.bot.app import build_dispatcher
from polish_exam_trainer.config import Settings
from polish_exam_trainer.db.session import create_engine, create_session_factory


async def run() -> None:
    settings = Settings()  # values come from the environment
    # Never log message texts or payment data: only our own messages and aiogram's update ids.
    logging.basicConfig(
        level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )

    engine = create_engine(settings.database_url)
    storage = RedisStorage.from_url(settings.redis_url)
    bot = Bot(
        settings.bot_token.get_secret_value(),
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dispatcher = build_dispatcher(settings, storage, create_session_factory(engine))
    try:
        await dispatcher.start_polling(bot)
    finally:
        await bot.session.close()
        await storage.close()
        await engine.dispose()


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
