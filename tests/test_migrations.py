"""Alembic migrations must create the same tables and columns as the models."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from polish_exam_trainer.db import models  # noqa: F401  (registers tables in Base.metadata)
from polish_exam_trainer.db.base import Base

ROOT = Path(__file__).resolve().parent.parent


def test_migrations_match_models(tmp_path: Path) -> None:
    db_file = tmp_path / "migrated.sqlite3"
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", f"sqlite+aiosqlite:///{db_file.as_posix()}")

    command.upgrade(config, "head")

    engine = create_engine(f"sqlite:///{db_file.as_posix()}")
    inspector = inspect(engine)
    try:
        for table in Base.metadata.sorted_tables:
            assert inspector.has_table(table.name), table.name
            migrated = {column["name"] for column in inspector.get_columns(table.name)}
            assert migrated == set(table.columns.keys()), table.name
    finally:
        engine.dispose()
