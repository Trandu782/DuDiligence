<p align="center">
  <img src="apps/web/public/logo.jpg" alt="DuDiligence logo" width="220" />
</p>

# DuDiligence

Quantitative portfolio optimization, risk analytics, and backtesting for Vietnamese equities (HOSE, HNX, UPCoM).
Decision support only, **not financial advice**.

## What it does

Nine pages share one persisted client store (with **Strategy Lab** and **Live Board**
keeping live/run results in local state), so leaving a page and coming back
never loses the portfolio, the selected stocks, the optimization result or the
mix you chose:

| Page | Purpose |
| --- | --- |
| **Portfolio** | Enter holdings (shares, average cost), cash, optional buy dates; live valuation, weights and a liquidity warning. Saved portfolios, CSV/JSON import/export, and auto-detected CSV/XLSX trade-history templates & import (`v3.0.2`). |
| **P&L** | Unrealized profit and loss from holdings plus average cost alone, net of the sell tax and your brokerage fee, with a per-stock breakdown. |
| **Optimize** | Pick stocks (seeded from the portfolio, VN30, or V2 sector/index/liquidity filters), money, a timeframe (6M, 1Y, 2Y, 3Y, 5Y, Max or a custom range) and one of three plain goals. Includes a collapsible **Stock-vs-Benchmark** tracker in Step 1 (`v3.0.2`), the Monte Carlo cloud, exact efficient frontier, min-variance / max-Sharpe / current portfolio points, interactive chart + risk slider, "Use this portfolio", and the V3 **Out-of-Sample Backtesting (Beta)** section. |
| **Sector** | Compare ICB level-2 sector returns, beta, R², volatility, correlation, a **Market Heatmap** treemap (`v3.0.4`), and expandable top influential constituent drivers (Market sub-tab), or inspect a ticker's TTM, Annual, and Quarterly ratios across 51 metrics with peer box plots and plain-English descriptions (Fundamentals sub-tab). |
| **Risk** | Volatility, beta, Sharpe, Treynor, Jensen's alpha, maximum drawdown and historical VaR for the current, optimized, equal-weight and benchmark portfolios over its own timeframe, plus interactive performance and drawdown charts, a hoverable correlation heatmap, and a standalone **Stress-Test Resampling** (`v3.0.1`) section for any custom portfolio. |
| **Rebalance** | Target weights start from the optimized mix (or the current weights) and stay editable; the page returns a lot-rounded order list with costs, using the `full` or `threshold_band` policy. |
| **Settings** | Your brokerage fee rate, risk-free rate, and browser-scoped **Database Connection** backend switcher (`Cloudflare R2` vs `Postgres`/`SQLite`), sent with calculations and stored in the browser. |
| **Strategy Lab (Beta)** | Composable 2-axis VND cash-flow backtester (`FundingSchedule` × `AllocationStrategy`) with buy-only DCA inflows, rebalance execution counts, and plain-English diagnostics (`/strategy-lab`). |
| **Live Board** | Real-time Vietnam market board (`/intraday`) with live benchmark indices, market breadth, per-exchange summaries, foreign flow, company names, and 1-minute intraday charts. |

### Timeframe and charts

The Optimize and Risk pages each keep a **timeframe** (6M, 1Y, 2Y, 3Y, 5Y, Max, or a
custom start/end). Optimize defaults to 3Y and Risk to 1Y; the choice is stored in
the same persisted browser store as the universe, so it survives switching tabs
and reloads. Each tab also offers a "Use same as ..." link to copy the other
tab's window.

The timeframe is resolved to an explicit `start` / `end` date against the latest
available data date and sent with `POST /api/v1/optimize/frontier` and
`POST /api/v1/risk/compare` (both already accept ISO `start` and `end`); the same
window drives returns, covariance, the frontier, the random cloud, every risk
metric, the benchmark and the performance chart. A window is validated in the
browser before any request: the start must be before the end, the end must not be
after the latest data, and it needs at least ~60 trading days. A symbol with too
little history in the chosen window is dropped with a plain-language reason.

Charts are built with **Recharts**. Every chart shows labelled tick values and
units, and the interactive views support hover/tap tooltips, a clickable frontier
that keeps the risk slider in sync, show/hide toggles, a performance brush with a
reset button and a correlation heatmap that highlights the hovered row/column. The
P&L by-stock / market-value charts and the Rebalance current-versus-target weights
are built the same way, with VND and percent axes. The random-portfolio cloud can
be run up to 100,000 portfolios; the API simulates all of them and plots a
stratified sample (6,000 points by default), so the chart stays responsive and
still shows the cloud's hull and density.

