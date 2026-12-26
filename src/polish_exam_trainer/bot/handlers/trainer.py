"""/trainer: the B1 trainer (reading and grammar), /progress, and admin /grant and /revoke.

Light on purpose: a few small database queries per press, no images, so the free quiz is not
slowed down on a small server. A typed word (gap tasks) is checked and never stored or logged.
"""

import html
from collections.abc import Callable
from datetime import datetime

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.bot.handlers.payments import fmt_moment, send_offer
from polish_exam_trainer.bot.helpers import pick_language, registered_user
from polish_exam_trainer.bot.keyboards import (
    OPTION_LETTERS,
    OfferCallback,
    TrainerAnswerCallback,
    TrainerCallback,
)
from polish_exam_trainer.config import Settings
from polish_exam_trainer.db.models import B1Training, User
from polish_exam_trainer.domain.b1_rules import SECTIONS
from polish_exam_trainer.locales.i18n import Translator
from polish_exam_trainer.services.trainer import (
    AnswerOutcome,
    Feedback,
    FreeLimitError,
    NoTasksError,
    Progress,
    TrainerClosedError,
    TrainerService,
)

Clock = Callable[[], datetime]


def menu_keyboard(t: Translator, language: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for section in (*SECTIONS[::-1], "all"):  # grammar, reading, all
        builder.button(
            text=t.t(language, f"b1_section_{section}"),
            callback_data=TrainerCallback(action="start", section=section),
        )
    builder.button(
        text=t.t(language, "b1_progress_button"), callback_data=TrainerCallback(action="progress")
    )
    builder.adjust(2, 1, 1)
    return builder.as_markup()


def after_training_keyboard(t: Translator, language: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(
        text=t.t(language, "b1_again_button"), callback_data=TrainerCallback(action="start")
    )
    builder.button(
        text=t.t(language, "b1_progress_button"), callback_data=TrainerCallback(action="progress")
    )
    builder.adjust(1)
    return builder.as_markup()


def offer_keyboard(t: Translator, language: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=t.t(language, "menu_buy_button"), callback_data=OfferCallback())
    return builder.as_markup()


async def send_menu(
    message: Message, user: User, trainer: TrainerService, settings: Settings, t: Translator
) -> None:
    language = pick_language(user, None)
    text = t.t(language, "trainer_menu", size=settings.trainer_training_size)
    left = await trainer.free_left(user)
    if left is not None:
        text += "\n\n" + t.t(language, "b1_free_left", count=left)
    await message.answer(text, reply_markup=menu_keyboard(t, language))


async def send_task(
    message: Message, user: User, trainer: TrainerService, training: B1Training, t: Translator
) -> bool:
    """Send the current task; False if the training is over."""
    language = pick_language(user, None)
    view = await trainer.current_task(training, language)
    if view is None:
        return False
    parts = []
    if view.is_draft:
        parts.append(t.t(language, "draft_label"))
    section = t.t(language, f"b1_section_{view.section}")
    parts.append(
        t.t(language, "b1_task_header", section=section, number=view.position + 1, total=view.total)
    )
    if view.passage:
        parts.append(f"<i>{html.escape(view.passage)}</i>")
    parts.append(f"<b>{html.escape(view.prompt)}</b>")

    markup = None
    if view.kind == "choice" and view.options:
        parts.append(
            "\n".join(
                f"{OPTION_LETTERS[n]}) {html.escape(option)}"
                for n, option in enumerate(view.options)
            )
        )
        builder = InlineKeyboardBuilder()
        for n in range(len(view.options)):
            builder.button(
                text=OPTION_LETTERS[n],
                callback_data=TrainerAnswerCallback(
                    training_id=view.training_id, position=view.position, option=n
                ),
            )
        builder.adjust(len(view.options))
        markup = builder.as_markup()
    else:
        parts.append(t.t(language, "b1_gap_hint"))
    await message.answer("\n\n".join(parts), reply_markup=markup)
    return True


async def send_free_used(
    message: Message, language: str, settings: Settings, t: Translator
) -> None:
    await message.answer(
        t.t(language, "b1_free_used", count=settings.trainer_free_tasks),
        reply_markup=offer_keyboard(t, language),
    )


async def send_feedback(
    message: Message,
    user: User,
    trainer: TrainerService,
    feedback: Feedback,
    settings: Settings,
    t: Translator,
) -> None:
    language = pick_language(user, None)
    verdict = (
        t.t(language, "b1_correct")
        if feedback.correct
        else t.t(language, "b1_wrong", answer=html.escape(feedback.right_answer))
    )
    if feedback.missing_polish_letters:
        verdict += "\n" + t.t(language, "b1_wrong_polish_letters")
    await message.answer(f"{verdict}\n\n{html.escape(feedback.explanation)}")
    training = feedback.training
    if training is None:
        return
    if not feedback.finished:
        await send_task(message, user, trainer, training, t)
        return
    await message.answer(
        t.t(
            language,
            "b1_summary",
            correct=training.correct_count,
            total=len(training.task_ids),
        ),
        reply_markup=after_training_keyboard(t, language),
    )
    if await trainer.free_left(user) == 0:
        await send_free_used(message, language, settings, t)


def render_progress(t: Translator, language: str, progress: Progress) -> str:
    lines = [t.t(language, "b1_progress_title")]
    if progress.answered == 0:
        lines.append(t.t(language, "b1_progress_empty"))
        return "\n\n".join(lines)
    for section in SECTIONS:
        correct, total = progress.sections.get(section, (0, 0))
        if total == 0:
            continue
        mark = t.t(
            language, "b1_progress_pass" if progress.passed(section) else "b1_progress_below"
        )
        lines.append(
            t.t(
                language,
                "b1_progress_section",
                section=t.t(language, f"b1_section_{section}"),
                correct=correct,
                total=total,
                percent=round(100 * correct / total),
                mark=mark,
            )
        )
    if progress.weak_topics:
        names = ", ".join(t.t(language, f"b1_topic_{topic}") for topic in progress.weak_topics)
        lines.append(t.t(language, "b1_progress_weak", topics=names))
    else:
        lines.append(t.t(language, "b1_progress_no_weak"))
    lines.append(t.t(language, "b1_progress_due", count=progress.due_reviews))
    return "\n\n".join(lines)


# --- handlers ------------------------------------------------------------------------


async def handle_trainer_command(
    message: Message,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
    clock: Clock,
) -> None:
    if message.from_user is None:
        return
    user = await registered_user(session, message.from_user.id)
    if user is None:
        await message.answer(translator.t(pick_language(None, message.from_user), "need_start"))
        return
    trainer = TrainerService(session, settings, clock=clock)
    if not await trainer.can_open(user):
        await message.answer(translator.t(pick_language(user, None), "trainer_closed"))
        await send_offer(message, user, session, settings, translator, clock)
        return
    active = await trainer.active_training(user)
    if active is not None and await send_task(message, user, trainer, active, translator):
        return  # continue where the user stopped, also after a restart
    await send_menu(message, user, trainer, settings, translator)


async def handle_trainer_button(
    callback: CallbackQuery,
    callback_data: TrainerCallback,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
    clock: Clock,
) -> None:
    user = await registered_user(session, callback.from_user.id)
    await callback.answer()
    if user is None or not isinstance(callback.message, Message):
        return
    message = callback.message
    language = pick_language(user, None)
    trainer = TrainerService(session, settings, clock=clock)

    if callback_data.action == "progress":
        await message.answer(render_progress(translator, language, await trainer.progress(user)))
        return
    section = None if callback_data.section == "all" else callback_data.section
    try:
        training = await trainer.start(user, section)
    except TrainerClosedError:
        await message.answer(translator.t(language, "trainer_closed"))
        await send_offer(message, user, session, settings, translator, clock)
        return
    except FreeLimitError:
        await send_free_used(message, language, settings, translator)
        return
    except NoTasksError:
        await message.answer(translator.t(language, "b1_no_tasks"))
        return
    await send_task(message, user, trainer, training, translator)


async def handle_answer_button(
    callback: CallbackQuery,
    callback_data: TrainerAnswerCallback,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
    clock: Clock,
) -> None:
    user = await registered_user(session, callback.from_user.id)
    if user is None or not isinstance(callback.message, Message):
        await callback.answer(translator.t(pick_language(None, callback.from_user), "need_start"))
        return
    language = pick_language(user, None)
    trainer = TrainerService(session, settings, clock=clock)
    feedback = await trainer.answer(
        user,
        callback_data.training_id,
        callback_data.position,
        option=callback_data.option,
        language=language,
    )
    if feedback.outcome != AnswerOutcome.ACCEPTED:
        await callback.answer(translator.t(language, "answer_not_accepted"))
        return
    await callback.answer()
    await callback.message.edit_reply_markup(reply_markup=None)
    await send_feedback(callback.message, user, trainer, feedback, settings, translator)


async def handle_typed_answer(
    message: Message,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
    clock: Clock,
) -> None:
    """Plain text is an answer only while a gap task waits for one; otherwise it is ignored."""
    if message.from_user is None or message.text is None:
        return
    user = await registered_user(session, message.from_user.id)
    if user is None:
        return
    trainer = TrainerService(session, settings, clock=clock)
    training = await trainer.active_training(user)
    if training is None:
        return
    language = pick_language(user, None)
    view = await trainer.current_task(training, language)
    if view is None or view.kind != "gap":
        return
    feedback = await trainer.answer(
        user, training.id, view.position, text=message.text, language=language
    )
    if feedback.outcome == AnswerOutcome.ACCEPTED:
        await send_feedback(message, user, trainer, feedback, settings, translator)


async def handle_progress_command(
    message: Message,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
    clock: Clock,
) -> None:
    if message.from_user is None:
        return
    user = await registered_user(session, message.from_user.id)
    if user is None:
        await message.answer(translator.t(pick_language(None, message.from_user), "need_start"))
        return
    progress = await TrainerService(session, settings, clock=clock).progress(user)
    await message.answer(render_progress(translator, pick_language(user, None), progress))


async def handle_grant(
    message: Message,
    command: CommandObject,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
    clock: Clock,
) -> None:
    """/grant <telegram_id> [days] and /revoke <telegram_id>: admins only, silent for others."""
    if message.from_user is None or message.from_user.id not in settings.admin_ids:
        return
    language = settings.default_admin_language
    args = (command.args or "").split()
    days = settings.trainer_grant_days
    if not args or not args[0].isdigit() or (len(args) > 1 and not args[1].isdigit()):
        await message.answer(html.escape(translator.t(language, "admin_grant_usage")))
        return
    telegram_id = int(args[0])
    trainer = TrainerService(session, settings, clock=clock)
    if command.command == "revoke":
        key = "admin_revoke_done" if await trainer.revoke(telegram_id) else "admin_revoke_none"
        await message.answer(translator.t(language, key, telegram_id=telegram_id))
        return
    if len(args) > 1:
        days = max(1, int(args[1]))
    until = await trainer.grant(telegram_id, days=days, granted_by=message.from_user.id)
    if until is None:
        await message.answer(translator.t(language, "admin_grant_unknown", telegram_id=telegram_id))
        return
    await message.answer(
        translator.t(language, "admin_grant_done", telegram_id=telegram_id, until=fmt_moment(until))
    )


def create_router() -> Router:
    router = Router(name="trainer")
    router.message.register(handle_trainer_command, Command("trainer"))
    router.message.register(handle_progress_command, Command("progress"))
    router.message.register(handle_grant, Command("grant", "revoke"))
    router.callback_query.register(handle_trainer_button, TrainerCallback.filter())
    router.callback_query.register(handle_answer_button, TrainerAnswerCallback.filter())
    # Last: plain text that is not a command (only gap answers are taken).
    router.message.register(handle_typed_answer, F.text, ~F.text.startswith("/"))
    return router
