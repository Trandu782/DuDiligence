"""Drop unused V1 corporate_actions stub table (superseded by v2_corporate_actions).

Revision ID: 0008_drop_v1_corporate_actions
Revises: 0007_v2_financial_statements
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0008_drop_v1_corporate_actions"
down_revision: str | None = "0007_v2_financial_statements"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "corporate_actions" in inspector.get_table_names():
        op.drop_table("corporate_actions")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "corporate_actions" not in inspector.get_table_names():
        op.create_table(
            "corporate_actions",
            sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True),
        )
