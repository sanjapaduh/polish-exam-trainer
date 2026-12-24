"""Turn quiz data into message texts. Question texts are escaped: they come from files."""

import math
from datetime import timedelta

from aiogram import html

from polish_exam_trainer.bot.keyboards import OPTION_LETTERS
from polish_exam_trainer.domain.quiz_rules import QuizRules
from polish_exam_trainer.locales.i18n import Translator
from polish_exam_trainer.services.quiz import AttemptResult, QuestionView
from polish_exam_trainer.services.review import DetailedReview

# Telegram allows 4096 characters per message; keep the mistakes list well below that.
MAX_MISTAKES_SHOWN = 10
MAX_QUESTION_CHARS = 120
# The detailed review is split into several messages of at most this size.
MAX_REVIEW_MESSAGE_CHARS = 3500


def minutes_left(remaining: timedelta) -> int:
    return max(1, math.ceil(remaining.total_seconds() / 60))


def shorten(text: str, limit: int = MAX_QUESTION_CHARS) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def render_intro(t: Translator, language: str, rules: QuizRules) -> str:
    sections = "\n".join(
        t.t(
            language,
            "quiz_intro_section",
            title=t.t(language, f"section_{rule.section}"),
            threshold=rule.pass_threshold,
            questions=rule.questions,
        )
        for rule in rules.sections
    )
    intro = t.t(
        language,
        "quiz_intro",
        questions=rules.total_questions,
        minutes=rules.time_limit_minutes,
        sections=sections,
    )
    return f"{intro}\n\n{t.t(language, 'disclaimer_unofficial')}"


def render_question(t: Translator, language: str, view: QuestionView) -> str:
    options = "\n".join(
        f"<b>{letter})</b> {html.quote(option)}"
        for letter, option in zip(OPTION_LETTERS, view.options, strict=True)
    )
    text = t.t(
        language,
        "quiz_question",
        position=view.position,
        total=view.total,
        section=t.t(language, f"section_{view.section}"),
        minutes=minutes_left(view.remaining),
        text=html.quote(view.text),
        options=options,
    )
    return f"{t.t(language, 'draft_label')}\n\n{text}" if view.is_draft else text


def render_result(t: Translator, language: str, attempt_result: AttemptResult) -> str:
    result = attempt_result.result
    lines = []
    if attempt_result.is_dev:
        lines += [t.t(language, "draft_label"), ""]
    if attempt_result.timed_out:
        lines += [t.t(language, "quiz_time_is_up"), ""]

    lines.append(t.t(language, "quiz_result_passed" if result.passed else "quiz_result_failed"))
    for section in result.sections:
        lines.append(
            t.t(
                language,
                "quiz_result_section",
                mark="✅" if section.passed else "❌",
                title=t.t(language, f"section_{section.section}"),
                correct=section.correct,
                total=section.total,
                threshold=section.pass_threshold,
            )
        )

    mistakes = attempt_result.mistakes
    if mistakes:
        lines += ["", t.t(language, "quiz_result_mistakes_title")]
        for mistake in mistakes[:MAX_MISTAKES_SHOWN]:
            answer = mistake.selected_option_text or t.t(language, "quiz_result_no_answer")
            lines.append(
                t.t(
                    language,
                    "quiz_result_mistake",
                    position=mistake.position,
                    question=html.quote(shorten(mistake.question_text)),
                    answer=html.quote(answer),
                )
            )
        if len(mistakes) > MAX_MISTAKES_SHOWN:
            hidden = len(mistakes) - MAX_MISTAKES_SHOWN
            lines.append(t.t(language, "quiz_result_more_mistakes", count=hidden))

    lines += ["", t.t(language, "disclaimer_unofficial")]
    return "\n".join(lines)


def render_review(t: Translator, language: str, review: DetailedReview) -> list[str]:
    """Detailed review as a list of messages, each below Telegram's size limit."""
    header = t.t(language, "review_title", count=len(review.items))
    if not review.items:
        return [f"{header}\n\n{t.t(language, 'review_no_mistakes')}"]

    messages: list[str] = []
    current = header
    for item in review.items:
        selected = item.selected_option_text or t.t(language, "quiz_result_no_answer")
        block = t.t(
            language,
            "review_item",
            position=item.position,
            question=html.quote(item.question_text),
            selected=html.quote(selected),
            correct=html.quote(item.correct_option_text),
            explanation=html.quote(item.explanation),
            source=html.quote(item.source_url),
        )
        if len(current) + len(block) + 2 > MAX_REVIEW_MESSAGE_CHARS:
            messages.append(current)
            current = block
        else:
            current = f"{current}\n\n{block}"
    messages.append(current)
    return messages
