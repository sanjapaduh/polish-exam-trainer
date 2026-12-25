"""B1 task files: format, checks (one right answer, explanations, no repeats), samples, sync."""

from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer import check_tasks
from polish_exam_trainer.config import SAMPLE_CONTENT_DIR
from polish_exam_trainer.db.models import B1Task, QuestionStatus
from polish_exam_trainer.services.b1_content import TaskError, load_tasks, sync_tasks
from polish_exam_trainer.services.content import load_questions

B1_SAMPLES = SAMPLE_CONTENT_DIR / "b1"


def choice(code: str = "gram-0001", **overrides: Any) -> dict[str, Any]:
    task: dict[str, Any] = {
        "code": code,
        "section": "grammar",
        "kind": "choice",
        "topic": "aspect",
        "prompt": f"Wczoraj ___ list ({code}).",
        "options": ["napisałem", "pisałem", "piszę", "napiszę"],
        "correct": 0,
        "explanation": {"ru": "Совершённый вид.", "uk": "Доконаний вид."},
    }
    task.update(overrides)
    return task


def gap(code: str = "gram-0002", **overrides: Any) -> dict[str, Any]:
    task: dict[str, Any] = {
        "code": code,
        "section": "grammar",
        "kind": "gap",
        "topic": "cases",
        "prompt": f"Nie mam ___ (czas) [{code}].",
        "answers": ["czasu"],
        "explanation": {
            "ru": "После отрицания родительный падеж.",
            "uk": "Після заперечення родовий.",
        },
    }
    task.update(overrides)
    return task


def write(folder: Path, *tasks: dict[str, Any], name: str = "tasks.yaml") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(yaml.safe_dump({"tasks": list(tasks)}, allow_unicode=True), "utf-8")
    return folder


def test_a_valid_file_loads(tmp_path: Path) -> None:
    reading = choice(
        "read-0001",
        section="reading",
        topic="detail",
        passage="Sklep jest otwarty od 9 do 17.",
        prompt="Kiedy sklep jest otwarty?",
        options=["Od 9 do 17", "Od 17 do 9", "Tylko rano"],
        correct=0,
    )
    tasks = load_tasks([write(tmp_path, choice(), gap(), reading)])
    assert [t.code for t in tasks] == ["gram-0001", "gram-0002", "read-0001"]
    assert all(t.status == "draft" for t in tasks)  # draft unless a person says otherwise


@pytest.mark.parametrize(
    ("task", "message"),
    [
        (choice(correct=4), "correct"),
        (choice(options=["tak", "tak", "nie"]), "same option"),  # two right answers
        (choice(options=["tak"]), "options"),
        (gap(answers=[]), "answers"),
        (gap(prompt="Nie mam (czas)."), "___"),
        (gap(prompt="Nie ___ mam ___."), "___"),
        (choice(explanation={"ru": "Есть.", "uk": " "}), "uk"),
        (choice(explanation={"ru": "Есть."}), "uk"),
        (choice(topic="spelling"), "topic"),
        (choice(section="listening"), "section"),
        (choice(status="checked"), "status"),
        (choice(section="reading", topic="aspect"), "topic"),
        (gap(options=["a", "b"]), "options"),
    ],
)
def test_broken_tasks_are_refused(tmp_path: Path, task: dict[str, Any], message: str) -> None:
    with pytest.raises(TaskError, match=message):
        load_tasks([write(tmp_path, task)])


def test_duplicate_codes_are_refused(tmp_path: Path) -> None:
    write(tmp_path, choice("gram-0001"), name="a.yaml")
    write(tmp_path, gap("gram-0001"), name="b.yaml")
    with pytest.raises(TaskError, match="duplicate task code"):
        load_tasks([tmp_path])


def test_the_same_task_twice_under_two_codes_is_refused(tmp_path: Path) -> None:
    first = choice("gram-0001", prompt="Wczoraj ___ list.")
    second = choice("gram-0009", prompt="  wczoraj ___  LIST. ")
    with pytest.raises(TaskError, match="same task"):
        load_tasks([write(tmp_path, first, second)])


def test_the_repository_has_ten_own_draft_samples() -> None:
    tasks = load_tasks([B1_SAMPLES])
    assert len(tasks) == 10
    assert {t.status for t in tasks} == {"draft"}
    assert {t.section for t in tasks} == {"reading", "grammar"}
    assert {t.kind for t in tasks} == {"choice", "gap"}


def test_the_citizenship_quiz_ignores_b1_folders(tmp_path: Path) -> None:
    write(tmp_path / "b1", choice())
    assert load_questions([tmp_path]) == []
    # and the repository samples still load as before
    assert len(load_questions([SAMPLE_CONTENT_DIR])) == 10


def test_the_checker_reports_counts_and_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert check_tasks.main([str(write(tmp_path / "ok", choice(), gap()))]) == 0
    assert "2 tasks" in capsys.readouterr().out
    assert check_tasks.main([str(write(tmp_path / "bad", choice(correct=9)))]) == 1
    assert "ERROR" in capsys.readouterr().err


async def test_sync_creates_and_updates_by_code(session: AsyncSession) -> None:
    await sync_tasks(session, load_tasks([B1_SAMPLES]))
    rows = (await session.execute(select(B1Task))).scalars().all()
    assert len(rows) == 10
    data = load_tasks([B1_SAMPLES])
    first = next(row for row in rows if row.code == data[0].code)
    assert first.status == QuestionStatus.DRAFT

    changed = data[0].model_copy(update={"status": "reviewed"})
    report = await sync_tasks(session, [changed, *data[1:]])
    assert (report.created, report.updated) == (0, 1)
    await session.refresh(first)
    assert first.status == QuestionStatus.REVIEWED
