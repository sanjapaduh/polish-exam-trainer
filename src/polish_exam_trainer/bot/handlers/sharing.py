"""Virality: result card, "send to a friend" via inline mode, referral notices, /review.

Inline mode must be enabled in @BotFather (/setinline), and inline feedback (/setinlinefeedback)
so Telegram reports which result was actually sent; that report is our `result_shared` event.
"""

import logging

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    ChosenInlineResult,
    InlineQuery,
    InlineQueryResultCachedPhoto,
    InlineQueryResultsButton,
    LinkPreviewOptions,
    Message,
)
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.bot.helpers import pick_language, registered_user
from polish_exam_trainer.bot.keyboards import QuizCallback, result_keyboard, share_keyboard
from polish_exam_trainer.bot.rendering import render_review
from polish_exam_trainer.config import Settings
from polish_exam_trainer.db.models import Attempt, User
from polish_exam_trainer.domain.referrals import referral_link
from polish_exam_trainer.locales.i18n import Translator
from polish_exam_trainer.services.access import AccessService
from polish_exam_trainer.services.quiz import AttemptResult, QuizService
from polish_exam_trainer.services.result_card import CardRenderer, card_texts
from polish_exam_trainer.services.review import ReviewService, visible_items
from polish_exam_trainer.services.sharing import SharingService

logger = logging.getLogger(__name__)

NO_PREVIEW = LinkPreviewOptions(is_disabled=True)


async def bot_username(bot: Bot) -> str:
    return (await bot.me()).username or ""


async def share_caption(bot: Bot, user: User, translator: Translator) -> str:
    link = referral_link(await bot_username(bot), user.referral_code)
    return translator.t(pick_language(user, None), "share_caption", link=link)


async def send_result_card(
    message: Message,
    bot: Bot,
    session: AsyncSession,
    attempt: Attempt,
    attempt_result: AttemptResult,
    user: User,
    translator: Translator,
    card_renderer: CardRenderer,
) -> None:
    """Send the PNG card after the result and remember its file_id for sharing.

    The result text is already sent. If the card fails, the user still has the result,
    so the error is only logged (no user data in the log).
    """
    if attempt_result.is_dev:
        return  # draft quizzes are not shared
    language = pick_language(user, None)
    texts = card_texts(translator, language, attempt_result.result, await bot_username(bot))
    # Give the database connection back while the card waits in the queue.
    await session.commit()
    try:
        png = await card_renderer.render(attempt_result.result, texts)
        sent = await message.answer_photo(
            BufferedInputFile(png, filename="result.png"),
            caption=await share_caption(bot, user, translator),
            reply_markup=result_keyboard(translator, language),
        )
    except Exception:
        logger.exception("Could not draw or send the result card")
        return
    if sent.photo:
        await SharingService(session).save_card(attempt, sent.photo[-1].file_id)


async def notify_credited_inviters(bot: Bot, service: QuizService, translator: Translator) -> None:
    """Tell inviters that their detailed review is now open."""
    for inviter in service.credited_inviters:
        try:
            await bot.send_message(
                inviter.telegram_id, translator.t(pick_language(inviter, None), "referral_credited")
            )
        except TelegramAPIError:
            # The inviter may have blocked the bot; the review is open anyway.
            logger.info("Could not notify an inviter about a credited referral")
    service.credited_inviters.clear()


# --- inline mode: "send to a friend" -----------------------------------------------


# Cards made by /dev_card (development only). Kept in memory: they are not real results.
_dev_cards: dict[int, str] = {}
DEV_RESULT_ID = "dev_card"


def remember_dev_card(telegram_id: int, file_id: str) -> None:
    _dev_cards[telegram_id] = file_id


async def handle_inline_query(
    inline_query: InlineQuery,
    bot: Bot,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
) -> None:
    user = await registered_user(session, inline_query.from_user.id)
    language = pick_language(user, inline_query.from_user)
    result_id, card = "result", None
    if user is not None and settings.environment == "development":
        card = _dev_cards.get(user.telegram_id)
        result_id = DEV_RESULT_ID
    if user is not None and card is None:
        result_id, card = "result", await SharingService(session).latest_card(user)

    if user is None or card is None:
        button = InlineQueryResultsButton(
            text=translator.t(language, "share_no_card"), start_parameter="from_inline"
        )
        await inline_query.answer([], cache_time=0, is_personal=True, button=button)
        return

    result = InlineQueryResultCachedPhoto(
        id=result_id,
        photo_file_id=card,
        title=translator.t(language, "share_inline_title"),
        caption=await share_caption(bot, user, translator),
    )
    await inline_query.answer([result], cache_time=0, is_personal=True)


async def handle_chosen_inline_result(chosen: ChosenInlineResult, session: AsyncSession) -> None:
    if chosen.result_id == DEV_RESULT_ID:
        return  # test cards from /dev_card are not analytics
    user = await registered_user(session, chosen.from_user.id)
    if user is not None:
        await SharingService(session).record_share(user)


# --- detailed review ------------------------------------------------------------------


async def send_review(
    message: Message,
    user: User,
    bot: Bot,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
) -> None:
    """Mistakes of the latest finished attempt: the first few for everyone, all after a referral."""
    language = pick_language(user, None)
    review = await ReviewService(session).latest_review(user, language)
    if review is None:
        await message.answer(translator.t(language, "review_none"))
        return

    unlocked = await AccessService(session, settings).has_detailed_review(user)
    shown, hidden = visible_items(review, unlocked=unlocked, free_items=settings.free_review_items)
    for text in render_review(translator, language, len(review.items), shown):
        await message.answer(text, link_preview_options=NO_PREVIEW)

    if hidden:
        link = referral_link(await bot_username(bot), user.referral_code)
        await message.answer(
            translator.t(language, "review_locked", count=hidden, link=link),
            reply_markup=share_keyboard(translator, language),
            link_preview_options=NO_PREVIEW,
        )


async def handle_review_command(
    message: Message, bot: Bot, session: AsyncSession, settings: Settings, translator: Translator
) -> None:
    if message.from_user is None:
        return
    user = await registered_user(session, message.from_user.id)
    if user is None:
        await message.answer(translator.t(pick_language(None, message.from_user), "need_start"))
        return
    await send_review(message, user, bot, session, settings, translator)


async def handle_review_button(
    callback: CallbackQuery,
    bot: Bot,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
) -> None:
    user = await registered_user(session, callback.from_user.id)
    if user is None or not isinstance(callback.message, Message):
        await callback.answer(translator.t(pick_language(None, callback.from_user), "need_start"))
        return
    await callback.answer()
    await send_review(callback.message, user, bot, session, settings, translator)


def create_router() -> Router:
    router = Router(name="sharing")
    router.inline_query.register(handle_inline_query)
    router.chosen_inline_result.register(handle_chosen_inline_result)
    router.message.register(handle_review_command, Command("review"))
    router.callback_query.register(handle_review_button, QuizCallback.filter(F.action == "review"))
    return router