Only CFA Level 1/2 methods are implemented: mean, variance, covariance,
correlation, beta, Sharpe, Treynor, Jensen's alpha, maximum drawdown, historical
VaR, minimum-variance and tangency portfolios and the efficient frontier (with
sample mean and sample covariance estimates). Everything else was removed in
V1.1; `docs/ROADMAP.md` lists what may return in V2.

## V2 — precomputed sector & fundamentals analysis

V2 adds a precomputed pipeline (run on a GitHub Actions runner, not a serverless
function) that stores ICB level-2 sectors, index membership, adjusted daily prices,
20-session ADTV/ADV medians, full market cap and TTM financial ratios in
additive `v2_*` tables (`docs/V2_SPEC.md`, `docs/DECISIONS.md`). On top of that:

- **Optimize tab** gains a sector/index/liquidity universe filter (`GET /v2/universe`,
  `GET /v2/sectors`) backed by the same `filter_universe` the Sector tab uses, so
  both return the same tickers for the same settings.
- **Sector Analysis** (Market sub-tab) — relative sector returns, beta, R²,
  volatility and correlation against a chosen benchmark (`GET /v2/analytics`).
- **Sector Analysis** (Fundamentals sub-tab) — a ticker's ratios compared with its
  sector peers (median, winsorized mean, percentile rank) with an
  all/liquidity/VN100 peer toggle (`GET /v2/fundamentals/{symbol}`).
- **V2 price routing & data quality (v2.0.2)** — Optimize, P&L, Risk and Rebalance
  read from the V2 price layer (`v2_daily_prices`) so corporate actions do not
  create fake returns, and stale trailing bars are flagged separately as
  `stale_price_data` rather than `suspended`.
- **Performance, security & egress tuning (v2.0.2–v2.0.3)** — Precompute uses
  most-stale-first candidate ordering, a 30-day `pre_screen_rejected` cooldown,
  pooled HTTP connections, concurrent price fetching and batched DB writes
  (`0006_v2_query_indexes`). The API adds slim/column-projected reads,
  `data_as_of`-keyed caching and `Cache-Control` CDN headers, alongside API/web
  security hardening and a Graphite (light/dark) UI/UX redesign across all routes
  and charts. Weekday scheduled precompute (`47 12 * * 1-5`, 19:47 ICT) was
  temporarily paused in `v2.0.3` and has since resumed targeting **Cloudflare R2**
  compressed SQLite snapshots (`$0` Supabase egress), with `workflow_dispatch`
  supporting both `r2` and `supabase`.

Precompute commands, provider setup/failover and how to add a provider or ratio are
in `docs/DATA.md` and `docs/V2_PRECOMPUTE_VALIDATION.md`. Run the V2 jobs with:

```sh
python -m data.v2.jobs.precompute --incremental        # daily update (1 page/ticker)
python -m data.v2.jobs.precompute --full --start 2023-01-01 --limit 150   # chunked backfill
python -m data.v2.jobs.precompute --incremental --recompute-flags --members VN30
```

## V3 — backtesting, analytics & platform updates

### v3.0.0 — Out-of-Sample Backtesting (Beta)

V3 adds an **Out-of-Sample Backtesting (Beta)** section mounted under the
**Optimize** tab (`POST /api/v1/backtest`, `GET /api/v1/backtest/options`),
powered by `packages/core/core/backtest/` (pure `numpy`, `pandas`, `scipy`, and
`pydantic` so the serverless bundle stays slim):

- **All-universe support & fast path** — Works with any known HOSE, HNX, or
  UPCoM stock from the V2 universe, and supports a `precomputed_returns` zero-DB
  fast path from the browser's built universe.
- **Three backtest methods**:
  - **Chronological Split** (`chronological_split`) — single train/test split
    with a configurable train ratio.
  - **Walk-Forward** (`walk_forward`) — rolling or expanding window with
    configurable lookback and rebalance cadence.
  - **Stationary Block Bootstrap** (`block_bootstrap`) — Politis-Romano
    resampling with configurable paths, expected block length, horizon and
    optional seed, visualized with a percentile fan chart.
