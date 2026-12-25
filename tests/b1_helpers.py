"""Test helpers for the B1 trainer (kept apart from factories.py, which other tests share)."""

from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.db.models import B1Task, QuestionStatus


async def add_tasks(
    session: AsyncSession,
    section: str,
    count: int,
    *,
    kind: str = "choice",
    topic: str | None = None,
    status: QuestionStatus = QuestionStatus.REVIEWED,
    prefix: str | None = None,
) -> list[B1Task]:
    """Tasks whose right answer is always option 0 (choice) or the word "dobrze" (gap)."""
    topic = topic or ("aspect" if section == "grammar" else "detail")
    prefix = prefix or f"{section}-{kind}-{status.value}"
    tasks = []
    for n in range(count):
        code = f"{prefix}-{n:03d}"
        content = {
            "passage": "Tekst." if section == "reading" else None,
            "prompt": f"Zadanie {code} ___",
            "options": [f"{code} dobra", f"{code} zła", f"{code} inna"]
            if kind == "choice"
            else None,
            "correct": 0 if kind == "choice" else None,
            "answers": ["dobrze"] if kind == "gap" else None,
            "explanation": {"ru": f"Потому что {code}.", "uk": f"Тому що {code}."},
        }
        task = B1Task(
            code=code, section=section, kind=kind, topic=topic, status=status, content=content
        )
        session.add(task)
        tasks.append(task)
    await session.commit()
    return tasks
