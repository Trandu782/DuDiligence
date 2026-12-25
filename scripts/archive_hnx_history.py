"""Export a permanent archive of HNX-Index bars and HNX-listed tickers before cutover.

Under Circular 139/2025/TT-BTC:
- 2026-12-23 is the last trading session for all HNX-listed equities and HNX-Index.
- 2026-12-24 to 2026-12-25: trading of those equities is suspended.
- 2026-12-28: those equities resume trading on HOSE (daily price limit shifts from
  ±10% to ±7%), and HNX permanently discontinues ``HNXINDEX``.

This script exports two CSV files from the configured database into
``data/reference/archive/hnx_2026_12_23/``:

1. ``hnxindex_daily.csv`` — every ``indices_daily`` row for ``HNXINDEX`` through
   ``2026-12-23``.
2. ``hnx_listed_tickers_2026_12_23.csv`` — every ``v2_ticker_master`` row whose
   ``exchange`` is ``HNX`` prior to the Dec 28 cutover (``ticker,exchange,as_of``).

Run from the repo root:

    python scripts/archive_hnx_history.py
    python scripts/archive_hnx_history.py --database-url sqlite:///vnopt.db
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from data.db.base import create_engine_for, create_session_factory, session_scope
from data.db.models import IndexDaily, V2TickerMaster
from data.settings import get_settings

#: Final trading session for HNX-listed equities and HNX-Index.
HNX_CUTOFF_DATE = date(2026, 12, 23)

#: Default output directory under ``data/reference/archive/``.
DEFAULT_ARCHIVE_DIR = (
    Path(__file__).resolve().parents[1] / "data" / "reference" / "archive" / "hnx_2026_12_23"
)

HNXINDEX_FILENAME = "hnxindex_daily.csv"
HNX_TICKERS_FILENAME = "hnx_listed_tickers_2026_12_23.csv"

HNXINDEX_COLUMNS: tuple[str, ...] = (
    "index_code",
    "date",
    "open",
    "high",
    "low",
    "close",
    "adj_close",
    "volume",
    "value",
    "source",
)
HNX_TICKERS_COLUMNS: tuple[str, ...] = ("ticker", "exchange", "as_of")


def export_hnxindex_daily(
    session: Session,
    out_path: Path,
    *,
    cutoff: date = HNX_CUTOFF_DATE,
) -> int:
    """Write all ``indices_daily`` rows for ``HNXINDEX`` through ``cutoff`` to CSV."""
    rows = list(
        session.scalars(
            select(IndexDaily)
            .where(IndexDaily.index_code == "HNXINDEX", IndexDaily.date <= cutoff)
            .order_by(IndexDaily.date)
        )
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(HNXINDEX_COLUMNS)
        for row in rows:
            writer.writerow(
                [
                    row.index_code,
                    row.date.isoformat(),
                    row.open,
                    row.high,
                    row.low,
                    row.close,
                    row.adj_close,
                    row.volume,
                    "" if row.value is None else row.value,
                    row.source,
                ]
            )
    return len(rows)


def export_hnx_listed_tickers(
    session: Session,
    out_path: Path,
    *,
    overwrite_empty: bool = False,
) -> int:
    """Write ``v2_ticker_master`` rows with ``exchange == 'HNX'`` to CSV.

    If the database has already flipped all HNX tickers to HOSE (0 matching rows)
    and ``out_path`` already exists, the existing archive is preserved unless
    ``overwrite_empty=True``.
    """
    rows = list(
        session.scalars(
            select(V2TickerMaster)
            .where(func.upper(V2TickerMaster.exchange) == "HNX")
            .order_by(V2TickerMaster.ticker)
        )
    )
    if not rows and out_path.is_file() and not overwrite_empty:
        print(
            f"warning: 0 HNX rows in v2_ticker_master; keeping existing {out_path}",
            file=sys.stderr,
        )
        return 0
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(HNX_TICKERS_COLUMNS)
        for row in rows:
            writer.writerow(
                [
                    row.ticker.strip().upper(),
                    row.exchange.strip().upper(),
                    row.data_as_of.isoformat(),
                ]
            )
    return len(rows)


def export_hnx_archive(
    session_factory: sessionmaker[Session],
    out_dir: Path = DEFAULT_ARCHIVE_DIR,
    *,
    cutoff: date = HNX_CUTOFF_DATE,
    overwrite_empty: bool = False,
) -> tuple[int, int]:
    """Export both HNX archive CSV files into ``out_dir`` and return ``(index_rows, tickers)``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    with session_scope(session_factory) as session:
        index_count = export_hnxindex_daily(session, out_dir / HNXINDEX_FILENAME, cutoff=cutoff)
        ticker_count = export_hnx_listed_tickers(
            session, out_dir / HNX_TICKERS_FILENAME, overwrite_empty=overwrite_empty
        )
    return index_count, ticker_count


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python scripts/archive_hnx_history.py",
        description="Archive HNXINDEX history and pre-cutover HNX-listed tickers to CSV.",
    )
    parser.add_argument(
        "--database-url",
        default=None,
        help="SQLAlchemy database URL (defaults to DATABASE_URL / local vnopt.db).",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=DEFAULT_ARCHIVE_DIR,
        help=f"Output archive directory (default: {DEFAULT_ARCHIVE_DIR}).",
    )
    parser.add_argument(
        "--cutoff",
        default=HNX_CUTOFF_DATE.isoformat(),
        metavar="YYYY-MM-DD",
        help="Inclusive final date for HNXINDEX bars (default: 2026-12-23).",
    )
    parser.add_argument(
        "--force-empty",
        action="store_true",
        help="Overwrite an existing ticker CSV even if v2_ticker_master has 0 HNX rows.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    try:
        cutoff = date.fromisoformat(args.cutoff)
    except ValueError:
        print(f"invalid --cutoff date: {args.cutoff!r} (expected YYYY-MM-DD)", file=sys.stderr)
        return 2

    db_url = args.database_url or get_settings().database_url
    engine = create_engine_for(db_url)
    try:
        session_factory = create_session_factory(engine)
        index_count, ticker_count = export_hnx_archive(
            session_factory,
            args.out_dir,
            cutoff=cutoff,
            overwrite_empty=args.force_empty,
        )
    finally:
        engine.dispose()

    print(
        f"archived {index_count} HNXINDEX bars -> {args.out_dir / HNXINDEX_FILENAME}"
    )
    print(
        f"archived {ticker_count} HNX tickers  -> {args.out_dir / HNX_TICKERS_FILENAME}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
