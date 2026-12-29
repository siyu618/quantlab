# Phase 7 Results & Final Acceptance (25 Questions)

Date: 2026-12-29 (Asia/Shanghai). Branch `phase7-paper-trading`. Existing production artifacts: `/Users/zhiyutian/quantlab/data` (`data_version` now `dv_78cf1f31192d`) and `/Users/zhiyutian/quantlab/artifacts`. Historical replays are isolated under `artifacts/paper/replay/` (git-ignored) and labelled `HISTORICAL_REPLAY` / DEMO.

## Status separation (do not conflate)
| layer | state | evidence |
|---|---|---|
| implementation complete | YES (code, CLI, docs, skills, tests) | `src/quantlab/paper/*`, `forward/protocol_v3.py`, `phase6/residual_fixes.py`; docs/PHASE7_*.md |
| synthetic tests pass | YES (all Phase 7 tests + existing suite; see Q22) | `pytest -q`, `ruff check .` |
| historical replay success | YES (60-day 7-account + 250-day, all reconciliations pass; 60-day engine comparison) | `artifacts/paper/replay/phase7_60d/`, `phase7_250d/` |
| real prediction generated | YES (9 TRUE_PROSPECTIVE signal 2026-12-29 → target 2026-12-30, pre-existing untouched; protocol v3 implemented for future generation) | `artifacts/forward/backups/pre_phase7_20261229T105923Z/`, `artifacts/forward/` |
| real simulated fill | NO → **PENDING** (target open 2026-12-30 09:30 CST; data not yet available at 2026-12-29 21:xx CST) | production paper DB has 0 orders/0 trades; accounts PENDING_START; freeze manifest for 2026-12-30 ready |
| realized forward return | NO → **PENDING** (exit open 2026-12-31 09:30 CST; earliest legal evaluation after 2026-12-31 data update) | 0 new EVALUATED; legacy 9 INSUFFICIENT_DATA preserved; evaluation lifecycle auto-retry tested |

## 25 acceptance answers

### 1. Are the hashes of the original 9 TRUE_PROSPECTIVE predictions unchanged?
**YES.** Pre-change backup audit (SQLite online backup API + byte copies + SHA-256) saved before any development:
`/Users/zhiyutian/quantlab/artifacts/forward/backups/pre_phase7_20261229T105923Z/audit_report.json` (18 observations; 9 TRUE_PROSPECTIVE; 42 files hashed; backup row counts/hashes verified).
Re-checked at end of work: all 18 observation immutable hashes match backup; all 42 payload files byte-identical; forward ledger sqlite 18 obs / 9 evals / 9 strategies unchanged (new evaluation attempts on production = 0). Original 9 hashes:
- low_volatility_top30 `4a38f522f92760f4` `10fdc035613c839b7cf313c6a425f4e25cd62d9977ae0ccf9ae30229ec256d03`
- ivol_proxy_top30 `4f4a7a6b70249e84` `e4a32246222512ddb7b82deef6174fb7c5cf60a2c0e653ec972281b1ea994bfe`
- csi500_index `538618823a9f00ce` `3f8bf43933af5ae72a648f0637dd5d4f3646f64f80a9c105dce22db8106a1461`
- theoretical_ew_market `581ef2076ad3a827` `4bc9f00d76c1620de2191ab90658075eebbf718e7759b3953884f2a475e2057f`
- max_lottery_low_top30 `d67d1a045c68a45c` `7cab4c6dbcf04492441aef6e05b5fd5d65acfc95bc40372816c2c8fd8dcb3966`
- random_top30_seed20260101 `d6ab9bfe9e484874` `eaf3b85d7a5b423ff388a69515e368889dca99539a0bc872521eb70da3d1dc89`
- reversal20_negative_control `dc05190a2e139d7c` `8ce68e260f42c96361b0f81649b184119651f3d43eacf348b5008f7f73cab813`
- min_float_market_cap_top30 `fb394f67dcb0b831` `be8463c056cfb209948189f4965c7ba003bfe0f30b0486edf6b59fdccd53fb74`
- low_amount_top30 `fe9e5f0d3476543a` `39607046adb281a5a1c23f0d4cd1233e770eb7b6b9b1f4c2d883c28e293feaf1`
No original prediction, hash, generation/commit time, frozen target holding, or evaluation file was modified. The 9 existing TRUE_PROSPECTIVE records are protocol v2 (committed_at strict rule); they were **not** upgraded to v3 proof (kept v2 class/hash); new CLI generation defaults to v3.

