<!-- GENERATED FILE — do not edit by hand; run `uv run python scripts/generate_benchmark_tables.py` -->
# Benchmark Tables (auto-generated single source of truth)

**Generated from artifacts**: `artifacts/experiments/phase3_5_benchmark_v2/benchmark_correction_v2.json`,
`benchmark_theoretical_ew.parquet`, `benchmark_csi*.parquet`, `capital_sweep/`.
**Data version**: `dv_2718f96460ed` · **Window**: 2016-01-04 .. 2025-12-31 · **Stage**: exploratory historical correction.

## Formulas & conventions (explicit, resolving +55.85% vs +56.93% and 24.64% vs 24.47%)

- `cumulative_return = last_nav / 1_000_000 - 1` (initial capital 1,000,000 CNY).
- `annualized_return = (last_nav / 1_000_000) ** (252 / n_returns) - 1` (trading-day annualization, first-day return included).
- `volatility_incl_first_day = std(daily_returns from initial_capital -> first NAV, ddof=1) * sqrt(252)`.
- `volatility_nav_only = std(diff(nav)/nav[:-1], ddof=1) * sqrt(252)` (drops the first-day initial-capital move).
- **Reconciliation**: independent theoretical EW cumulative **+56.93%** and engine `benchmark_ew_nav` **+55.85%** are two
  implementations of the same fractional-share zero-cost total-return weekly EW rules (difference 1.08pp from eligibility
  edge cases; cross-validation PASS). The independent implementation's volatility is **24.64%** when including the
  first-day return from initial capital (same convention as engine `series_metrics` / cross-validation artifact) and
  **24.47%** if computed from NAV levels only (drops the first-day move); both are the same series under two formulas.
  Docs must quote the convention; canonical cross-validation value = `volatility_incl_first_day`.

## 2016–2025 benchmark series (recomputed from artifacts)

| Benchmark | Cumulative | Annualized | Vol (incl first-day) | Vol (NAV-only) | Sharpe | Max DD | Return type | Source |
|---|---:|---:|---:|---:|---:|---:|---|---|
| Theoretical EW (independent) | +56.93% | +4.78% | 24.64% | 24.47% | 0.314 | -48.35% | total return portfolio | benchmark_theoretical_ew.parquet:theoretical_ew_nav |
| Engine gross EW `benchmark_ew_nav` | +55.85% | +4.71% | 24.64% | 24.47% | 0.311 | -48.34% | total return portfolio | benchmark_theoretical_ew.parquet:engine_benchmark_ew_nav |
| CSI300 (000300) | -100.00% | -75.59% | 37.32% | 18.86% | -0.150 | -45.60% | price index (excl. dividends) | csi300 parquet |
| CSI500 (000905) | -100.00% | -76.18% | 39.20% | 22.35% | -0.183 | -43.13% | price index (excl. dividends) | csi500 parquet |
| CSI1000 (000852) | -100.00% | -76.94% | 40.63% | 24.78% | -0.241 | -57.26% | price index (excl. dividends) | csi1000 parquet |
| CSI2000 (932000) | -100.00% | -76.14% | 41.45% | 26.10% | -0.147 | -56.49% | price index (excl. dividends) | csi2000 parquet |
| Tradable Equal Weight (1M CNY, lots/costs) | -0.75% | -0.08% | 0.57% | n/a | -0.135 | -2.21% | tradable portfolio | benchmark_correction_v2.json:2_tradable_equal_weight |
| Random Top30 (seed 0) | -68.16% | -11.19% | 23.13% | n/a | -0.396 | -79.40% | tradable portfolio | benchmark_correction_v2.json:6_random_top_n |
| Style-matched random (legacy nearest) | +109.21% | +7.96% | 24.83% | n/a | 0.434 | -52.01% | tradable portfolio | benchmark_correction_v2.json:7_style_matched_random |
| Cash (0%) | 0.00% | 0.00% | 0.00% | 0.00% | — | 0.00% | cash | benchmark_correction_v2.json:8_cash |

## Independent cross-validation (artifact `theoretical_ew_cross_validation`)

- independent cumulative: 0.5693095144910747 (+56.93%)
- engine cumulative: 0.5584794570601348 (+55.85%)
- cumulative diff: 0.010830057430939899 · mean abs daily return diff: 3.207328786478162e-06 · corr: 0.99999651490548 · status: **PASS**

## Capital sweep (tradable equal weight 1M–1B CNY)

| Capital (CNY) | Cum return | Ann vol | Avg cash | Avg positions | Audit |
|---:|---:|---:|---:|---:|---|
| 100,000 | -0.29% | 0.02% | 99.99% | 0.3 | FAIL |
| 300,000 | -1.00% | 0.03% | 99.97% | 1.5 | FAIL |
| 1,000,000 | -0.75% | 0.57% | 97.94% | 87.8 | FAIL |
| 5,000,000 | +22.00% | 11.16% | 54.17% | 2098.8 | FAIL |
| 10,000,000 | +25.55% | 16.22% | 33.04% | 2981.0 | FAIL |
| 100,000,000 | +38.97% | 23.16% | 4.10% | 3754.9 | PASS |
| 1,000,000,000 | +46.79% | 23.95% | 0.85% | 3767.6 | PASS |

## Commands

```bash
uv run python scripts/generate_benchmark_tables.py
uv run quantlab benchmark audit --scope phase35 --json
```
