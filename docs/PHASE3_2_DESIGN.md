# Phase 3.2 Design — Low Liquidity & Micro-Cap Alpha Research

**Status:** implementation complete (code); real-data results in `docs/PHASE3_2_RESULTS.md`.
**Research stage:** exploratory (2016–2025 has been viewed in Phase 2/3.1; 2026 data
is already loaded in the warehouse; no pristine holdout claim).

## 1. Objective and falsification-first principles

Phase 3.1 found that a weekly low-liquidity strategy (bottom-30 by 20-day average
traded amount, equal weight, next-open execution, 1M CNY initial capital) earned
+318.73% cumulative / +16.01% annualised / Sharpe 0.798 / MDD −46.10% over
2016–2025. Phase 3.2 treats that result as a **hypothesis to falsify**, not as
validated alpha:

- No pre-set conclusion; no metric is hard-coded; no parameter tuning on 2016–2025.
- All experiments, including failed/negative cells, are saved under
  `artifacts/experiments/phase3_2/` (or the configured artifacts dir).
- Every artifact records `data_version`, `config_hash`, implementation
  fingerprint and git commit.
- Unavailable data is recorded as a gap and marked unavailable; nothing is
  fabricated or back-filled from current snapshots.

## 2. Architecture overview

| Layer | Module | Phase 3.2 additions |
|---|---|---|
| Reference data | `providers/akshare_provider.py`, `providers/baostock_provider.py`, `data/portal.py`, `schemas.py` | PIT share capital (cninfo + Baidu-implied estimates), daily float shares (Sina raw `outstanding_share`), BaoStock ST/suspension intervals, CSRC quarterly industry snapshots, SW industry changes, SZ name changes, index bars (CSI 2000 `932000`) and constituents; `DataPortal` readers |
| Factors | `factors/library/market_cap.py`, `risk_liquidity.py`, `compute_engine.py` | 22 new factors (market cap/price/liquidity/trading risk); total 61 registered factors; PIT as-of share joins; `free_float_market_cap` marked unavailable |
| Execution / risk controls | `portfolio/config.py`, `portfolio/engine.py`, `execution/costs.py` | ADV20 participation cap, sqrt impact stress model, conservative open, delay 1/2 days, split 2/3/5 tranches, buffer exit rank, min holding days, turnover cap, per-symbol ST source (legacy/bao/merged), risk filters |
| Selection | `portfolio/selection.py`, `strategies/registry.py` | `double_sort`, `matched_random` (PIT matching buckets), percentile selection in `factor_top_k` |
| Experiment cache | `experiments/fingerprint.py`, `batch.py` | Unified implementation fingerprint, automatic cache invalidation on code change, shard fingerprint guard |
| Research layer | `experiments/low_liquidity_research.py` | Dense PIT panel, execution-aware forward returns, double-sort theoretical groups, neutralisation (OLS/rank-OLS/Huber IRLS), HAC/bootstrap IC, Fama-MacBeth, VIF collinearity |
| Experiments | `experiments/phase32.py` | Exp 0–11 orchestration, sharded matched random, attribution, governance |
| Shadow portfolio | `experiments/shadow.py` | Write-once daily PIT predictions + universe snapshots, validation against subsequent bars |
| Report | `report/phase32_html.py` | 25 required Chinese sections + 20-question appendix, independent Markdown summary |

## 3. Implementation fingerprint and result reuse

`experiments/fingerprint.py` hashes source files grouped into:

- `engine_hash`: portfolio engine/data/config/corporate actions/metrics/runner,
  accounting, universe/statuses/calendar, Phase 2 engine;
- `strategy_hash`: strategy registry + selection helpers;
- `factor_hash`: factor base/registry/compute/cache/preprocessing + all library files;
- `execution_hash`: cost model, execution models, trading rules;
- `data_hash`: portal/sync/store/parquet/schemas;
- `dependency_hash`: numpy/polars/pandas/pyarrow/duckdb/akshare/typer/pydantic/
  PyYAML versions and Python major.minor;
- `git_dirty_fingerprint`: code-only dirty file hashes (docs/artifacts/data and
  `*.md`/`*.txt` are ignored so documentation edits never invalidate results).

`BatchJobRunner` records the full metadata (git commit, dirty fingerprint,
engine/strategy/factor/execution/data/dependency hashes) and only reuses a record
when `config_hash`, `factor_window_mode`, `factor_max_calendar_span`,
`implementation_fingerprint`, `data_version`, `override_id`, `override_hash` and
`status=ok` all match. On implementation change, old records are not reused and
previous fingerprints are appended to `implementation_history`. Batch groups and
shard merges refuse to mix implementation fingerprints (`merge_shard_records`,
`summarize_exp10`).

Tests: `tests/unit/test_phase32_fingerprint.py` covers deterministic reuse, cache
invalidation after strategy/execution/engine/factor/dependency edits, data input
change, docs-only edits, and shard mixing rejection.

## 4. PIT reference data

See `docs/MARKET_CAP_DATA.md` for full source probes, schemas, coverage and
limitations. Key rules:

