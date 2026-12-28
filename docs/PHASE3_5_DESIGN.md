# Phase 3.5 Design — Multi-Factor Alpha Model, Risk Model & Portfolio Optimization

**Branch**: `siyu618/phase3-5-multifactor` (base `af6c9a4`, Phase 3.3 final)
**Data version**: `dv_2718f96460ed` + research overlay `rem_phase35_v1` (raw/standardized warehouse is never modified in place)
**Research stage**: **EXPLORATORY** — 2016–2025 has been viewed in Phases 2/3/3.1/3.2/3.3 and 2026 bars are loaded; no interval is a pristine holdout.

## Target pipeline

`Data → Universe → Factor Library → Factor Selection → Alpha Model → Risk Model → Portfolio Optimization → Execution → Backtest → Attribution → Research Report → Forward Validation`

Modules are decoupled and replaceable:

| Layer | Code | Notes |
|---|---|---|
| P0 data remediation | `data/remediation.py`, `scripts/phase35_fetch_tencent.py`, `scripts/phase35_build_remediation.py` | Tencent turnover-implied float shares for 253 delisted SH/SZ symbols; overlay only, all rows `estimated` |
| Bias audit | `validation/bias_audit.py` | 10 bias types, PASS/WARNING/FAIL/INCONCLUSIVE, CLI `audit` |
| Factor screening/governance | `experiments/phase35_screening.py`, `alpha/selection.py` | 64 registered factors (1 unavailable), weekly cache, training-only selection |
| Alpha models | `alpha/{base,weighting,combination,ml,evaluation,prediction}.py` | 8 combiners + Linear/Ridge/Lasso/ElasticNet/LightGBM |
| Risk model | `risk/{base,exposures,covariance,specific_risk,factor_risk,attribution,constraints}.py` | lightweight weekly style model, `Sigma = X F X^T + D`, low-rank operators |
| Optimization | `optimization/{base,equal_weight,minimum_variance,mean_variance,risk_parity,turnover,cost_model,solver}.py` | 8 methods, explicit constraints/fallback, engine hook `optimized_weights` |
| Walk-forward | `validation/{purged_split,walk_forward}.py` | rolling/expanding/purged/nested, purge + embargo, stitched continuous test backtest |
| Attribution | `experiments/phase35_common.py`, `scripts/phase35_run_attribution.py` | factor/style/industry/specific + costs/cash/unfilled/delisting; reconciliation |
| Shadow forward | `experiments/phase35_shadow.py` | write-once local ledger, true prospective rules, 8 candidates |
| Model registry | `models/registry.py` | immutable versions, explicit status history, payload checksum/schema validation |
| Report | `report/phase35_html.py` | 30-section Chinese interactive HTML, byte-identical regeneration |

## Experiment groups (`configs/experiments/phase3_5.yaml` pre-registered)

- **A benchmarks**: A1 CSI500 (000905), A2 CSI1000 (000852), A3 EW universe gross (costs off), A4 EW tradable, A5 random selection (seed 0), A6 style-matched random nearest (market_cap, industry, amount, volatility).
- **B single factor**: B1 min float cap (remediated primary + preserved pre-remediation reference flagged rejected), B2 min total cap, B3 low amount, B4 low volatility, B5 moderate reversal (rank band 11–110, random seed 0).
- **C multi-factor (walk-forward)**: C1 equal weight, C2 equal rank, C3 family equal weight, C4 historical IC, C5 historical ICIR, C6 covariance adjusted, C7 orthogonalized.
- **D ML (walk-forward)**: D1 Linear, D2 Ridge, D3 Lasso, D4 ElasticNet, D5 LightGBM (excess 5d return label; risk/style/cap/liquidity/market-state features).
- **E optimization with fixed Alpha (C3)**: E1 EW, E2 alpha rank, E3 inverse vol, E4 min variance, E5 mean variance, E6 risk parity, E7 risk-constrained, E8 cost-aware.

Frozen base config for portfolio engine: 2016-01-01..2025-12-31, initial capital 1,000,000 CNY, weekly rebalance, 30 names equal weight, min listing 250 trading days, max weight 10%, cash buffer 1%, commission 3bp min 5 CNY, historical stamp duty/transfer fee, 5bp slippage, board lots, theoretical limit checks, research universe mode (SH/SZ), delisted settle at last close, benchmark 000905.
Walk-forward models use rolling 3y train / 6m valid / 6m test (step 6m, purge + 5 trading-day embargo) on weekly signal dates from 2019-07 to 2025-12; 2016–2019 is training only. Scores of test windows are stitched into ONE continuous engine backtest so cash/holdings carry across windows.

## Reproducibility
- Each artifact records `data_version`, `implementation_fingerprint`, `config_hash`, input hashes where engine artifacts are used.
- Scripts are checkpointed/resumable (per-run JSON, per-method target parquet, factor cache npy, risk cache npz, registry records).
- Commands: `uv run quantlab phase35 status|run|resume|report`, plus `audit`, `alpha`, `risk`, `portfolio optimize|analyze`, `walkforward run`, `model`, `shadow` apps.
- `scripts/phase35_*` scripts can be run individually; all are deterministic and safe to resume.

## Non-goals / documented gaps
No paid or company-internal data; no broker/live trading. Free-float shares, historical limit prices, opening-auction volume, announced delisting dates and calibrated impact are unavailable. 2016–2025 results are exploratory historical simulation, not a pristine out-of-sample claim.