### 2. Current TRUE_PROSPECTIVE count?
**9** (read-only `SELECT provenance, count(*)` on `forward.sqlite`: TRUE_PROSPECTIVE=9, BACKFILLED=9, INVALID=0, INCONCLUSIVE=0). Paper import read-only copied the 9 signals as `A_REAL_FROZEN_SIGNAL` with `continuous_eligible=true` (`protocol_links` 9 rows; original hashes verified).

### 3. Completed return evaluations count?
**0 new validated EVALUATED returns** on production; 9 legacy `INSUFFICIENT_DATA` evaluation rows/files preserved untouched and re-evaluable. Real observations target 2026-12-30, exit 2026-12-31 → earliest legal evaluation is the exit open 2026-12-31 09:30 CST after data update. Synthetic lifecycle tests cover early/before-open/entry-only/partial-exit/late-data/suspension/delisting/repeat/fail-recover/legacy-upgrade.

### 4. Latest stock and index data dates?
`stock_bars` latest **2026-12-29** (5,575 symbols, 12,059,594 rows); `index_bars` latest **2026-12-29** (incremental sync added 2026-12-24..2026-12-29 for 000300/000905/000852/932000/000001/399006); `trade_calendar` max 2026-12-31; `stock_dividends` ex_date max 2026-12-30. Data version **`dv_78cf1f31192d`** (previous `dv_70baf4ef4ea4` preserved). Required indices 000300/000905/000852/932000 all present through 2026-12-29. Report: `artifacts/paper/data_completeness.json`; exchange close 15:00 CST ≠ local publication time noted.

### 5. Does early evaluation auto-recover?
**YES.** Lifecycle states `PENDING/WAITING_FOR_ENTRY/WAITING_FOR_EXIT/WAITING_FOR_DATA/PARTIALLY_EVALUATED/EVALUATED/BLOCKED/FAILED`; only validated `EVALUATED` is terminal/counts; waiting states retried on subsequent calls; append-only `evaluation_attempts` + JSON attempts + `evaluation_events`; repeated evaluate idempotent; legacy `INSUFFICIENT_DATA` re-evaluable; FAILED retriable. Tests: `tests/unit/test_phase7_forward_v2v3.py::test_eval_lifecycle_early_exit_repeat_and_idempotency`, `::test_eval_late_data_partial_exit_missing_index_fail_recover`, `::test_eval_partial_exit_data_and_legacy_upgrade` (all pass).

### 6. Is the persistence-time problem solved?
**YES for protocol v3; legacy v1/v2 preserved.** v3 flow: immutable payload (`payload_created_at`, `persistence_started_at`, `source_data_available_at`) → atomic write+fsync → DB commit (provisional INCONCLUSIVE) → fresh-connection + file sha256 verify → real-clock `persistence_confirmed_at` → immutable confirmation file+row. `TRUE_PROSPECTIVE` iff `source_data_available_at <= computed_at <= persistence_confirmed_at < target_execution_time`. Crossing open → BACKFILLED; crash/file-fail/DB-fail/interrupted confirmation → INCONCLUSIVE/INVALID and never backfilled (orphan payload refused confirmation on rerun). Tests: `test_v3_true_prospective_and_cross_open`, `test_v3_crash_unconfirmed_and_failure_injection`.

