"""Frozen lookup map of the active 499-ticker universe for intraday polling.

Loaded once at startup from :func:`data.v2.analytics.universe_reader.load_universe_snapshot`
so the intraday poller never queries the EOD database on every poll cycle.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

from sqlalchemy.orm import Session, sessionmaker

from data.v2.analytics.universe_reader import load_universe_snapshot
from data.v2.intraday.blocks import normalize_exchange_key


@dataclass(frozen=True)
class SymbolMeta:
    """Static universe metadata attached to each intraday quote."""

    symbol: str
    exchange: str
    sector: str | None = None
    company_name: str | None = None
    market_cap: float | None = None
    is_vn30: bool = False


@dataclass(frozen=True)
class UniverseSymbolSet:
    """Immutable universe symbol registry with exchange and sector lookup."""

    by_symbol: Mapping[str, SymbolMeta]
    symbols: tuple[str, ...]
    exchanges: frozenset[str]

    @classmethod
    def from_metas(cls, metas: Sequence[SymbolMeta]) -> UniverseSymbolSet:
        """Build a frozen :class:`UniverseSymbolSet` from a sequence of metadata items."""
        deduped: dict[str, SymbolMeta] = {}
        for meta in metas:
            sym = meta.symbol.strip().upper()
            if not sym:
                continue
            deduped[sym] = SymbolMeta(
                symbol=sym,
                exchange=normalize_exchange_key(meta.exchange) or "HOSE",
                sector=meta.sector.strip() or None if meta.sector else None,
                company_name=meta.company_name.strip() or None if meta.company_name else None,
                market_cap=(
                    float(meta.market_cap)
                    if meta.market_cap is not None and meta.market_cap > 0
                    else None
                ),
                is_vn30=bool(meta.is_vn30),
            )
        ordered_symbols = tuple(sorted(deduped.keys()))
        exchanges = frozenset(m.exchange for m in deduped.values() if m.exchange)
        return cls(
            by_symbol=MappingProxyType(deduped),
            symbols=ordered_symbols,
            exchanges=exchanges,
        )

    def __len__(self) -> int:
        return len(self.symbols)

    def __contains__(self, symbol: object) -> bool:
        return isinstance(symbol, str) and symbol.strip().upper() in self.by_symbol


def load_universe_symbol_set(session_factory: sessionmaker[Session]) -> UniverseSymbolSet:
    """Load the active universe tickers, exchanges, sectors, and names once from V2 tables."""
    snapshot = load_universe_snapshot(
        session_factory,
        include_price_bases=False,
        include_history_starts=False,
    )
    metas = [
        SymbolMeta(
            symbol=row.ticker,
            exchange=row.exchange,
            sector=row.sector,
            company_name=row.name,
            market_cap=(
                float(row.market_cap)
                if row.market_cap is not None and row.market_cap > 0
                else None
            ),
            is_vn30="VN30" in row.index_memberships,
        )
        for row in snapshot.rows
    ]
    return UniverseSymbolSet.from_metas(metas)


__all__ = [
    "SymbolMeta",
    "UniverseSymbolSet",
    "load_universe_symbol_set",
]
