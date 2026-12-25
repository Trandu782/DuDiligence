"""Tests for scripts/archive_hnx_history.py."""

from __future__ import annotations

import csv
import importlib.util
from datetime import date
from pathlib import Path

from data.db.base import create_all, create_engine_for, create_session_factory, session_scope
from data.db.repositories import SqlIndexRepository
from data.models import PriceBar
from data.v2.precompute_schemas import TickerRecord
from data.v2.store import V2Store

SCRIPT_PATH = Path(__file__).resolve().parents[3] / "scripts" / "archive_hnx_history.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("archive_hnx_history", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_archive_hnx_history_exports_index_and_hnx_tickers(tmp_path: Path) -> None:
    mod = _load_script()
    engine = create_engine_for(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    create_all(engine)
    factory = create_session_factory(engine)
    try:
        with session_scope(factory) as session:
            SqlIndexRepository(session).upsert_many(
                "HNXINDEX",
                [
                    PriceBar(
                        date=date(2026, 12, 22),
                        open=260.0,
                        high=262.0,
                        low=259.0,
                        close=261.0,
                        adj_close=261.0,
                        volume=40_000_000,
                        value=None,
                        source="vci",
                    ),
                    PriceBar(
                        date=date(2026, 12, 23),
                        open=261.0,
                        high=263.0,
                        low=260.0,
                        close=262.5,
                        adj_close=262.5,
                        volume=45_000_000,
                        value=800_000_000_000.0,
                        source="vci",
                    ),
                    # Beyond cutoff: must be excluded
                    PriceBar(
                        date=date(2026, 12, 28),
                        open=0.0,
                        high=0.0,
                        low=0.0,
                        close=0.0,
                        adj_close=0.0,
                        volume=0,
                        value=None,
                        source="vci",
                    ),
                ],
            )
            V2Store(session).upsert_ticker_master(
                [
                    TickerRecord(
                        ticker="PVS",
                        exchange="HNX",
                        source="ssi_statistics",
                        data_as_of=date(2026, 12, 23),
                    ),
                    TickerRecord(
                        ticker="SHS",
                        exchange="HNX",
                        source="ssi_statistics",
                        data_as_of=date(2026, 12, 23),
                    ),
                    TickerRecord(
                        ticker="VCB",
                        exchange="HOSE",
                        source="ssi_statistics",
                        data_as_of=date(2026, 12, 23),
                    ),
                ]
            )

        out_dir = tmp_path / "archive"
        index_rows, ticker_rows = mod.export_hnx_archive(factory, out_dir)
        assert index_rows == 2
        assert ticker_rows == 2

        with (out_dir / mod.HNXINDEX_FILENAME).open("r", encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        assert [row["date"] for row in rows] == ["2026-12-22", "2026-12-23"]
        assert rows[0]["value"] == ""
        assert rows[1]["close"] == "262.5"

        with (out_dir / mod.HNX_TICKERS_FILENAME).open("r", encoding="utf-8", newline="") as f:
            tickers = list(csv.DictReader(f))
        assert tickers == [
            {"ticker": "PVS", "exchange": "HNX", "as_of": "2026-12-23"},
            {"ticker": "SHS", "exchange": "HNX", "as_of": "2026-12-23"},
        ]
    finally:
        engine.dispose()