### 7. How many paper accounts initialized?
**9 accounts**: 7 tradable paper accounts `P001..P007` mapped to actual frozen forward strategy IDs (`low_amount_top30`, `min_float_market_cap_top30`, `low_volatility_top30`, `ivol_proxy_top30`, `max_lottery_low_top30`, `reversal20_negative_control`, `random_top30_seed20260101` v1.0.0) + 2 independent theoretical benchmark accounts `B001 theoretical_ew_market` and `B002 csi500_index`. Frozen protocol `paper_continuous_v1__6ba0c2406808` (content hash `6ba0c2406808a91cbc713ab8d89812f334f19f319952e754dd6b85c2703989fa`), frozen_at 2026-12-29T11:47:44Z (19:47 CST), effective_from 2026-12-30, `pre_open_frozen=true`, inception 2026-12-30, status `PENDING_START`, no trades.

### 8. Initial capital each?
**1,000,000 CNY each** (9 × 1,000,000 = 9,000,000 CNY notional; benchmarks indexed theoretical NAV, no 1M buying thousands of stocks).

### 9. Continuous carry-over?
**YES.** Account state/ledger/positions persist in `artifacts/paper/paper.sqlite`; no daily reset; `current_trading_date`, `entry_date`, `holding_days`, ledger history, avg cost, realized P&L carried across days; T+1 unlock only resets today-buy lock. 60-day replay: each of 9 accounts has 60 nav_history rows (540 total) and 7 paper reconciliations pass; 250-day replay: 250 rows each (2,250 total) and reconciliations pass; production 2026-12-29 prep run has 0 nav rows (before inception), 0 orders/trades, and freeze manifest `artifacts/paper/freeze/FORWARD_PAPER/2026-12-30.json` with 9 predictions.

### 10. Is T+1 correct?
**YES.** Buy increments `today_buy_quantity` (not sellable); `available = max(0, total - frozen - today_buy)`; `start_new_day` unlocks after trading day rollover; broker rejects same-day sells `t_plus_one`; sell over available rejected. Tests: `test_phase7_accounting.py::test_account_open_ledger_t1_fees_and_conservation`, `test_phase7_broker_oms.py::test_oms_no_churn_idempotency_t1_and_order_events`, property-based random sequence test (80 steps).

### 11. Min commission / stamp duty correct?
**YES.** Reuses `execution/costs.py`: commission 3bp with minimum 5 CNY per fill; **sell-side only** historical stamp duty 0.10% through 2023-08-27 and 0.05% from 2023-08-28; historical transfer fee both sides 0.006%→0.002%→0.001% from 2022-04-29; rounding to cents; slippage embedded in fill price once (informational SLIPPAGE ledger event has zero cash delta, verified not double-deducted). Broker unit tests assert buy stamp=0, sell 0.05% for 2024 dates, min commission, transfer; 250-day replay ledger: COMMISSION 11,940 events −104,859.59, STAMP_DUTY 5,528 −78,495.36, TRANSFER_FEE 11,940 −3,213.78, SLIPPAGE informational 160,696.25 (embedded).

### 12. Dividends / bonus / delisting correct?
**YES (tested and observed in replay).** Cash dividends credited on ex-date to shares held at prior close; transfer/bonus shares increase quantity with cost basis unchanged (floor share units); delisted holdings settled at last valid close with configurable haircut (default 0), never trapped at last price; symbol changes preserve quantity/basis. 60-day replay: 22 DIVIDEND events +11,616.72 CNY, 4 DELISTING_SETTLEMENT +99,407.20 CNY, 1,184 sells with stamp duty, 1 STALE_PRICE position retained; 250-day replay: 197 DIVIDEND +104,343.19 CNY, 9 BONUS_SHARE, 24 DELISTING_SETTLEMENT +608,251.67 CNY; unit test `test_dividend_bonus_delisting_symbol_change_and_stale_marks`; attribution ex-date reconciles with residual < 1 CNY.

