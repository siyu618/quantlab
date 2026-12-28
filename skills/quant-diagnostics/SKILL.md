---
name: quant-diagnostics
description: Use when diagnosing a single factor's behaviour in detail — extreme rank tails, nonlinearity (U/inverted-U/tail failure), window-definition effects (trading_days vs valid_observations), missing-return/delisting/sample-selection bias, instability across regimes/boards/age/price/liquidity/volatility, turnover/cost decay, or redundancy/correlation — and for interpreting quantlab research artifacts and HTML reports.
---
> **Phase 3.5:** for the unified bias audit (`quantlab audit ...`), multi-factor alpha/ML models, lightweight risk model, portfolio optimization, walk-forward, local model registry and shadow forward validation, use the new skills `quant-bias-audit`, `quant-alpha`, `quant-risk`, `quant-portfolio`, `quant-model`, `quant-walkforward`, `quant-shadow` and see `docs/PHASE3_5_*.md`.


# quant-diagnostics — factor diagnosis & artifact interpretation

> **Phase 3.1:** selection-benchmark diagnostics (rank-return nonlinearity across
> 10/20/50/100 groups, extreme Top-N bands, research-vs-engine gap chain, Monte
> Carlo percentiles, risk-filter paired deltas, cost attribution) live in
> `experiments/phase31.py` and `docs/PHASE3_1_*.md`; see `quant-experiment`.

Companion to `quant-research` (unified workflow) and `STATISTICAL_METHODS.md`
(exact formulas). Use deterministic `quantlab` commands; never fabricate
numbers.

## 1. Trigger conditions

- A factor's IC is positive but a top-N portfolio loses / an extreme tail looks
  anomalous.
- Missing future returns, delisting or ST status could bias conclusions.
- Need to choose or audit `trading_days` vs `valid_observations` windows.
- Need stability by year/quarter/month/board/exchange/listing age/price/
  amount/volatility or market regimes.
- Need to check factor redundancy / correlation / incremental IC.
- Need to read or regenerate `artifacts/research/<id>/report.html` and
  `factor_library_overview.html`.

## 2. Data & artifact checks

```bash
uv run quantlab data status --json
uv run quantlab research show --id <research_id> --json
python - <<'PY'
# required artifact check
from pathlib import Path
rd = Path("/Users/zhiyutian/quantlab/artifacts/research/<research_id>")
for n in ["factor_summary.json","ic.parquet","rank_ic.parquet","quantile_returns.parquet",
          "factor_decay.parquet","extreme_groups.parquet","turnover.parquet",
          "stability.parquet","data_quality.json","report.html"]:
    print(n, (rd/n).exists())
PY
```

Check `data_quality.json`: coverage_of_bars_in_window, stale_rows,
window_span_days, forward_return_missing (by horizon/year/reason),
neutralization_availability (both market_cap and industry must be reported
unavailable unless historical aux exists).

## 3. Diagnostic commands

```bash
# single factor focused views
uv run quantlab factor quantile reversal_20 --groups 10 --horizon 5 --start 2016-01-01 --end 2025-12-31 --json
uv run quantlab factor extreme reversal_20 --horizon 5 --start 2016-01-01 --end 2025-12-31 --json
uv run quantlab factor decay reversal_20 --start 2016-01-01 --end 2025-12-31 --json
uv run quantlab factor analyze reversal_20 --start 2016-01-01 --end 2025-12-31 --horizon 5 --groups 10 --json
# window comparison
uv run quantlab factor analyze reversal_20 --window-mode trading_days --start ... --end ... --json
# correlation / redundancy
uv run quantlab factor correlation --factors reversal_20,momentum_20,volatility_20 --json
uv run quantlab factor compare reversal_20 momentum_20 --json
```

## 4. Diagnostic checklist & how to read each artifact

### Extreme tails & nonlinearity (`extreme_groups.parquet`, `factor_summary.json -> extreme`)
- Bands are never mixed: `cumulative_absolute_rank` (Top 1-10 ⊂ Top 1-30 …),
  `exclusive_absolute_rank` (disjoint, sums to all obs),
  `cumulative_percentile`, `exclusive_percentile`. Always name the family.
- Read mean/median, P(loss), P(<−10%), P(<−20%), missing ratio, ST true/unknown,
  price/amount/volatility, executable ratio. Future delisted ratio is post-hoc
  attribution only.
- `nonlinearity[h].relation` ∈ monotone increasing/decreasing, u_shape,
  inverted_u, non_monotone; `extreme_tail_failure = Top 1-10 mean < Rank 11-30
  mean`. Look at value-bin curve and Top-N curve to confirm.
