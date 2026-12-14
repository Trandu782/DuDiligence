"""Repository over the V2 precompute tables.

One small class wraps a SQLAlchemy :class:`~sqlalchemy.orm.Session` and exposes the
upsert/read operations the pipeline and the reader need. Upserts are idempotent
(``ON CONFLICT`` on SQLite and Postgres, via the shared helper in
``data.db.repositories``), so re-running the pipeline never duplicates a row.

Every write records provenance (``source``) and the run date (``data_as_of``), and the
price rows keep the per-bar adjustment/volume basis flags. This is the storage choice
recorded in ``docs/DECISIONS.md``: the repo's existing SQLAlchemy + SQLite/Postgres +
Alembic stack, with V2 data in additive tables so V1 is untouched.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Any, Literal

from sqlalchemy import case, delete, func, select
from sqlalchemy.orm import Session

from core.risk.price_range import PriceRangeBar
from data.db.models import (
    IndexDaily,
    V2AdjustmentFlag,
    V2CorporateAction,
    V2DailyPrice,
    V2FinancialRatio,
    V2FinancialStatement,
    V2Liquidity,
    V2MarketCap,
    V2Membership,
    V2Progress,
    V2SectorMap,
    V2SectorStatistic,
    V2TickerMaster,
    utcnow,
)
from data.db.repositories import _bulk_upsert
from data.v2.precompute_schemas import (
    AdjustmentAnomalyRecord,
    AdjustmentFlagRecord,
    LiquidityRecord,
    MarketCapRecord,
    ProgressRecord,
    RatioRecord,
    SectorStatisticRecord,
    StatementRecord,
    TickerRecord,
)
from data.v2.schemas import AdjustedOHLCV, CorporateAction, SectorMap

#: Basis written when a provider separates order-matching flow.
_VOLUME_MATCHED = "matched"
#: Basis written when only total volume is available.
_VOLUME_TOTAL = "total"


def _ticker_record(row: V2TickerMaster) -> TickerRecord:
    return TickerRecord(
        ticker=row.ticker,
        exchange=row.exchange,
        name=row.name,
        security_type=row.security_type,
        source=row.source,
        data_as_of=row.data_as_of,
    )


def _sector_record(row: V2SectorMap) -> SectorMap:
    return SectorMap(
        ticker=row.ticker,
        exchange="",
        icb_level2_name=row.icb_level2_name,
        icb_level2_code=row.icb_level2_code,
        source=row.source,
        as_of=row.as_of,
    )


def _price_bar(row: V2DailyPrice) -> AdjustedOHLCV:
    return AdjustedOHLCV(
        date=row.date,
        open=row.open,
        high=row.high,
        low=row.low,
        close=row.close_adj,
        close_raw=row.close_raw,
        volume=row.volume,
        matched_volume=row.matched_volume,
        matched_value=row.matched_value,
        value=row.value,
        source=row.source,
    )


def _liquidity_record(row: V2Liquidity) -> LiquidityRecord:
    return LiquidityRecord(
        symbol=row.symbol_code,
        as_of=row.as_of,
        adtv_median=row.adtv_median,
        adv_median=row.adv_median,
        window=row.window,
        volume_basis=row.volume_basis,  # type: ignore[arg-type]
        source=row.source,
        data_as_of=row.data_as_of,
    )


def _market_cap_record(row: V2MarketCap) -> MarketCapRecord:
    return MarketCapRecord(
        symbol=row.symbol_code,
        as_of=row.as_of,
        shares_outstanding=row.shares_outstanding,
        market_cap=row.market_cap,
        basis=row.basis,  # type: ignore[arg-type]
        source=row.source,
        data_as_of=row.data_as_of,
    )


def _adjustment_flag_record(row: V2AdjustmentFlag) -> AdjustmentFlagRecord:
    return AdjustmentFlagRecord(
        ticker=row.ticker,
        severity=row.severity,  # type: ignore[arg-type]
        flagged=row.flagged,
        exclude_from_group_indices=row.exclude_from_group_indices,
        reasons=list(row.reasons or []),
        dates=[date.fromisoformat(value) for value in (row.dates or [])],
        anomalies=_anomaly_records(row.anomalies),
        source=row.source,
        data_as_of=row.data_as_of,
    )


def _anomaly_records(
    raw: list[dict[str, object]] | None,
) -> list[AdjustmentAnomalyRecord]:
    """Decode the stored per-anomaly JSON into typed records (skipping bad rows)."""
    records: list[AdjustmentAnomalyRecord] = []
    for item in raw or []:
        day = item.get("date")
        if not isinstance(day, str):
            continue
        category: Literal["data_glitch", "thin_trading"] = (
            "thin_trading" if item.get("category") == "thin_trading" else "data_glitch"
        )
        raw_reason = item.get("reason")
        records.append(
            AdjustmentAnomalyRecord(
                date=date.fromisoformat(day),
                exclude=bool(item.get("exclude", False)),
                category=category,
                reason=raw_reason if isinstance(raw_reason, str) else "",
            )
        )
    return records


def _progress_record(row: V2Progress) -> ProgressRecord:
    return ProgressRecord(
        kind=row.kind,
        symbol=row.symbol,
        state=row.state,
        last_date=row.last_date,
        rows=row.rows,
        error=row.error,
    )


def _action_record(row: V2CorporateAction) -> CorporateAction:
    return CorporateAction(
        ticker=row.ticker,
        event_type=row.event_type,
        exright_date=row.exright_date,
        record_date=row.record_date,
        ratio=row.ratio,
        value=row.value,
        source=row.source,
    )


def _ratio_record(row: V2FinancialRatio) -> RatioRecord:
    return RatioRecord(
        symbol=row.symbol_code,
        period=row.period,
        period_type=row.period_type,  # type: ignore[arg-type]
        ratio_group=row.ratio_group,  # type: ignore[arg-type]
        ratios=dict(row.ratios or {}),
        source=row.source,
        data_as_of=row.data_as_of,
    )


def _sector_statistic_record(row: V2SectorStatistic) -> SectorStatisticRecord:
    return SectorStatisticRecord(
        sector=row.sector,
        ratio=row.ratio,
        period=row.period,
        period_type=row.period_type,  # type: ignore[arg-type]
        n=row.n,
        median=row.median,
        mean=row.mean,
        winsorized_mean=row.winsorized_mean,
        p5=row.p5,
        p95=row.p95,
        minimum=row.minimum,
        maximum=row.maximum,
        percentile_ranks=dict(row.percentile_ranks or {}),
        source=row.source,
        data_as_of=row.data_as_of,
    )


def _statement_record(row: V2FinancialStatement) -> StatementRecord:
    return StatementRecord(
        symbol=row.symbol_code,
        statement_type=row.statement_type,  # type: ignore[arg-type]
        period=row.period,
        period_type=row.period_type,  # type: ignore[arg-type]
        template_group=row.template_group,  # type: ignore[arg-type]
        items=dict(row.items or {}),
        source=row.source,
        data_as_of=row.data_as_of,
    )


class V2Store:
    """Read/write access to the V2 precompute tables for one session."""

    def __init__(self, session: Session) -> None:
        self._session = session

    # -- ticker master / sectors -------------------------------------------
    def upsert_ticker_master(self, records: Sequence[TickerRecord]) -> int:
        """Upsert the cleaned universe, replacing stale metadata."""
        rows = [
            {
                "ticker": record.ticker,
                "exchange": record.exchange,
                "name": record.name,
                "security_type": record.security_type,
                "source": record.source,
                "data_as_of": record.data_as_of,
            }
            for record in records
        ]
        return _bulk_upsert(
            self._session,
            V2TickerMaster,
            rows,
            key_columns=["ticker"],
            update_columns=["exchange", "name", "security_type", "source", "data_as_of"],
        )

    def count_ticker_master(self) -> int:
        """Return the number of rows in ``v2_ticker_master``."""
        total = self._session.scalar(select(func.count()).select_from(V2TickerMaster))
        return int(total or 0)

    def list_ticker_master(self, exchange: str | None = None) -> list[TickerRecord]:
        """Return the stored universe, optionally filtered by exchange, sorted by ticker."""
        statement = select(V2TickerMaster).order_by(V2TickerMaster.ticker)
        if exchange:
            statement = statement.where(V2TickerMaster.exchange == exchange.strip().upper())
        return [_ticker_record(row) for row in self._session.scalars(statement)]

    def get_ticker_master(self, ticker: str) -> TickerRecord | None:
        """Return one ticker's master metadata, or ``None`` when unknown."""
        key = ticker.strip().upper()
        if not key:
            return None
        row = self._session.get(V2TickerMaster, key)
        return _ticker_record(row) if row is not None else None

    def get_ticker_master_batch(
        self, tickers: Sequence[str], *, chunk_size: int = 500
    ) -> dict[str, TickerRecord]:
        """Return stored master metadata keyed by upper-cased ticker."""
        unique = sorted({ticker.strip().upper() for ticker in tickers if ticker.strip()})
        if not unique:
            return {}
        result: dict[str, TickerRecord] = {}
        for idx in range(0, len(unique), chunk_size):
            chunk = unique[idx : idx + chunk_size]
            statement = select(V2TickerMaster).where(V2TickerMaster.ticker.in_(chunk))
            for row in self._session.scalars(statement):
                result[row.ticker.upper()] = _ticker_record(row)
        return result

    # -- trading calendar --------------------------------------------------
    def list_index_dates(self, index_code: str = "VNINDEX") -> list[date]:
        """Return the stored bar dates for an index (the trading-calendar source).

        Pass the result to :func:`data.calendar.trading_days_from_dates` to derive the
        real exchange calendar from benchmark bars instead of a hardcoded holiday set.
        """
        statement = (
            select(IndexDaily.date)
            .where(IndexDaily.index_code == index_code.upper())
            .order_by(IndexDaily.date)
        )
        return list(self._session.scalars(statement))

    def upsert_sectors(self, records: Sequence[SectorMap]) -> int:
        """Upsert the ICB level-2 map for the universe."""
        rows = [
            {
                "ticker": record.ticker,
                "icb_level2_name": record.icb_level2_name or "",
                "icb_level2_code": record.icb_level2_code,
                "source": record.source,
                "as_of": record.as_of or date.min,
            }
            for record in records
            if record.icb_level2_name
        ]
        return _bulk_upsert(
            self._session,
            V2SectorMap,
            rows,
            key_columns=["ticker"],
            update_columns=["icb_level2_name", "icb_level2_code", "source", "as_of"],
        )

    def get_sector(self, ticker: str) -> SectorMap | None:
        """Return one ticker's sector, or ``None`` when it is a coverage gap."""
        row = self._session.get(V2SectorMap, ticker.upper())
        return _sector_record(row) if row is not None else None

    def list_sectors(self) -> list[SectorMap]:
        """Return every stored sector row, sorted by ticker."""
        statement = select(V2SectorMap).order_by(V2SectorMap.ticker)
        return [_sector_record(row) for row in self._session.scalars(statement)]

    def get_sectors_batch(self, tickers: Sequence[str]) -> dict[str, str]:
        """Return ``{TICKER: icb_level2_name}`` for the requested tickers.

        Tickers are upper-cased before the lookup and a ticker without a stored
        sector row (a coverage gap) is omitted, so the caller can fall back to its
        own label instead of receiving an empty name.
        """
        unique = sorted({ticker.strip().upper() for ticker in tickers if ticker.strip()})
        if not unique:
            return {}
        statement = select(V2SectorMap.ticker, V2SectorMap.icb_level2_name).where(
            V2SectorMap.ticker.in_(unique)
        )
        return {
            ticker.upper(): name
            for ticker, name in self._session.execute(statement)
            if name
        }

    # -- index membership --------------------------------------------------
    def replace_membership(
        self, index_code: str, codes: Sequence[str], *, as_of: date, source: str
    ) -> int:
        """Replace one index's membership with ``codes`` at ``as_of``."""
        code = index_code.upper()
        self._session.execute(delete(V2Membership).where(V2Membership.index_code == code))
        unique = list(dict.fromkeys(item.strip().upper() for item in codes if item.strip()))
        rows = [
            {"index_code": code, "symbol_code": symbol, "as_of": as_of, "source": source}
            for symbol in unique
        ]
        return _bulk_upsert(
            self._session,
            V2Membership,
            rows,
            key_columns=["index_code", "symbol_code"],
            update_columns=["as_of", "source"],
        )

    def get_membership(self, index_code: str) -> list[str]:
        """Return one index's stored members, sorted."""
        statement = (
            select(V2Membership.symbol_code)
            .where(V2Membership.index_code == index_code.upper())
            .order_by(V2Membership.symbol_code)
        )
        return list(self._session.scalars(statement))

    # -- daily prices ------------------------------------------------------
    def upsert_prices(
        self,
        symbol: str,
        bars: Sequence[AdjustedOHLCV],
        *,
        price_adjustment_basis: str,
        data_as_of: date,
    ) -> int:
        """Upsert daily bars with their per-bar volume basis and provenance."""
        code = symbol.upper()
        rows = [
            {
                "symbol_code": code,
                "date": bar.date,
                "open": bar.open,
                "high": bar.high,
                "low": bar.low,
                "close_adj": bar.close,
                "close_raw": bar.close_raw,
                "volume": bar.volume,
                "matched_volume": bar.matched_volume,
                "matched_value": bar.matched_value,
                "value": bar.value,
                "price_adjustment_basis": price_adjustment_basis,
                "volume_basis": (
                    _VOLUME_MATCHED if bar.matched_volume is not None else _VOLUME_TOTAL
                ),
                "source": bar.source,
                "data_as_of": data_as_of,
            }
            for bar in bars
        ]
        return _bulk_upsert(
            self._session,
            V2DailyPrice,
            rows,
            key_columns=["symbol_code", "date"],
            update_columns=[
                "open",
                "high",
                "low",
                "close_adj",
                "close_raw",
                "volume",
                "matched_volume",
                "matched_value",
                "value",
                "price_adjustment_basis",
                "volume_basis",
                "source",
                "data_as_of",
            ],
        )

    def get_prices(
        self, symbol: str, start: date | None = None, end: date | None = None
    ) -> list[AdjustedOHLCV]:
        """Return stored bars for ``symbol`` in ``[start, end]``, sorted by date."""
        statement = select(V2DailyPrice).where(V2DailyPrice.symbol_code == symbol.upper())
        if start is not None:
            statement = statement.where(V2DailyPrice.date >= start)
        if end is not None:
            statement = statement.where(V2DailyPrice.date <= end)
        statement = statement.order_by(V2DailyPrice.date)
        return [_price_bar(row) for row in self._session.scalars(statement)]

    def get_prices_batch(
        self,
        symbols: Sequence[str],
        start: date | None = None,
        end: date | None = None,
        *,
        chunk_size: int = 200,
    ) -> dict[str, list[AdjustedOHLCV]]:
        """Return stored bars per symbol in ``[start, end]``, sorted by date."""
        unique = sorted({symbol.strip().upper() for symbol in symbols if symbol.strip()})
        if not unique:
            return {}
        grouped: dict[str, list[AdjustedOHLCV]] = {}
        for idx in range(0, len(unique), chunk_size):
            chunk = unique[idx : idx + chunk_size]
            statement = select(V2DailyPrice).where(V2DailyPrice.symbol_code.in_(chunk))
            if start is not None:
                statement = statement.where(V2DailyPrice.date >= start)
            if end is not None:
                statement = statement.where(V2DailyPrice.date <= end)
            statement = statement.order_by(V2DailyPrice.symbol_code, V2DailyPrice.date)
            for row in self._session.scalars(statement):
                grouped.setdefault(row.symbol_code.upper(), []).append(_price_bar(row))
        return grouped

    def get_prices_slim_batch(
        self,
        symbols: Sequence[str],
        start: date | None = None,
        end: date | None = None,
        *,
        include_volume: bool = False,
        chunk_size: int = 200,
    ) -> dict[str, list[AdjustedOHLCV]]:
        """Return column-projected V2 bars per symbol in ``[start, end]``.

        Fetches only ``symbol_code, date, close_adj, close_raw, source`` (plus
        ``volume, value`` when ``include_volume=True``) instead of all 15
        ``V2DailyPrice`` columns.
        """
        unique = sorted({symbol.strip().upper() for symbol in symbols if symbol.strip()})
        if not unique:
            return {}
        grouped: dict[str, list[AdjustedOHLCV]] = {}
        for idx in range(0, len(unique), chunk_size):
            chunk = unique[idx : idx + chunk_size]
            columns: list[Any] = [
                V2DailyPrice.symbol_code,
                V2DailyPrice.date,
                V2DailyPrice.close_adj,
                V2DailyPrice.close_raw,
                V2DailyPrice.source,
            ]
            if include_volume:
                columns.extend([V2DailyPrice.volume, V2DailyPrice.value])
            statement = select(*columns)
            statement = statement.where(V2DailyPrice.symbol_code.in_(chunk))
            if start is not None:
                statement = statement.where(V2DailyPrice.date >= start)
            if end is not None:
                statement = statement.where(V2DailyPrice.date <= end)
            statement = statement.order_by(V2DailyPrice.symbol_code, V2DailyPrice.date)
            for row in self._session.execute(statement):
                symbol_code, bar_date, close_adj, close_raw, source = row[:5]
                adj = float(close_adj)
                raw = (
                    float(close_raw)
                    if close_raw is not None and float(close_raw) > 0.0
                    else None
                )
                spot = raw if raw is not None else adj
                vol = int(row[5] or 0) if include_volume else 0
                val = (float(row[6]) if row[6] is not None else None) if include_volume else None
                grouped.setdefault(symbol_code.upper(), []).append(
                    AdjustedOHLCV(
                        date=bar_date,
                        open=spot,
                        high=spot,
                        low=spot,
                        close=adj,
                        close_raw=raw,
                        volume=vol,
                        value=val,
                        source=source,
                    )
                )
        return grouped

    def get_close_prices_batch(
        self,
        symbols: Sequence[str],
        start: date,
        end: date,
        *,
        chunk_size: int = 200,
    ) -> dict[str, list[tuple[date, float]]]:
        """Return ``(date, close_adj)`` pairs per ticker in ``[start, end]``."""
        unique = sorted({symbol.strip().upper() for symbol in symbols if symbol.strip()})
        if not unique:
            return {}
        grouped: dict[str, list[tuple[date, float]]] = {}
        for idx in range(0, len(unique), chunk_size):
            chunk = unique[idx : idx + chunk_size]
            statement = (
                select(
                    V2DailyPrice.symbol_code,
                    V2DailyPrice.date,
                    V2DailyPrice.close_adj,
                )
                .where(
                    V2DailyPrice.symbol_code.in_(chunk),
                    V2DailyPrice.date >= start,
                    V2DailyPrice.date <= end,
                )
                .order_by(V2DailyPrice.symbol_code, V2DailyPrice.date)
            )
            for symbol_code, bar_date, close_adj in self._session.execute(statement):
                grouped.setdefault(symbol_code.upper(), []).append(
                    (bar_date, float(close_adj))
                )
        return grouped

    def get_recent_price_range_bars(
        self,
        symbols: Sequence[str],
        *,
        sessions: int = 253,
    ) -> tuple[dict[str, list[PriceRangeBar]], dict[str, str]]:
        """Return up to the latest ``sessions`` adjusted bars and exchanges per ticker."""
        unique = sorted({symbol.strip().upper() for symbol in symbols if symbol.strip()})
        if not unique:
            return {}, {}

        ranked = (
            select(
                V2DailyPrice.symbol_code.label("symbol_code"),
                V2DailyPrice.date.label("date"),
                V2DailyPrice.high.label("high"),
                V2DailyPrice.low.label("low"),
                V2DailyPrice.close_adj.label("close_adj"),
                V2DailyPrice.close_raw.label("close_raw"),
                func.row_number()
                .over(
                    partition_by=V2DailyPrice.symbol_code,
                    order_by=V2DailyPrice.date.desc(),
                )
                .label("rn"),
            )
            .where(V2DailyPrice.symbol_code.in_(unique))
            .subquery()
        )
        bars_stmt = (
            select(
                ranked.c.symbol_code,
                ranked.c.date,
                ranked.c.high,
                ranked.c.low,
                ranked.c.close_adj,
                ranked.c.close_raw,
            )
            .where(ranked.c.rn <= sessions)
            .order_by(ranked.c.symbol_code, ranked.c.date.asc())
        )
        bars_by_symbol: dict[str, list[PriceRangeBar]] = {}
        for symbol_code, bar_date, high, low, close_adj, close_raw in self._session.execute(
            bars_stmt
        ):
            adj = float(close_adj)
            if close_raw is not None and close_raw > 0.0 and adj > 0.0:
                factor = adj / float(close_raw)
            else:
                factor = 1.0
            bars_by_symbol.setdefault(symbol_code.upper(), []).append(
                PriceRangeBar(
                    date=bar_date,
                    high=float(high) * factor,
                    low=float(low) * factor,
                    close=adj,
                )
            )

        exchange_stmt = select(V2TickerMaster.ticker, V2TickerMaster.exchange).where(
            V2TickerMaster.ticker.in_(unique)
        )
        exchanges = {
            ticker.upper(): exchange
            for ticker, exchange in self._session.execute(exchange_stmt)
            if exchange
        }
        return bars_by_symbol, exchanges

    def latest_price_date(self, symbol: str) -> date | None:
        """Return the newest stored bar date for ``symbol`` (or ``None``)."""
        return self._session.scalar(
            select(func.max(V2DailyPrice.date)).where(
                V2DailyPrice.symbol_code == symbol.upper()
            )
        )

    def latest_price_dates(self) -> dict[str, date]:
        """Return the newest stored bar date per ticker (one cheap group-by).

        The precompute candidate selector uses this to order pending tickers by
        staleness in a single query instead of issuing one ``MAX`` per ticker.
        """
        statement = select(
            V2DailyPrice.symbol_code, func.max(V2DailyPrice.date)
        ).group_by(V2DailyPrice.symbol_code)
        return {
            symbol.upper(): latest
            for symbol, latest in self._session.execute(statement)
        }

    def earliest_price_date(self, symbol: str) -> date | None:
        """Return the oldest stored bar date for ``symbol`` (or ``None``)."""
        return self._session.scalar(
            select(func.min(V2DailyPrice.date)).where(
                V2DailyPrice.symbol_code == symbol.upper()
            )
        )

    def count_prices(self, symbol: str) -> int:
        """Return the number of stored bars for ``symbol``."""
        total = self._session.scalar(
            select(func.count())
            .select_from(V2DailyPrice)
            .where(V2DailyPrice.symbol_code == symbol.upper())
        )
        return int(total or 0)

    def count_prices_by_symbol(self) -> dict[str, int]:
        """Return the stored bar count per ticker in one GROUP BY query."""
        statement = select(
            V2DailyPrice.symbol_code, func.count()
        ).group_by(V2DailyPrice.symbol_code)
        return {
            symbol.upper(): int(total)
            for symbol, total in self._session.execute(statement)
        }

    def latest_source(self) -> str | None:
        """Return the source of the newest stored bar across every ticker (or ``None``)."""
        return self._session.scalar(
            select(V2DailyPrice.source)
            .order_by(V2DailyPrice.date.desc())
            .limit(1)
        )

    def latest_price_meta(
        self, symbol: str
    ) -> tuple[str | None, str | None, date | None]:
        """Return ``(source, price_adjustment_basis, data_as_of)`` of the newest bar."""
        statement = (
            select(V2DailyPrice)
            .where(V2DailyPrice.symbol_code == symbol.upper())
            .order_by(V2DailyPrice.date.desc())
            .limit(1)
        )
        row = self._session.scalars(statement).first()
        if row is None:
            return None, None, None
        return row.source, row.price_adjustment_basis, row.data_as_of

    # -- liquidity / market cap -------------------------------------------
    def upsert_liquidity_many(self, records: Sequence[LiquidityRecord]) -> int:
        """Upsert rolling-median liquidity records in bulk."""
        if not records:
            return 0
        rows = [
            {
                "symbol_code": record.symbol.upper(),
                "as_of": record.as_of,
                "adtv_median": record.adtv_median,
                "adv_median": record.adv_median,
                "window": record.window,
                "volume_basis": record.volume_basis,
                "source": record.source,
                "data_as_of": record.data_as_of,
            }
            for record in records
        ]
        return _bulk_upsert(
            self._session,
            V2Liquidity,
            rows,
            key_columns=["symbol_code"],
            update_columns=[
                "as_of",
                "adtv_median",
                "adv_median",
                "window",
                "volume_basis",
                "source",
                "data_as_of",
            ],
        )

    def upsert_liquidity(self, record: LiquidityRecord) -> int:
        """Upsert one ticker's rolling-median liquidity."""
        return self.upsert_liquidity_many([record])

    def get_liquidity(self, symbol: str) -> LiquidityRecord | None:
        """Return one ticker's stored liquidity, or ``None``."""
        row = self._session.get(V2Liquidity, symbol.upper())
        return _liquidity_record(row) if row is not None else None

    def upsert_market_cap(self, record: MarketCapRecord) -> int:
        """Upsert one ticker's shares outstanding and full market cap."""
        return _bulk_upsert(
            self._session,
            V2MarketCap,
            [
                {
                    "symbol_code": record.symbol.upper(),
                    "as_of": record.as_of,
                    "shares_outstanding": record.shares_outstanding,
                    "market_cap": record.market_cap,
                    "basis": record.basis,
                    "source": record.source,
                    "data_as_of": record.data_as_of,
                }
            ],
            key_columns=["symbol_code"],
            update_columns=[
                "as_of",
                "shares_outstanding",
                "market_cap",
                "basis",
                "source",
                "data_as_of",
            ],
        )

    def get_market_cap(self, symbol: str) -> MarketCapRecord | None:
        """Return one ticker's stored market cap, or ``None``."""
        row = self._session.get(V2MarketCap, symbol.upper())
        return _market_cap_record(row) if row is not None else None

    # -- corporate actions -------------------------------------------------
    def replace_corporate_actions(
        self, ticker: str, actions: Sequence[CorporateAction], *, data_as_of: date
    ) -> int:
        """Replace one ticker's stored DIV/ISS events (idempotent per ticker)."""
        code = ticker.upper()
        self._session.execute(delete(V2CorporateAction).where(V2CorporateAction.ticker == code))
        rows = [
            {
                "ticker": code,
                "event_type": action.event_type,
                "exright_date": action.exright_date,
                "record_date": action.record_date,
                "ratio": action.ratio,
                "value": action.value,
                "source": action.source,
                "data_as_of": data_as_of,
            }
            for action in actions
            if action.event_type in {"DIV", "ISS"}
        ]
        if not rows:
            return 0
        self._session.add_all([V2CorporateAction(**row) for row in rows])
        self._session.flush()
        return len(rows)

    def get_corporate_actions(self, ticker: str) -> list[CorporateAction]:
        """Return one ticker's stored corporate actions, ordered by ex-date."""
        statement = (
            select(V2CorporateAction)
            .where(V2CorporateAction.ticker == ticker.upper())
            .order_by(V2CorporateAction.exright_date)
        )
        return [_action_record(row) for row in self._session.scalars(statement)]

    def list_all_corporate_actions(
        self, symbols: Sequence[str] | None = None, *, chunk_size: int = 200
    ) -> dict[str, list[CorporateAction]]:
        """Return stored corporate actions grouped by ticker, ordered by ex-date."""
        grouped: dict[str, list[CorporateAction]] = {}
        if symbols is not None:
            unique = sorted({symbol.strip().upper() for symbol in symbols if symbol.strip()})
            if not unique:
                return {}
            for idx in range(0, len(unique), chunk_size):
                chunk = unique[idx : idx + chunk_size]
                statement = (
                    select(V2CorporateAction)
                    .where(V2CorporateAction.ticker.in_(chunk))
                    .order_by(V2CorporateAction.ticker, V2CorporateAction.exright_date)
                )
                for row in self._session.scalars(statement):
                    grouped.setdefault(row.ticker.upper(), []).append(_action_record(row))
            return grouped
        statement = select(V2CorporateAction).order_by(
            V2CorporateAction.ticker, V2CorporateAction.exright_date
        )
        for row in self._session.scalars(statement):
            grouped.setdefault(row.ticker.upper(), []).append(_action_record(row))
        return grouped

    # -- progress / checkpoints -------------------------------------------
    def get_progress(self, kind: str, symbol: str) -> ProgressRecord | None:
        """Return one checkpoint, or ``None`` when the unit has never run."""
        row = self._session.get(V2Progress, (kind, symbol.upper()))
        return _progress_record(row) if row is not None else None

    def set_progress_many(self, records: Sequence[ProgressRecord]) -> int:
        """Upsert checkpoints in bulk, preserving existing positive row counts."""
        if not records:
            return 0
        need_existing = {r.symbol.upper() for r in records if r.rows <= 0}
        existing_rows: dict[tuple[str, str], int] = {}
        if need_existing:
            unique_symbols = sorted(need_existing)
            for idx in range(0, len(unique_symbols), 200):
                chunk = unique_symbols[idx : idx + 200]
                stmt = select(
                    V2Progress.kind, V2Progress.symbol, V2Progress.rows
                ).where(V2Progress.symbol.in_(chunk), V2Progress.rows > 0)
                for kind, sym, row_count in self._session.execute(stmt):
                    existing_rows[(kind, sym)] = int(row_count)
        now = utcnow()
        payload = []
        for record in records:
            symbol = record.symbol.upper()
            rows = record.rows
            if rows <= 0:
                stored = existing_rows.get((record.kind, symbol))
                if stored is not None and stored > 0:
                    rows = stored
            payload.append(
                {
                    "kind": record.kind,
                    "symbol": symbol,
                    "state": record.state,
                    "last_date": record.last_date,
                    "rows": rows,
                    "error": record.error,
                    "updated_at": now,
                }
            )
        return _bulk_upsert(
            self._session,
            V2Progress,
            payload,
            key_columns=["kind", "symbol"],
            update_columns=["state", "last_date", "rows", "error", "updated_at"],
        )

    def set_progress(self, record: ProgressRecord) -> int:
        """Upsert one checkpoint (state, last committed date, row count, error).

        A zero row count never blanks a historical one. An incremental fetch that
        brings no new bar for a ticker that already has stored rows reports zero,
        so the stored count is kept while ``state``, ``last_date``, ``error`` and
        ``updated_at`` still move forward. The stored count is read as a column
        scalar so an already-loaded ORM copy cannot shadow the committed value.
        """
        return self.set_progress_many([record])

    def list_progress(self, kind: str) -> list[ProgressRecord]:
        """Return every checkpoint for ``kind``, sorted by ticker."""
        statement = (
            select(V2Progress)
            .where(V2Progress.kind == kind)
            .order_by(V2Progress.symbol)
        )
        return [_progress_record(row) for row in self._session.scalars(statement)]

    # -- analytics helpers -------------------------------------------------
    def list_liquidity(self) -> list[LiquidityRecord]:
        """Return every stored liquidity record, sorted by ticker."""
        statement = select(V2Liquidity).order_by(V2Liquidity.symbol_code)
        return [_liquidity_record(row) for row in self._session.scalars(statement)]

    def list_market_cap(self) -> list[MarketCapRecord]:
        """Return every stored market-cap record, sorted by ticker."""
        statement = select(V2MarketCap).order_by(V2MarketCap.symbol_code)
        return [_market_cap_record(row) for row in self._session.scalars(statement)]

    def price_adjustment_bases(self) -> dict[str, str]:
        """Return the distinct price-adjustment basis (or bases) per ticker."""
        statement = select(
            V2DailyPrice.symbol_code, V2DailyPrice.price_adjustment_basis
        ).distinct()
        grouped: dict[str, set[str]] = {}
        for symbol, basis in self._session.execute(statement):
            grouped.setdefault(symbol.upper(), set()).add(basis)
        return {symbol: "+".join(sorted(bases)) for symbol, bases in grouped.items()}

    def overall_latest_price_date(self) -> date | None:
        """Return the newest stored bar date across every ticker (or ``None``)."""
        return self._session.scalar(select(func.max(V2DailyPrice.date)))

    def history_starts(self) -> dict[str, date]:
        """Return the first stored bar date per ticker (one cheap group-by).

        Used to surface a "partial history" warning without a query per ticker.
        """
        statement = select(V2DailyPrice.symbol_code, func.min(V2DailyPrice.date)).group_by(
            V2DailyPrice.symbol_code
        )
        return {symbol.upper(): start for symbol, start in self._session.execute(statement)}

    # -- adjustment-quality flags -----------------------------------------
    def upsert_adjustment_flags(self, records: Sequence[AdjustmentFlagRecord]) -> int:
        """Upsert the per-ticker adjustment-quality flags computed by the job."""
        rows = [
            {
                "ticker": record.ticker.strip().upper(),
                "severity": record.severity,
                "flagged": record.flagged,
                "exclude_from_group_indices": record.exclude_from_group_indices,
                "reasons": list(record.reasons),
                "dates": [day.isoformat() for day in record.dates],
                "anomalies": [
                    {
                        "date": anomaly.date.isoformat(),
                        "exclude": anomaly.exclude,
                        "category": anomaly.category,
                        "reason": anomaly.reason,
                    }
                    for anomaly in record.anomalies
                ],
                "source": record.source,
                "data_as_of": record.data_as_of,
            }
            for record in records
        ]
        return _bulk_upsert(
            self._session,
            V2AdjustmentFlag,
            rows,
            key_columns=["ticker"],
            update_columns=[
                "severity",
                "flagged",
                "exclude_from_group_indices",
                "reasons",
                "dates",
                "anomalies",
                "source",
                "data_as_of",
            ],
        )

    def list_adjustment_flags(
        self,
        *,
        include_anomalies: bool = True,
        anomalies_for_excluded_only: bool = False,
    ) -> list[AdjustmentFlagRecord]:
        """Return every stored adjustment-quality flag, sorted by ticker."""
        if include_anomalies and not anomalies_for_excluded_only:
            statement = select(V2AdjustmentFlag).order_by(V2AdjustmentFlag.ticker)
            return [_adjustment_flag_record(row) for row in self._session.scalars(statement)]

        anomalies_col = (
            case(
                (V2AdjustmentFlag.exclude_from_group_indices.is_(True), V2AdjustmentFlag.anomalies),
                else_=None,
            )
            if include_anomalies
            else None
        )
        columns: list[Any] = [
            V2AdjustmentFlag.ticker,
            V2AdjustmentFlag.severity,
            V2AdjustmentFlag.flagged,
            V2AdjustmentFlag.exclude_from_group_indices,
            V2AdjustmentFlag.reasons,
            V2AdjustmentFlag.dates,
            V2AdjustmentFlag.source,
            V2AdjustmentFlag.data_as_of,
        ]
        if anomalies_col is not None:
            columns.append(anomalies_col)
        flag_statement = select(*columns).order_by(V2AdjustmentFlag.ticker)
        records: list[AdjustmentFlagRecord] = []
        for row in self._session.execute(flag_statement):
            raw_anomalies = row[8] if anomalies_col is not None else None
            records.append(
                AdjustmentFlagRecord(
                    ticker=row[0],
                    severity=row[1],
                    flagged=row[2],
                    exclude_from_group_indices=row[3],
                    reasons=list(row[4] or []),
                    dates=[date.fromisoformat(value) for value in (row[5] or [])],
                    anomalies=_anomaly_records(raw_anomalies),
                    source=row[6],
                    data_as_of=row[7],
                )
            )
        return records

    def adjustment_flags_available(self) -> bool:
        """Return ``True`` when the flags were computed (the table is not empty)."""
        count = self._session.scalar(select(func.count()).select_from(V2AdjustmentFlag))
        return bool(count)

    def adjustment_flags_stamp(self) -> tuple[int, date | None]:
        """Return ``(row_count, max_data_as_of)`` for cache invalidation."""
        row = self._session.execute(
            select(func.count(), func.max(V2AdjustmentFlag.data_as_of))
        ).one()
        return int(row[0] or 0), row[1]

    def universe_snapshot_stamp(self) -> tuple[date | None, int, int, int, int]:
        """Return ``(latest_price, master_n, liq_n, cap_n, flag_n)`` in one SQL query."""
        row = self._session.execute(
            select(
                select(func.max(V2DailyPrice.date)).scalar_subquery(),
                select(func.count()).select_from(V2TickerMaster).scalar_subquery(),
                select(func.count()).select_from(V2Liquidity).scalar_subquery(),
                select(func.count()).select_from(V2MarketCap).scalar_subquery(),
                select(func.count()).select_from(V2AdjustmentFlag).scalar_subquery(),
            )
        ).one()
        return (
            row[0],
            int(row[1] or 0),
            int(row[2] or 0),
            int(row[3] or 0),
            int(row[4] or 0),
        )


    # -- financial ratios (V2b) -------------------------------------------
    def upsert_ratios(self, records: Sequence[RatioRecord]) -> int:
        """Upsert per-ticker, per-period trimmed ratios.

        A provider can return the same ``(symbol, period, period_type)`` twice in
        one batch (SSI did for ``AAH``). ``_bulk_upsert`` merges such duplicates
        before building the ``ON CONFLICT DO UPDATE`` statement, because Postgres
        raises ``CardinalityViolation`` when one statement names a row twice.
        """
        rows = [
            {
                "symbol_code": record.symbol.upper(),
                "period": record.period,
                "period_type": record.period_type,
                "ratio_group": record.ratio_group,
                "ratios": dict(record.ratios),
                "source": record.source,
                "data_as_of": record.data_as_of,
            }
            for record in records
        ]
        return _bulk_upsert(
            self._session,
            V2FinancialRatio,
            rows,
            key_columns=["symbol_code", "period", "period_type"],
            update_columns=["ratio_group", "ratios", "source", "data_as_of"],
        )

    def get_ratios(self, symbol: str) -> list[RatioRecord]:
        """Return one ticker's stored ratios, newest period first."""
        statement = (
            select(V2FinancialRatio)
            .where(V2FinancialRatio.symbol_code == symbol.upper())
            .order_by(V2FinancialRatio.period.desc(), V2FinancialRatio.period_type)
        )
        return [_ratio_record(row) for row in self._session.scalars(statement)]

    def list_ratio_periods(self, symbol: str) -> list[tuple[date, str]]:
        """Return ``(period, period_type)`` pairs for ``symbol``, newest first."""
        statement = (
            select(V2FinancialRatio.period, V2FinancialRatio.period_type)
            .where(V2FinancialRatio.symbol_code == symbol.upper())
            .order_by(V2FinancialRatio.period.desc(), V2FinancialRatio.period_type)
        )
        return [
            (period, period_type)
            for period, period_type in self._session.execute(statement)
        ]

    def count_ratio_peers_by_period(
        self,
        symbols: Sequence[str],
        *,
        period_type: str,
        chunk_size: int = 200,
    ) -> dict[date, int]:
        """Return ``{period: peer_count}`` for ``symbols`` under ``period_type``."""
        unique = sorted({symbol.strip().upper() for symbol in symbols if symbol.strip()})
        if not unique:
            return {}
        counts: dict[date, int] = {}
        for idx in range(0, len(unique), chunk_size):
            chunk = unique[idx : idx + chunk_size]
            statement = (
                select(V2FinancialRatio.period, func.count())
                .where(
                    V2FinancialRatio.symbol_code.in_(chunk),
                    V2FinancialRatio.period_type == period_type,
                )
                .group_by(V2FinancialRatio.period)
            )
            for period, total in self._session.execute(statement):
                counts[period] = counts.get(period, 0) + int(total or 0)
        return counts

    def list_ratios_for_symbols(
        self,
        symbols: Sequence[str],
        *,
        period: date,
        period_type: str,
        chunk_size: int = 200,
    ) -> list[RatioRecord]:
        """Return ratios for ``symbols`` at ``(period, period_type)``."""
        unique = sorted({symbol.strip().upper() for symbol in symbols if symbol.strip()})
        if not unique:
            return []
        rows: list[RatioRecord] = []
        for idx in range(0, len(unique), chunk_size):
            chunk = unique[idx : idx + chunk_size]
            statement = (
                select(V2FinancialRatio)
                .where(
                    V2FinancialRatio.symbol_code.in_(chunk),
                    V2FinancialRatio.period == period,
                    V2FinancialRatio.period_type == period_type,
                )
                .order_by(V2FinancialRatio.symbol_code, V2FinancialRatio.period)
            )
            rows.extend(_ratio_record(row) for row in self._session.scalars(statement))
        return rows

    def list_ratios_history_for_symbols(
        self,
        symbols: Sequence[str],
        *,
        max_period: date | None = None,
        chunk_size: int = 200,
    ) -> dict[str, list[RatioRecord]]:
        """Return all stored ratio periods per symbol, ordered oldest period first."""
        unique = sorted({symbol.strip().upper() for symbol in symbols if symbol.strip()})
        if not unique:
            return {}
        grouped: dict[str, list[RatioRecord]] = {}
        for idx in range(0, len(unique), chunk_size):
            chunk = unique[idx : idx + chunk_size]
            statement = select(V2FinancialRatio).where(
                V2FinancialRatio.symbol_code.in_(chunk)
            )
            if max_period is not None:
                statement = statement.where(V2FinancialRatio.period <= max_period)
            statement = statement.order_by(
                V2FinancialRatio.symbol_code,
                V2FinancialRatio.period.asc(),
                V2FinancialRatio.period_type.asc(),
            )
            for row in self._session.scalars(statement):
                grouped.setdefault(row.symbol_code.upper(), []).append(_ratio_record(row))
        return grouped

    def get_ratio(
        self, symbol: str, period: date, period_type: str
    ) -> RatioRecord | None:
        """Return one ticker's ratio record for ``(period, period_type)``, or ``None``."""
        row = self._session.get(V2FinancialRatio, (symbol.upper(), period, period_type))
        return _ratio_record(row) if row is not None else None

    def list_ratios(
        self, *, period: date | None = None, period_type: str | None = None
    ) -> list[RatioRecord]:
        """Return stored ratios, optionally filtered to one period and period type."""
        statement = select(V2FinancialRatio)
        if period is not None:
            statement = statement.where(V2FinancialRatio.period == period)
        if period_type is not None:
            statement = statement.where(V2FinancialRatio.period_type == period_type)
        statement = statement.order_by(
            V2FinancialRatio.symbol_code, V2FinancialRatio.period
        )
        return [_ratio_record(row) for row in self._session.scalars(statement)]

    def latest_ratio_period(self, symbol: str) -> date | None:
        """Return the newest stored ratio period for ``symbol`` (or ``None``)."""
        return self._session.scalar(
            select(func.max(V2FinancialRatio.period)).where(
                V2FinancialRatio.symbol_code == symbol.upper()
            )
        )

    # -- precomputed sector statistics (V2b) ------------------------------
    def upsert_sector_statistics(
        self, records: Sequence[SectorStatisticRecord]
    ) -> int:
        """Upsert the precomputed sector peer statistics."""
        rows = [
            {
                "sector": record.sector,
                "ratio": record.ratio,
                "period": record.period,
                "period_type": record.period_type,
                "n": record.n,
                "median": record.median,
                "mean": record.mean,
                "winsorized_mean": record.winsorized_mean,
                "p5": record.p5,
                "p95": record.p95,
                "minimum": record.minimum,
                "maximum": record.maximum,
                "percentile_ranks": dict(record.percentile_ranks),
                "source": record.source,
                "data_as_of": record.data_as_of,
            }
            for record in records
        ]
        return _bulk_upsert(
            self._session,
            V2SectorStatistic,
            rows,
            key_columns=["sector", "ratio", "period", "period_type"],
            update_columns=[
                "n", "median", "mean", "winsorized_mean", "p5", "p95",
                "minimum", "maximum", "percentile_ranks", "source", "data_as_of",
            ],
        )

    def list_sector_statistics(self) -> list[SectorStatisticRecord]:
        """Return every stored sector statistic, sorted by sector/ratio/period."""
        statement = select(V2SectorStatistic).order_by(
            V2SectorStatistic.sector,
            V2SectorStatistic.ratio,
            V2SectorStatistic.period,
            V2SectorStatistic.period_type,
        )
        return [
            _sector_statistic_record(row) for row in self._session.scalars(statement)
        ]

    def count_sector_statistics(self) -> int:
        """Return the number of precomputed sector-statistic rows."""
        total = self._session.scalar(select(func.count()).select_from(V2SectorStatistic))
        return int(total or 0)

    # -- financial statements ---------------------------------------------
    def upsert_statements(self, records: Sequence[StatementRecord]) -> int:
        """Upsert per-ticker, per-period normalized financial statements."""
        rows = [
            {
                "symbol_code": record.symbol.strip().upper(),
                "statement_type": record.statement_type,
                "period": record.period,
                "period_type": record.period_type,
                "template_group": record.template_group,
                "items": dict(record.items),
                "source": record.source,
                "data_as_of": record.data_as_of,
            }
            for record in records
        ]
        return _bulk_upsert(
            self._session,
            V2FinancialStatement,
            rows,
            key_columns=["symbol_code", "statement_type", "period", "period_type"],
            update_columns=["template_group", "items", "source", "data_as_of"],
        )

    def get_statements(
        self,
        symbol: str,
        *,
        statement_type: str,
        period_type: str,
        limit: int | None = None,
    ) -> list[StatementRecord]:
        """Return stored statements for ``symbol``, newest period first."""
        statement = (
            select(V2FinancialStatement)
            .where(
                V2FinancialStatement.symbol_code == symbol.strip().upper(),
                V2FinancialStatement.statement_type == statement_type,
                V2FinancialStatement.period_type == period_type,
            )
            .order_by(V2FinancialStatement.period.desc())
        )
        if limit is not None and limit > 0:
            statement = statement.limit(limit)
        return [_statement_record(row) for row in self._session.scalars(statement)]

    def list_statements(
        self,
        *,
        symbol: str | None = None,
        statement_type: str | None = None,
        period_type: str | None = None,
    ) -> list[StatementRecord]:
        """Return stored financial statements, optionally filtered."""
        statement = select(V2FinancialStatement)
        if symbol is not None:
            statement = statement.where(
                V2FinancialStatement.symbol_code == symbol.strip().upper()
            )
        if statement_type is not None:
            statement = statement.where(
                V2FinancialStatement.statement_type == statement_type
            )
        if period_type is not None:
            statement = statement.where(V2FinancialStatement.period_type == period_type)
        statement = statement.order_by(
            V2FinancialStatement.symbol_code,
            V2FinancialStatement.statement_type,
            V2FinancialStatement.period_type,
            V2FinancialStatement.period.desc(),
        )
        return [_statement_record(row) for row in self._session.scalars(statement)]

    def list_statement_period_types(
        self, symbol: str, *, statement_type: str | None = None
    ) -> list[str]:
        """Return distinct ``period_type`` values stored for ``symbol``."""
        statement = (
            select(V2FinancialStatement.period_type)
            .where(V2FinancialStatement.symbol_code == symbol.strip().upper())
            .distinct()
        )
        if statement_type is not None:
            statement = statement.where(
                V2FinancialStatement.statement_type == statement_type
            )
        return list(self._session.scalars(statement))

    def has_any_statements(self, symbol: str) -> bool:
        """Return ``True`` when at least one statement row exists for ``symbol``."""
        found = self._session.scalar(
            select(V2FinancialStatement.period)
            .where(V2FinancialStatement.symbol_code == symbol.strip().upper())
            .limit(1)
        )
        return found is not None

    def statement_freshness_summary(self) -> dict[str, dict[str, date]]:
        """Return ``{symbol: {period_type: max_period}}`` across all stored statements."""
        statement = select(
            V2FinancialStatement.symbol_code,
            V2FinancialStatement.period_type,
            func.max(V2FinancialStatement.period),
        ).group_by(V2FinancialStatement.symbol_code, V2FinancialStatement.period_type)
        summary: dict[str, dict[str, date]] = {}
        for sym, pt, max_period in self._session.execute(statement):
            if max_period is not None:
                summary.setdefault(sym.upper(), {})[pt] = max_period
        return summary


__all__ = ["V2Store"]

