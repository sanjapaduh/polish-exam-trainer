"""Admin-only commands. For anyone else they behave as if they did not exist."""

from collections.abc import Callable
from datetime import datetime

from aiogram import Router, html
from aiogram.filters import Command, CommandObject
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.config import Settings
from polish_exam_trainer.locales.i18n import Translator
from polish_exam_trainer.services.stats import FunnelRow, StatsService, total


def percent(part: int, whole: int) -> str:
    return f"{round(100 * part / whole)}%" if whole else "–"


def render_stats(t: Translator, language: str, rows: list[FunnelRow], days: int | None) -> str:
    """A monospace table; conversion of each step is counted from consent."""
    header = t.t(language, "stats_title_days", days=days) if days else t.t(language, "stats_title")
    if not rows:
        return f"{header}\n\n{t.t(language, 'stats_empty')}"
    lines = [f"{'source':<16}{'cons':>6}{'start':>6}{'done':>6}{'share':>6}{'ref':>5}{'wait':>5}"]
    for row in [*rows, total(rows)]:
        lines.append(
            f"{row.source[:15]:<16}{row.consent:>6}{row.started:>6}{row.finished:>6}"
            f"{row.shared:>6}{row.referred:>5}{row.waitlist:>5}"
        )
    summary = total(rows)
    conversion = t.t(
        language,
        "stats_conversion",
        started=percent(summary.started, summary.consent),
        finished=percent(summary.finished, summary.consent),
        shared=percent(summary.shared, summary.consent),
        starts=summary.starts,
    )
    table = html.quote("\n".join(lines))
    return f"{header}\n<pre>{table}</pre>\n{conversion}\n{t.t(language, 'stats_legend')}"


async def handle_stats(
    message: Message,
    command: CommandObject,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
    clock: Callable[[], datetime],
) -> None:
    if message.from_user is None or message.from_user.id not in settings.admin_ids:
        return
    days = int(command.args) if command.args and command.args.strip().isdigit() else None
    rows = await StatsService(session, clock=clock).funnel(days=days)
    await message.answer(render_stats(translator, settings.default_admin_language, rows, days))


def create_router() -> Router:
    router = Router(name="admin")
    router.message.register(handle_stats, Command("stats"))
    return router
