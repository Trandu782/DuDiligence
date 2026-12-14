# Beta Execution Plan: Strategy Lab (`/strategy-lab`)

**Target Audience:** Retail investors with CFA Level I (or lower) knowledge — keep essential finance terminology intact, interpret it in plain English, and place deeper intuition behind `InfoTip` (`?` hover/focus tooltip).  
**Release Mode:** Beta (standalone `/strategy-lab` tab gated by feature flag, compact compute & response payloads, backend-agnostic price/benchmark caching across Cloudflare R2 / Supabase / Local SQLite).  
**Isolation Rule:** Place all new code, tests, docs, and UI components inside dedicated new folders. Do not crowd existing modules; limit edits to existing files to minimal wiring/registration only.

---

## 0. Governance & Scope Authorization

Register Strategy Lab (Beta) in governance docs before implementing code (keeping the serverless constraint of `numpy`, `pandas`, `scipy`, and `pydantic` only — no `cvxpy`, `scikit-learn`, or `torch`):

- `docs/ROADMAP.md`
- `docs/ARCHITECTURE.md`
- `docs/CHANGELOG.md` (update as each phase lands)

---

## 1. Strict Isolation Rule & Folder Structure

| Layer | New Dedicated Folder | Minimal Changes to Existing Files |
| :--- | :--- | :--- |
| **Docs / Beta Spec** | `docs/strategy-lab/` (`BETA_PLAN.md`) | Governance doc updates listed in Section 0 |
| **Core Domain** | `packages/core/core/strategy_lab/` (`__init__.py`, `interfaces.py`, `engine.py`, `cash_flows.py`, `metrics.py`, `funding/`, `allocations/`, `overlays/`) | None (pure Python; no web, DB, or network imports) |
| **Core Tests** | `packages/core/tests/strategy_lab/` (`test_engine.py`, `test_funding.py`, `test_allocations.py`, `test_overlays.py`, `test_metrics.py`) | None |
| **API Routes** | `apps/api/app/api/v1/strategy_lab/` (`__init__.py`, `routes.py`, `schemas.py`) | Include `strategy_lab_router` in `apps/api/app/main.py` (optionally gated by `STRATEGY_LAB_BETA_ENABLED`); add `"/api/v1/strategy-lab/run"` to `_COMPUTE_PATHS` in `apps/api/app/security.py` |
| **API Tests** | `apps/api/tests/strategy_lab/` (`test_strategy_lab_endpoint.py`) | None |
| **Web Route** | `apps/web/app/strategy-lab/` (`page.tsx`) | Add gated Strategy Lab nav link (`beta: true`, `isStrategyLabBetaEnabled()`) in `apps/web/components/Nav.tsx` |
| **Web Lib** | `apps/web/lib/strategy-lab/` (`feature.ts`, `client.ts`, `presets.ts`, `glossary.ts`, `helpers.ts`, `strategy-lab.test.ts`) | Regenerate `apps/web/lib/schema.d.ts` via `make client` |
| **Web UI** | `apps/web/components/strategy-lab/` (`StrategyLabPage.tsx`, `StrategyLabControls.tsx`, `StrategyLabEquityChart.tsx`, `StrategyLabDrawdownChart.tsx`, `StrategyLabCashFlowChart.tsx`, `StrategyLabComparisonTable.tsx`) | None |

---

## 2. Serverless, R2 & Caching Constraints

1. **Dependencies (pure serverless bundle):**
   - `packages/core/core/strategy_lab/` uses only `numpy`, `pandas`, `scipy`, and `pydantic` (plus stdlib and existing pure `core.*` modules such as `core.market_rules`, `core.settings`, `core.registry`, `core.optimize`, `core.rebalance`, and `core.risk._math`).
   - No `cvxpy`, `scikit-learn`, `torch`, DB, network, or web imports inside `core.strategy_lab`.
