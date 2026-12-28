# Multi-Factor Research (Phase 3.5)

This document summarizes the multi-factor governance, screening and combination design and points to observed artifacts (numbers are recorded in `docs/PHASE3_5_RESULTS.md` and `artifacts/research/phase3_5/factor_screening.json`; no metric is fabricated here).

## Factor universe
Registered library: 64 factors exposed by `quantlab factor list` (CLAUDE.md historically mentioned 39 Phase 3 built-ins; the registry now exposes 64 including legacy/Phase 3.2/3.3 additions; `free_float_market_cap` is `data_availability=unavailable`, never substituted). Families: Size, Liquidity, Momentum, Reversal, Volatility, Price, Volume, Price-Volume, Technical, Risk Filter, Share Structure (mapped for governance).

## Screening outputs
For every factor: coverage overall/daily tail, 5d RankIC/Pearson IC/ICIR/HAC t/BH-FDR q, decay at 1/5/10/20d, 5-quintile monotonicity and spread, weekly rank stability, top/bottom decile turnover and cost proxy, yearly RankIC/sign consistency, style rank correlations (cap/float cap/amount/vol/momentum/reversal/price/age), industry R², extreme-tail coverage, correlation matrix, high-correlation (≥0.90) / opposite-equivalent (≤−0.90) pairs, same-formula different-window groups, approximate incremental IC, and unified bias audit levels.

## Governance
- Duplicate/high-correlation/opposite-equivalent factors and same-formula multi-window factors are clustered (complete-linkage |corr| threshold) and reduced to one representative per cluster/base; at most one factor per family (`max_per_family=1`) in model selection.
- Selected factor list, direction (training IC sign), weights and clustering are recomputed inside each walk-forward training window using only labels realized by the purge cutoff — never from full-sample or test data.
- Severely biased factors (Bias Audit critical FAIL) are barred from formal candidate Alpha, though exploratory outputs remain labelled.
- Multi-window same factor family cannot receive implicit over-weight: cluster dedupe + family cap + family-equal combiner.

## Findings to verify in results
Check `factor_screening.json` and `PHASE3_5_RESULTS.md` for: number of valid factors, number with |5d RankIC| > 0.005, barred factors, duplicate/opposite/same-window groups, and walk-forward selected factors per window. Full-sample screening is descriptive/exploratory only; no confirmatory claim.

## Reproduce
```bash
uv run quantlab factor list --json
uv run python scripts/phase35_run_screening.py
uv run python scripts/phase35_run_matrix_cd.py --groups C,D
uv run quantlab audit all --json
```
