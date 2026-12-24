"""Commands that exist only with ENVIRONMENT=development. Never registered in production."""

import asyncio

from aiogram import Bot, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import BufferedInputFile, Message
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.bot.handlers.quiz import begin
from polish_exam_trainer.bot.handlers.sharing import bot_username, remember_dev_card, share_caption
from polish_exam_trainer.bot.helpers import pick_language, registered_user
from polish_exam_trainer.bot.keyboards import share_keyboard
from polish_exam_trainer.config import Settings
from polish_exam_trainer.domain.quiz_rules import sample_scores, score_quiz
from polish_exam_trainer.locales.i18n import Translator
from polish_exam_trainer.services.quiz import QuizService
from polish_exam_trainer.services.result_card import card_texts, render_result_card

DEFAULT_SAMPLE_TOTAL = 24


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


async def handle_dev_card(
    message: Message,
    command: CommandObject,
    bot: Bot,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
) -> None:
    """Result card with sample scores and the share button, to try sharing without questions."""
    if message.from_user is None:
        return
    user = await registered_user(session, message.from_user.id)
    if user is None:
        await message.answer(translator.t(pick_language(None, message.from_user), "need_start"))
        return
    language = pick_language(user, None)

    rules = settings.citizenship_quiz
    try:
        total = int(command.args) if command.args else DEFAULT_SAMPLE_TOTAL
        scores = sample_scores(rules, total)
    except ValueError:
        await message.answer(translator.t(language, "dev_card_usage"))
        return

    result = score_quiz(rules, scores)
    texts = card_texts(translator, language, result, await bot_username(bot))
    png = await asyncio.to_thread(render_result_card, result, texts)
    caption = (
        f"{translator.t(language, 'draft_label')}\n\n{await share_caption(bot, user, translator)}"
    )
    sent = await message.answer_photo(
        BufferedInputFile(png, filename="sample_result.png"),
        caption=caption,
        reply_markup=share_keyboard(translator, language),
    )
    if sent.photo:
        remember_dev_card(user.telegram_id, sent.photo[-1].file_id)


def create_router() -> Router:
    router = Router(name="dev")
    router.message.register(handle_dev_quiz, Command("dev_quiz"))
    router.message.register(handle_dev_card, Command("dev_card"))
    return router
