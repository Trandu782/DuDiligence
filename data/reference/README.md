# Static reference data

`data/reference/sector_map.csv` is an **optional, user-supplied** file that fills
the ICB sector gap when no keyless provider is used. It is never generated from
memory or invented: copy every row from a real, cited source and keep the
`source` / `as_of` columns truthful.

## `sector_map.csv`

UTF-8 (a BOM is tolerated), comma-separated, with exactly these header columns
(extra columns are ignored):

| Column | Required | Meaning |
| --- | --- | --- |
| `ticker` | yes | Exchange code, e.g. `VCB` (matched case-insensitively). |
| `icb_level1` | yes | ICB level-1 industry name, e.g. `Banks`. |
| `icb_level2` | yes | ICB level-2 supersector name, e.g. `Banks`. |
| `source` | yes | Where the row came from (a URL or the source's name). |
| `as_of` | yes | ISO date (`YYYY-MM-DD`) the classification is valid for. |

Example:

```csv
ticker,icb_level1,icb_level2,source,as_of
VCB,Banks,Banks,https://example.com/icb,2026-11-01
```

## How it is validated

`data.v2.static_sector.load_sector_map_csv` is a pure function. It validates the
file against the **KBS symbol list** (`GET /stock/search/data`) and:

- fails loudly, listing **every** unknown ticker, when a `ticker` is not in the
  KBS list;
- fails on missing columns, blank required cells, duplicate tickers and a
  non-ISO `as_of`;
- fills `SectorMap.exchange` from the KBS list (the CSV has no exchange column);
- reports coverage with `sector_coverage` (covered / known / missing) without
  failing on a deliberately partial file.

A ticker missing from the CSV is allowed (partial coverage is reported); a ticker
in the CSV that KBS does not list is a hard error, so a typo cannot silently drop
a sector.

No fabricated fallback is used for a missing sector: the feature is hidden or
disabled instead (see `docs/V2_DATA_GAPS.md`).

## `archive/hnx_2026_12_23/` (Circular 139/2025/TT-BTC cutover archive)

Under Vietnam's Circular 139/2025/TT-BTC, **2026-12-23** was the final trading
session for HNX-listed equities and `HNX-Index` (`HNXINDEX`). Trading of those
299 stocks was suspended on **2026-12-24 – 2026-12-25** and resumed on **HOSE**
on **2026-12-28** (daily price limit shifting from ±10% to ±7%), while
`HNXINDEX` was permanently discontinued (`UPCOMINDEX` remains active).

`scripts/archive_hnx_history.py` exports a permanent snapshot from the database
into `data/reference/archive/hnx_2026_12_23/`:

- `hnxindex_daily.csv`: all stored `indices_daily` rows for `HNXINDEX` through
  `2026-12-23` (`index_code,date,open,high,low,close,adj_close,volume,value,source`).
- `hnx_listed_tickers_2026_12_23.csv`: all `v2_ticker_master` rows where
  `exchange == "HNX"` prior to the Dec 28 cutover (`ticker,exchange,as_of`).

`data.v2.adjustment.load_hnx_migrated_tickers` reads
`hnx_listed_tickers_2026_12_23.csv` so `adjust_price_gaps()` continues to apply
the ±10% HNX daily price limit to bars on or before `2026-12-23` and the ±7%
HOSE limit to bars on or after `2026-12-28` even after `v2_ticker_master`
updates those tickers to `HOSE`.

To regenerate or refresh the archive against a specific database (for example,
the latest R2 SQLite snapshot pulled locally):

```bash
python scripts/archive_hnx_history.py --database-url sqlite:///vnopt.db
```
