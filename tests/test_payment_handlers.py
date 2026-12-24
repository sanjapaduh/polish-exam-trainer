"""Payment commands through the real dispatcher, with Telegram replaced by a recorder."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest
from aiogram import Bot
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import (
    AnswerPreCheckoutQuery,
    RefundStarPayment,
    SendInvoice,
    SendMessage,
    TelegramMethod,
)
from aiogram.types import (
    Chat,
    InlineKeyboardMarkup,
    Message,
    MessageEntity,
    PreCheckoutQuery,
    SuccessfulPayment,
    Update,
)
from aiogram.types import User as TelegramUser
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from polish_exam_trainer.bot.app import build_dispatcher
from polish_exam_trainer.db import models  # noqa: F401  (registers tables)
from polish_exam_trainer.db.base import Base
from polish_exam_trainer.db.models import Event, Purchase
from polish_exam_trainer.domain.start_payload import StartPayload
from polish_exam_trainer.locales.i18n import Translator
from polish_exam_trainer.services.onboarding import OnboardingService
from polish_exam_trainer.services.payments import PaymentService, SaleMode, build_payload
from tests.factories import make_settings
from tests.test_delete_me_handler import RecordingSession

TG_ID = 1001
ADMIN_ID = 9999
T = Translator()
PAYLOAD = build_payload(SaleMode.PRESALE, "2027-03")
# Fixed time so the tests do not depend on today's date: before the presale start.
NOW = datetime(2027, 1, 10, 12, 0, tzinfo=UTC)


class PaymentRecorder(RecordingSession):
    """Also answers invoices, pre-checkout answers and refunds."""

    async def make_request(
        self,
        bot: Bot,
        method: TelegramMethod[Any],
        timeout: int | None = None,  # noqa: ASYNC109  (signature required by aiogram)
    ) -> Any:
        if isinstance(method, SendInvoice):
            self.requests.append(method)
            return Message(
                message_id=11, date=datetime.now(UTC), chat=Chat(id=TG_ID, type="private")
            )
        if isinstance(method, AnswerPreCheckoutQuery | RefundStarPayment):
            self.requests.append(method)
            return True
        return await super().make_request(bot, method, timeout)

    def sent(self, kind: type[Any]) -> list[Any]:
        return [m for m in self.requests if isinstance(m, kind)]


@pytest.fixture
async def session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def user_of(telegram_id: int = TG_ID) -> TelegramUser:
    return TelegramUser(id=telegram_id, is_bot=False, first_name="Alice", language_code="ru")


def command(update_id: int, text: str, telegram_id: int = TG_ID) -> Update:
    name = text.split()[0]
    return Update(
        update_id=update_id,
        message=Message(
            message_id=update_id,
            date=datetime.now(UTC),
            chat=Chat(id=telegram_id, type="private"),
            from_user=user_of(telegram_id),
            text=text,
            entities=[MessageEntity(type="bot_command", offset=0, length=len(name))],
        ),
    )


def pre_checkout(update_id: int, payload: str = PAYLOAD, amount: int = 500) -> Update:
    return Update(
        update_id=update_id,
        pre_checkout_query=PreCheckoutQuery(
            id=f"q{update_id}",
            from_user=user_of(),
            currency="XTR",
            total_amount=amount,
            invoice_payload=payload,
        ),
    )


def successful_payment(update_id: int, charge_id: str = "charge-1") -> Update:
    return Update(
        update_id=update_id,
        message=Message(
            message_id=update_id,
            date=datetime.now(UTC),
            chat=Chat(id=TG_ID, type="private"),
            from_user=user_of(),
            successful_payment=SuccessfulPayment(
                currency="XTR",
                total_amount=500,
                invoice_payload=PAYLOAD,
                telegram_payment_charge_id=charge_id,
                provider_payment_charge_id="",
            ),
        ),
    )


async def start(
    session_factory: async_sessionmaker[AsyncSession], *, terms: bool = True, **settings: Any
) -> tuple[Any, Bot, PaymentRecorder]:
    async with session_factory() as session:
        user = await OnboardingService(session).accept_consent(
            TG_ID, language="ru", payload=StartPayload(source="facebook_01")
        )
        if terms:
            await PaymentService(session, make_settings(), clock=lambda: NOW).accept_terms(user)
    recorder = PaymentRecorder()
    bot = Bot("123456:TEST", session=recorder)
    values: dict[str, Any] = {"admin_ids": [ADMIN_ID]}
    values.update(settings)
    dispatcher = build_dispatcher(
        make_settings(**values), MemoryStorage(), session_factory, clock=lambda: NOW
    )
    return dispatcher, bot, recorder


async def purchases(session_factory: async_sessionmaker[AsyncSession]) -> int:
    async with session_factory() as session:
        return int((await session.execute(select(func.count()).select_from(Purchase))).scalar_one())


def buttons(markup: Any) -> list[Any]:
    assert isinstance(markup, InlineKeyboardMarkup)
    return [button for row in markup.inline_keyboard for button in row]


async def test_terms_command_says_stars_are_returned_not_money(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    dispatcher, bot, recorder = await start(session_factory)

    await dispatcher.feed_update(bot, command(1, "/terms"))

    [text] = recorder.texts()
    assert T.t("ru", "stars_not_money") in text
    assert "/paysupport" in text


async def test_buy_when_nothing_is_on_sale(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    dispatcher, bot, recorder = await start(session_factory)

    await dispatcher.feed_update(bot, command(1, "/buy"))

    assert recorder.texts() == [T.t("ru", "sale_not_open")]
    async with session_factory() as session:
        names = list((await session.execute(select(Event.name))).scalars())
    assert "paywall_viewed" in names


async def test_presale_offer_shows_date_terms_and_sessions(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    dispatcher, bot, recorder = await start(session_factory, presale_enabled=True)

    await dispatcher.feed_update(bot, command(1, "/buy"))

    [offer] = recorder.sent(SendMessage)
    assert "01.02.2027" in offer.text
    assert "500" in offer.text
    assert T.t("ru", "stars_not_money") in offer.text
    assert "zł" not in offer.text
    assert len(buttons(offer.reply_markup)) >= 1


async def test_pre_checkout_is_refused_when_nothing_is_on_sale(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    dispatcher, bot, recorder = await start(session_factory)

    await dispatcher.feed_update(bot, pre_checkout(1))

    [answer] = recorder.sent(AnswerPreCheckoutQuery)
    assert answer.ok is False
    assert answer.error_message


async def test_pre_checkout_is_accepted_for_a_valid_presale_payment(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    dispatcher, bot, recorder = await start(session_factory, presale_enabled=True)

    await dispatcher.feed_update(bot, pre_checkout(1))

    [answer] = recorder.sent(AnswerPreCheckoutQuery)
    assert answer.ok is True


async def test_successful_payment_twice_creates_one_purchase(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    dispatcher, bot, recorder = await start(session_factory, presale_enabled=True)

    await dispatcher.feed_update(bot, successful_payment(1))
    await dispatcher.feed_update(bot, successful_payment(2))

    assert await purchases(session_factory) == 1
    assert recorder.texts()


async def test_paysupport_offers_a_refund_when_allowed(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    dispatcher, bot, recorder = await start(session_factory, presale_enabled=True)
    await dispatcher.feed_update(bot, successful_payment(1))

    await dispatcher.feed_update(bot, command(2, "/paysupport"))

    support = recorder.sent(SendMessage)[-1]
    assert T.t("ru", "paysupport_text") in support.text
    assert any(b.callback_data for b in buttons(support.reply_markup))


async def test_delete_me_with_a_purchase_warns_and_offers_a_refund(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    dispatcher, bot, recorder = await start(session_factory, presale_enabled=True)
    await dispatcher.feed_update(bot, successful_payment(1))

    await dispatcher.feed_update(bot, command(2, "/delete_me"))

    warning = recorder.sent(SendMessage)[-1]
    assert T.t("ru", "delete_with_purchase_warning") in warning.text
    assert len(buttons(warning.reply_markup)) == 3  # refund, delete anyway, cancel


async def test_refund_command_is_admin_only(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    dispatcher, bot, recorder = await start(session_factory, presale_enabled=True)
    await dispatcher.feed_update(bot, successful_payment(1))

    await dispatcher.feed_update(bot, command(2, "/refund charge-1"))
    assert recorder.sent(RefundStarPayment) == []

    await dispatcher.feed_update(bot, command(3, "/refund charge-1", telegram_id=ADMIN_ID))
    [refund] = recorder.sent(RefundStarPayment)
    assert (refund.user_id, refund.telegram_payment_charge_id) == (TG_ID, "charge-1")
