# Benchmark Audit (Phase 4 P0)

**Data version**: `dv_2718f96460ed` · **Window**: 2016-01-04 .. 2025-12-31 (2,430 trading days) · **Stage**: exploratory historical correction.
Code: `src/quantlab/agent/benchmark.py`, `src/quantlab/agent/phase35_corrections.py`; artifacts: `artifacts/experiments/phase3_5_benchmark_v2/` (old `artifacts/experiments/phase3_5/` preserved untouched).

## 1. Anomaly investigated

Phase 3.5 reported `A3_EW_universe_gross` **+4.00%** cumulative with **0.63%** annualized volatility and `A4_EW_tradable` **−0.75%** with **0.57%** volatility — inconsistent with an equity universe benchmark (CSI500 price index vol 22.35%, CSI1000 24.78%, CSI300 18.86%).

No cause was assumed; we inspected capital, cash, holdings count, position weights, turnover, fills, costs and reran the exact legacy configurations. Findings:

| Legacy run | Initial capital | Avg cash weight | Avg positions | Cum return | Ann vol | Max DD | Turnover | Costs (CNY) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| A3 (equal_weight_all, costs off) | 1,000,000 | **97.69%** | 98.7 | +4.00% | 0.63% | −1.35% | 0.23 | 0 |
| A4 (equal_weight_all, standard costs) | 1,000,000 | **97.94%** | 87.8 | −0.75% | 0.57% | −2.21% | 0.21 | 40,202 |
| Engine gross EW benchmark `benchmark_ew_nav` | 1,000,000 | 0% (fractional) | ~3,700 | **+55.85%** | **24.64%** | −49.81% | 0.58* | 0 |

\*theoretical EW rebalances weekly with no costs; turnover field is 0 by construction.

### Root cause

The legacy A3/A4 configs used `strategy="equal_weight", top_n=0` in the portfolio engine (`equal_weight_all` selection over the full SH/SZ research universe, ~3,700 tradable names at each weekly rebalance) with **1,000,000 CNY** initial capital and **integer 100-share board lots**. Equal target weight ≈ 0.027%; target value ≈ **250 CNY per stock**, below the price of one 100-share lot (median price × 100 ≈ 1,000+ CNY). Almost every name was unaffordable, so the engine bought only the ~88–99 cheapest/highest-priced-lot-affordable names and left **~97.9% of capital idle in cash**. The resulting series is a **cash proxy** (tiny volatility, tiny positive return from the few held stocks), not an equal-weight market benchmark. This is a benchmark-definition/capital-utilization error, not an engine accounting bug.

### Capital sweep (`equal_weight_all`, real lots/costs/suspension/limits, 2016–2025)

Artifacts: `artifacts/experiments/phase3_5_benchmark_v2/capital_sweep/`.

| Capital (CNY) | Cum return | Ann vol | Avg cash | Avg positions | Audit |
|---:|---:|---:|---:|---:|---|
| 100,000 (10万) | −0.29% | 0.02% | 99.99% | 0.3 | FAIL |
| 300,000 (30万) | −1.00% | 0.03% | 99.97% | 1.5 | FAIL |
| 1,000,000 (100万) | −0.75% | 0.57% | 97.94% | 87.8 | FAIL |
| 5,000,000 (500万) | +22.00% | 11.07% | 54.17% | 2,098.8 | FAIL |
| 10,000,000 (1000万) | +25.55% | 16.08% | 33.04% | 2,981.0 | FAIL |
| 100,000,000 (1亿) | +38.97% | 22.99% | 4.10% | 3,754.9 | PASS |
| 1,000,000,000 (10亿) | +46.79% | 23.78% | 0.85% | 3,767.6 | PASS |

Even at 100M–1B the tradable EW differs from theoretical gross EW (+55.85%): costs, lot/limit/suspension blocks and delisting settlement. Capital-dependent cash drag is explicit and auditable.

## 2. Benchmark system

All series carry `return_type` (`total_return_portfolio` / `price_index` / `cash`) and period.

