"""Commands that exist only with ENVIRONMENT=development. Never registered in production."""

from aiogram import Bot, Router
from aiogram.filters import Command
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.bot.handlers.quiz import begin
from polish_exam_trainer.bot.helpers import pick_language, registered_user
from polish_exam_trainer.config import Settings
from polish_exam_trainer.locales.i18n import Translator
from polish_exam_trainer.services.quiz import QuizService


async def handle_dev_quiz(
    message: Message, bot: Bot, session: AsyncSession, settings: Settings, translator: Translator
) -> None:
    """Short quiz from draft questions, to check new content in the real bot."""
    if message.from_user is None:
        return
    user = await registered_user(session, message.from_user.id)
    if user is None:
        await message.answer(translator.t(pick_language(None, message.from_user), "need_start"))
        return
    # The service refuses too if the environment is not development.
    await begin(message, user, bot, session, QuizService(session, settings), translator, dev=True)


def create_router() -> Router:
    router = Router(name="dev")
    router.message.register(handle_dev_quiz, Command("dev_quiz"))
    return router