- **Realistic execution & inspection** — Simulates continuous daily weight drift,
  Vietnamese brokerage fees + 0.1% sell tax (with a Net/Gross toggle),
  per-window `>= 60`-day eligibility, solver fallback and survivorship-bias
  warnings. Includes equity/drawdown charts, a strategy comparison table,
  expandable `"Detail"` method guides and a read-only
  `"Portfolios tested in this backtest"` breakdown.

### v3.0.1 — Flexible Portfolio Stress-Test Resampling

- Adds a standalone **Stress-Test Resampling** section on `/risk` (no Optimize
  run required) and a **Frontier Mix** vs **Custom Portfolio** toggle in the
  Block Bootstrap tab on `/optimize`.
- Features a reusable weight editor with ticker autocomplete, CSV import,
  quick-fill presets (**Current Portfolio**, **Saved Portfolios**,
  **Optimized/Frontier Mix**, **Equal Split 1/N**), `±0.5%` weight-sum validation
  with one-click normalization, persisted draft state across tabs
  (`APP_STORAGE_SCHEMA_VERSION = 5`), and per-symbol finite history validation
  (`MIN_BOOTSTRAP_OBSERVATIONS = 30`).

### Platform & Fundamentals Updates (v3.0.1 → v3.0.2)

- **Annual & Quarterly Fundamentals (TCBS backfill)** — Enables **Annual** and
  **Quarterly** reporting periods alongside **TTM** on the Fundamentals sub-tab
  and `GET /api/v1/v2/fundamentals/{symbol}?period_type=...`, backed by TCBS
  historical ratio backfill (`data.v2.tcbs_import`,
  `scripts/import_tcbs_ratios.py`).
- **Cloudflare R2 SQLite Snapshot Backend & Multi-DB Switcher** — Adds
  zero-egress production reads from compressed `.db.zst` snapshots in a private
  Cloudflare R2 bucket (`scripts/r2_snapshot.py`, 5-minute `ETag` polling of
  `manifest.json` into `/tmp/vnopt-r2`), `DataContextRegistry` +
  `DatabaseBackendMiddleware` (`GET /api/v1/data/backends`, `X-Database-Backend`
  header, read-only guards, isolated caches), and a browser-scoped switcher in
  the navbar freshness badge and `/settings` (**Database Connection**) for
  side-by-side R2 vs Supabase comparison.

### v3.0.2 — Trade-History Import & Optimize Step 1 Tracker

- **Portfolio Trading-History Templates & CSV/XLSX Import** — Adds downloadable
  `Template XLSX` (lazy-loaded `exceljs` workbook with `"Trades"` dropdown
  validation and `"Instructions"` sheet) and `Template CSV` on `/portfolio`, plus
  unified auto-detected CSV/XLSX import supporting both holdings snapshots and
  chronological `BUY`/`SELL` trade logs (moving-average cost basis, folding buy
  fees into cost, omitting closed positions, and rejecting oversells).
- **Optimize Step 1 Collapsible Stock-vs-Benchmark Tracker** — Adds a
  collapsible comparison panel inside Step 1 (`POST /api/v1/universe/compare`,
  `core.risk.compare_stocks`) with a normalized cumulative return chart (top-8
  default visible series + equal-weight basket), sortable metrics table (total
  return, excess return, annualized return, volatility, Sharpe, beta), `Details`
  / `Remove` actions, and bidirectional benchmark/timeframe sync.

### v3.0.3 — Expanded Financial Ratios & Category Filtering

- **51-Ratio Fundamentals Taxonomy** — Expands `GENERAL_RATIOS`, `BANK_RATIOS`,
  `SECURITIES_RATIOS`, and `INSURANCE_RATIOS` to cover 51 distinct financial
  ratios across Valuation, Profitability, Growth, Solvency, Liquidity, Efficiency,
  and Asset Quality (adding EV/EBITDA, dividend yield, EPS/BVPS, growth rates,
  bank NIM/CIR/LDR/NPL/provision coverage, and more).
- **Category Tabs & Ratio Preservation** — Adds category filter tabs (`All` +
  per-category) and refined table formatting in the Fundamentals detail view, and
  preserves TCBS-only ratios during incremental SSI precompute refreshes.

### v3.0.4 — Market Heatmap, Sector Drivers & Ratio Tooltips

- **Market Heatmap Treemap** — Adds an interactive treemap on `/sector`
  (`GET /api/v1/v2/market-heatmap`) for **Top 100 Cap** and **VN30** across
  `1D`, `1W`, `1M`, `YTD`, and the active **Sector window**, grouped by ICB
  sector with market-cap tile sizing and click-to-inspect ticker drawer.