| # | Benchmark | Definition | 2016–2025 Cum | Ann | Vol | Sharpe | MDD | Return type |
|---|---|---|---:|---:|---:|---:|---:|---|
| 1 | Theoretical Equal Weight (independent) | fractional shares, zero costs/lots, weekly open rebalance, dividends on ex-date, bonus shares, delist at last close | +56.93% | 4.78% | 24.64% | 0.314 | −48.35% | total return |
| 1b | Engine gross EW `benchmark_ew_nav` | same rules inside portfolio engine | +55.85% | 4.71% | 24.64% | 0.311 | −49.81% | total return |
| 2 | Tradable Equal Weight (1M CNY, lots/costs) | real cash account, board lots, fees, slippage, limits | −0.75% | −0.08% | 0.57% | −0.119 | −2.21% | total return (cash-constrained) |
| 3 | CSI300 (`000300`) | official price index; first-day open entry (matches engine, includes first-day return) | +24.27% | 2.28% | 18.99% | 0.214 | −45.60% | price index (excl. dividends) |
| 4 | CSI500 (`000905`) | official price index; first-day open entry | −1.97% | −0.21% | 22.51% | 0.104 | −43.13% | price index |
| 5 | CSI1000 (`000852`) | official price index; first-day open entry | −28.33% | −3.40% | 24.93% | −0.013 | −57.26% | price index |
| 5b | CSI2000 (`932000`) | official price index; first-day open entry | −0.24% | −0.02% | 26.22% | 0.132 | −56.49% | price index |
| 6 | Random Top30 (seed 0) | deterministic uniform random, weekly | −68.16% | −10.82% | 22.96% | −0.359 | −79.40% | total return portfolio |
| 7 | Style-matched random | matched_random nearest (market_cap, industry, amount20, vol20), seed 0 | +109.21% | 7.67% | 24.69% | 0.471 | −52.01% | total return portfolio |
| 8 | Cash | 0% annual | 0.00% | 0% | 0% | — | 0% | cash |

Note CSI price indices exclude dividends; comparisons to total-return portfolio series must state this convention. All index/portfolio series now enter at first trading-day open and mark at close, so first-day return is included consistently (previously index NAV used first close as base, omitting the large first-day 2016 move; fixed after final review; e.g. CSI500 2016–2025 is −1.97% matching engine benchmark_index_metrics, not +6.90%).

### Independent cross-validation of Theoretical EW

`independent_theoretical_ew` reads raw standardized Parquet (`stock_bars`, `stock_dividends`, `st_status`, `stock_list`, `delistings`) directly and re-implements fractional-share EW accounting without calling engine code. Same-rule comparison vs engine `benchmark_ew_nav` (both include first-day return with trading-day 252/N annualization):

- Cumulative return: independent **+56.93%** vs engine **+55.85%** (diff 1.08%); vol 24.64% vs 24.64%
- Mean absolute daily return diff **3.21e-6**; daily return correlation **0.9999965**
- Status **PASS** (thresholds: mean daily diff >0.002 warn / >0.01 fail; cum diff >2% warn / >5% fail)
- Residual difference comes from eligibility edge cases (IPO listing-age boundary, suspension/corporate-action ordering) and is disclosed, not hidden.

## 3. Benchmark audit checks & thresholds

Implemented in `audit_benchmark_series()` with configurable `DEFAULT_THRESHOLDS`:

| Check | Warning | Fail | Rationale |
|---|---|---|---|
| `cash_ratio` | avg cash ≥15% | ≥30% | fully invested benchmark should hold ~(1−cash_buffer) in positions |
| `abnormal_low_volatility` | vol ratio ≤0.50 of market | ≤0.25 | idle-cash/scale bug vs equity exposure |
| `target_vs_actual_weight_gap` | ≥10% | ≥25% | target vs realised exposure loss |
| `capital_utilization` | <85% | <60% | board-lot/min-commission/cap/liquidity drag |
| `date_alignment` | — | any mismatch/duplicate/unsorted | no date misalignment |
| `return_convention` | — | price index labelled total return | price index vs total-return vs portfolio |
| `same_period_comparison` | — | strategy/benchmark window mismatch | prevents 10y vs 6.5y compares |
| `benchmark_definition_consistency` | — | EW label with avg cash ≥30% | prevents strategy-as-benchmark mislabelling |
| `sufficient_history` | <20 days | <5 days | too few observations |
| `ew_cross_validation_*` | see above | see above | independent EW implementation agreement |

Legacy A3 and A4 both **FAIL** on `cash_ratio`, `abnormal_low_volatility`, `target_vs_actual_weight_gap`, `capital_utilization`, `benchmark_definition_consistency` (`audit_A3.json`, `audit_A4.json`).

## 4. Commands

```bash
export QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts
uv run quantlab benchmark audit --scope phase35 --json     # rerun/resume correction artifacts
uv run quantlab benchmark audit --run-id p3_rev20_baseline --json
```