- Every share-capital record stores `effective_date`, `announcement_date`,
  `available_date`, `total_shares`, `float_shares`, `free_float_shares`
  (unavailable), `change_reason`, `source`, `retrieved_at`, `is_estimated`.
- PIT join rule: latest record with `available_date <= signal_date`; official
  cninfo rows win over estimated rows with the same `available_date`.
- Estimated values (Baidu market cap × close implied shares) are always flagged
  `is_estimated=true`; never presented as official history.
- `free_float_market_cap` is registered `data_availability="unavailable"` and
  returns an empty panel.
- BaoStock ST/suspension coverage is per-symbol (coverage marker rows for
  successful zero-event queries; failed symbols remain UNKNOWN).

## 5. Factor library additions

All factors have metadata: mathematical definition, data dependency, window,
units, economic hypothesis, version/implementation hash, tests.

- Market cap: `market_cap`, `float_market_cap`, `free_float_market_cap`
  (unavailable), `log_market_cap`, `log_float_market_cap`.
- Price: `raw_close`, `log_price`, `price_percentile`, `low_price`.
- Liquidity: `amount_mean_5/10/20/60/120`, `amount_median_20`,
  `turnover_mean_20/60`, `volume_mean_20`, `amihud_20/60`,
  `zero_volume_ratio_20`, `volume_volatility_20`, `amount_volatility_20`.
- Risk: `volatility_20`, `downside_volatility_20`, `max_drawdown_60`,
  `suspension_days_60/250`, `days_since_resume`, `recent_missing_ratio`,
  `listing_age`.

Existing Phase 2/3 factors are reused where available; units come from the
canonical schema (amount CNY, turnover %, prices CNY, shares shares, returns
decimals). Tests: `tests/unit/test_phase32_factors.py`.

## 6. Execution models and selection extensions

Configurable in `PortfolioConfig`:

- `fill_model=adv20_amount_cap` + `max_participation`: cap each order at
  `max_participation × trailing 20-day average amount` known strictly before the
  open (order residual is reduced/rejected and tracked). Missing/suspended days
  inside the trailing 20-trading-day window count as zero turnover in the
  average (a conservative lower ADV); an order is rejected only when the
  window has no valid amount at all, and that rejection is counted in
  `adv_cap_rejected_orders`. When `conservative_open` and `adv20_amount_cap`
  are both enabled the tighter cap applies.
- `impact_model=sqrt`, `impact_y`, `impact_sigma_window`: stress-test assumption
  `impact = Y × sigma20 × sqrt(order_value / ADV20)`; not a calibrated estimate.
- `conservative_open`: never treat full-day volume/amount as open-auction
  capacity (cap by prior-day volume); reject buys at theoretical limit-up and
  sells at theoretical limit-down; invalid open prices unfillable.
- `execution_schedule`: `delay_1`, `delay_2`, `split_2`, `split_3`, `split_5`;
  later signals supersede unfinished tranches; expired residuals recorded.
- `buffer_exit_rank`: keep existing holdings while rank ≤ exit rank (e.g. enter
  top 30, exit after falling beyond 60).
- `min_hold_days`, `max_turnover_per_rebalance`: holding-period protection and
  one-way turnover cap scaling.
- `st_data_source` (`legacy`/`bao`/`merged`) and risk filters
  (`filter_exclude_st_unknown`, `filter_exclude_recent_gap_days`,
  `filter_exclude_long_suspension_run`, `filter_exclude_price_below`, etc.).
- Selection: `double_sort` (primary × secondary equal-count buckets),
  `matched_random` (PIT bucket matching on market cap/industry/price/volatility/
  liquidity/turnover), and `top_percentile` for `factor_top_k`.

All order checks use only information available at the execution open (signal
date data, prior closes/volumes, known corporate actions, ST intervals, limit
model). Tests: `tests/unit/test_phase32_execution.py`.

**Implementation-fingerprint review fixes (session 2):** factor panels cached
across tasks in a `BatchContext` now key on a content hash of any override
panel and on a signature of the factor reference bundle (previously an exp3
neutralised variant could reuse the cached raw factor); research-panel PIT
eligibility mirrors the engine boundaries (execution-date delisting, ST on
signal or execution date, listing age = `day_idx + 1 - listing_pos`); exp10
shard summaries validate current implementation fingerprint, data version,
full grid completeness and use the checked exp0 baseline; the theoretical
double-sort turnover is the equal-weight one-way traded fraction (not Jaccard)
annualised at 252/5 periods; full review in `PHASE3_2_REVIEW.md`.

## 7. Experiments 0–11

