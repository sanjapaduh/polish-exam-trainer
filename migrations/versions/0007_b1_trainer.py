"""B1 trainer: tasks, trainings, answers, repetitions, admin grants

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "b1_tasks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("section", sa.String(16), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("topic", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("code", name="uq_b1_tasks_code"),
    )
    op.create_index("ix_b1_tasks_section", "b1_tasks", ["section"])

    op.create_table(
        "b1_trainings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_b1_trainings_user_id_users"),
            nullable=False,
        ),
        sa.Column("is_dev", sa.Boolean(), nullable=False),
        sa.Column("task_ids", sa.JSON(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("correct_count", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_b1_trainings_user_id", "b1_trainings", ["user_id"])

    op.create_table(
        "b1_answers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_b1_answers_user_id_users"),
            nullable=False,
        ),
        sa.Column(
            "training_id",
            sa.Integer(),
            sa.ForeignKey(
                "b1_trainings.id",
                ondelete="CASCADE",
                name="fk_b1_answers_training_id_b1_trainings",
            ),
            nullable=False,
        ),
        sa.Column(
            "task_id",
            sa.Integer(),
            sa.ForeignKey("b1_tasks.id", name="fk_b1_answers_task_id_b1_tasks"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("is_correct", sa.Boolean(), nullable=False),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("training_id", "position", name="uq_b1_answers_training_id"),
    )
    op.create_index("ix_b1_answers_user_id", "b1_answers", ["user_id"])

    op.create_table(
        "b1_reviews",
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_b1_reviews_user_id_users"),
            primary_key=True,
        ),
        sa.Column(
            "task_id",
            sa.Integer(),
            sa.ForeignKey("b1_tasks.id", name="fk_b1_reviews_task_id_b1_tasks"),
            primary_key=True,
        ),
        sa.Column("step", sa.Integer(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_b1_reviews_due_at", "b1_reviews", ["due_at"])

    op.create_table(
        "trainer_grants",
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_trainer_grants_user_id_users"),
            primary_key=True,
        ),
        sa.Column("granted_by", sa.BigInteger(), nullable=False),
        sa.Column("granted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("trainer_grants")
    op.drop_index("ix_b1_reviews_due_at", "b1_reviews")
    op.drop_table("b1_reviews")
    op.drop_index("ix_b1_answers_user_id", "b1_answers")
    op.drop_table("b1_answers")
    op.drop_index("ix_b1_trainings_user_id", "b1_trainings")
    op.drop_table("b1_trainings")
    op.drop_index("ix_b1_tasks_section", "b1_tasks")
    op.drop_table("b1_tasks")