- **Sector Influential Drivers** — Enhances the Sector Beta table with
  expandable top-5 / top-10 constituent drivers (plus optional inline top-3
  chips) ranked by **Return contribution (% pts)** or **Index weight (%)**, with
  clickable ticker chips opening the ticker detail drawer.
- **Plain-English Ratio Explanations & UI/UX Polish** — Adds expandable
  plain-English summaries and *How to read it* guides for all 51 financial
  ratios in the Fundamentals detail table, alongside responsive table, contrast,
  and tooltip layout fixes across Fundamentals and Market Heatmap.

### v3.0.5 — Price Range Bars & Financial Statements

- **Fireant-Style Price Range Bars (Optimize Step 1)** — Adds an independent
  **Price range** table inside Optimize Step 1's collapsible
  **Track selected stocks vs benchmark** panel (`POST /api/v1/v2/price-range`,
  `core.risk.price_range`), plotting 1D, 1W (5D), 1M (21D), and 1Y (252D)
  adjusted price ranges anchored at each ticker's latest session, with 1D
  Vietnam exchange colors (ceiling/up/ref/down/floor), prior-close reference
  tick, hover tooltips, and sorting by 52W range position.
- **3 Financial Statements (Annual & Quarterly)** — Restructures **Sector →
  Fundamentals** with a shared ticker search and a **Financial ratios** |
  **Financial statements** segmented toggle (`GET /api/v1/v2/fundamentals/{symbol}/statements`,
  migration `0007_v2_financial_statements`), rendering Bank and Non-Bank Income
  Statement, Balance Sheet, and Cash Flow tables in Billion VND with Vietnamese
  `InfoTip` labels, YoY/QoQ growth sub-values, and click-to-plot bar charts.
- **Extensible Statement Ingestion & R2 Concurrency Safety** — Adds the
  `FinancialStatementProvider` registry (`data.v2.statement_providers`), VN
  reporting-deadline staleness planner (`data.v2.tcbs_statements_import`),
  unified `scripts/import_tcbs_fundamentals.py` CLI with R2 `manifest.json`
  optimistic locking, and `.agents/skills/refresh-tcbs-fundamentals/SKILL.md`.

### v3.0.6 — Strategy Lab (Beta), Intraday Engine, V1-to-V2 Cleanup & Rebrand

- **Strategy Lab (Beta, `/strategy-lab`)** — Adds the isolated 2-axis VND cash-flow
  backtester (`core.strategy_lab`, `/api/v1/strategy-lab/*`) with buy-only DCA
  inflows, relative quarterly/annual rebalance cadences, execution counts, and
  plain-English `InfoTip` diagnostics.
- **Real-Time Intraday Board (`/intraday`)** — Launches the zero-DB-write live
  Vietnam market board (`data.v2.intraday`, `/api/v1/intraday/*`) with live
  benchmark indices, High/Low columns, per-exchange summaries, mobile layout, and
  iOS Safari ergonomics.
- **V1-to-V2 Cleanup & DuDiligence Rebrand** — Completes V1-to-V2 database
  cleanup (migrations `0008`–`0009`), rebrands the app to **DuDiligence**, and
  moves the frontend domain to `dudiligence.vercel.app`.

### v3.0.7 — Official Live Board, Search Fix & Company Names

- **Live Board Promoted to Official** — Removes `BETA` badges and experimental
  copy from `/intraday` and renames the navbar label to **Live Board** (keeping
  `/intraday` and `INTRADAY_BETA_ENABLED` as a backward-compatible kill-switch).
- **Intraday Search Precision** — Switches company and sector search to
  word-prefix matching with exact-ticker prioritization on both backend and
  frontend (fixing false positives such as `VIC` matching `"Services"`).
- **Company Names Everywhere** — Displays company names alongside tickers in the
  Intraday ticker drawer, Market Heatmap tooltips, ticker detail drawers, and
  Fundamentals (Ratios & Financial Statements) with overflow-safe truncation.

### v3.0.8 — Grouped Navigation, Live Market Heatmap & Price-Range Fix

- **Grouped Routes & Sub-Nav Tabs** — Reorganizes routes under `/market`
  (`fundamentals`, `sectors`, `live`), `/optimize` (`optimize`, `risk`), and
  `/portfolio` (`portfolio`, `pnl`, `rebalance`) with shared `SubNavTabs`,
  plus home-page quick-access cards for **Strategy Lab** and **Live Board**
  and UI/UX polish across tables and builders.
