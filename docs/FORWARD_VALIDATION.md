# Forward Validation & Governance (Phase 3.2)

This document records the sample-usage audit, held-out-set management,
hypothesis register, frozen parameters and the local **Shadow Portfolio**
capability built in Phase 3.2 (Experiment 11, artifact
`artifacts/experiments/phase3_2/exp11_governance.json`).

Nothing here is independent out-of-sample evidence for 2016–2025. All
2016–2025 Phase 3.2 experiments are **exploratory**: the period (including
2023–2025) has already been viewed in Phase 2/3/3.1, and 2026 bars are already
loaded in the warehouse (`dv_2718f96460ed`, 1,302,618 bars for 1,652 symbols up
to 2026-12-23). Loading data does not make a year untouched.

## 1. Data-usage audit (Experiment 11)

Observed on the real warehouse on 2026-12-26:

| Item | Observed value |
|---|---|
| Warehouse data version | `dv_2718f96460ed` (extends Phase 1.5 base `dv_aa0f5ec7e4e8`, 17,408 legacy partitions unchanged) |
| Latest `stock_bars` date | 2026-12-23 |
| 2026 stock-bar rows | 1,302,618 (1,652 symbols) |
| Artifact files with "2026" in the name (`data_reports/`, `research/`, `experiments/`, `backtests/`) | 30 (listed in `exp11_governance.json` → `data_audit.examples_2026_related_artifacts`) |
| `frozen_params.viewed_intervals` | 2015-01-01 .. 2025-12-31 (Phase 2/3/3.1; exploratory, not holdout) |
| Unverified pristine intervals | 2016–2025; 2026 (loaded in warehouse, coverage/audit reports only) |
| Configured forward-validation start | next trading day after the latest warehouse bar = **2026-12-24** |

Conclusion of the audit: **no historical interval can be certified as an
untouched independent holdout.** The Phase 3.2 report, artifacts, docs and
skills all carry `research_stage: exploratory`. Any confirmatory claim would
require a new pre-registered hypothesis evaluated strictly on data arriving
after 2026-12-23.

## 2. Hypothesis register (pre-declared in `configs/experiments/phase3_2.yaml`)

| ID | Hypothesis | Tests |
|---|---|---|
| H1 | 低流动性溢价主要来自小市值（规模效应） | exp1, exp2, exp3 |
| H2 | 控制市值后低流动性仍有独立预测能力 | exp2, exp3 |
| H3 | 收益主要来自低价股效应 | exp1, exp2, exp3 |
| H4 | 收益主要来自历史壳价值/重组等特殊事件 | exp4, exp5, exp6 |
| H5 | 收益集中于少数极端盈利股票 | exp4 |
| H6 | 收益集中于特定年份（2016–2020） | exp5 |
| H7 | ST/退市/停牌数据缺失或处理错误造成虚假收益 | exp6 |
| H8 | 固定滑点高估可成交收益，提高成本后策略失效 | exp7, exp8 |
| H9 | 资金容量受限，大资金下收益显著衰减 | exp8 |
| H10 | 降低换手/延长持有可改善风险调整收益 | exp9 |
| H11 | 策略可跑赢同市值等风格匹配随机组合 | exp10 |

No pre-set direction is claimed for any hypothesis; the evidence and verdicts
are in `PHASE3_2_RESULTS.md`, `LOW_LIQUIDITY_RESEARCH.md`,
`MICRO_CAP_RESEARCH.md`, `EXECUTION_REALISM.md` and `STRATEGY_CAPACITY.md`.

## 3. Frozen parameters and provenance

Experiment 11 records:

- `frozen_params.base_config` — full `PortfolioConfig.to_dict()` of the frozen
  Phase 3.1 Low Liquidity strategy and its `config_hash` (`69dd840eb7ac633d`;
  differs from Phase 3.1's hash only because Phase 3.2 added default-valued
  config fields with identical trading semantics — verified by exact metric
  match in Experiment 0);
- `frozen_params.experiment_config_hash` — hash of
  `configs/experiments/phase3_2.yaml`;
- `frozen_params.data_version` — `dv_2718f96460ed`;
- `frozen_params.implementation_fingerprint` — unified code fingerprint
  (`engine_hash`, `strategy_hash`, `factor_hash`, `execution_hash`,
  `data_hash`, `dependency_hash`, `git_commit`, `git_dirty_fingerprint`);
- `start`/`end` (2016-01-01..2025-12-31), `benchmark` (000905),
  strategy `low_liquidity`, factor `amount_mean_20`, `top_n=30`,
  `rebalance=weekly`, `initial_capital=1,000,000`.