- Check quantile monotonicity (`quantile.h*_g*`), group NAV (non-overlapping
  every H days) and theoretical long-short separately.

### Sample & missingness bias
- Compare `forward_return_sample_comparison` (complete_case vs
  delisting_adjusted vs execution_aware): IC difference, missing ratio and
  reason counts. Large gap between complete_case and delisting_adjusted points
  to delisting/terminal names; execution_aware lower IC/returns reflects
  tradability, overnight timing and costs.
- `forward_return_missing` per horizon/year: tail missing near sample end is
  normal (label buffer); rising missing by year indicates data gaps.

### Window definitions
- `trading_days` requires exact t−w trading-day bar; missing bars yield NaN
  (or flagged carry). `valid_observations` uses last w valid bars and can span
  long suspensions; default research `max_calendar_span` caps it (52 days for
  w=20). Check `stale_rows`, `window_span_days` mean/p95/max.
- A large weight difference often comes from suspended-resume stocks: compare
  factor value match ratio, IC, top/bottom decile and Top30 portfolios of both
  modes (see `EXP5` results in `docs/PHASE3_RESULTS.md`).

### Stability & regimes (`stability.parquet`)
- Yearly Rank IC mean/positive ratio/worst year (library row + ic.parquet).
- Regime definitions are documented and use only data ≤ t (trailing 60-day
  benchmark return ±5% trend; benchmark 20-day vol vs trailing 250-day median);
  they are ex-post grouping labels, not tradable signals.
- market_cap / industry rows are visibly unavailable (never backfilled).

### Turnover, cost & decay (`factor_decay.parquet`, `turnover.parquet`)
- Factor autocorrelation & rank autocorrelation decay with holding horizon;
  half-life is only estimated when log|IC| fit passes R² ≥ 0.5 and sign
  consistency — otherwise status explains why.
- One-way turnover/cost estimates are proportional-cost approximations, not a
  backtest; the Phase 2 engine adds min commission, board lots, limit checks,
  cash drag and delisting settlement.

### Correlation & redundancy (`correlation.parquet`, `correlation_summary.json`)
- Opposite-direction equivalent (|corr| near −1) is the same signal with flipped
  sign (e.g. reversal_20 vs momentum_20); identical/scaled and same-family
  variants are not independent alpha sources.
- Incremental prediction: residual IC of B orthogonalised against A per date;
  residual_ic None means exact collinearity.

## 5. Parameter constraints / pitfalls

- Do not use `min_obs` smaller than the number of names in a cross-section.
- Do not compare cumulative NAV from overlapping H-day mean returns; NAV uses
  non-overlapping rebalances.
- Do not treat `execution_aware` as a portfolio backtest.
- Never exclude stocks using future delisting/ST info; filter with PIT data only.
- Report missing ratios whenever reporting IC/returns.

## 6. Error recovery

- Empty extreme/quantile groups → universe too small for `min_obs`/groups; lower
  groups or use a larger universe; groups may legitimately be empty.
- All-NaN IC → constant factor or insufficient observations; check data_quality.
- Window mode NaN spike → inspect suspension gaps and `max_calendar_span`.
- Negative/None metrics → inspect reason codes; missing return ratios.

## 7. Result validation

- Cross-check summary numbers against Parquet frames (e.g. extreme table,
  quantile group means, decay rows) and against `library_summary.parquet`.
- Verify the report matches artifacts (`research report --id` regenerates
  byte-identically).
- For any claimed cause, quantify with a controlled one-variable comparison
  (see `artifacts/research/experiments/exp*.json`) and state interaction/
  order-dependence caveats.

## 8. Research discipline

- Explore then confirm; label exploratory vs confirmatory; 2016–2025 has been
  viewed in Phase 2, so 2023–2025 is not pristine OOS for new hypotheses.
- Record diagnostics in the research artifact set; preserve failed runs; never
  tune thresholds on the evaluation sample to improve returns.

## 9. Output format

Structured answer:
1. what was checked (factor, window, universe, sample, horizon, research id);
2. observed numbers with units/percentages and uncertainty (t/HAC/n-overlap);
3. tail/nonlinearity/sample-bias/window/stability/correlation findings;
4. mechanism evidence and explicit alternative explanations;
5. data quality & limitations (coverage, unavailable fields, gaps);
6. recommended next controlled experiments and artifact paths.

## 10. Research memory update

Append diagnostic findings to the relevant doc (`docs/REVERSAL_20_RESEARCH.md`
or `docs/PHASE3_RESULTS.md`) with exact commands, data version and observed
numbers; note new experiment ids in `docs/PHASE3_PROGRESS.md`; keep failed runs.
