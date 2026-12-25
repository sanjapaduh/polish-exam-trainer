"""Citizenship quiz in Telegram: rules, questions with A-D buttons, result.

Progress lives in the database, not in the dialog state, so the quiz survives bot restarts
and Redis expiry. One message is edited from question to question to keep the chat clean.
"""

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.bot.handlers.sharing import (
    notify_credited_inviters,
    send_result_card,
    send_review,
)
from polish_exam_trainer.bot.helpers import pick_language, registered_user
from polish_exam_trainer.bot.keyboards import (
    AnswerCallback,
    QuizCallback,
    answer_keyboard,
    single_button,
)
from polish_exam_trainer.bot.rendering import (
    minutes_left,
    render_intro,
    render_question,
    render_result,
)
from polish_exam_trainer.config import Settings
from polish_exam_trainer.db.models import Attempt, User
from polish_exam_trainer.locales.i18n import Translator
from polish_exam_trainer.services.quiz import AnswerOutcome, NotEnoughQuestionsError, QuizService
from polish_exam_trainer.services.result_card import CardRenderer


async def send_intro(
    message: Message,
    user: User,
    bot: Bot,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
) -> None:
    language = pick_language(user, None)
    service = QuizService(session, settings)
    active = await service.get_active_attempt(user)
    await notify_credited_inviters(bot, service, translator)  # an expired attempt may finish here
    if active is not None:
        remaining = active.deadline_at - service.now()
        text = translator.t(language, "quiz_resume", minutes=minutes_left(remaining))
        button = translator.t(language, "quiz_continue_button")
    else:
        text = render_intro(translator, language, settings.citizenship_quiz)
        button = translator.t(language, "quiz_start_button")
    await message.answer(text, reply_markup=single_button(button, "start"))


async def show_next(
    message: Message,
    attempt: Attempt,
    user: User,
    bot: Bot,
    session: AsyncSession,
    service: QuizService,
    translator: Translator,
    *,
    edit: bool,
    card_renderer: CardRenderer | None = None,
) -> None:
    """Show the next question, or the result and the result card if the attempt is over."""
    language = pick_language(user, None)
    view = await service.next_question(attempt, language)
    result = None
    if view is not None:
        text = render_question(translator, language, view)
        markup = answer_keyboard(view.answer_id)
    else:
        result = await service.get_result(attempt, language)
        text = render_result(translator, language, result)
        markup = single_button(translator.t(language, "quiz_retry_button"), "intro")

    if edit:
        await message.edit_text(text, reply_markup=markup)
    else:
        await message.answer(text, reply_markup=markup)

    if result is not None:
        # Texts first, the card last: it may wait in the drawing queue.
        await send_review(message, user, bot, session, service.settings, translator)
        if card_renderer is not None:  # None only where a quiz cannot end (its first question)
            await send_result_card(
                message, bot, session, attempt, result, user, translator, card_renderer
            )
    await notify_credited_inviters(bot, service, translator)


async def begin(
    message: Message,
    user: User,
    bot: Bot,
    session: AsyncSession,
    service: QuizService,
    translator: Translator,
    *,
    dev: bool = False,
) -> None:
    language = pick_language(user, None)
    try:
        attempt = await service.start_attempt(user, dev=dev)
    except NotEnoughQuestionsError:
        await message.answer(translator.t(language, "quiz_not_enough_questions"))
        return
    await show_next(message, attempt, user, bot, session, service, translator, edit=False)


async def handle_quiz_command(
    message: Message, bot: Bot, session: AsyncSession, settings: Settings, translator: Translator
) -> None:
    if message.from_user is None:
        return
    user = await registered_user(session, message.from_user.id)
    if user is None:
        await message.answer(translator.t(pick_language(None, message.from_user), "need_start"))
        return
    await send_intro(message, user, bot, session, settings, translator)


async def handle_intro_button(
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
    await send_intro(callback.message, user, bot, session, settings, translator)


async def handle_start_button(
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
    await callback.message.edit_reply_markup(reply_markup=None)
    await begin(callback.message, user, bot, session, QuizService(session, settings), translator)


async def handle_answer(
    callback: CallbackQuery,
    callback_data: AnswerCallback,
    bot: Bot,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
    card_renderer: CardRenderer,
) -> None:
    user = await registered_user(session, callback.from_user.id)
    if user is None or not isinstance(callback.message, Message):
        await callback.answer(translator.t(pick_language(None, callback.from_user), "need_start"))
        return
    language = pick_language(user, None)
    if not 0 <= callback_data.option <= 3:
        await callback.answer(translator.t(language, "answer_not_accepted"))
        return

    service = QuizService(session, settings)
    reply = await service.answer(user, callback_data.answer_id, callback_data.option)

    if reply.attempt is None or reply.outcome in (
        AnswerOutcome.ALREADY_ANSWERED,
        AnswerOutcome.ATTEMPT_FINISHED,
        AnswerOutcome.NOT_FOUND,
    ):
        await callback.answer(translator.t(language, "answer_not_accepted"), show_alert=True)
        return

    await callback.answer()
    # ACCEPTED shows the next question; TIME_IS_UP shows the result.
    await show_next(
        callback.message,
        reply.attempt,
        user,
        bot,
        session,
        service,
        translator,
        edit=True,
        card_renderer=card_renderer,
    )


def create_router() -> Router:
    router = Router(name="quiz")
    router.message.register(handle_quiz_command, Command("quiz"))
    router.callback_query.register(handle_intro_button, QuizCallback.filter(F.action == "intro"))
    router.callback_query.register(handle_start_button, QuizCallback.filter(F.action == "start"))
    router.callback_query.register(handle_answer, AnswerCallback.filter())
    return router