- **Live Market Heatmap** — Propagates `market_cap` and `is_vn30` into live
  `IntradayQuote` payloads and adds a board-poll-powered treemap on the
  Live Board.
- **Price-Range Bar Fix** — Removes double adjustment of historical `high`/`low`
  bars in `V2Store`.

### v3.0.9 — TradingView Price Chart & 3-Level Order Book

- **Shared `lightweight-charts` Candlestick Chart** — Adds a reusable
  candlestick + volume + toggleable `MA10`/`MA20`/`MA50` chart
  (`StockPriceChart`) with crosshair OHLCV+MA legend, `1d`–`5y` timeframe
  pills, 80-day MA lookback buffer, ICT/GMT+7 intraday formatting, and theme
  sync, integrated into both **Market → Fundamentals** (`Price chart` pill) and
  **Market → Live Board** (`IntradayTickerDrawer`).
- **3-Level Bid / Ask Order Book** — Exposes `bid_levels` and `ask_levels` on
  `IntradayQuote` from existing intraday providers through the reducer and API,
  and renders a 3-row Bid/Ask ladder with proportional depth bars and Vietnam
  price-color conventions (`IntradayOrderBook`) inside `IntradayTickerDrawer`.

## Layout

```
apps/web      Next.js + TypeScript + Tailwind UI (one persisted client store)
apps/api      Thin FastAPI layer (deploys to Vercel as a Python function)
packages/core Pure domain logic (optimizer, frontier, risk, P&L, rebalance, backtest)
packages/data Data providers, repositories and sync jobs
docs/         Architecture, extension guide, roadmap, deployment, changelog, ADRs
```

## Prerequisites

- Python 3.12+
- Node.js 22+ and npm
- GNU `make` (Linux/macOS ship it; on Windows install it with
  `winget install --id ezwinports.make -e` or `choco install make`)

## Local setup

```sh
make install
```

This installs the Python packages in editable mode (`core`, `data`, `api`) and
the web dependencies (including `openapi-typescript`).

## Development

```sh
make dev          # run the API (port 8000) and web app (port 3000) together
make test         # run the Python test suite
make test-web     # run the web unit tests (Node test runner)
make lint         # ruff + web lint
make typecheck    # mypy + web typecheck
make client       # regenerate apps/api/openapi.json and apps/web/lib/schema.d.ts
make client-check # fail if the generated typed client is out of date
make check        # lint + typecheck + client-check + tests (the full gate)
```

The web app calls `GET /api/v1/health`; the Next.js dev server proxies `/api/*`
to the FastAPI server so no CORS configuration is needed during development.

### Typed web client

`apps/web/lib/api.ts` is the runtime client; every payload type is derived from
`apps/web/lib/schema.d.ts`, which is generated from the FastAPI OpenAPI schema
(`apps/api/openapi.json`) by `make client`. `make check` runs `make client-check`,
which regenerates both artefacts and fails (with a diff) when they drift, so a
change to an API model cannot silently desynchronise the UI.

## Deploy from this folder (Vercel CLI, no Git)

Two Vercel projects share one database (either **Cloudflare R2** SQLite snapshots
for `$0` egress, or Postgres, or both side-by-side via `VNOPT_DEFAULT_DB_BACKEND`):

1. **API** — Root Directory **the repository root** (so `packages/core` and
   `packages/data` are included); the Vercel FastAPI preset loads the root
   `asgi.py`, which re-exports the app from `apps/api/app/main.py`; region
   `sin1`.
2. **Web** — Root Directory `apps/web`, Next.js, region `sin1`.

```sh
npm i -g vercel

# API project — run from the repository root
vercel link            # create/select the API project
vercel env add R2_ACCOUNT_ID production     # Cloudflare R2 account ID (for $0-egress SQLite snapshots)
vercel env add R2_BUCKET production         # R2 bucket name (e.g. vnopt-db)
vercel env add R2_ACCESS_KEY_ID production  # Scoped R2 Read-Only key ID
vercel env add R2_SECRET_ACCESS_KEY production # Scoped R2 Read-Only secret
vercel env add VNOPT_DEFAULT_DB_BACKEND production # cloudflare_r2 (optional if DATABASE_URL is unset)
vercel env add DATABASE_URL production      # Optional Postgres URL (Neon/Supabase)
vercel env add PROVIDER_ORDER production    # kbs,vci,dnse,tcbs,ssi_iboard
vercel env add REFRESH_TOKEN production     # long random string
vercel env add CRON_SECRET production       # same value as REFRESH_TOKEN
vercel --prod

# Web project
cd apps/web
vercel link            # create/select the web project
vercel env add API_URL production   # the API project URL from the step above
vercel --prod
```

