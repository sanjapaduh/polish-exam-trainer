"""Check question files without a database or bot token.

    uv run python -m polish_exam_trainer.check_questions questions/

Prints how many questions each section has in each status, or the first error found.
"""

import sys
from collections import Counter
from pathlib import Path

from polish_exam_trainer.config import SAMPLE_CONTENT_DIR
from polish_exam_trainer.services.content import ContentError, load_questions


def main(argv: list[str]) -> int:
    folders = [Path(arg) for arg in argv] or [SAMPLE_CONTENT_DIR]
    try:
        questions = load_questions(folders)
    except ContentError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1

    counts = Counter((q.section, q.status) for q in questions)
    print(f"{len(questions)} questions in {', '.join(str(f) for f in folders)}")
    for (section, status), count in sorted(counts.items()):
        print(f"  {section:<22} {status:<9} {count}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