2. **Compute Budget & Guardrails:**
   - Enforce a `15.0s` compute time budget per run (matching `core.backtest.interfaces.DEFAULT_TIME_BUDGET_SECONDS`, well inside Vercel's `30.0s` serverless limit).
   - Cap universe size at `Settings.max_optimize_stocks` (default `30` tickers) and cap simultaneous strategy comparison slots per request (max `6` composed strategies + benchmark baselines).
   - Fail fast with HTTP `422` if a run violates window, symbol, or budget bounds.
3. **Price & Benchmark Reuse (Backend-Agnostic: Cloudflare R2 / Supabase / Local SQLite):**
   - Load daily stock prices via `DataService.get_prices_v2_batch(..., include_volume=False)` (which routes through `get_context().session_factory()` to the active Cloudflare R2 `/tmp` SQLite snapshot or fallback backend via `V2Store.get_prices_slim_batch`), hitting the process-wide `_v2_price_cache` stamped by `data_as_of`.
   - Reuse a bounded process-wide benchmark cache keyed by `(ctx.backend_id, ctx.snapshot_version, index_code, start, end, data_as_of)` (matching `apps/api/app/api/v1/backtest/routes.py`) so R2 snapshot refreshes or backend switches invalidate cleanly.
   - Set `Cache-Control: public, max-age=3600, s-maxage=43200, stale-while-revalidate=86400` on `GET /api/v1/strategy-lab/options`.
   - Add the exact path `"/api/v1/strategy-lab/run"` to `_COMPUTE_PATHS` (`20` requests / `60s` per IP) in `apps/api/app/security.py` (since `security.py` checks exact path membership, leaving `/options` in the general bucket).
4. **Client State Isolation:**
   - Keep all Strategy Lab inputs, presets, and run results in **local React state** inside `apps/web/components/strategy-lab/`.
   - **Never** write Strategy Lab results or VND cash-flow curves into `apps/web/lib/app-store.ts` or `localStorage`, avoiding storage bloat and `APP_STORAGE_SCHEMA_VERSION` churn.
   - Mark displayed results as outdated whenever tickers, date range, budget, funding schedule, allocation rule, overlay, lot mode, or `UserSettings` change.

---

## 3. Composable 2-Axis Strategy Model (`packages/core/core/strategy_lab/`)

Follow the repository's `Interface + Registry[T]` pattern (`packages/core/core/registry.py`). Every run composes:

$$\text{Strategy} = (\text{Funding Schedule}) \times (\text{Allocation / Signal Strategy}) + \text{Optional Overlay} + \text{Rebalance Trigger}$$

### Axis 1 — Funding Schedules (`funding_schedules: Registry[FundingSchedule]`)

Controls **when** and **how much** VND cash transfers from `reserve_cash` into the deployed portfolio from the user's total budget $B$:

| ID | Label | Mechanism & Key Pydantic Params |
| :--- | :--- | :--- |
| `lump_sum` | Lump Sum | Deploys 100% of total budget $B$ on session 0 (`t = 0`). |
| `fixed_dca` | Fixed DCA | Deploys equal periodic tranches across the chosen cadence (`frequency: Literal["weekly", "biweekly", "monthly"]`). Remaining reserve stays in `reserve_cash` until deployed. |
| `contribute_underweight_dca` | Contribute-to-Underweight DCA | Periodic cash tranches (`frequency`) directed only toward the most underweight holdings relative to target weights — **DCA-only rebalancing without selling** (avoids VN sell tax and sell-side brokerage drag). |
| `dip_boosted_dca` | Dip-Boosted DCA | Splits total budget into base periodic DCA (`base_share`, `frequency`) plus a tactical reserve pool (`reserve_share`) deployed in tranches when benchmark (`VNINDEX`) or portfolio drawdown breaches `drawdown_trigger` (e.g., `-5%`, `-10%`, `-15%`), with optional `cooldown_days`. |
| `value_averaging` | Value Averaging | Targets a deterministic deployed-value path $V_0^* = C_{\text{base}},\; V_k^* = V_{k-1}^* (1 + g_{\text{period}}) + C_{\text{base}}$ (`target_period_return`, `frequency`, where $C_{\text{base}} = B / K_{\text{periods}}$). Computes required contribution $c_k = \max(0,\, V_k^* - V_k^{\text{pre}})$, capped by `max_contribution` and remaining `reserve_cash` (no forced withdrawals in beta). |

### Axis 2 — Allocation & Signal Strategies (`allocation_strategies: Registry[AllocationStrategy]`)

Controls **what weights** $w_t^*$ the portfolio targets at each allocation/rebalance event (strictly causal using data up to `t - 1`, reusing `core.optimize` solvers and constraints where applicable; long-only, $\sum_i w_i \le 1$, per-window eligibility `>= 60` finite observations):

| ID | Label | Mechanism & Key Pydantic Params |
| :--- | :--- | :--- |
| `equal_weight` | Equal Weight ($1/N$) | Assigns $1/N$ across eligible tickers. |
| `min_variance` | Minimum Variance | Sample-covariance minimum-variance solver (`core.optimize`), respecting `max_weight` and optional `max_sector_weight`. |
| `max_sharpe` | Max Sharpe (Tangency) | Sample-mean / sample-covariance tangency portfolio using `UserSettings.risk_free_rate`, respecting `max_weight` and optional `max_sector_weight`. |
| `inverse_volatility` | Inverse Volatility | Weights proportional to $1 / \sigma_i$ over `lookback_days` (default `252`), reusing `core.optimize.objectives.inverse_volatility` and respecting `max_weight`. |
| `custom_weights` | Custom Weights | Fixed user-supplied target weights (validated non-negative, normalized to sum to `1.0` across active tickers). |
| `momentum_top_k` | Momentum Top-K | Ranks eligible tickers by trailing return over `lookback_days` (optionally excluding most recent `skip_days` to avoid short-term reversal); allocates equal-weight or inverse-vol to top `top_k` tickers. |
| `low_volatility_top_k` | Low Volatility Top-K | Ranks eligible tickers by lowest realized volatility over `lookback_days`; allocates equal-weight or inverse-vol to bottom-vol `top_k` tickers. |

### Optional Overlay & Rebalance Trigger

- **Trend Filter Cash Overlay (`trend_filter_cash`):**
  - Optional binary risk-off overlay (`enabled: bool = False`, `scope: Literal["benchmark", "per_stock"] = "benchmark"`, `sma_window: int = Field(default=200, ge=20, le=300)`).
  - `benchmark` mode: when benchmark close (`VNINDEX`) < `SMA(sma_window)` (evaluated at `t - 1`), target equity weight rotates to `0%` (held in `residual_cash`).
  - `per_stock` mode: when an individual stock's close < its own `SMA(sma_window)`, that stock's target weight rotates to `residual_cash` (leaving remaining risk-on stocks either unscaled or re-normalized per `reallocate_cash` flag).
- **Rebalance Trigger (`rebalance_trigger`):**
  - `none`: no active selling to rebalance (new contributions follow the funding schedule only).
  - `calendar`: rebalance on schedule (`weekly`, `biweekly`, `monthly`, `quarterly`, `annual`).
  - `threshold_band`: rebalance only when any holding drifts beyond `abs(w_i - w_target_i) > drift_band` (e.g., `0.05` = ±5%), reusing `core.rebalance.policies.threshold_band`.

---

## 4. VN Market Mechanics, Cash Flows & Metrics

### 4.1 Total-Budget Parity & Two-Bucket Cash Accounting

- **Fair Total-Budget Parity:** Every strategy in a comparison run starts with the **exact same total VND budget $B$** (e.g., `100,000,000 VND`) on session 0.
  - `lump_sum` transfers 100% of $B$ into the deployed portfolio on day 0 (`reserve_cash = 0`).
  - DCA / dip-boosted / value-averaging strategies hold undeployed capital in `reserve_cash` and transfer tranches into the **deployed portfolio** (`EquityValue + ResidualCash`) according to their schedule.
  - Total wealth at any day $t$ is always:
    $$W_t = \underbrace{\text{EquityValue}_t + \text{ResidualCash}_t}_{\text{Deployed Portfolio } P_t} + \text{ReserveCash}_t$$
- **Uninvested Cash Yield (`cash_yield_mode`):**
  - Toggle between `zero` (`0%` annual) and `risk_free` (`UserSettings.risk_free_rate`, accrued daily using `252` trading days per year).
  - Applies consistently to both `reserve_cash` and `residual_cash` (unspent lot-rounding cash or trend-filter exits).

### 4.2 Vietnamese Transaction Costs

At every executed buy or sell order on date $t$, deduct real VND cash using:

- **Brokerage Fee:** `UserSettings.brokerage_fee_rate` ($f_{\text{broker}}$, e.g., `0.0015` = 0.15% per side) on **both buys and sells**.
- **Sell Tax:** `DEFAULT_MARKET_RULES.sell_tax` ($\tau_{\text{sell}} = \text{Decimal("0.001")}$ = 0.10%) on **sells only**.
- **Per-order cost equations:**
  $$\text{BuyFee}_t = \text{BuyNotional}_t \cdot f_{\text{broker}}$$
  $$\text{SellCost}_t = \text{SellNotional}_t \cdot (f_{\text{broker}} + \tau_{\text{sell}})$$
- Accumulate exact VND totals into `total_fees_vnd`, `total_tax_vnd`, and `total_costs_vnd`.

### 4.3 Share Sizing: Fractional vs. VN 100-Share Board Lots

- Toggle `lot_mode: Literal["fractional", "board_lot_100"]`:
  - **`fractional`:** Idealized continuous share quantities for pure strategy comparison.
  - **`board_lot_100`:** Realistic Vietnamese board-lot rounding using `DEFAULT_MARKET_RULES.exchanges[exchange].lot_size == 100` (HOSE/HNX/UPCoM).
    - Always round buy/sell share counts down to multiples of `lot_size` (`100` shares).
    - Sells execute before buys on rebalance dates; buys are funded strictly from `available_cash + net_sell_proceeds`.
    - Any unspent remainder stays in `residual_cash` and carries forward to future funding/rebalance events (earning configured cash yield).
    - Never oversell held shares; never create negative cash.

### 4.4 Required Output Metrics (Per Strategy)

Every simulated strategy returns full daily series (`dates`, `total_value_vnd`, `invested_equity_vnd`, `cash_vnd`, `cumulative_contributed_vnd`, `twr_growth_100`, `drawdown`, `cash_flows`) plus the following summary metrics:

| Metric Key | Label | Definition / Units |
| :--- | :--- | :--- |
| `total_invested_vnd` | Total Invested (VND) | Sum of deployed cash transfers from `reserve_cash` into the deployed portfolio $P_t$ (also expose `total_budget_vnd` and `ending_reserve_cash_vnd` for full parity transparency). |
| `final_value_vnd` | Final Value (VND) | Ending total wealth $W_T = P_T + \text{ReserveCash}_T$. |
| `net_profit_vnd` | Net Profit (VND) | $W_T - B$ (total wealth minus total budget). |
| `net_profit_pct` | Net Profit (%) | $(W_T - B) / B$. |
| `xirr` | XIRR (Money-Weighted Return) | Annualized IRR solving $\sum_k \frac{CF_k}{(1 + r)^{(t_k - t_0)/365}} = 0$ over dated transfers into the deployed portfolio (negative) and terminal deployed value $P_T$ (positive), solved via `scipy.optimize.brentq` with safe fallback (`None` if no sign change / non-convergent). |
| `twr` | TWR (Time-Weighted Return) | Annualized geometric return from daily sub-period returns of the **deployed portfolio** $P_t$ stripped of external transfers: $r_{p,t} = \frac{P_t^{\text{end}}}{P_{t-1}^{\text{end}} + CF_t} - 1$, then $\prod_t (1 + r_{p,t})^{252/N} - 1$. |
| `annualized_volatility` | Annualized Volatility | `annualized_volatility(twr_daily_returns, 252)` reusing `core.risk._math`. |
| `sharpe` | Sharpe Ratio | `(mean_return(twr_daily_returns, 252) - r_f) / annualized_volatility` using `UserSettings.risk_free_rate` (matching `core.backtest._sim.py`; `None` when volatility is `0`). |
| `max_drawdown` | Max Drawdown | Worst peak-to-trough percentage drop of the TWR cumulative wealth curve (`drawdown_series(twr_daily_returns)`). |
| `annual_turnover` | Annualized Turnover | Annualized one-way traded notional divided by average deployed portfolio value. |
| `total_fees_and_tax_vnd` | Total Fees & Tax Paid (VND) | Exact sum of brokerage fees + sell taxes paid in VND over the simulation (`total_fees_vnd + total_tax_vnd`). |
| `cost_drag_pct` | Cost Drag (%) | Exact `total_fees_and_tax_vnd / total_budget_vnd` (single-pass computation—avoids doubling simulation runtime inside the 15s serverless budget). |

### 4.5 Mandatory Disclaimers & Warnings

Always emit in both API `warnings` and visible UI callouts:

- **Survivorship-bias disclaimer:** Universe constituents and liquidity/history filters are evaluated on the current/selected snapshot; delisted or dropped historical tickers may be excluded, potentially overstating historical returns.
- **Adjusted-price disclaimer:** Simulations use split/dividend-adjusted closing prices (`adj_close`). Under `board_lot_100` mode, lot counts derived from historical adjusted prices are approximations of historical unadjusted cash prices; T+2 settlement, daily price limits, and intraday slippage are not modeled in Beta.
- **Non-advice disclaimer:** Decision support only; historical simulation does not guarantee future returns.

---

## 5. API Contract (`apps/api/app/api/v1/strategy_lab/`)

- **`GET /api/v1/strategy-lab/options`**
  - Publishes registered `funding_schedules`, `allocation_strategies`, overlay options, rebalance triggers, default budget/limits, and `Cache-Control` headers.
- **`POST /api/v1/strategy-lab/run`**
  - Request body: `symbols`, `start`, `end`, `total_budget_vnd`, `lot_mode`, `cash_yield_mode`, `benchmark` (default `VNINDEX`), `strategies` (list of 1–6 composable specs: `id`, `label`, `funding`, `allocation`, `trend_filter`, `rebalance_trigger`), optional `sectors`, and `settings` (`UserSettings`).
  - Response body: aligned `dates`, per-strategy VND series + metrics + cash-flow events + warnings, benchmark Lump Sum & Monthly DCA baselines, `assumptions` (echoing `UserSettings`, `sell_tax`, `lot_size`, `data_as_of`), and compute duration.
  - Validation errors / infeasible windows / missing data return HTTP `422`.
  - Registered in `_COMPUTE_PATHS` (`"/api/v1/strategy-lab/run"`) in `apps/api/app/security.py`.

---

## 6. UI Structure (`apps/web/app/strategy-lab/` & `apps/web/components/strategy-lab/`)

All plain-English labels, metric interpretations, and `?` tooltip strings live in `apps/web/lib/strategy-lab/glossary.ts`. Gate the tab with `isStrategyLabBetaEnabled()` (`NEXT_PUBLIC_STRATEGY_LAB_BETA`) in `apps/web/lib/strategy-lab/feature.ts`. Reuse `InfoTip.tsx` and `Badge.tsx`.

1. **Header:** Title **Strategy Lab** + `BETA` badge + concise subtitle explaining real-VND cash-flow strategy backtesting.
2. **Global Simulation Controls:** Ticker selector, date range (`1Y`/`2Y`/`3Y`/`5Y`/custom), Total Budget (VND), `Lot Mode` (`Fractional` / `VN 100-Share Board Lot`), `Cash Yield` (`0%` / `Risk-free rate`), Benchmark (`VNINDEX`).
3. **Composable Strategy Builder:** Add/compare up to 6 strategies (each choosing Axis 1 Funding Schedule, Axis 2 Allocation/Signal Strategy, optional Trend Filter Cash overlay, and Calendar vs. Threshold-Band rebalancing). Include quick presets (e.g., *Lump Sum vs Monthly DCA*, *Dip-Boosted DCA vs Fixed DCA*, *Trend-Filtered Equal Weight*).
4. **Outputs (Local State Only):**
   - **Plain-English Takeaway Callout** (comparing highest XIRR / lowest Max Drawdown / lowest Cost Drag across strategies).
   - `StrategyLabEquityChart.tsx`: Total Wealth (VND) over time vs. stepped Cumulative Contributed Cash & Benchmark (with toggle to TWR Growth of 100).
   - `StrategyLabCashFlowChart.tsx`: Deployed equity vs. reserve/residual cash balance over time (highlights dip buys and trend-filter rotations).
   - `StrategyLabDrawdownChart.tsx`: TWR drawdown curves.
   - `StrategyLabComparisonTable.tsx`: All Section 4.4 metrics with plain sublabels and `?` `InfoTip`s.
   - Visible **Survivorship-Bias & Adjusted-Price Disclaimers** footer.

---

## 7. Phased Delivery & Verification Plan

### Phases

1. **Phase 1 — Core Engine & Tests:** Implement `packages/core/core/strategy_lab/` (`interfaces.py`, `cash_flows.py`, `metrics.py`, `engine.py`, Axis 1 funding schedules, Axis 2 allocation strategies, `trend_filter_cash` overlay, unit tests).
2. **Phase 2 — API Layer & Tests:** Implement `apps/api/app/api/v1/strategy_lab/`, wire `main.py` and `security.py`, reuse `V2Store.get_prices_slim_batch` and backend-aware benchmark cache, run `make client`.
3. **Phase 3 — Isolated Web Tab:** Implement `apps/web/app/strategy-lab/`, `apps/web/components/strategy-lab/`, `apps/web/lib/strategy-lab/`, add gated nav link in `apps/web/components/Nav.tsx`.

### Verification Checklist

- **Core tests (`packages/core/tests/strategy_lab/`):**
  - Total-budget parity (`W_0 == B`, exact cash conservation across buys/sells/fees/tax/yield).
  - XIRR verification against analytical single-period and multi-period cash flows; graceful `None` fallback when unsolvable.
  - TWR invariance to external cash inflows vs. money-weighted XIRR sensitivity; Sharpe parity with `core.backtest._sim.py` on identical buy-and-hold returns.
  - `board_lot_100` rounding: all quantities multiples of `100`, no negative cash, residual cash carry-forward.
  - Funding schedules: `lump_sum`, `fixed_dca`, `contribute_underweight_dca` (zero sells!), `dip_boosted_dca` trigger & cooldown, `value_averaging` non-zero path & capped contribution.
  - Allocations & overlays: `equal_weight`, `min_variance`, `max_sharpe`, `inverse_volatility`, `custom_weights`, `momentum_top_k`, `low_volatility_top_k`, `trend_filter_cash` (benchmark & per-stock), calendar vs. `threshold_band` rebalance.
  - Zero look-ahead bias (mutating future prices never alters past signals/trades).
- **API tests (`apps/api/tests/strategy_lab/`):**
  - `/options` response schema and `Cache-Control` headers.
  - `/run` parity, `422` validation on bad tickers/dates/weights, `UserSettings` echo, disclaimers present, `"/api/v1/strategy-lab/run"` in `_COMPUTE_PATHS`, benchmark cache invalidation on `snapshot_version` / `backend_id` change.
- **Web tests (`apps/web/lib/strategy-lab/strategy-lab.test.ts`):**
  - Feature flag toggling, presets validity, glossary/formatters, request builder validation, and pure chart-series helpers.
- **Full Repo Gate:** `make client`, `make check`, `make build`.
