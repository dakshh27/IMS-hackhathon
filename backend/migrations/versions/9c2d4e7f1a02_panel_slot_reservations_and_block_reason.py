"""add panel participant slot reservation and slot block_reason

Revision ID: 9c2d4e7f1a02
Revises: 8b4e2f1a9c01
Create Date: 2026-12-05 12:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "9c2d4e7f1a02"
down_revision: Union[str, None] = "8b4e2f1a9c01"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("interview_slots", sa.Column("block_reason", sa.String(length=255), nullable=True))
    with op.batch_alter_table("interview_participants") as batch_op:
        batch_op.add_column(sa.Column("slot_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("active_lock_key", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_participant_slot_id",
            "interview_slots",
            ["slot_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_unique_constraint(
            "uq_participant_active_slot", ["slot_id", "active_lock_key"]
        )


def downgrade() -> None:
    with op.batch_alter_table("interview_participants") as batch_op:
        batch_op.drop_constraint("uq_participant_active_slot", type_="unique")
        batch_op.drop_constraint("fk_participant_slot_id", type_="foreignkey")
        batch_op.drop_column("active_lock_key")
        batch_op.drop_column("slot_id")
    op.drop_column("interview_slots", "block_reason")
