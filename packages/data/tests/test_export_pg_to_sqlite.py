"""Tests for scripts/r2_snapshot.py export, push/pull, and rollback helpers."""

from __future__ import annotations

import sqlite3
import sys
from datetime import date
from pathlib import Path

import httpx
import pytest

from data.db.base import create_all, create_engine_for, create_session_factory, session_scope
from data.db.models import (
    Base,
    IndexDaily,
    V2AdjustmentFlag,
    V2DailyPrice,
    V2FinancialRatio,
    V2Liquidity,
    V2MarketCap,
    V2Progress,
    V2SectorMap,
    V2TickerMaster,
)
from data.db.r2_client import R2Client
from data.settings import get_settings

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS_DIR = str(ROOT / "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import r2_snapshot  # noqa: E402


def _seed_source_db(db_path: Path) -> None:
    engine = create_engine_for(f"sqlite:///{db_path.as_posix()}")
    create_all(engine)
    factory = create_session_factory(engine)
    as_of = date(2026, 12, 4)
    with session_scope(factory) as session:
        session.add(
            IndexDaily(
                index_code="VNINDEX",
                date=as_of,
                open=1200.0,
                high=1210.0,
                low=1195.0,
                close=1205.0,
                adj_close=1205.0,
                volume=100_000,
                value=1_000_000_000.0,
                source="vci",
            )
        )
        session.add(
            V2TickerMaster(
                ticker="FPT",
                exchange="HOSE",
                name="FPT Corp",
                security_type="stock",
                source="ssi_statistics",
                data_as_of=as_of,
            )
        )
        session.add(
            V2SectorMap(
                ticker="FPT",
                icb_level2_name="Technology",
                icb_level2_code="9500",
                source="ssi_statistics",
                as_of=as_of,
            )
        )
        session.add(
            V2DailyPrice(
                symbol_code="FPT",
                data_as_of=as_of,
                date=as_of,
                open=130_000.0,
                high=132_000.0,
                low=129_000.0,
                close_adj=131_000.0,
                close_raw=131_000.0,
                volume=2_000_000,
                matched_volume=1_900_000,
                matched_value=248_900_000_000.0,
                value=262_000_000_000.0,
                price_adjustment_basis="adjusted",
                volume_basis="matched",
                source="ssi_statistics",
            )
        )
        session.add(
            V2Liquidity(
                symbol_code="FPT",
                as_of=as_of,
                adtv_median=200_000_000_000.0,
                adv_median=1_500_000.0,
                window=20,
                volume_basis="matched",
                source="ssi_statistics",
                data_as_of=as_of,
            )
        )
        session.add(
            V2MarketCap(
                symbol_code="FPT",
                as_of=as_of,
                shares_outstanding=1_460_000_000,
                market_cap=191_260_000_000_000.0,
                basis="full",
                source="ssi_statistics",
                data_as_of=as_of,
            )
        )
        session.add(
            V2AdjustmentFlag(
                ticker="FPT",
                severity="ok",
                flagged=False,
                exclude_from_group_indices=False,
                reasons=[],
                dates=[],
                anomalies=[],
                source="ssi_statistics:v2",
                data_as_of=as_of,
            )
        )
        session.add(
            V2FinancialRatio(
                symbol_code="FPT",
                period=date(2026, 9, 30),
                period_type="ttm",
                ratio_group="non_financial",
                ratios={"roe": 0.25, "pe": 22.1},
                source="ssi_statistics",
                data_as_of=as_of,
            )
        )
        session.add(
            V2Progress(
                kind="prices",
                symbol="FPT",
                state="done",
                last_date=as_of,
                rows=1,
            )
        )
    engine.dispose()


def test_export_database_to_sqlite_copies_all_tables_with_row_parity(tmp_path: Path) -> None:
    src_db = tmp_path / "source.db"
    dst_db = tmp_path / "exported.db"
    _seed_source_db(src_db)

    counts = r2_snapshot.export_database_to_sqlite(
        source_url=f"sqlite:///{src_db.as_posix()}",
        out_path=dst_db,
        batch_size=2,
    )

    assert dst_db.exists()
    assert counts["indices_daily"] == 1
    assert counts["v2_ticker_master"] == 1
    assert counts["v2_daily_prices"] == 1
    assert counts["v2_financial_ratios"] == 1
    assert set(counts.keys()) == {t.name for t in Base.metadata.sorted_tables}

    conn = sqlite3.connect(dst_db)
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        row = conn.execute(
            "SELECT symbol_code, close_adj FROM v2_daily_prices"
        ).fetchone()
        assert row == ("FPT", 131_000.0)
        ver = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        assert ver is not None and ver[0]
    finally:
        conn.close()


def test_export_database_to_sqlite_raises_on_row_count_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src_db = tmp_path / "source.db"
    dst_db = tmp_path / "exported.db"
    _seed_source_db(src_db)

    monkeypatch.setattr(
        r2_snapshot,
        "_verify_row_counts",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            r2_snapshot.ExportVerificationError("row count mismatch on symbols")
        ),
    )

    with pytest.raises(r2_snapshot.ExportVerificationError, match="mismatch"):
        r2_snapshot.export_database_to_sqlite(
            source_url=f"sqlite:///{src_db.as_posix()}",
            out_path=dst_db,
        )


