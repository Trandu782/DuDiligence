"""Repository interfaces and SQLAlchemy 2 implementations.

``SqlIndexRepository`` reads and writes ``indices_daily`` (shared by benchmark
queries and the V2 trading calendar). ``_bulk_upsert`` is the shared idempotent
``ON CONFLICT`` helper used by both ``SqlIndexRepository`` and ``V2Store``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any, Protocol

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from data.db.models import IndexDaily
from data.models import PriceBar


class IndexRepository(Protocol):
    """Reads and writes the ``indices_daily`` table."""

    def latest_date(self, index_code: str) -> date | None: ...
    def earliest_date(self, index_code: str) -> date | None: ...
    def get_range(self, index_code: str, start: date, end: date) -> list[PriceBar]: ...
    def upsert_many(self, index_code: str, bars: Sequence[PriceBar]) -> int: ...
    def count(self, index_code: str) -> int: ...


def _dialect(session: Session) -> str:
    """Return the underlying database dialect name."""
    return session.get_bind().dialect.name


def _dedupe_rows(
    rows: Sequence[dict[str, Any]], key_columns: Sequence[str]
) -> list[dict[str, Any]]:
    """Collapse rows that repeat a conflict key, keeping one row per key.

    Postgres rejects an ``ON CONFLICT DO UPDATE`` statement whose input names the
    same key twice (``psycopg.errors.CardinalityViolation``), and a provider can
    repeat a key inside one batch — SSI's ``finance-indicator`` returned the same
    ``(symbol, period, period_type)`` twice for ``AAH``. Duplicates are therefore
    merged before the statement is built: the last value wins, a ``None`` never
    blanks an already populated value, mapping values (a ratio or percentile map)
    are merged key by key, and the first occurrence fixes the row order.
    """
    deduped: dict[tuple[Any, ...], dict[str, Any]] = {}
    for row in rows:
        key = tuple(row[column] for column in key_columns)
        existing = deduped.get(key)
        if existing is None:
            deduped[key] = dict(row)
            continue
        for column, value in row.items():
            current = existing.get(column)
            if isinstance(current, Mapping) and isinstance(value, Mapping):
                existing[column] = {**current, **value}
            elif value is not None:
                existing[column] = value
    return list(deduped.values())


def _bulk_upsert(
    session: Session,
    model: type[Any],
    rows: Sequence[dict[str, Any]],
    *,
    key_columns: Sequence[str],
    update_columns: Sequence[str],
    chunk: int = 500,
) -> int:
    """Insert ``rows`` and update ``update_columns`` on conflict; return count.

    ``rows`` that repeat a conflict key are merged first (:func:`_dedupe_rows`),
    because one statement may not affect the same row twice on Postgres.
    """
    if not rows:
        return 0
    rows = _dedupe_rows(rows, key_columns)
    dialect = _dialect(session)
    written = 0
    for start in range(0, len(rows), chunk):
        batch = list(rows[start : start + chunk])
        if dialect == "sqlite":
            from sqlalchemy.dialects.sqlite import insert as sqlite_insert

            statement = sqlite_insert(model).values(batch)
            statement = statement.on_conflict_do_update(
                index_elements=list(key_columns),
                set_={col: statement.excluded[col] for col in update_columns},
            )
            session.execute(statement)
        elif dialect == "postgresql":
            from sqlalchemy.dialects.postgresql import insert as pg_insert

            pg_statement = pg_insert(model).values(batch)
            pg_statement = pg_statement.on_conflict_do_update(
                index_elements=list(key_columns),
                set_={col: pg_statement.excluded[col] for col in update_columns},
            )
            session.execute(pg_statement)
        else:  # pragma: no cover - other databases use a portable merge
            for row in batch:
                session.merge(model(**row))
        written += len(batch)
    return written


def _index_to_bar(row: IndexDaily) -> PriceBar:
    return PriceBar(
        date=row.date,
        open=row.open,
        high=row.high,
        low=row.low,
        close=row.close,
        adj_close=row.adj_close,
        volume=row.volume,
        value=row.value,
        source=row.source,
    )


class SqlIndexRepository:
    """SQLAlchemy implementation of :class:`IndexRepository`."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def latest_date(self, index_code: str) -> date | None:
        return self._session.scalar(
            select(func.max(IndexDaily.date)).where(IndexDaily.index_code == index_code)
        )

    def earliest_date(self, index_code: str) -> date | None:
        return self._session.scalar(
            select(func.min(IndexDaily.date)).where(IndexDaily.index_code == index_code)
        )

    def get_range(self, index_code: str, start: date, end: date) -> list[PriceBar]:
        statement = (
            select(IndexDaily)
            .where(
                IndexDaily.index_code == index_code,
                IndexDaily.date >= start,
                IndexDaily.date <= end,
            )
            .order_by(IndexDaily.date)
        )
        return [_index_to_bar(row) for row in self._session.scalars(statement)]

    def upsert_many(self, index_code: str, bars: Sequence[PriceBar]) -> int:
        rows = [
            {
                "index_code": index_code,
                "date": bar.date,
                "open": bar.open,
                "high": bar.high,
                "low": bar.low,
                "close": bar.close,
                "adj_close": bar.adj_close,
                "volume": bar.volume,
                "value": bar.value,
                "source": bar.source,
            }
            for bar in bars
        ]
        return _bulk_upsert(
            self._session,
            IndexDaily,
            rows,
            key_columns=["index_code", "date"],
            update_columns=[
                "open",
                "high",
                "low",
                "close",
                "adj_close",
                "volume",
                "value",
                "source",
            ],
        )

    def count(self, index_code: str) -> int:
        total = self._session.scalar(
            select(func.count())
            .select_from(IndexDaily)
            .where(IndexDaily.index_code == index_code)
        )
        return int(total or 0)
