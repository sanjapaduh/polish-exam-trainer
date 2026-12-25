"""Load test inside the bot container: N users take the quiz at the same time.

Telegram is replaced by a local stub; PostgreSQL and Redis are the real ones from compose.
Each user presses the real buttons (start, then A-D) through the dispatcher, like updates
from Telegram, with a pause between answers. Prints latency percentiles as JSON.

    python /loadtest/quiz_load.py seed --history-users 3000
    python /loadtest/quiz_load.py run --users 20 --think 0.6
    python /loadtest/quiz_load.py card
"""

import argparse
import asyncio
import json
import random
import statistics
import sys
import time
from datetime import UTC, datetime
from typing import Any

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.fsm.storage.redis import RedisStorage
from aiogram.methods import EditMessageText, GetMe, SendMessage, SendPhoto, TelegramMethod
from aiogram.types import (
    CallbackQuery,
    Chat,
    InlineKeyboardMarkup,
    Message,
    MessageEntity,
    PhotoSize,
    Update,
)
from aiogram.types import User as TgUser
from sqlalchemy import text

from polish_exam_trainer.bot.app import build_dispatcher
from polish_exam_trainer.bot.rate_limit import RedisCounter
from polish_exam_trainer.config import Settings
from polish_exam_trainer.db.models import Question, QuestionStatus
from polish_exam_trainer.db.session import create_engine, create_session_factory
from polish_exam_trainer.domain.quiz_rules import CURRENT_EVENTS, HISTORY, VALUES
from polish_exam_trainer.domain.start_payload import StartPayload
from polish_exam_trainer.services.onboarding import OnboardingService

FIRST_USER = 700_000


class StubTelegram(BaseSession):
    """Answers every Bot API call locally; remembers the last keyboard per chat."""

    def __init__(self) -> None:
        super().__init__()
        self.keyboards: dict[int, InlineKeyboardMarkup | None] = {}
        # When the result text ("try again" button) and the card reached each chat.
        self.result_at: dict[int, float] = {}
        self.card_at: dict[int, float] = {}

    async def close(self) -> None:
        pass

    async def make_request(
        self,
        bot: Bot,
        method: TelegramMethod[Any],
        timeout: int | None = None,  # noqa: ASYNC109  (signature required by aiogram)
    ) -> Any:
        if isinstance(method, GetMe):
            return TgUser(id=1, is_bot=True, first_name="Bot", username="load_bot")
        chat_id = int(getattr(method, "chat_id", 0) or 0)
        if isinstance(method, SendMessage | EditMessageText | SendPhoto):
            markup = getattr(method, "reply_markup", None)
            if isinstance(markup, InlineKeyboardMarkup) and chat_id:
                self.keyboards[chat_id] = markup
                if any(
                    b.callback_data == "quiz:intro" for row in markup.inline_keyboard for b in row
                ):
                    self.result_at[chat_id] = time.perf_counter()
            if isinstance(method, SendPhoto):
                self.card_at[chat_id] = time.perf_counter()
            photo = (
                [PhotoSize(file_id="f", file_unique_id="u", width=1080, height=1350)]
                if isinstance(method, SendPhoto)
                else None
            )
            return Message(
                message_id=1,
                date=datetime.now(UTC),
                chat=Chat(id=chat_id or 1, type="private"),
                text=getattr(method, "text", None),
                photo=photo,
            )
        return True

    async def stream_content(self, *args: Any, **kwargs: Any) -> Any:  # pragma: no cover
        yield b""


def tg_user(telegram_id: int) -> TgUser:
    return TgUser(id=telegram_id, is_bot=False, first_name="L", language_code="ru")


def command(update_id: int, telegram_id: int, text_: str) -> Update:
    return Update(
        update_id=update_id,
        message=Message(
            message_id=update_id,
            date=datetime.now(UTC),
            chat=Chat(id=telegram_id, type="private"),
            from_user=tg_user(telegram_id),
            text=text_,
            entities=[MessageEntity(type="bot_command", offset=0, length=len(text_))],
        ),
    )