### Live deployments

- **API** — https://vn-portfolio-optimizer-re.vercel.app (FastAPI function, `sin1`)
- **Web** — https://dudiligence.vercel.app (Next.js, `sin1`)

After deploying, run the reusable smoke test from the repository root. It reads
the refresh token from the environment so the secret is never printed (pass
`--bypass` only for a protected preview):

```sh
VNOPT_REFRESH_TOKEN=... python scripts/smoke_test.py \
  --api-url https://vn-portfolio-optimizer-re.vercel.app \
  --web-url https://dudiligence.vercel.app
```

Roll back a bad deploy with `vercel rollback` (run from the project directory);
it promotes the previous production deployment.

See `docs/DEPLOYMENT.md` for the verified Vercel Python limits, the measured
bundle size, the cron schedule and the full environment-variable table.

## Environment variables

| Variable | Where | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | API, migrations, jobs | SQLAlchemy URL (SQLite locally, Postgres in production; optional once Cloudflare R2 is active). GitHub Actions reads it from the `DATABASE_URL` **secret**. |
| `R2_ACCOUNT_ID`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` | API, precompute job, `r2_snapshot` | Cloudflare R2 S3 credentials for zero-egress compressed SQLite snapshot storage (`manifest.json` + `.db.zst`). |
| `VNOPT_DEFAULT_DB_BACKEND` | API | Default backend (`cloudflare_r2`, `postgres`, or `sqlite`) when multiple backends are configured. |
| `R2_MANIFEST_KEY`, `R2_CACHE_DIR`, `R2_MANIFEST_TTL_SECONDS` | API, precompute job | Optional R2 snapshot manifest key (`manifest.json`), local cache dir (`/tmp/vnopt-r2`), and `ETag` poll TTL (`300` s). |
| `PROVIDER_ORDER` | API | V1 failover order, default `kbs,vci,dnse,tcbs,ssi_iboard` (KBS first). |
| `VNOPT_V2_*_ORDER` | API | V2 failover chains per data type (`ohlcv`, `constituents`, `sector_map`, `ratios`, ...); default `ssi_statistics` first (see `data/v2/config.py`). The precompute job wires its adapters explicitly, so it ignores these. |
| `VNOPT_V2_*_RATE_LIMIT_PER_MINUTE` | API | Per-data-type request budget for the V2 failover runner (defaults 10-20/min). |
| `VNOPT_V2_BACKFILL_START_DATE` | precompute job | Backfill start date (`2023-01-01`). |
| `VNOPT_V2_CLIENT_REQUESTS_PER_SECOND` | precompute job | Shared-client throttle (`0.5` = 30 requests/min); set as a repo variable. |
| `REFRESH_TOKEN` / `VNOPT_REFRESH_TOKEN` | API | Shared secret for `/data/refresh` and `/data/probe`. |
| `CRON_SECRET` | API | Vercel Cron sends it as `Authorization: Bearer`; set it equal to `REFRESH_TOKEN`. |
| `API_URL` | Web | Base URL the Next.js server proxies `/api/*` to. |

Optional tuning keys (`VNOPT_SYNC_BATCH_SIZE`, `VNOPT_SYNC_TIME_BUDGET_SECONDS`,
`VNOPT_ON_DEMAND_HISTORY_DAYS`, `VNOPT_FRONTIER_MAX_PORTFOLIOS`,
`VNOPT_FRONTIER_CLOUD_POINTS`, ...) are documented in `.env.example` and
`docs/DATA.md`.

## Documentation

- `docs/ARCHITECTURE.md` — components, diagram, request flow.
- `docs/EXTENDING.md` — worked examples for each registry.
- `docs/ROADMAP.md` — V2/V3 items and the extension point each plugs into.
- `docs/DATA.md` — providers, failover, sync and cron.
- `docs/DEPLOYMENT.md` — Vercel CLI deploy, limits, bundle size.
- `docs/CHANGELOG.md` — release history.
