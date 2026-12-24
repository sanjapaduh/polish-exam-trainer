"""shuffled answer options

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-24

Existing questions get shuffle_options = true. Existing answers get no option_order,
so attempts started before this migration continue in the original option order.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("questions") as batch:
        batch.add_column(
            sa.Column("shuffle_options", sa.Boolean(), nullable=False, server_default=sa.true())
        )
    with op.batch_alter_table("answers") as batch:
        batch.add_column(sa.Column("option_order", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("answers") as batch:
        batch.drop_column("option_order")
    with op.batch_alter_table("questions") as batch:
        batch.drop_column("shuffle_options")