def press(update_id: int, telegram_id: int, data: str) -> Update:
    return Update(
        update_id=update_id,
        callback_query=CallbackQuery(
            id=str(update_id),
            from_user=tg_user(telegram_id),
            chat_instance="c",
            data=data,
            message=Message(
                message_id=1, date=datetime.now(UTC), chat=Chat(id=telegram_id, type="private")
            ),
        ),
    )


async def seed(settings: Settings, history_users: int) -> None:
    engine = create_engine(settings.database_url)
    factory = create_session_factory(engine)
    async with factory() as session:
        existing = (await session.execute(text("select count(*) from questions"))).scalar_one()
        if not existing or existing < 56:
            for section, count in ((HISTORY, 40), (CURRENT_EVENTS, 8), (VALUES, 8)):
                for n in range(count):
                    code = f"load-{section[:4]}-{n}"
                    content = {
                        lang: {
                            "text": f"Вопрос {code}: какой вариант верный? " * 2,
                            "options": [f"Вариант {k} для {code}" for k in "ABCD"],
                            "explanation": f"Объяснение к {code}. " * 4,
                        }
                        for lang in ("ru", "uk")
                    }
                    session.add(
                        Question(
                            code=code,
                            exam_type="citizenship",
                            section=section,
                            status=QuestionStatus.REVIEWED,
                            correct_option=0,
                            content=content,
                            source_url="https://example.org/source",
                        )
                    )
            await session.commit()
        # Past users with one finished attempt each, to give the backup a realistic size.
        await session.execute(
            text("""
            insert into users (telegram_id, language, referral_code, source, data_consent_at,
                               created_at)
            select 500000 + g, 'ru', 'h' || g, 'facebook_01', now(), now()
            from generate_series(1, :n) g on conflict do nothing"""),
            {"n": history_users},
        )
        await session.execute(
            text("""
            insert into attempts (user_id, exam_type, is_dev, started_at, deadline_at,
                                  finished_at, section_scores, passed)
            select u.id, 'citizenship', false, now(), now(), now(),
                   '{"history_geo_society": 20, "current_events": 4, "values": 4}', true
            from users u where u.telegram_id between 500001 and 500000 + :n
              and not exists (select 1 from attempts a where a.user_id = u.id)"""),
            {"n": history_users},
        )
        await session.execute(
            text("""
            insert into answers (attempt_id, question_id, position, option_order,
                                 selected_option, is_correct, answered_at)
            select a.id, q.id, row_number() over (partition by a.id order by q.id),
                   '[0, 1, 2, 3]', 0, true, now()
            from attempts a cross join lateral (
                select id from questions order by id limit 35) q
            where not exists (select 1 from answers x where x.attempt_id = a.id)""")
        )
        await session.execute(
            text("""
            insert into events (user_id, name, source, created_at)
            select u.id, e.name, 'facebook_01', now() from users u
            cross join (values ('consent_given'), ('quiz_started'), ('quiz_finished')) e(name)
            where u.telegram_id between 500001 and 500000 + :n
              and not exists (select 1 from events x where x.user_id = u.id)"""),
            {"n": history_users},
        )
        await session.commit()
        for table in ("users", "attempts", "answers", "events", "questions"):
            rows = (await session.execute(text(f"select count(*) from {table}"))).scalar_one()
            print(f"{table}: {rows}")
    await engine.dispose()


def rss_mb() -> float:
    with open("/proc/self/status") as status:
        for line in status:
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024
    return 0.0


