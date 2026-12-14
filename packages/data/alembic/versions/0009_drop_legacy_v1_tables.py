"""Drop legacy V1 tables (prices_daily, sync_log, index_constituents, symbols).

Keeps ``indices_daily`` intact for benchmarks and the V2 trading calendar.

Revision ID: 0009_drop_legacy_v1_tables
Revises: 0008_drop_v1_corporate_actions
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0009_drop_legacy_v1_tables"
down_revision: str | None = "0008_drop_v1_corporate_actions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = set(inspector.get_table_names())

    # Drop in reverse foreign-key order: prices_daily references symbols.code.
    if "prices_daily" in existing:
        op.drop_table("prices_daily")
    if "sync_log" in existing:
        op.drop_table("sync_log")
    if "index_constituents" in existing:
        op.drop_table("index_constituents")
    if "symbols" in existing:
        indexes = {idx["name"] for idx in inspector.get_indexes("symbols")}
        if "ix_symbols_exchange" in indexes:
            op.drop_index("ix_symbols_exchange", table_name="symbols")
        op.drop_table("symbols")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = set(inspector.get_table_names())

    if "symbols" not in existing:
        op.create_table(
            "symbols",
            sa.Column("code", sa.String(length=16), primary_key=True),
            sa.Column("exchange", sa.String(length=16), nullable=False),
            sa.Column("name", sa.String(length=255), nullable=True),
            sa.Column("type", sa.String(length=32), nullable=True),
            sa.Column("source", sa.String(length=32), nullable=False),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("CURRENT_TIMESTAMP"),
            ),
        )
        op.create_index("ix_symbols_exchange", "symbols", ["exchange"])

    if "index_constituents" not in existing:
        op.create_table(
            "index_constituents",
            sa.Column("index_code", sa.String(length=32), primary_key=True),
            sa.Column("symbol_code", sa.String(length=16), primary_key=True),
            sa.Column("source", sa.String(length=32), nullable=False, server_default="unknown"),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("CURRENT_TIMESTAMP"),
            ),
        )

    if "sync_log" not in existing:
        op.create_table(
            "sync_log",
            sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True),
            sa.Column("kind", sa.String(length=32), nullable=False),
            sa.Column("symbol", sa.String(length=32), nullable=True),
            sa.Column("provider", sa.String(length=32), nullable=True),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column("error", sa.String(length=1024), nullable=True),
            sa.Column("error_type", sa.String(length=32), nullable=True),
            sa.Column("rows_upserted", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("message", sa.String(length=1024), nullable=True),
            sa.Column(
                "started_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("CURRENT_TIMESTAMP"),
            ),
            sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        )

    if "prices_daily" not in existing:
        op.create_table(
            "prices_daily",
            sa.Column(
                "symbol_code",
                sa.String(length=16),
                sa.ForeignKey("symbols.code", ondelete="CASCADE"),
                primary_key=True,
            ),
            sa.Column("date", sa.Date(), primary_key=True),
            sa.Column("open", sa.Float(), nullable=False),
            sa.Column("high", sa.Float(), nullable=False),
            sa.Column("low", sa.Float(), nullable=False),
            sa.Column("close", sa.Float(), nullable=False),
            sa.Column("adj_close", sa.Float(), nullable=False),
            sa.Column("volume", sa.BigInteger(), nullable=False),
            sa.Column("value", sa.Float(), nullable=True),
            sa.Column("source", sa.String(length=32), nullable=False),
        )