Every Phase 3.2 artifact records the implementation fingerprint and data
version; result reuse is keyed on `config_hash + implementation_fingerprint +
data_version + override_hash` (`experiments/fingerprint.py`,
`experiments/batch.py`; see `tests/unit/test_phase32_fingerprint.py`).

## 4. Shadow Portfolio (local simulation only)

Module `src/quantlab/experiments/shadow.py`. It never connects to a broker,
never places orders, and creates no external scheduled tasks.

### 4.1 What is written

For every signal date *t* (after close, using data ≤ *t* only):

- `artifacts/research/phase3_2/shadow/predictions/{t}.json` — target list for
  the **next trading day's open** (top-30 lowest trailing 20-observation mean
  amount, SH+SZ PIT universe, listing ≥ 250 trading days, legacy ST
  exclusion), factor values, eligible-universe SHA-256, snapshot reference,
  `data_version`, implementation fingerprint, git commit, mode
  (`historical_replay` or `prospective_snapshot`).
- `artifacts/research/phase3_2/shadow/universe_snapshots/{t}.parquet` — the
  full eligible universe with factor values and the `selected` flag.

Write-once rule (`_write_once`): the immutable unit is the prediction
**content** — `schema`, `signal_date`, `target_date`, `strategy`, `factor`,
`params`, `symbols`, `factor_values`, `n_eligible`, `eligible_universe_sha256`,
`data_version`, `mode`. Regenerating identical content is idempotent
(`already_identical`). A provenance-only difference (same content, e.g. a newer
implementation fingerprint/git commit after a code fix) returns
`identical_content`, is counted in the summary (`already_identical_content`)
and leaves the historical file untouched (the old provenance stays recorded).
Any content difference raises `ShadowImmutabilityError` — nothing is ever
overwritten. The eligible universe in the prediction uses the same PIT
eligibility boundaries as the engine (execution-date delisting, ST checked on
signal and execution dates, listing age = `day_idx + 1 - listing_pos`).

### 4.2 Commands

```bash
# prospective snapshot for the latest warehouse close (target = next trading day's open)
uv run quantlab phase32 shadow generate --latest --top-n 30 --mode prospective_snapshot
# one-off / range historical replay (labelled historical_replay; NOT OOS)
uv run quantlab phase32 shadow generate --start 2016-01-01 --end 2025-12-31 --top-n 30 --mode historical_replay
uv run quantlab phase32 shadow generate --date 2026-12-23 --top-n 30 --mode prospective_snapshot
# validate saved predictions against subsequently arrived bars
uv run quantlab phase32 shadow validate [--start A --end B]
uv run quantlab phase32 shadow status [--json]
```

Daily forward operation after new data arrives: run `data update` (or targeted
sync) for the new trading day(s), then `shadow validate`, then
`shadow generate --latest` for the next target date. No automatic scheduler is
installed.

### 4.3 Observed state (2026-12-26; ledger regenerated after review fixes)

**Ledger versions:** session-1 predictions (fingerprint `9cde6780eca359d2`,
504/510 shared signal dates identical to the engine, 6 boundary mismatches due to
the off-by-one listing-age / signal-date delisting / ST-date discrepancies) were
archived to `artifacts/research/phase3_2/shadow_pre_fix_9cde6780/`; the current
ledger was generated under the fixed code/fingerprint in `exp11` (see
`exp11_governance.json` for the exact match ratio).

- 2,431 predictions saved: 2,430 `historical_replay` (2016-01-04 .. 2025-12-31)
  and 1 `prospective_snapshot` (2026-12-23 → target 2026-12-24), all under
  `data_version=dv_2718f96460ed`.
- 2,430 validated (2016-01-05 .. 2026-01-05), 1 pending (2026-12-24 target; no
  bar in warehouse yet). The 2026-01-06 .. 2026-12-22 dates were not replayed
  as predictions; they remain loaded history, not forward evidence.
- Historical-replay validation (daily rebalanced equal-weight top-30,
  adjusted open-to-next-open, fallback last valid close):
  gross annualized **24.65%** (cumulative 736.8%, MDD −36.5%, Sharpe 1.03),
  approximate-cost net annualized **20.89%** (cumulative 523.2%, MDD −39.0%),
  equal-weight-universe benchmark 7.76% annualized (cumulative 105.7%),
  daily excess t-statistic 3.99, hit rate vs equal weight 53.6%, daily return
  correlation with the weekly engine 0.906, average one-way daily turnover
  11.4% (cost assumption 10.6 bp per side).
