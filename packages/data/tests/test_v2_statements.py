"""Unit tests for V2 financial statement templates, store, service, and provider registry."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from data.db.base import create_all, create_engine_for, create_session_factory, session_scope
from data.v2.precompute_schemas import StatementRecord, TickerRecord
from data.v2.schemas import SectorMap
from data.v2.statement_providers import (
    FinancialStatementProvider,
    build_statement_provider,
    statement_providers,
)
from data.v2.statements import (
    STATEMENT_TEMPLATES,
    FinancialStatementsService,
    format_statement_period_label,
    get_statement_template,
    template_group_for,
)
from data.v2.store import V2Store

AS_OF = date(2026, 12, 10)


def test_template_registry_covers_all_groups_and_types() -> None:
    for group in ("non_bank", "bank"):
        for stmt_type in ("income_statement", "balance_sheet", "cash_flow"):
            specs = get_statement_template(group, stmt_type)  # type: ignore[arg-type]
            assert specs, f"missing template for ({group}, {stmt_type})"
            keys = [spec.key for spec in specs]
            assert len(keys) == len(set(keys)), f"duplicate keys in ({group}, {stmt_type})"
    assert len(STATEMENT_TEMPLATES) == 6
    assert template_group_for("Banks") == "bank"
    assert template_group_for("Technology") == "non_bank"
    assert template_group_for("Financial Services") == "non_bank"
    assert template_group_for(None) == "non_bank"


def test_period_label_formatting() -> None:
    assert format_statement_period_label(date(2025, 12, 31), "annual") == "2025"
    assert format_statement_period_label(date(2026, 3, 31), "quarter") == "Q1/26"
    assert format_statement_period_label(date(2026, 6, 30), "quarter") == "Q2/26"
    assert format_statement_period_label(date(2026, 9, 30), "quarter") == "Q3/26"
    assert format_statement_period_label(date(2025, 12, 31), "quarter") == "Q4/25"


def test_upsert_statements_is_idempotent_and_service_orders_oldest_to_newest(
    tmp_path: Path,
) -> None:
    engine = create_engine_for(f"sqlite:///{(tmp_path / 'stmt.db').as_posix()}")
    create_all(engine)
    factory = create_session_factory(engine)
    try:
        with session_scope(factory) as session:
            store = V2Store(session)
            store.upsert_ticker_master(
                [
                    TickerRecord(
                        ticker="FPT",
                        exchange="HOSE",
                        name="FPT Corporation",
                        source="test",
                        data_as_of=AS_OF,
                    )
                ]
            )
            store.upsert_sectors(
                [
                    SectorMap(
                        ticker="FPT",
                        exchange="HOSE",
                        icb_level2_name="Technology",
                        source="test",
                        as_of=AS_OF,
                    ),
                    SectorMap(
                        ticker="VCB",
                        exchange="HOSE",
                        icb_level2_name="Banks",
                        source="test",
                        as_of=AS_OF,
                    ),
                ]
            )
            records = [
                StatementRecord(
                    symbol="FPT",
                    statement_type="income_statement",
                    period=date(2024, 12, 31),
                    period_type="annual",
                    template_group="non_bank",
                    items={"revenue": 62_849.0, "yearRevenueGrowth": 19.4},
                    source="tcbs",
                    data_as_of=AS_OF,
                ),
                StatementRecord(
                    symbol="FPT",
                    statement_type="income_statement",
                    period=date(2025, 12, 31),
                    period_type="annual",
                    template_group="non_bank",
                    items={"revenue": 70_100.0, "yearRevenueGrowth": 11.5},
                    source="tcbs",
                    data_as_of=AS_OF,
                ),
                StatementRecord(
                    symbol="FPT",
                    statement_type="income_statement",
                    period=date(2026, 9, 30),
                    period_type="quarter",
                    template_group="non_bank",
                    items={"revenue": 18_200.0, "quarterRevenueGrowth": 4.2},
                    source="tcbs",
                    data_as_of=AS_OF,
                ),
            ]
            assert store.upsert_statements(records) == 3
            # Upsert again with updated 2025 revenue -> idempotent replacement
            assert (
                store.upsert_statements(
                    [
                        records[1].model_copy(
                            update={"items": {"revenue": 70_250.0, "yearRevenueGrowth": 11.8}}
                        )
                    ]
                )
                == 1
            )

        svc = FinancialStatementsService(factory)
        payload = svc.get_statements(
            "FPT", statement_type="income_statement", period_type="annual", limit=8
        )
        assert payload.company_name == "FPT Corporation"
        assert payload.template_group == "non_bank"
        assert payload.available_period_types == ["annual", "quarter"]
        assert [c.label for c in payload.periods] == ["2024", "2025"]
        assert payload.periods[1].values["revenue"] == pytest.approx(70_250.0)
        assert payload.periods[1].yoy["revenue"] == pytest.approx(11.8)

        with pytest.raises(LookupError):
            svc.get_statements("UNKNOWN")
    finally:
        engine.dispose()


def test_statement_provider_registry_builds_tcbs_mcp_cache(tmp_path: Path) -> None:
    assert "tcbs_mcp_cache" in statement_providers.list()
    cache_dir = tmp_path / "tcbs_statements"
    cache_dir.mkdir(parents=True)
    (cache_dir / "FPT.json").write_text(
        json.dumps(
            {
                "symbol": "FPT",
                "is_bank": False,
                "fetched_at": "2026-12-10",
                "income_statement": {
                    "annual": [
                        {
                            "ticker": "FPT",
                            "quarter": 5,
                            "year": 2025,
                            "revenue": 70100,
                            "yearRevenueGrowth": 0.116,
                        }
                    ],
                    "quarter": [],
                },
            }
        ),
        encoding="utf-8",
    )
    provider = build_statement_provider("tcbs_mcp_cache", {"cache_dir": cache_dir})
    assert isinstance(provider, FinancialStatementProvider)
    records = provider.get_statements("FPT")
    assert len(records) == 1
    assert records[0].period == date(2025, 12, 31)
    assert records[0].items["revenue"] == pytest.approx(70100.0)
    assert records[0].items["yearRevenueGrowth"] == pytest.approx(11.6)