async def run(
    settings: Settings, users: int, think: float, profile: bool = False, waves: int = 1
) -> dict[str, Any]:
    engine = create_engine(settings.database_url)
    factory = create_session_factory(engine)
    ids = [FIRST_USER + n for n in range(users)]
    async with factory() as session:
        await session.execute(
            text(
                "delete from answers where attempt_id in (select a.id from attempts a "
                "join users u on u.id = a.user_id where u.telegram_id >= :f)"
            ),
            {"f": FIRST_USER},
        )
        await session.execute(
            text(
                "delete from attempts where user_id in "
                "(select id from users where telegram_id >= :f)"
            ),
            {"f": FIRST_USER},
        )
        await session.commit()
        for telegram_id in ids:
            await OnboardingService(session).accept_consent(
                telegram_id, language="ru", payload=StartPayload(source="load")
            )
    storage = RedisStorage.from_url(settings.redis_url, state_ttl=60, data_ttl=60)
    stub = StubTelegram()
    bot = Bot("123456:LOAD", session=stub)
    dispatcher = build_dispatcher(
        settings, storage, factory, rate_counter=RedisCounter(storage.redis)
    )
    answer_ms: list[float] = []
    final_ms: list[float] = []
    result_text_ms: list[float] = []
    card_ms: list[float] = []
    counter = iter(range(1, 10_000_000))
    state = {"in_flight": 0, "renders": 0, "renders_max": 0}

    if profile:
        import gc
        import threading
        import tracemalloc

        from polish_exam_trainer.services import result_card

        tracemalloc.start()
        original_render = result_card.render_result_card

        def counted_render(*args: Any, **kwargs: Any) -> bytes:
            state["renders"] += 1
            state["renders_max"] = max(state["renders_max"], state["renders"])
            try:
                return original_render(*args, **kwargs)
            finally:
                state["renders"] -= 1

        result_card.render_result_card = counted_render  # type: ignore[assignment]

        def snapshot(label: str) -> dict[str, Any]:
            current, peak = tracemalloc.get_traced_memory()
            return {
                "t": label,
                "rss_mb": round(rss_mb(), 1),
                "py_mb": round(current / 2**20, 1),
                "py_peak_mb": round(peak / 2**20, 1),
                "renders": state["renders"],
                "in_flight": state["in_flight"],
                "threads": threading.active_count(),
                "db_checked_out": engine.pool.checkedout(),  # type: ignore[attr-defined]
            }

        async def sampler() -> None:
            started_at = time.perf_counter()
            while True:
                print(
                    "PROF",
                    json.dumps(snapshot(f"{time.perf_counter() - started_at:.0f}")),
                    flush=True,
                )
                await asyncio.sleep(1)

        print("PROF", json.dumps(snapshot("before")), flush=True)
        sampler_task = asyncio.create_task(sampler())

    async def timed(update: Update) -> float:
        started = time.perf_counter()
        state["in_flight"] += 1
        try:
            await dispatcher.feed_update(bot, update)
        finally:
            state["in_flight"] -= 1
        return (time.perf_counter() - started) * 1000

    async def one_user(telegram_id: int) -> None:
        await asyncio.sleep(random.random() * think)
        await timed(command(next(counter), telegram_id, "/quiz"))
        await timed(press(next(counter), telegram_id, "quiz:start"))
        for _ in range(60):
            markup = stub.keyboards.get(telegram_id)
            answers = [
                b.callback_data
                for row in (markup.inline_keyboard if markup else [])
                for b in row
                if b.callback_data and b.callback_data.startswith("ans:")
            ]
            if not answers:
                return
            await asyncio.sleep(think)
            pressed = time.perf_counter()
            elapsed = await timed(press(next(counter), telegram_id, random.choice(answers)))
            after = stub.keyboards.get(telegram_id)
            still_quiz = after is not None and any(
                b.callback_data and b.callback_data.startswith("ans:")
                for row in after.inline_keyboard
                for b in row
            )
            (answer_ms if still_quiz else final_ms).append(elapsed)
            if not still_quiz:
                if telegram_id in stub.result_at:
                    result_text_ms.append((stub.result_at[telegram_id] - pressed) * 1000)
                    print(f"RES {result_text_ms[-1]:.1f}", flush=True)
                if telegram_id in stub.card_at:
                    card_ms.append((stub.card_at[telegram_id] - pressed) * 1000)
                    print(f"CARD {card_ms[-1]:.1f}", flush=True)
            # Printed at once, so the numbers survive even if the process is killed.
            print(f"{'ANS' if still_quiz else 'FIN'} {elapsed:.1f}", flush=True)

    started = time.perf_counter()
    for wave in range(waves):
        await asyncio.gather(*(one_user(telegram_id) for telegram_id in ids))
        if profile:
            gc.collect()
            await asyncio.sleep(3)
            print("PROF", json.dumps(snapshot(f"after-wave-{wave + 1}")), flush=True)
    wall = time.perf_counter() - started
    if profile:
        sampler_task.cancel()
        print("PROF", json.dumps({"renders_max": state["renders_max"]}), flush=True)
        top = tracemalloc.take_snapshot().statistics("filename")[:8]
        for stat in top:
            print("TOP", f"{stat.size / 2**20:.1f} MiB", stat.traceback[0].filename, flush=True)
    await storage.close()
    await engine.dispose()

    def pct(values: list[float], p: float) -> float:
        return round(sorted(values)[min(len(values) - 1, int(len(values) * p))], 1) if values else 0

    return {
        "users": users,
        "finished": len(final_ms),
        "answers": len(answer_ms),
        "wall_s": round(wall, 1),
        "answer_ms": {
            "p50": pct(answer_ms, 0.5),
            "p95": pct(answer_ms, 0.95),
            "max": round(max(answer_ms, default=0), 1),
        },
        "final_ms": {
            "p50": pct(final_ms, 0.5),
            "p95": pct(final_ms, 0.95),
            "max": round(max(final_ms, default=0), 1),
        },
        "result_text_ms": {"p50": pct(result_text_ms, 0.5), "p95": pct(result_text_ms, 0.95)},
        "card_ms": {"p50": pct(card_ms, 0.5), "p95": pct(card_ms, 0.95), "count": len(card_ms)},
        "mean_answer_ms": round(statistics.fmean(answer_ms), 1) if answer_ms else 0,
    }


