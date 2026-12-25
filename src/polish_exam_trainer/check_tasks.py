"""Check B1 task files without a database or bot token.

    uv run python -m polish_exam_trainer.check_tasks questions/b1/

Checks one right answer, explanations in ru and uk, known topics and no repeated tasks.
Prints how many tasks each section has in each status, or the first error found.
"""

import sys
from collections import Counter
from pathlib import Path

from polish_exam_trainer.config import SAMPLE_CONTENT_DIR
from polish_exam_trainer.services.b1_content import B1_FOLDER, TaskError, load_tasks


def main(argv: list[str]) -> int:
    folders = [Path(arg) for arg in argv] or [SAMPLE_CONTENT_DIR / B1_FOLDER]
    try:
        tasks = load_tasks(folders)
    except TaskError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1

    counts = Counter((t.section, t.kind, t.status) for t in tasks)
    print(f"{len(tasks)} tasks in {', '.join(str(f) for f in folders)}")
    for (section, kind, status), number in sorted(counts.items()):
        print(f"  {section:<8} {kind:<7} {status:<9} {number}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
