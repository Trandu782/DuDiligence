"""API endpoint tests for /api/v1/strategy-lab."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.v1.data import get_data_service
from app.api.v1.strategy_lab import clear_strategy_lab_benchmark_cache
from app.main import create_app
from app.security import _COMPUTE_PATHS
from data.models import PriceBar, PriceSeries, SymbolInfo


class _FakeDataService:
    """In-memory DataService stub for Strategy Lab endpoint tests."""

    def __init__(self) -> None:
        self.index_calls = 0

    def get_symbols_batch(self, codes: list[str]) -> dict[str, SymbolInfo]:
        known = {
            "VNM": SymbolInfo(
                code="VNM",
                name="Vinamilk",
                exchange="HOSE",
                type="stock",
                sector="Consumer",
                source="test",
            ),
            "FPT": SymbolInfo(
                code="FPT",
                name="FPT Corp",
                exchange="HOSE",
                type="stock",
                sector="Technology",
                source="test",
            ),
        }
        return {code: known[code] for code in codes if code in known}

    def get_prices_v2_batch(
        self,
        codes: list[str],
        *,
        start: date,
        end: date,
        include_volume: bool = False,
    ) -> dict[str, PriceSeries]:
        del include_volume
        days: list[date] = []
        cur = start
        while cur <= end:
            if cur.weekday() < 5:
                days.append(cur)
            cur += timedelta(days=1)

        out: dict[str, PriceSeries] = {}
        for idx, code in enumerate(codes):
            base = 50_000.0 + idx * 10_000.0
            rows = tuple(
                PriceBar(
                    date=d,
                    open=base * (1.0 + 0.001 * i),
                    high=base * (1.0 + 0.001 * i),
                    low=base * (1.0 + 0.001 * i),
                    close=base * (1.0 + 0.001 * i),
                    adj_close=base * (1.0 + 0.001 * i),
                    volume=100_000,
                    source="test",
                )
                for i, d in enumerate(days)
            )
            out[code] = PriceSeries(symbol=code, source="test", stale=False, rows=rows)
        return out

    def get_index_prices(
        self,
        benchmark: str,
        *,
        start: date,
        end: date,
    ) -> PriceSeries:
        self.index_calls += 1
        days: list[date] = []
        cur = start
        while cur <= end:
            if cur.weekday() < 5:
                days.append(cur)
            cur += timedelta(days=1)
        rows = tuple(
            PriceBar(
                date=d,
                open=1200.0 * (1.0 + 0.0005 * i),
                high=1200.0 * (1.0 + 0.0005 * i),
                low=1200.0 * (1.0 + 0.0005 * i),
                close=1200.0 * (1.0 + 0.0005 * i),
                adj_close=1200.0 * (1.0 + 0.0005 * i),
                volume=0,
                source="test",
            )
            for i, d in enumerate(days)
        )
        return PriceSeries(symbol=benchmark, source="test", stale=False, rows=rows)


@pytest.fixture()
def client_and_service() -> Iterator[tuple[TestClient, _FakeDataService]]:
    clear_strategy_lab_benchmark_cache()
    app = create_app()
    fake_service = _FakeDataService()
    app.dependency_overrides[get_data_service] = lambda: fake_service
    with TestClient(app) as client:
        yield client, fake_service
    app.dependency_overrides.clear()
    clear_strategy_lab_benchmark_cache()


def test_compute_path_registered() -> None:
    assert "/api/v1/strategy-lab/run" in _COMPUTE_PATHS


def test_options_endpoint_and_cache_headers(
    client_and_service: tuple[TestClient, _FakeDataService],
) -> None:
    client, _ = client_and_service
    resp = client.get("/api/v1/strategy-lab/options")
    assert resp.status_code == 200
    assert (
        resp.headers["cache-control"]
        == "public, max-age=3600, s-maxage=43200, stale-while-revalidate=86400"
    )
    body = resp.json()
    assert body["max_strategies"] == 6
    assert body["max_stocks"] >= 1
    assert "lump_sum" in {s["id"] for s in body["funding_schedules"]}
    assert "equal_weight" in {a["id"] for a in body["allocation_strategies"]}
    assert "quality_value_top_k" in {a["id"] for a in body["allocation_strategies"]}
    assert "VNINDEX" in body["benchmarks"]


def test_run_parity_and_board_lot_100(
    client_and_service: tuple[TestClient, _FakeDataService],
) -> None:
    client, _ = client_and_service
    payload = {
        "symbols": ["VNM", "FPT"],
        "start": "2024-01-02",
        "end": "2024-04-30",
        "total_budget_vnd": 100_000_000.0,
        "lot_mode": "board_lot_100",
        "cash_yield_mode": "zero",
        "benchmark": "VNINDEX",
        "strategies": [
            {
                "id": "lump_ew",
                "label": "Lump Sum EW",
                "funding": {"id": "lump_sum", "params": {}},
                "allocation": {"id": "equal_weight", "params": {}},
            },
            {
                "id": "dca_ew",
                "label": "Monthly DCA EW",
                "funding": {"id": "fixed_dca", "params": {"frequency": "monthly"}},
                "allocation": {"id": "equal_weight", "params": {}},
            },
        ],
    }
    resp = client.post("/api/v1/strategy-lab/run", json=payload)
    assert resp.status_code == 200
    body = resp.json()
    assert body["lot_mode"] == "board_lot_100"
    assert body["cash_yield_mode"] == "zero"
    assert len(body["strategies"]) == 2
    assert len(body["baselines"]) == 2
    assert body["assumptions"]["lot_size"] == 100
    assert body["assumptions"]["sell_tax"] == pytest.approx(0.001)
    assert any("Survivorship-bias" in w for w in body["warnings"])
    for strat in body["strategies"]:
        assert strat["metrics"]["total_budget_vnd"] == pytest.approx(100_000_000.0)
        assert 99_000_000.0 <= strat["total_value_vnd"][0] <= 100_000_000.0
        assert "sell_count" in strat
        assert "rebalance_sell_days" in strat
        assert "scheduled_rebalance_days" in strat
        assert "warnings" in strat


def test_run_returns_rebalance_counts_and_per_strategy_warnings(
    client_and_service: tuple[TestClient, _FakeDataService],
) -> None:
    client, _ = client_and_service
    payload = {
        "symbols": ["VNM", "FPT"],
        "start": "2024-01-02",
        "end": "2024-06-28",
        "total_budget_vnd": 100_000_000.0,
        "lot_mode": "board_lot_100",
        "strategies": [
            {
                "id": "dca_monthly",
                "label": "DCA Monthly Rebal",
                "funding": {"id": "fixed_dca", "params": {"frequency": "monthly"}},
                "allocation": {"id": "equal_weight", "params": {}},
                "rebalance_trigger": {"mode": "calendar", "frequency": "monthly"},
            },
            {
                "id": "dca_annual",
                "label": "DCA Annual Rebal",
                "funding": {"id": "fixed_dca", "params": {"frequency": "monthly"}},
                "allocation": {"id": "equal_weight", "params": {}},
                "rebalance_trigger": {"mode": "calendar", "frequency": "annual"},
            },
            {
                "id": "cu_monthly",
                "label": "Contribute Underweight",
                "funding": {"id": "contribute_underweight_dca", "params": {"frequency": "monthly"}},
                "allocation": {"id": "equal_weight", "params": {}},
                "rebalance_trigger": {"mode": "calendar", "frequency": "monthly"},
            },
        ],
    }
    resp = client.post("/api/v1/strategy-lab/run", json=payload)
    assert resp.status_code == 200
    by_id = {s["id"]: s for s in resp.json()["strategies"]}

    assert by_id["dca_monthly"]["scheduled_rebalance_days"] > 0
    assert by_id["dca_monthly"]["sell_count"] == 0
    assert by_id["dca_monthly"]["rebalance_sell_days"] == 0
    assert any("executed 0 active sells" in w for w in by_id["dca_monthly"]["warnings"])

    assert by_id["dca_annual"]["scheduled_rebalance_days"] == 0
    assert by_id["dca_annual"]["sell_count"] == 0
    assert any(
        "No post-inception annual rebalance occurred" in w
        for w in by_id["dca_annual"]["warnings"]
    )

    assert by_id["cu_monthly"]["sell_count"] == 0
    assert any(
        "Contribute-to-Underweight DCA never sells" in w
        for w in by_id["cu_monthly"]["warnings"]
    )


def test_run_422_errors(
    client_and_service: tuple[TestClient, _FakeDataService],
) -> None:
    client, _ = client_and_service

    bad_ticker = client.post(
        "/api/v1/strategy-lab/run",
        json={
            "symbols": ["UNKNOWN123"],
            "start": "2024-01-02",
            "end": "2024-04-30",
            "strategies": [{"id": "s1", "label": "S1"}],
        },
    )
    assert bad_ticker.status_code == 422

    bad_dates = client.post(
        "/api/v1/strategy-lab/run",
        json={
            "symbols": ["VNM"],
            "start": "2024-05-01",
            "end": "2024-04-30",
            "strategies": [{"id": "s1", "label": "S1"}],
        },
    )
    assert bad_dates.status_code == 422

    bad_bench = client.post(
        "/api/v1/strategy-lab/run",
        json={
            "symbols": ["VNM"],
            "start": "2024-01-02",
            "end": "2024-04-30",
            "benchmark": "NO_SUCH_INDEX",
            "strategies": [{"id": "s1", "label": "S1"}],
        },
    )
    assert bad_bench.status_code == 422


def test_benchmark_cache_invalidation_on_snapshot_and_backend_change(
    client_and_service: tuple[TestClient, _FakeDataService],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, service = client_and_service
    from data.context import get_context

    real_ctx = get_context()
    state = {"backend_id": "r2", "snapshot_version": "snap-1"}

    def _fake_get_context() -> object:
        return SimpleNamespace(
            backend_id=state["backend_id"],
            snapshot_version=state["snapshot_version"],
            session_factory=real_ctx.session_factory,
        )

    monkeypatch.setattr("app.api.v1.strategy_lab.routes.get_context", _fake_get_context)

    payload = {
        "symbols": ["VNM"],
        "start": "2024-01-02",
        "end": "2024-03-29",
        "strategies": [{"id": "s1", "label": "S1"}],
    }

    assert client.post("/api/v1/strategy-lab/run", json=payload).status_code == 200
    assert service.index_calls == 1

    # Same backend_id + snapshot_version hits cache
    assert client.post("/api/v1/strategy-lab/run", json=payload).status_code == 200
    assert service.index_calls == 1

    # Changing snapshot_version invalidates cache
    state["snapshot_version"] = "snap-2"
    assert client.post("/api/v1/strategy-lab/run", json=payload).status_code == 200
    assert service.index_calls == 2

    # Changing backend_id invalidates cache
    state["backend_id"] = "supabase"
    assert client.post("/api/v1/strategy-lab/run", json=payload).status_code == 200
    assert service.index_calls == 3


def test_quality_value_endpoint_loads_lagged_ratios_and_skips_for_price_only(
    client_and_service: tuple[TestClient, _FakeDataService],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from data.db.models import Base, V2FinancialRatio
    from data.v2.fundamentals import load_point_in_time_ratios as real_loader

    client, _ = client_and_service

    # Build an isolated in-memory SQLite DB shared across FastAPI worker threads.
    engine = create_engine(
        "sqlite:///:memory:",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        session.add_all(
            [
                # Q3 2023 (visible from 2023-11-14): VNM beats FPT.
                V2FinancialRatio(
                    symbol_code="VNM",
                    period=date(2023, 9, 30),
                    period_type="quarter",
                    ratio_group="general",
                    ratios={"roe": 25.0, "pe": 10.0, "pb": 2.0, "debtEquity": 0.4},
                    source="test",
                    data_as_of=date(2024, 6, 1),
                ),
                V2FinancialRatio(
                    symbol_code="FPT",
                    period=date(2023, 9, 30),
                    period_type="quarter",
                    ratio_group="general",
                    ratios={"roe": 12.0, "pe": 22.0, "pb": 4.0, "debtEquity": 0.5},
                    source="test",
                    data_as_of=date(2024, 6, 1),
                ),
                # Q4/FY 2023 (visible from 2024-03-30 = 2023-12-31 + 90d): FPT beats VNM.
                V2FinancialRatio(
                    symbol_code="VNM",
                    period=date(2023, 12, 31),
                    period_type="annual",
                    ratio_group="general",
                    ratios={"roe": 9.0, "pe": 24.0, "pb": 3.5, "debtEquity": 0.4},
                    source="test",
                    data_as_of=date(2024, 6, 1),
                ),
                V2FinancialRatio(
                    symbol_code="FPT",
                    period=date(2023, 12, 31),
                    period_type="annual",
                    ratio_group="general",
                    ratios={"roe": 30.0, "pe": 8.0, "pb": 1.5, "debtEquity": 0.3},
                    source="test",
                    data_as_of=date(2024, 6, 1),
                ),
            ]
        )
        session.commit()

    monkeypatch.setattr(
        "app.api.v1.strategy_lab.routes.get_context",
        lambda: SimpleNamespace(
            backend_id="test-sqlite",
            snapshot_version="v1",
            session_factory=factory,
        ),
    )

    loader_calls = 0

    def _spy_loader(*args: object, **kwargs: object) -> object:
        nonlocal loader_calls
        loader_calls += 1
        return real_loader(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(
        "app.api.v1.strategy_lab.routes.load_point_in_time_ratios",
        _spy_loader,
    )

    # 1) Price-only strategy must trigger ZERO ratio DB reads.
    price_only_resp = client.post(
        "/api/v1/strategy-lab/run",
        json={
            "symbols": ["VNM", "FPT"],
            "start": "2024-01-02",
            "end": "2024-04-30",
            "strategies": [
                {
                    "id": "ew_only",
                    "label": "Equal Weight",
                    "funding": {"id": "lump_sum", "params": {}},
                    "allocation": {"id": "equal_weight", "params": {}},
                }
            ],
        },
    )
    assert price_only_resp.status_code == 200
    assert loader_calls == 0

    # 2) quality_value_top_k loads lagged ratios once; flips VNM -> FPT after 2024-03-30.
    qv_resp = client.post(
        "/api/v1/strategy-lab/run",
        json={
            "symbols": ["VNM", "FPT"],
            "start": "2024-01-02",
            "end": "2024-04-30",
            "lot_mode": "fractional",
            "strategies": [
                {
                    "id": "qv_top1",
                    "label": "Quality-Value Top-1",
                    "funding": {"id": "fixed_dca", "params": {"frequency": "monthly"}},
                    "allocation": {
                        "id": "quality_value_top_k",
                        "params": {"top_k": 1, "value_metric": "pe", "weighting": "equal"},
                    },
                    "rebalance_trigger": {"mode": "calendar", "frequency": "monthly"},
                }
            ],
        },
    )
    assert qv_resp.status_code == 200
    assert loader_calls == 1

    snapshots = qv_resp.json()["strategies"][0]["weight_snapshots"]
    assert len(snapshots) >= 4
    # Jan/Feb/Mar (before 2024-03-30) only see Q3 2023 -> VNM = 1.0, FPT = 0.0.
    before_q4 = [s for s in snapshots if s["date"] < "2024-03-30"]
    after_q4 = [s for s in snapshots if s["date"] >= "2024-03-30"]
    assert before_q4 and after_q4
    for snap in before_q4:
        assert snap["weights"]["VNM"] == pytest.approx(1.0)
        assert snap["weights"]["FPT"] == pytest.approx(0.0)
    for snap in after_q4:
        assert snap["weights"]["FPT"] == pytest.approx(1.0)
        assert snap["weights"]["VNM"] == pytest.approx(0.0)
