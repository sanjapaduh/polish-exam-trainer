from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import PRODUCTION, TEST
from aiogram.enums import ParseMode

from polish_exam_trainer.config import Settings


def create_bot(settings: Settings) -> Bot:
    """The bot client: Telegram's main API, or its test environment in development.

    The test environment (https://api.telegram.org/bot<token>/test/<method>) has its own
    accounts, bots and tokens; Stars payments there are for testing only.
    """
    api = TEST if settings.telegram_test_environment else PRODUCTION
    return Bot(
        settings.bot_token.get_secret_value(),
        session=AiohttpSession(api=api),
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
