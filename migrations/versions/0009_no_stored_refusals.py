"""users: refusals are not stored; drop unused fields

Old refusals (a row with a Telegram ID and no consent) are deleted. The refusal date and the
two fields that were never used (reminders consent, exam date) are dropped. The upgrade
stops if a dropped field holds data: such data must be looked at first, never lost silently.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UNUSED = ("reminders_consent_at", "exam_date")


def upgrade() -> None:
    connection = op.get_bind()
    for column in UNUSED:
        filled = connection.execute(
            sa.text(f"select count(*) from users where {column} is not null")
        ).scalar_one()
        if filled:
            raise RuntimeError(
                f"users.{column} is not empty ({filled} rows): check before dropping"
            )

    # People who declined consent: nothing about them may stay.
    op.execute("delete from users where data_consent_at is null")

    with op.batch_alter_table("users") as batch:
        batch.drop_column("data_consent_declined_at")
        batch.drop_column("reminders_consent_at")
        batch.drop_column("exam_date")


def downgrade() -> None:
    # The deleted refusals cannot come back; the columns come back empty.
    with op.batch_alter_table("users") as batch:
        batch.add_column(
            sa.Column("data_consent_declined_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch.add_column(
            sa.Column("reminders_consent_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch.add_column(sa.Column("exam_date", sa.Date(), nullable=True))