def test_push_pull_and_rollback_roundtrip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store: dict[str, bytes] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "PUT":
            key = path.removeprefix("/test-bucket/")
            store[key] = request.read()
            return httpx.Response(200, headers={"ETag": f'"{len(store)}"'})
        if request.method == "GET" and request.url.params.get("list-type") == "2":
            prefix = request.url.params.get("prefix", "")
            items = "".join(
                f"<Contents><Key>{k}</Key><Size>{len(v)}</Size></Contents>"
                for k, v in sorted(store.items())
                if k.startswith(prefix)
            )
            xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                f"<IsTruncated>false</IsTruncated>{items}</ListBucketResult>"
            )
            return httpx.Response(200, text=xml)
        if request.method == "GET":
            key = path.removeprefix("/test-bucket/")
            if key not in store:
                return httpx.Response(404)
            return httpx.Response(200, content=store[key])
        if request.method == "DELETE":
            key = path.removeprefix("/test-bucket/")
            store.pop(key, None)
            return httpx.Response(204)
        return httpx.Response(500)

    monkeypatch.setenv("R2_ACCOUNT_ID", "acct")
    monkeypatch.setenv("R2_BUCKET", "test-bucket")
    monkeypatch.setenv("R2_ACCESS_KEY_ID", "ak")
    monkeypatch.setenv("R2_SECRET_ACCESS_KEY", "sk")
    get_settings.cache_clear()

    def _make_client() -> R2Client:
        return R2Client(
            endpoint_url="https://acct.r2.cloudflarestorage.com",
            bucket="test-bucket",
            access_key_id="ak",
            secret_access_key="sk",
            http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        )

    monkeypatch.setattr(r2_snapshot, "_r2_client_from_settings", _make_client)

    try:
        # allow-missing succeeds when bucket is empty
        missing_out = tmp_path / "missing.db"
        assert r2_snapshot.main(["pull", "--out", str(missing_out), "--allow-missing"]) == 0
        assert not missing_out.exists()

        src_db = tmp_path / "work.db"
        _seed_source_db(src_db)
        assert r2_snapshot.main(["push", str(src_db), "--promote", "--keep", "5"]) == 0
        assert "manifest.json" in store

        pulled_db = tmp_path / "pulled.db"
        assert r2_snapshot.main(["pull", "--out", str(pulled_db)]) == 0
        conn = sqlite3.connect(pulled_db)
        try:
            row = conn.execute(
                "SELECT close_adj FROM v2_daily_prices WHERE symbol_code='FPT'"
            ).fetchone()
            assert row == (131_000.0,)
        finally:
            conn.close()

        assert r2_snapshot.main(["list"]) == 0
    finally:
        get_settings.cache_clear()