### 13. Can an unlevered account go negative?
**NO under normal rules.** Cash buckets checked ≥0 on every ledger event; buys capped to cash (with frozen release); sells cannot exceed available; positions cannot go negative; overdraft raises `CashViolationError`; no leverage config; property test 80 random steps always non-negative cash/equity/positions. Delisting static sensitivity linear subtraction can look negative (e.g., p31 50%: final NAV 21,064.82 + static delta −202,166.56 = −181,101.74) but is **not** an achievable account NAV; full cash-constrained rerun (2016–2025 config, delisted_policy=haircut) gives: 50% final NAV **112,217.09**, min cash 0.77, min NAV 112,217.09; 100% final NAV **5.09**, min cash 0.77, min NAV 5.09 — cash_non_negative=true, nav_non_negative=true (`artifacts/research/phase6/audit/haircut_cash_constrained_rerun.json`).

### 14. Cash/position reconciliation result?
**All pass.** 60-day replay: 7/7 paper accounts `ok=true` (all 60 days); 250-day replay: 7/7 paper accounts `ok=true` (all 250 days); reconciliation rebuilds cash buckets/positions from ledger `_deltas`, cash chain continuity, per-trade fee events (one COMMISSION/TRANSFER_FEE, stamp only on sells), no duplicate keys/trades, NAV/identity checks. Production 2026-12-29 prep run: step 11 passes for all accounts; 0 orders/trades. Benchmark theoretical accounts reconciled separately (equity = nav × initial_capital). Deliberate corruption test blocks account and refuses further settlement (`test_pipeline_blocked_reconciliation_rejects_further_settlement`).

### 15. Is historical replay consistent with the backtest engine?
**Consistent within explained implementation differences (not identical).** 60-day replay (2026-09-30..2026-12-29) vs Phase 2 portfolio engine under matched capital/universe/factors/rebalance/costs for `low_amount_top30` (P001):
- Paper final NAV **0.869980** vs engine normalized **0.875364** (diff **−0.005384**);
- mean abs daily return diff **0.001811**, max **0.005530**; mean holdings overlap Jaccard **0.8576** (min 0.7143);
- fees paper **2,783.94** vs engine **3,222.11**; trades **284** vs **355**; orders **284** vs **355**;
- corporate actions: paper 1 dividend 201.00 CNY; engine 578 corporate-action rows, 2 delisting settlements;
- legitimate differences documented in `artifacts/paper/replay/phase7_60d/comparison_low_amount_top30.json` (factor/window-mode boundary selection, order sizing/sequence + partial/carry rules, Decimal cent rounding, dividend reconciliation vs adj-factor, no-churn identical targets, rejection policy, benchmark accounts excluded). Comparison covers all 60 daily dates, holdings, fees, trades, cash/positions, CA, delisting — not only final cumulative return.

### 16. 60-day replay result?
**Complete, all reconciliations pass.** 60 trading days 2026-09-30..2026-12-29, isolated DB `artifacts/paper/replay/phase7_60d/paper.sqlite`: statuses 41 COMPLETED / 19 COMPLETED_WITH_WARNINGS; **2,821 orders, 2,802 trades (1,618 buys, 1,184 sells), 17 rejected (3 delisted, 11 insufficient_cash, 1 limit_down, 2 limit_up), 3 deferred, 10 cancelled, 16,126 ledger events, 444 risk alerts**. Final NAV / cumulative: B001 0.829631/−17.04%, B002 0.849478/−15.05%, P001 0.869980/−13.00%, P002 0.728056/−27.19%, P003 1.018214/+1.82%, P004 0.947474/−5.25%, P005 0.979573/−2.04%, P006 0.598940/−40.11%, P007 0.818127/−18.19%; max drawdowns −5.28%..−39.89%; all 7 paper reconciliations true. Demo dashboard: `artifacts/paper/reports/dashboard_phase7_60d_replay_DEMO.html`.

