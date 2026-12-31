# Phase 8.3.1 — Benchmark v2 (Definition, Fix and 2026-12-30 Verification)

## Authoritative multi-day continuity (final hardening)

`benchmark_cumulative_nav()` is the unified authority for cumulative benchmark NAV: it recomputes every trading day from account inception through the target date from local standardized data (first day open→close, later close→close), never uses stored `nav_history` placeholders as a compounding base, ignores data after the target date, returns explicit unavailable on missing intermediate days (failures not cached; recovers after data sync), rejects non-trading days, and caches by data version + data directory. It feeds pipeline `_update_benchmark_nav`, reconciliation, benchmark check, web overview/performance, dashboard and AI tools. Stored ORIGINAL placeholder rows remain untouched; reconciliation reports `BENCHMARK_STORED_PLACEHOLDER`/`BENCHMARK_PRIOR_PLACEHOLDER` warnings and validates newer rows against the authoritative path. See `PHASE8_3_1_FINAL_REVIEW.md` for multi-day B001/B002 results, missing-bar, cross-year and as-of tests.

## 1. Definitions

### B002 — CSI 500 index (`000905`)

- Source: local standardized `index_bars` (raw index levels). No synthetic replacement.
- **Matched interval**: first building day (no prior NAV) = **open→close** because the account is built at the open; later days = **close→close** using the previous trading day close.
- **Standard daily return** (close→close) is always computed and returned separately (`standard_daily_return`, `standard_return_interval=close_to_close`).
- Non-trading day → `NOT_TRADING_DAY`; missing bar/prev close → `MISSING_BENCHMARK_DATA`/null (never 0); pending day (e.g. 2026-12-31) → `MISSING_BENCHMARK_DATA` with explicit reason; no settlement is fabricated.

### B001 — Equal-weight A-share market (theoretical)

- Universe: PIT-listed A-shares from `stock_list` (`list_date <= relevant close`), not delisted before the day; no future universe, no survivorship filtering.
- Weights: equal weight at the previous close (or at the open on the first day); no rebalancing cost or lot constraints; missing/suspended bars are excluded and counted (coverage disclosed; never 0-filled).
- Corporate actions: raw prices, gross price-return proxy, no dividend reinvestment; no costs; **not a tradable portfolio**.
- First day matched = open→close; later matched = close→close; standard close→close reported separately.

## 2. Excess-return formulas (decimal ratio; 0.01 = 1%)

- `absolute_return = end_equity / start_equity − 1`
- `benchmark_return = matched benchmark interval return`
- `arithmetic_excess_return = absolute_return − benchmark_return`
- `geometric_relative_return = (1 + absolute_return) / (1 + benchmark_return) − 1`
- Missing/unavailable benchmark → excess fields `null`, `status=UNAVAILABLE`, explicit reason; AI cannot conclude excess on invalid benchmark.

## 3. What was wrong before (d5f59f0 / 2135e35)

- `pipeline._update_benchmark_nav` forced `nav=1.0, daily_return=0.0` on the first day (including 2026-12-30) even though accounts bought at the open.
- Later-day missing data fell back to return `0.0`; B001/B002 were placeholders (`nav=1`, `daily_pnl=0`); `nav_history.benchmark_nav` stored `1.000000` for all 7 paper accounts.
- Overview `relative_csi500_return` subtracted the placeholder 0, so it equalled absolute return; B001/B002 were not usable for excess; AI tools only exposed raw index open/close (`market_reference`) and warned B002 was placeholder.

## 4. Real 2026-12-30 verification (read-only, independent calculation)

- Trading date **2026-12-30**, previous trading day **2026-12-29**; derived view status **READY** (`RESTATED_DERIVED_BENCHMARK_VIEW`).
- B002 CSI500 raw: open **6284.892**, close **6311.386**, prev close **6316.007**; matched open→close **0.4216%**; standard close→close **-0.0732%**.
- B001 equal-weight: matched open→close **-1.3283%**; standard close→close **-1.6686%**; used 5576/5584 eligible open bars (coverage 0.9986); 8 missing excluded.
- Stored ORIGINAL placeholder rows: **7**; derived v2 does not rewrite the DB (hashes unchanged: True).
- Non-trading day (2026-12-26): status **NOT_TRADING_DAY**, return `None` (not 0). Pending data day 2026-12-31: **MISSING_BENCHMARK_DATA** — index 000905 bar missing for 2026-12-31.

