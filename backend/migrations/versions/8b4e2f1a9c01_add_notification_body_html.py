"""add notification body_html column

Revision ID: 8b4e2f1a9c01
Revises: 5a6bc7d97b3f
Create Date: 2026-11-28 19:12:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "8b4e2f1a9c01"
down_revision: Union[str, None] = "5a6bc7d97b3f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("notifications", sa.Column("body_html", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("notifications", "body_html")