### 17. 250-day replay result?
**Complete (recovered from interruption), all reconciliations pass.** 250 trading days 2025-12-18..2026-12-29, `artifacts/paper/replay/phase7_250d/paper.sqlite` (137 MB): 170 COMPLETED / 80 COMPLETED_WITH_WARNINGS (58 completed days skipped on resume; stuck RUNNING day recovered via idempotent step resume); **12,177 orders, 11,940 trades, 227 rejected (17 delisted, 178 insufficient_cash, 26 limit_down, 4 limit_up, 2 lot_size), 3 deferred, 98 cancelled, 68,266 ledger events, 2,094 risk alerts; CA: 197 DIVIDEND +104,343.19 CNY, 9 BONUS_SHARE, 24 DELISTING_SETTLEMENT +608,251.67 CNY; 2 STALE_PRICE positions retained**. Final NAV/cumulative: B001 0.814110/−18.59%, B002 0.889469/−11.05%, P001 0.838001/−16.20%, P002 0.629491/−37.05%, P003 0.924156/−7.58%, P004 0.910591/−8.94%, P005 0.949864/−5.01%, P006 0.449497/−55.05%, P007 0.839687/−16.03%; MDD −16.13%..−61.64%; all 7 paper reconciliations true; 250 nav points each (2,250 attribution account-days backfilled and reconciled). Summary: `artifacts/paper/replay/phase7_250d/replay_summary.json` (summary_hash `347f18a0217c5d721c9c3f32dccf9f973cedc5eed9f004745fe7427e41932388`).

### 18. Is the scheduler install-ready?
**YES (templates + doctor pass; nothing installed).** `configs/paper/scheduler.yaml` retry times 16:30/17:00/17:30/18:00/19:00/20:00 CST, single-instance flock, heartbeat, log rotation, doctor checks (timezone CST, dirs writable, lock free, data fresh, DB readable, disk, python); `scheduler install --dry-run` prints launchd plist with 6 StartCalendarInterval entries and returns `system_modified=false`; `scheduler doctor`: ok=true, 2 INFO-only non-fail items (no heartbeat yet, no plist installed). Evidence: `artifacts/paper/reports/scheduler_{doctor,status,install_dryrun}.json`. Installing requires explicit owner authorization (`--apply` + `QUANTLAB_ALLOW_TIMER_INSTALL=1`).

### 19. Was any system config modified?
**NO.** No launchd plist written (`~/Library/LaunchAgents/com.quantlab.paper.daily.plist` absent), no crontab entry, no login items, no system timers, no broker/credentials; only repo files + git-ignored artifacts under `/Users/zhiyutian/quantlab/artifacts` (backup/forward untouched; paper/replay/audit outputs) were written. Only owner-authorized data update was the real `index_bars` incremental sync (2026-12-24..2026-12-29) creating data version `dv_78cf1f31192d` while preserving prior version.

