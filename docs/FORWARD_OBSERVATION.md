# Forward Observation (Phase 6.0)

Code: `src/quantlab/forward/observation.py`; CLI: `quantlab forward init|register|status|generate|evaluate|report|audit [--json]`; storage `artifacts/forward/forward.sqlite` + immutable JSON payloads under `artifacts/forward/{strategies,predictions,evaluations,reports}`. Legacy `shadow` CLI and Phase 3.2/3.5 shadow modules remain unchanged and compatible.

## Frozen 9 observation strategies (all observation-only, no broker/orders)
| strategy_id | expression / definition | direction | top_n |
|---|---|---|---:|
| `theoretical_ew_market` | all PIT-eligible stocks equal weight | all | all |
| `csi500_index` | CSI 500 index 000905 (index observation, not tradable portfolio) | n/a | n/a |
| `low_amount_top30` | `rolling_mean(amount, 20)` | ascending | 30 |
| `min_float_market_cap_top30` | `float_market_cap` using repaired float overlay (estimated for delisted SH/SZ, never official) | ascending | 30 |
| `low_volatility_top30` | `rolling_std(daily_return, 20)` | ascending | 30 |
| `ivol_proxy_top30` | `rolling_residual_std(daily_return, market_return, window=21)` | ascending | 30 |
| `max_lottery_low_top30` | `rolling_max(daily_return, 21)` (avoid high MAX) | ascending | 30 |
| `reversal20_negative_control` | `negate(pct_change(close, 20))` (20d losers; negative control) | descending | 30 |
| `random_top30_seed20260101` | seeded uniform(random) from eligible universe, pre-registered seed 20260101 | random | 30 |

Each strategy registration freezes: factor expression/version, strategy config, model version `phase6-forward-v1`, universe definition (SH/SZ, exclude known ST research mode, suspended/zero-volume, listing >=250d), cost model (3bp commission min 5 CNY, historical sell stamp/transfer, 5bp slippage), data cutoff rule (latest closed trading day at generation), code fingerprint (`compute_implementation_fingerprint`), git commit, observation start rule (first target after registration with real timestamp), evaluation protocol, strategy content hash. Registration is immutable per (strategy_id, version); different content requires a version bump.

## Prediction record fields
`schema`, `observation_id`, `strategy_id`, `strategy_version`, `strategy_content_hash`, `generated_at` (real UTC now), `data_available_at` (cutoff 15:00 CST), `data_cutoff`, `signal_date`, `target_execution_date`, `target_execution_time` (target 09:30 CST), `target_symbols`, `target_weights`, `target_scores`, `n_eligible`, `eligible_symbols_sha256`, `expected_cost`, `execution_rules` (next_open, lot 100, board lots, T+1, long-only, no leverage, 5bp slippage), `source_data_hash` (warehouse data version), `source_code_hash` (implementation fingerprint), `git_commit`, `provenance`, `provenance_reasons`, `lifecycle_status`, `insufficient_reason`, `universe_definition`, `evaluation_protocol`, `immutable_prediction_hash`, `realized_execution` (initially null), `realized_return` (initially null), `observation_only=true`, `no_broker_no_orders=true`.

## Authenticity vs lifecycle (strictly separated)
- Immutable provenance: `TRUE_PROSPECTIVE` only if `data_available_at <= generated_at < target_execution_time` AND `data_cutoff == signal_date < target_execution_date` AND target is next trading day AND weights valid. Otherwise `BACKFILLED` (if generated after target open) or `INVALID` (cutoff/signal/target/weight violations).
- Append-only lifecycle: `PENDING`, `EVALUATED`, `MISSED`, `INSUFFICIENT_DATA`. Evaluation never mutates prediction files; provenance/timestamps are never overwritten. Derived `status` = INVALID / EVALUATED / MISSED / INSUFFICIENT_DATA / TRUE_PROSPECTIVE / BACKFILLED for display only.
- Idempotency key `(strategy_id, strategy_version, target_execution_date)`: identical hash regeneration returns `already_identical`; differing content/timestamp for same key raises `ForwardImmutabilityError`.
- Stale warehouse data: if latest bar < latest closed trading day, lifecycle is marked `INSUFFICIENT_DATA` with exact blocker reason; no fake prospective record.
- Evaluation: open(target date) → open(next trading day), equal-weight priced symbols, missing entry/exit bars excluded; all missing → `INSUFFICIENT_DATA` with reason; approximate buy+sell costs deducted for equities; index gross; no synthetic prices.

## Real data status and blockers (2026-12-29)
- Local real time at start: 2026-12-29 10:08 CST (Tuesday); latest warehouse bar was 2026-12-23 (stale by 3 trading days; Dec 24, 25, 28 closed).
- Live provider test (`get_stock_bars('000001', 2026-12-18..2026-12-29)`) succeeded and returned bars through 2026-12-28, confirming source incrementality.
- Incremental update launched preserving old versions: `data update --datasets stock_bars --concurrency 4 --refresh-days 5 --no-refresh-factors --resume`. `--background` child and concurrent multi-thread startup crashed inside `libmini_racer`; direct detached foreground process with concurrency 4 was stable and ran ~1.36 tasks/s across 9,428 tasks (progress tracked in `docs/PHASE6_PROGRESS.md`). Early small runs with concurrency 2/4 succeeded; failure mode noted for future provider hardening.
- Because update was still running during development, no true prospective record was generated until data freshness was restored. First true prospective window: after 2026-12-29 close (15:05 CST) using 2026-12-29 bars for target 2026-12-30 09:30 CST — or after update completes if generating for 2026-12-29 target would be after open (backfilled). Actual outcome is recorded in `docs/PHASE6_RESULTS.md` and `artifacts/forward/reports/forward_report.json`.
- Historical backfilled test records, if any, are labelled `BACKFILLED` and never counted as prospective.
- Optional scheduling examples are documented in `docs/PHASE6_RESULTS.md`; **no launchd/cron/system timer was installed** (requires explicit owner authorization).

## Audit (`forward audit`)
Verifies: payload files exist, immutable hash matches DB and payload, data_cutoff <= signal_date, target > signal, generated_at >= data_available_at, TRUE_PROSPECTIVE label satisfies timestamp/cutoff rules, weight sums/non-negativity, no duplicate keys, recent scheduled targets with no pre-target record reported as `MISSED`. Audit never alters records.

## Tests
`test_forward_timestamps_immutability_cutoff_and_evaluation`: init/register 9 strategies, true prospective with now between close and target open, required fields, cutoff == signal, target open clock, idempotent regeneration, conflicting timestamp refused, missing next bars → INSUFFICIENT_DATA, audit clean, backfilled store classification, report files. CLI test covers all forward subcommands.
