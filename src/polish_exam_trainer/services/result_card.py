"""Shareable result card: PNG 1080x1350 with the verdict and a bar per section.

The card holds no personal data: no name, no Telegram ID, only scores and the bot link.
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from polish_exam_trainer.domain.quiz_rules import QuizResult
from polish_exam_trainer.locales.i18n import Translator

CARD_SIZE = (1080, 1350)
FONT_PATH = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "DejaVuSans.ttf"

WHITE = (255, 255, 255)
BACKGROUND = (247, 247, 245)
POLISH_RED = (220, 20, 60)
TEXT = (33, 37, 41)
MUTED = (108, 117, 125)
BAR_EMPTY = (222, 226, 230)
GREEN = (27, 135, 63)
RED = (200, 35, 51)

MARGIN = 80


@dataclass(frozen=True)
class CardTexts:
    title: str
    verdict: str
    section_titles: list[str]
    threshold_template: str  # e.g. "нужно {threshold}"
    disclaimer: str
    call_to_action: str


def card_texts(
    translator: Translator, language: str, result: QuizResult, bot_username: str
) -> CardTexts:
    t = translator.t
    return CardTexts(
        title=t(language, "card_title"),
        verdict=t(language, "card_verdict_passed" if result.passed else "card_verdict_failed"),
        section_titles=[t(language, f"section_{s.section}") for s in result.sections],
        threshold_template=t(language, "card_threshold"),
        disclaimer=t(language, "card_disclaimer"),
        call_to_action=t(language, "card_call_to_action", bot=bot_username),
    )


def _font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_PATH), size)


def _wrap(
    draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, width: int
) -> list[str]:
    """Split text into lines that fit into `width` pixels."""
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if draw.textlength(candidate, font=font) <= width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def _draw_lines(
    draw: ImageDraw.ImageDraw,
    lines: list[str],
    font: ImageFont.FreeTypeFont,
    top: int,
    fill: tuple[int, int, int],
    *,
    line_height: int,
    bold: bool = False,
) -> int:
    """Draw centered lines; return the y below the last line."""
    for line in lines:
        x = (CARD_SIZE[0] - draw.textlength(line, font=font)) / 2
        stroke = 1 if bold else 0
        draw.text((x, top), line, font=font, fill=fill, stroke_width=stroke, stroke_fill=fill)
        top += line_height
    return top


def render_result_card(result: QuizResult, texts: CardTexts) -> bytes:
    image = Image.new("RGB", CARD_SIZE, BACKGROUND)
    draw = ImageDraw.Draw(image)
    width = CARD_SIZE[0] - 2 * MARGIN

    # Header: red band with the quiz title.
    draw.rectangle((0, 0, CARD_SIZE[0], 300), fill=POLISH_RED)
    title_font = _font(56)
    title_lines = _wrap(draw, texts.title, title_font, width)
    title_top = (300 - len(title_lines) * 72) // 2
    _draw_lines(draw, title_lines, title_font, title_top, WHITE, line_height=72, bold=True)

    # Verdict: large if it fits on one line, smaller on two lines.
    verdict_font = _font(88)
    verdict_lines = _wrap(draw, texts.verdict, verdict_font, width)
    if len(verdict_lines) > 1:
        verdict_font = _font(64)
        verdict_lines = _wrap(draw, texts.verdict, verdict_font, width)
    line_height = int(verdict_font.size * 1.2)
    verdict_color = GREEN if result.passed else RED
    y = _draw_lines(
        draw, verdict_lines, verdict_font, 350, verdict_color, line_height=line_height, bold=True
    )

    # One bar per section, with a tick at the pass threshold.
    label_font = _font(38)
    small_font = _font(30)
    y += 40
    for section, title in zip(result.sections, texts.section_titles, strict=True):
        for line in _wrap(draw, title, label_font, width - 160):
            draw.text((MARGIN, y), line, font=label_font, fill=TEXT)
            y += 48
        score = f"{section.correct}/{section.total}"
        score_x = CARD_SIZE[0] - MARGIN - draw.textlength(score, font=label_font)
        draw.text(
            (score_x, y - 48), score, font=label_font, fill=TEXT, stroke_width=1, stroke_fill=TEXT
        )

        bar_top, bar_bottom = y + 8, y + 44
        draw.rounded_rectangle((MARGIN, bar_top, MARGIN + width, bar_bottom), 18, fill=BAR_EMPTY)
        filled = int(width * section.correct / section.total)
        if filled > 0:
            color = GREEN if section.passed else RED
            draw.rounded_rectangle((MARGIN, bar_top, MARGIN + filled, bar_bottom), 18, fill=color)
        tick_x = MARGIN + int(width * section.pass_threshold / section.total)
        draw.line((tick_x, bar_top - 10, tick_x, bar_bottom + 10), fill=TEXT, width=4)

        threshold = texts.threshold_template.format(threshold=section.pass_threshold)
        draw.text((MARGIN, bar_bottom + 12), threshold, font=small_font, fill=MUTED)
        y = bar_bottom + 66

    # Footer: call to action and the disclaimer.
    cta_font = _font(44)
    footer_font = _font(28)
    disclaimer_lines = _wrap(draw, texts.disclaimer, footer_font, width)
    footer_top = CARD_SIZE[1] - 60 - len(disclaimer_lines) * 38
    _draw_lines(draw, disclaimer_lines, footer_font, footer_top, MUTED, line_height=38)
    _draw_lines(
        draw,
        _wrap(draw, texts.call_to_action, cta_font, width),
        cta_font,
        footer_top - 90,
        POLISH_RED,
        line_height=56,
        bold=True,
    )

    buffer = BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


class CardRenderer:
    """Draws result cards in a queue: at most `limit` at a time, in its own threads.

    Pillow keeps its image buffers outside Python's heap, and every thread that draws keeps
    its own memory arena. Under load (measured: 20 users at 0.25 CPU) drawing in the shared
    thread pool grew the bot by ~120 MB. A small fixed pool keeps memory flat; the other
    cards wait in the queue, and the event loop keeps answering everyone meanwhile.
    """

    def __init__(self, limit: int = 1) -> None:
        self.limit = limit
        self._pool = ThreadPoolExecutor(max_workers=limit, thread_name_prefix="card")

    async def render(self, result: QuizResult, texts: CardTexts) -> bytes:
        loop = asyncio.get_running_loop()
        # Looked up at call time, so tests can swap the drawing function.
        return await loop.run_in_executor(self._pool, render_result_card, result, texts)