| Exp | Question | Design | Main artifacts |
|---|---|---|---|
| 0 | Exact Phase 3.1 reproduction | Frozen Phase 3.1 config; new run id | `exp0_reproduction.json` |
| 1 | Liquidity vs size/price/turnover/volatility | A–I strategies + J equal-weight + K/L/M indices, same engine; factor correlations, holdings overlap, return correlations, PIT style exposures | `exp1_decomposition.json`, `exp1_style_exposures.json`, `exp1_overlap.parquet`, `exp1_return_correlations.parquet`, `exp1_factor_correlations.parquet` |
| 2 | Double sort (S1 cap×amount, S2 amount×cap, S3 price×amount, S4 vol×amount) | Theoretical 5×5 and 10×10 gross group returns + estimated-cost columns; engine 5×5 full backtests; yearly heatmaps | `exp2/*` |
| 3 | Neutralisation & incremental predictability | Primary factor `amount_mean_20` (the strategy's original factor; bottom-30 engine variants) + complementary `amihud_20` robustness factor (`exp3_alt/`; top-30); daily cross-sectional OLS/rank-OLS/Huber IRLS; cap/industry/price/vol variants; HAC + block bootstrap IC; decile/extreme returns; Fama-MacBeth; VIF; residual distribution; engine backtests on OLS-level neutralised weekly panels (including the pre-window 2015-12-31 signal for the first rebalance) | `exp3/*`, `exp3_alt/*` |
| 4 | Return attribution & concentration | Per-symbol P&L reconciliation; trade statistics; marginal top-K concentration + HHI; post-hoc exclusion fixed-P&L and exclusion rerun | `exp4_*` |
| 5 | Yearly / rolling / event analysis | 2016–2025 yearly table; rolling 1–36m windows; drawdown recovery; public event windows; 2024 execution statistics | `exp5_yearly.json` |
| 6 | ST / delisting / suspension risk | Held-stock risk counts; controls A–J; delist haircut stress; PIT delist check | `exp6_risk.json` |
| 7 | Execution realism & slippage | M1 baseline, M2 fixed bps (0–200 + breakeven points), M3 ADV20 participation (0.1%–10%), M4 sqrt impact Y grid, M5 conservative open, M6 delay/split; fill/reject/lag/impact metrics; breakeven and loss attribution | `exp7_execution.json` |
| 8 | Capital capacity | 10万–10亿 × ADV20 participation 10%/1% + impact stress + slippage stress; return/cash/fill/beta; headline and per-invested-unit returns | `exp8_capacity.json` |
| 9 | Holdings / rebalance grid | Full 9 positions × 7 frequencies grid (63); percentile 0.5/1/2%; buffer 1.5×/2×/3× exit ranks; min hold 20/60/120d; turnover caps 10/25/50% | `exp9_grid.json` |
| 10 | Matched random benchmark | 7 matching variants × 100 deterministic seeds; empirical percentile/p-value; full-market random kept separate | `exp10_matched_random.json` |
| 11 | Governance & forward validation | Data usage audit, viewed intervals, hypothesis register, frozen parameters, shadow predictions + validation | `exp11_governance.json` |

All experiments are exploratory and share the same data version, universe, cost
model and engine unless explicitly varied.

## 8. Shadow portfolio

`experiments/shadow.py`:

- `generate_predictions`: for each signal date t, uses only data ≤ t (PIT
  universe, trailing `amount_mean_20`, min listing days, legacy ST exclusion),
  selects lowest top-30, targets next trading day's open, writes:
  - `shadow/predictions/{signal_date}.json` (symbols, factor values, eligible
    universe hash, data version, implementation fingerprint, mode);
  - `shadow/universe_snapshots/{signal_date}.parquet` (eligible universe list).
- **Write-once**: identical regeneration is idempotent. The immutable unit is
  the prediction *content* (schema, signal/target dates, strategy, factor,
  params, symbols, factor values, eligible-universe hash, data version, mode);
  a provenance-only difference (e.g. a newer implementation fingerprint with
  identical predictions) returns `identical_content` and leaves the historical
  file untouched; any content difference raises `ShadowImmutabilityError`.
- `mode`: `historical_replay` for backfilled 2016–2025 predictions (explicitly
  NOT independent out-of-sample evidence) and `prospective_snapshot` for the
  latest available close.
- `validate_predictions`: enters at target-date adjusted open, exits next
  adjusted open (fallback last valid close), builds gross and approximate-cost
  daily shadow NAV, equal-weight universe benchmark, tracking error, hit rate,
  turnover, pending list; writes `validation.json` and `validation_nav.parquet`.
- No broker connection, no real orders, no external scheduled tasks.

## 9. CLI

```
uv run quantlab phase32 run [--config configs/experiments/phase3_2.yaml] [--groups exp0,...,report] [--force] [--background]
uv run quantlab phase32 run --groups exp10 --shards 4 --shard 0 [--background]
uv run quantlab phase32 summarize --group exp10
uv run quantlab phase32 status [--json]
uv run quantlab phase32 resume [--groups ...] [--background]
uv run quantlab phase32 report [--output PATH]
uv run quantlab phase32 shadow generate (--latest | --date YYYY-MM-DD | --start A --end B) [--mode historical_replay|prospective_snapshot]
uv run quantlab phase32 shadow validate [--start A --end B]
uv run quantlab phase32 shadow status [--json]
```

## 10. Reproducibility

- Same code + config + data version → identical metrics/NAV/trades.
- Report regeneration from saved artifacts is byte-identical (deterministic
  Plotly div ids, sorted JSON, no wall-clock strings).
- Report and summary are generated only from saved artifacts; missing artifacts
  render as “尚未运行”.
