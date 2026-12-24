from collections import Counter
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.db.models import Question, QuestionStatus
from polish_exam_trainer.domain.quiz_rules import CURRENT_EVENTS, DEV_RULES
from polish_exam_trainer.services.content import ContentError, load_questions, sync_questions
from tests.factories import make_settings

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "content"


def valid_question(**overrides: Any) -> dict[str, Any]:
    question: dict[str, Any] = {
        "code": "hist-test-0001",
        "section": "history_geo_society",
        "status": "draft",
        "source_url": "https://www.sejm.gov.pl/prawo/konst/polski/kon1.htm",
        "correct": 1,
        "ru": {"text": "Вопрос?", "options": ["а", "б", "в", "г"], "explanation": "Потому что."},
        "uk": {"text": "Питання?", "options": ["а", "б", "в", "г"], "explanation": "Тому що."},
    }
    question.update(overrides)
    return question


def write_dir(directory: Path, questions: list[dict[str, Any]], name: str = "q.yaml") -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump({"questions": questions}, allow_unicode=True)
    (directory / name).write_text(text, encoding="utf-8")
    return directory


# --- repository samples ------------------------------------------------------


def test_repository_contains_exactly_ten_draft_samples() -> None:
    questions = load_questions([SAMPLES])

    assert len(questions) == 10
    assert {q.status for q in questions} == {"draft"}
    assert len({q.code for q in questions}) == 10


def test_samples_are_enough_for_dev_quiz() -> None:
    counts = Counter(q.section for q in load_questions([SAMPLES]))

    for rule in DEV_RULES.sections:
        assert counts[rule.section] >= rule.questions, rule.section


def test_samples_have_sources_and_both_languages() -> None:
    for q in load_questions([SAMPLES]):
        assert q.source_url.startswith("https://"), q.code
        assert len(q.ru.options) == 4, q.code
        assert len(q.uk.options) == 4, q.code


def test_current_events_samples_have_check_and_expiry_dates() -> None:
    current = [q for q in load_questions([SAMPLES]) if q.section == CURRENT_EVENTS]

    assert current
    for q in current:
        assert q.checked_at is not None, q.code
        assert q.expires_at is not None, q.code


def test_private_question_folder_is_ignored_by_git() -> None:
    lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()

    assert "/questions/" in lines


def test_questions_dir_is_a_setting(tmp_path: Path) -> None:
    assert make_settings().questions_dir is None
    assert make_settings(questions_dir=tmp_path).questions_dir == tmp_path


# --- validation --------------------------------------------------------------


def test_valid_file_is_loaded(tmp_path: Path) -> None:
    [question] = load_questions([write_dir(tmp_path, [valid_question()])])

    assert question.code == "hist-test-0001"
    assert question.correct == 1
    assert question.ru.text == "Вопрос?"
    assert question.uk.options == ["а", "б", "в", "г"]


def test_status_defaults_to_draft(tmp_path: Path) -> None:
    raw = valid_question()
    del raw["status"]

    [question] = load_questions([write_dir(tmp_path, [raw])])

    assert question.status == "draft"


def _without(key: str) -> dict[str, Any]:
    raw = valid_question()
    del raw[key]
    return raw


INVALID = {
    "three_options": valid_question(
        ru={"text": "В?", "options": ["а", "б", "в"], "explanation": "П."}
    ),
    "correct_too_big": valid_question(correct=4),
    "correct_negative": valid_question(correct=-1),
    "missing_uk": _without("uk"),
    "missing_source": _without("source_url"),
    "source_not_url": valid_question(source_url="wikipedia"),
    "unknown_section": valid_question(section="sport"),
    "unknown_status": valid_question(status="approved"),
    "empty_text": valid_question(
        uk={"text": " ", "options": ["а", "б", "в", "г"], "explanation": "Т."}
    ),
    "current_events_without_dates": valid_question(section="current_events"),
}


@pytest.mark.parametrize("raw", list(INVALID.values()), ids=list(INVALID.keys()))
def test_invalid_question_is_rejected(tmp_path: Path, raw: dict[str, Any]) -> None:
    with pytest.raises(ContentError):
        load_questions([write_dir(tmp_path, [raw])])


def test_error_names_the_file(tmp_path: Path) -> None:
    write_dir(tmp_path, [valid_question(correct=9)], name="broken.yaml")

    with pytest.raises(ContentError, match=r"broken\.yaml"):
        load_questions([tmp_path])


def test_duplicate_codes_are_rejected_across_folders(tmp_path: Path) -> None:
    first = write_dir(tmp_path / "a", [valid_question()])
    second = write_dir(tmp_path / "b", [valid_question()])

    with pytest.raises(ContentError, match="hist-test-0001"):
        load_questions([first, second])


def test_files_in_subfolders_are_loaded(tmp_path: Path) -> None:
    write_dir(tmp_path / "nested", [valid_question()])

    assert len(load_questions([tmp_path])) == 1


# --- database sync -----------------------------------------------------------


async def test_sync_creates_then_updates_by_code(session: AsyncSession, tmp_path: Path) -> None:
    first = load_questions([write_dir(tmp_path / "v1", [valid_question()])])
    report = await sync_questions(session, first)
    assert (report.created, report.updated) == (1, 0)

    changed = valid_question(
        status="reviewed",
        ru={"text": "Новый вопрос?", "options": ["а", "б", "в", "г"], "explanation": "П."},
    )
    report = await sync_questions(session, load_questions([write_dir(tmp_path / "v2", [changed])]))
    assert (report.created, report.updated) == (0, 1)

    [stored] = (await session.execute(select(Question))).scalars().all()
    assert stored.code == "hist-test-0001"
    assert stored.status == QuestionStatus.REVIEWED
    assert stored.content["ru"]["text"] == "Новый вопрос?"
    assert stored.correct_option == 1


async def test_sync_of_samples_creates_only_drafts(session: AsyncSession) -> None:
    await sync_questions(session, load_questions([SAMPLES]))

    statuses = (await session.execute(select(Question.status))).scalars().all()
    assert len(statuses) == 10
    assert set(statuses) == {QuestionStatus.DRAFT}