### 20. Phase 6 residual issues resolved?
**YES in code/tests + audited real artifacts; one formal-conclusion block remains by design.**
- Alpha Library primary signal: removed default first metric (`next(iter(...))`); explicit primary_signal_id/primary_factor_id/primary_metric/primary_horizon required for multi-entry tables; single unambiguous entry recorded as such; versioned migration `migrate_primary_fields` run on real phase6 DB (18 alphas migrated to new versions; old versions preserved; all 18 marked `REQUIRES_EXPLICIT_SELECTION` because real reports have multi-entry tables; artifact `artifacts/research/phase6/audit/alpha_primary_migration.json`; backup `artifacts/research/phase6/backups/pre_phase7_alpha_migration/phase6.sqlite`).
- Illiquidity plan hash: registered `30be93ce7625a88b` vs executed `8af036df8986da9e`; spec_hash identical (`d59b906a6614bc54`), data_version identical (`dv_c2545e79e4dc`), executed plan spec == registered spec; recompile diff = 108 fields, 105 compiler-derived/cache/derived-hash fields, 0 config/logic/data differences; registered plan JSON not persisted → mismatch classified **unexplained (most consistent with compiler/derived-hash change)**, `formal_conclusion_blocked=true`; report `artifacts/research/phase6/audit/plan_hash_phase6_auto_illiquidity_regime.json`.
- Hypothesis direction checks: validation now enforces primary metric path syntax, factor orientation, Rank IC/HAC t/long-short/return/Sharpe sign vs expected_direction, predicted_behavior direction wording, acceptance/rejection criteria types/numeric values; registration blocked on conflicts. Real read-only audit: 3 existing records flagged (`phase6_h_a_reversal_tail`, `phase6_h_auto_dup_probe`: expected POSITIVE vs RankIC HAC t <= −2; `phase6_h_f_tail_risk`: non-path primary metric); `artifacts/research/phase6/audit/hypothesis_conflicts.json`; existing immutable records not rewritten.
- Budget used_configs: `fix_budget_used_configs` + `budget_stats` verify and reconcile from artifacts with audit rows; real round-2 budget verified 5/60/60 caps, used 5/30/30 (`used_configs=30` consistent); tests cover fix and consume limits.
- Negative NAV from delisting haircut: static PnL sensitivity separated from achievable NAV with cash-constrained floor + full rerun helper; real p31 reruns 50%/100% show min cash 0.77, min NAV positive (112,217.09 / 5.09), never negative under unlevered rules; updated real audit artifact `artifacts/research/phase6/delisting_audit_phase7.json` (+md).

### 21. Dashboard browser acceptance done?
**YES (visual acceptance after layout revisions at 1440/1920/1280 widths; screenshots regenerated post-fix).** Offline self-contained HTML (no CDN/external requests; verified string checks) generated for formal forward (empty state, no fabricated returns: returns shown as `—`, charts empty-state) and DEMO-tagged 60-day replay (real replay artifacts only). Headless Chrome screenshots inspected at 1440×900, 1920×1080, 1280×800, and full 1440×3600: `artifacts/paper/reports/screenshots/{replay_1440,replay_1920,replay_macbook,replay_full,forward_empty,forward_full}.png`; HTML `artifacts/paper/reports/dashboard_forward_paper.html`, `.../dashboard_phase7_60d_replay_DEMO.html`. Verified above-fold KPIs, strategy table alignment/no clipping, Chinese industry names, negative returns red, alerts, cumulative/relative NAV, drawdown, strategy comparison, industry/cash/turnover/cost/contribution/forward accumulation/risk charts, single-account detail (positions/fills/pending/NAV/attribution/anomalies), DEMO banner on replay, empty state on formal.

### 22. Runtime / resources / tests?
- Full pytest: **471 passed, 1 skipped in 111.20s** (run after all review fixes, clean tree); ruff clean (`uv run ruff check .`, exit 0).
- 60-day replay wall time ~**607 s** (includes one-load panel signal precompute and 60 daily pipelines; 33 MB DB); 250-day replay first phase ~19 min + resumed 192 days in **6 min** (total ~25 min wall; 137 MB DB); unit test suite synthetic replay 12 days ~seconds.
- Peak replay memory ~2.4 GB RSS (38 GB machine); production paper prep run 2026-12-29 ~5 s; dashboard HTML 39 KB formal / 349 KB demo; scheduler doctor 13 checks.
- Test counts: baseline 432 passed, 1 skipped; Phase 7 adds 39 test functions: `tests/unit/test_phase7_forward_v2v3.py` (6), `test_phase7_accounting.py` (5), `test_phase7_broker_oms.py` (5), `test_phase7_pipeline.py` (7), `test_phase7_phase6_and_misc.py` (8), `test_phase7_replay.py` (1), `tests/integration/test_phase7_cli.py` (1), `test_phase7_review_fixes.py` (6 review-regression tests). Final: 471 passed, 1 skipped.

