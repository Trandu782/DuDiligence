"""Migrate legacy HNX stock rows to HOSE under Circular 139/2025/TT-BTC.

Idempotent data backfill updating ``v2_ticker_master.exchange`` (and legacy
``symbols.exchange`` if still present) from ``HNX`` to ``HOSE``. Historical
HNX-listed ticker identities remain archived under
``data/reference/archive/hnx_2026_12_23/`` for date-aware ±10% gap adjustments.

Revision ID: 0010_migrate_hnx_to_hose
Revises: 0009_drop_legacy_v1_tables
Create Date: 2026-12-28
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0010_migrate_hnx_to_hose"
down_revision: str | None = "0009_drop_legacy_v1_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = set(inspector.get_table_names())

    if "v2_ticker_master" in existing:
        op.execute(
            sa.text(
                "UPDATE v2_ticker_master SET exchange = 'HOSE' WHERE UPPER(exchange) = 'HNX'"
            )
        )
    if "symbols" in existing:
        op.execute(
            sa.text("UPDATE symbols SET exchange = 'HOSE' WHERE UPPER(exchange) = 'HNX'")
        )


def downgrade() -> None:
    # Irreversible data backfill without re-reading the external archive CSV;
    # pre-cutover HNX membership is preserved in data/reference/archive/hnx_2026_12_23/.
    pass
