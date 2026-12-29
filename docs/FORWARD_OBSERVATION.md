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
`schema` (`quantlab.forward_observation.v2` for new records; legacy v1 records preserved), `observation_id`, `strategy_id`, `strategy_version`, `strategy_content_hash`, `generated_at` (kept for compatibility; equals `started_at` for new records), `started_at` (real UTC when generation begins), `computed_at` (real UTC after factor evaluation/selection completes), `committed_at` (real UTC sampled immediately at write-once commit finalization, never before computation), `data_available_at` (cutoff 15:00 CST), `data_cutoff`, `signal_date`, `target_execution_date`, `target_execution_time` (target 09:30 CST), `target_symbols`, `target_weights`, `target_scores`, `n_eligible`, `eligible_symbols_sha256`, `expected_cost`, `execution_rules` (next_open, lot 100, board lots, T+1, long-only, no leverage, 5bp slippage), `source_data_hash` (warehouse data version), `source_code_hash` (implementation fingerprint), `git_commit`, `provenance`, `provenance_reasons`, `lifecycle_status`, `insufficient_reason`, `universe_definition`, `evaluation_protocol`, `immutable_prediction_hash` (v2 hash covers `started_at`/`computed_at`/`committed_at`; legacy v1 hash uses the original key set so old records stay valid), `realized_execution` (initially null), `realized_return` (initially null), `observation_only=true`, `no_broker_no_orders=true`. DB `observations` table adds nullable `started_at`, `computed_at`, `committed_at` columns via backward-compatible `ALTER TABLE` migration; old rows keep NULLs.

## Authenticity vs lifecycle (strictly separated)
- Immutable provenance: `TRUE_PROSPECTIVE` only if `committed_at < target_execution_time` (strict; equal boundary is NOT prospective) AND `started_at <= computed_at <= committed_at` AND `data_available_at <= started_at, computed_at, committed_at` AND `data_cutoff == signal_date < target_execution_date` AND target is next trading day AND weights valid. `generated_at` alone is never sufficient. Otherwise `BACKFILLED` (committed at/after target open) or `INVALID` (cutoff/signal/target/weight/timestamp-ordering violations). Legacy v1 records without `committed_at` are preserved unchanged; they can never be `TRUE_PROSPECTIVE` under the strict rule (audit flags a legacy TRUE_PROSPECTIVE as FAIL).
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
Verifies: payload files exist, immutable hash matches DB and payload (legacy v1 key set vs v2 key set), data_cutoff <= signal_date, target > signal, phase timestamp presence/ordering (`started_at <= computed_at <= committed_at`), `data_available_at <= started_at/computed_at/committed_at`, DB `committed_at` equals payload, `TRUE_PROSPECTIVE` label satisfies the strict `committed_at < target_execution_time` rule, weight sums/non-negativity, no duplicate keys, recent scheduled targets with no pre-target record reported as `MISSED`. Audit never alters records.

## Tests
`test_forward_timestamps_immutability_cutoff_and_evaluation`: init/register 9 strategies, true prospective with now between close and target open, required fields including started_at/computed_at/committed_at, cutoff == signal, target open clock, idempotent regeneration, conflicting timestamp refused, missing next bars → INSUFFICIENT_DATA, audit clean, backfilled store classification, report files. `test_forward_phase_timestamp_boundaries_and_legacy_records`: computed before target but committed after → BACKFILLED; committed_at == target_execution_time → not TRUE_PROSPECTIVE; invalid phase ordering → INVALID; identical-clock idempotent no-op vs conflicting timestamp refused with payload/DB unchanged; legacy v1 record hash preserved, audited clean as BACKFILLED, and legacy TRUE_PROSPECTIVE rejected. CLI test covers all forward subcommands.