### 23. Remaining authenticity / data limits?
- Real forward observations target 2026-12-30: **no real simulated fill and no realized return yet** (honestly PENDING); production legacy 9 `INSUFFICIENT_DATA` evaluations preserved (not fabricated returns); existing 9 TRUE_PROSPECTIVE are v2 proof (not v3-confirmed; not upgraded).
- Historical replays 2016–2025 & loaded 2026 are **EXPLORATORY/HISTORICAL_REPLAY**, never prospective evidence; real historical replay results are losses for most strategies in these windows — reported as observed.
- Opening-auction volume/order-book depth/queue, exact partial fills, calibrated market impact unavailable → broker models are assumptions (documented disclosure); ADV/conservative caps use prior-day/ADV20 only.
- Data gaps remain: free-float shares for 253 delisted SH/SZ names only via estimated overlay; SH/BJ historical ST unknown; historical limit prices theoretical; some index/constituent limits; no broker/live orders/real money; no system timers.
- Benchmark B001 equal-weight universe uses all stock bars close-to-close approximation (theoretical, no costs/lots) and B002 CSI500 close index; theoretical NAV only.
- Track A Rank IC in paper signals uses frozen target scores (selected cross-section, disclosed) unless full cross-section stored; small-sample vol/Sharpe N/A INSUFFICIENT_HISTORY.
- Scheduler launchd relies on system timezone Asia/Shanghai (doctor checks); no timer installed.

### 24. What requires future trading days?
- **2026-12-30 after data update (evening, data may publish after 17:00 CST):** simulated fills at 2026-12-30 open for the frozen 2026-12-29 real signals (P001..P007), first marks/reconciliation/risk/report; earliest legal time for real simulated fills is 2026-12-30 open 09:30 CST, but processing requires 2026-12-30 bars available.
- **2026-12-31 after data update:** forward v2 evaluation matures (entry open 2026-12-30 → exit open 2026-12-31) for the 9 real TRUE_PROSPECTIVE observations; `daily run` step 12 / `forward evaluate` appends validated EVALUATED returns; earliest legal evaluation is 2026-12-31 open + data availability.
- Next weekly rebalance signal: 5 trading days after 2026-12-29 (calendar currently extends to 2026-12-31; future calendar/data update required); next true prospective prediction generation requires data update after a closed session and real clock strictly before next target open (protocol v3 persistence confirmation).
- True prospective forward validation beyond one observation requires future days/weeks accumulation; real 9-prediction realized return is PENDING.

### 25. Tomorrow's (and next-day) user commands?
```bash
export QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts
cd /Users/zhiyutian/orca/workspaces/quantlab/phase7-paper-trading
# 1) After 2026-12-30 close / data publication: update bars (stock + index) preserving versions
uv run quantlab data sync --datasets stock_bars,index_bars --index-symbols 000300,000905,000852,932000 --start 2026-12-30 --end 2026-12-30
# (or standard incremental update: uv run quantlab data update)
# 2) Run the daily paper pipeline for 2026-12-30 (executes frozen 12-29 real signals at 12-30 open locally; no broker)
uv run quantlab daily plan --date 2026-12-30 --json
uv run quantlab daily run --date 2026-12-30 --json
uv run quantlab daily audit --run-id day_forward_paper_20261230 --json
uv run quantlab account positions P001 --json
uv run quantlab account reconcile P001 --json
uv run quantlab daily digest --date 2026-12-30 --json
uv run quantlab daily report --date 2026-12-30 --json
uv run quantlab dashboard paper --output artifacts/paper/reports/dashboard_forward_paper.html
# 3) On 2026-12-31 after data update (through 2026-12-31): evaluate matured real forward signals
uv run quantlab daily run --date 2026-12-31 --json    # step 12 evaluates matured observations only
uv run quantlab forward evaluate --json
uv run quantlab forward audit --json
uv run quantlab forward status --json
uv run quantlab forward report --json
uv run quantlab forward digest --json
# Optional scheduler (only with explicit owner authorization)
uv run quantlab scheduler doctor --json
uv run quantlab scheduler install --dry-run
```