async def idle(settings: Settings, seconds: int) -> None:
    """The bot process at rest: dispatcher, DB pool and Redis open, no updates."""
    engine = create_engine(settings.database_url)
    storage = RedisStorage.from_url(settings.redis_url)
    build_dispatcher(settings, storage, create_session_factory(engine))
    async with create_session_factory(engine)() as session:
        await session.execute(text("select 1"))
    await asyncio.sleep(seconds)
    await storage.close()
    await engine.dispose()


def card() -> dict[str, float]:
    from polish_exam_trainer.domain.quiz_rules import CITIZENSHIP_RULES, sample_scores, score_quiz
    from polish_exam_trainer.locales.i18n import Translator
    from polish_exam_trainer.services.result_card import card_texts, render_result_card

    result = score_quiz(CITIZENSHIP_RULES, sample_scores(CITIZENSHIP_RULES, 24))
    texts = card_texts(Translator(), "ru", result, "load_bot")
    times = []
    for _ in range(5):
        started = time.perf_counter()
        render_result_card(result, texts)
        times.append((time.perf_counter() - started) * 1000)
    return {"card_ms_min": round(min(times), 1), "card_ms_max": round(max(times), 1)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["seed", "run", "card", "idle"])
    parser.add_argument("--seconds", type=int, default=40)
    parser.add_argument("--profile", action="store_true")
    parser.add_argument("--waves", type=int, default=1)
    parser.add_argument("--users", type=int, default=20)
    parser.add_argument("--think", type=float, default=0.6)
    parser.add_argument("--history-users", type=int, default=3000)
    args = parser.parse_args()
    settings = Settings()
    if args.mode == "seed":
        asyncio.run(seed(settings, args.history_users))
    elif args.mode == "run":
        result = asyncio.run(run(settings, args.users, args.think, args.profile, args.waves))
        print(json.dumps(result))
    elif args.mode == "idle":
        asyncio.run(idle(settings, args.seconds))
    else:
        print(json.dumps(card()))
    sys.stdout.flush()


if __name__ == "__main__":
    main()