- Consistency with the frozen weekly engine (Experiment 0): 504 / 510 shared
  signal dates (98.82%) select the identical 30 names. The 7 mismatches are
  boundary/tie cases between the shadow factor call (no calendar-span cap) and
  the engine factor (52-day research span cap), e.g. 2017-08-25 300375 vs
  300372; they are recorded in `consistency_vs_exp0_signals`.
- The historical replay differs from the frozen weekly engine (16.01%
  annualized) by construction: daily rebalance (not weekly), no lot/limit/T+1
  execution constraints, approximate costs, different universe snapshot file
  layout. It is a **validation harness for the prediction ledger**, not
  independent evidence of alpha.

### 4.4 Limitations

- Historical replay is in-sample (2016–2025 has been viewed); it cannot
  upgrade any conclusion to out-of-sample.
- 2026 bars are already present in the warehouse; 2026 is not a pristine
  holdout either. True prospective validation begins with data **after**
  2026-12-23, i.e. the saved 2026-12-23 prediction for 2026-12-24.
- Predictions inherit every data limitation in `MARKET_CAP_DATA.md` (legacy
  SZ-only ST for the frozen strategy; no opening-auction volume; theoretical
  limit model).
- The ledger is local files under `artifacts/research/phase3_2/shadow/`
  (git-ignored); they are immutable by convention and by the code guard, not by
  an external append-only store.

## Phase 3.3 — Shadow ledger provenance audit & exp14 (2026-12-26)

Phase 3.3 audits the Phase 3.2 ledger and adds a Phase 3.3 write-once ledger
(`artifacts/research/phase3_3/shadow/predictions/`, `exp14_shadow.json`):

- **Phase 3.2 ledger audit**: 2,431 records (2,430 `historical_replay` + 1
  `prospective_snapshot`). The single Phase 3.2 prospective record
  (signal 2026-12-23 → target 2026-12-24) was generated on 2026-12-26T12:44Z,
  **after** the 2026-12-24 09:30 CST (01:30Z) target open. It uses only
  2026-12-23 close data but fails `generated_at < execution_time`; it is
  reclassified as `backfilled_post_target` and is **not** counted as
  independent prospective evidence (0 true prospective records).
- **Phase 3.3 ledger (exp14)**: 30 predictions written under
  `data_version=dv_2718f96460ed` for 6 candidate portfolios
  (`low_amount_30`, `float_cap_30`, `float_cap_50`, `float_cap_100`,
  `matched_random_benchmark`, `equal_weight_benchmark`) over the last 5 trading
  signal dates available (2026-12-17 .. 2026-12-23):
  24 classified `historical_replay`, 6 classified `backfilled_post_target`
  (signal 2026-12-23 → target 2026-12-24, generated 2026-12-26),
  **0 true prospective predictions**.
- Provenance rules enforced in `experiments/phase33_shadow.py`: a prediction is
  `true_prospective` only if `generated_at < target open (09:30 CST)` and all
  inputs are known on/before the signal date; records are write-once by content
  (identical content idempotent, differing content raises and never overwrites);
  no broker, no real orders, no external scheduler.
- **Next genuine prospective signal**: the first warehouse bar after
  2026-12-23; run `data update`, then `phase33` shadow generation before the
  next open to obtain a record that satisfies `generated_at < execution_time`.
  Until then no out-of-sample confirmation exists.

## Phase 3.5 shadow forward validation (local simulation only)

- Module `src/quantlab/experiments/phase35_shadow.py`; CLI `quantlab shadow init|generate|validate|status|compare|report`; ledger `artifacts/research/phase3_5/shadow/`.
- Write-once prediction content hash; differing content raises and never overwrites; model/data/code versions, input cutoff, universe snapshot/hash, factor values, weights, bias audit gate and observation-only flags saved per prediction.
- Candidates (8): low_amount_30, float_cap_30/50 (bias diagnostics observation-only), family_equal_multi_factor_30, ridge_multi_factor_30, risk_constrained_multi_factor_30, cost_optimized_multi_factor_30, random_benchmark_30.
- True prospective rule: `generated_at < target execution open 09:30 CST (01:30 UTC)` AND all inputs available on/before signal date. As of 2026-12-28, latest warehouse bar is 2026-12-23, target 2026-12-24 open already passed when generation ran -> provenance `backfilled_post_target`, true prospective count **0**, validations pending.
- Optional launchd/cron templates exist under `configs/shadow/` only; no timer installed; no broker/live trading.