| Account | Strategy | Absolute | Benchmark (matched) | Interval | Arithmetic excess | Geometric relative | Status | Stored placeholder |
|---|---|---:|---:|---|---:|---:|---|---|
| P001 | low_amount_top30 | -1.0558% | 0.4216% | open_to_close | -1.4774% | -1.4711% | READY | True |
| P002 | min_float_market_cap_top30 | -1.6159% | 0.4216% | open_to_close | -2.0375% | -2.0289% | READY | True |
| P003 | low_volatility_top30 | 0.5611% | 0.4216% | open_to_close | 0.1395% | 0.1390% | READY | True |
| P004 | ivol_proxy_top30 | -0.4216% | 0.4216% | open_to_close | -0.8432% | -0.8396% | READY | True |
| P005 | max_lottery_low_top30 | 0.5582% | 0.4216% | open_to_close | 0.1366% | 0.1361% | READY | True |
| P006 | reversal20_negative_control | -0.4420% | 0.4216% | open_to_close | -0.8636% | -0.8599% | READY | True |
| P007 | random_top30_seed20260101 | -1.4073% | 0.4216% | open_to_close | -1.8289% | -1.8212% | READY | True |

- Aggregate 7 PAPER accounts: absolute **-0.5462%** (-38,234.21 CNY / 7,000,000), benchmark **0.4216%**, arithmetic excess **-0.9678%**, geometric relative **-0.9637%**. P003 (low volatility) and P005 (low MAX lottery) beat CSI500 on the matched first-day interval by **+0.1395%** and **+0.1366%** arithmetic; all others lagged.

## 5. Propagation to all surfaces

- **Pipeline** (`paper/pipeline.py`): B001/B002 computed with `benchmark_for_account`; first day open→close (`not hist or day==inception`); missing data returns `WAITING_FOR_DATA` and step-10 anomalies; paper accounts receive B002 matched NAV (`benchmark_nav`). New pipeline runs store computed values.
- **Web API/services**: `/api/v1/overview` KPIs/ranking/comparison, `/api/v1/accounts*`, `/api/v1/accounts/{id}/performance`, `/api/v1/attribution`, new `/api/v1/benchmark-check` and `/api/v1/execution-audit`; ORIGINAL stored placeholder values are flagged and the derived v2 view is labelled.
- **AI tools**: `get_account_summary`, `compare_accounts`, `get_account_performance`, `get_account_attribution` now return matched benchmark, absolute/arithmetic/geometric excess, interval/status/reason and formulas; answers must not claim excess when status != READY.
- **Dashboard/CLI**: `paper benchmark-check --date` (Markdown/JSON, non-zero if unavailable), `paper audit`, `paper reconcile`, and the generated `PHASE8_3_1_FIRST_DAY_ANALYSIS.md`.

## 6. Limitations

- B001 has 5,584 reference listed symbols; 5,576 have valid open/close on 2026-12-30 (8 missing excluded; coverage 99.86%). It is a gross price proxy, not total return; no dividend reinvestment and no costs.
- B002 uses the local index level as stored; local `amount`/`pct_chg` are null upstream, so returns are computed from open/close/prev close.
- 2026-12-31 data is not complete in the local warehouse; no benchmark/settlement is fabricated for it.

## 7. Verification

- Unit tests: `tests/unit/test_phase8_3_1_integrity.py` (first-day open→close vs standard close→close, missing/non-trading null, PIT/missing-bar exclusion, pipeline first-day computed value).
- Real data: `scripts/phase83_1_data_acceptance.py` (read-only; deterministic repeat-run `true`; production hashes unchanged).
